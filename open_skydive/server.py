"""Loopback-only interactive driver for Microsoft's OSWorld agent."""

import argparse
import json
import logging
from pathlib import Path
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from open_skydive.runtime import WINDOWS
from open_skydive.vm import Guest, DESK, local_session
from open_skydive.history import History, resume_context, resume_prompts
from open_skydive.agent import interactive_engine, weights, new_agent, run_task, StalePlan

URL = "http://127.0.0.1:7861"
ROOT = Path(__file__).resolve().parent / "web"
TOKEN = secrets.token_hex(32)
LOCK = threading.RLock()
NETWORK_PREF = DESK / "internet.txt"
REPETITION_PREF = DESK / "repetition.txt"


def saved_repetition_checks():
    try:
        return REPETITION_PREF.read_text(encoding="utf8").strip() == "on"
    except (OSError, UnicodeError):
        return False


def interactive_network():
    try:
        return NETWORK_PREF.read_text(encoding="utf-8").strip() == "on"
    except (OSError, UnicodeError):
        return False


class Session:
    def __init__(self, official, *, internet=None, history=None, repetition_checks=False):
        self.repetition_checks = repetition_checks
        self.history = history
        self.run_id = None
        self.desktop_id = secrets.token_hex(12)
        self.resumed_from = None
        self.resume_background = ""
        self.engine = interactive_engine(official)
        self.models = [] if official else [q for q in ("Q4", "Q5", "Q6", "Q8") if weights(q).is_file()]
        self.internet = internet
        self.guest = Guest(internet=internet)
        self.guest.fast_frames = not official
        self.stop = threading.Event()
        self.cv = threading.Condition(LOCK)
        self.paused = self.busy = self.inflight = self.closing = self.prepared = False
        self.status = "Starting"
        self.events = []
        self.step = self.revision = self.started = self.finished = 0
        self.limit = None
        self.pace = "fast"
        self.pending = None
        self.recent_file = None
        self.failed = self.task = self.instruction = ""

    def start(self):
        threading.Thread(target=self.engine.start, daemon=True).start()
        threading.Thread(target=self.prepare, daemon=True).start()

    def prepare(self):
        vm = self.guest
        try:
            vm.boot()
            if not vm.ready:
                return
            evidence = new_agent(self.engine, None).bootstrap_guest(vm)
            if not evidence["workspace"]["ok"]:
                raise RuntimeError("Could not prepare /tmp_workspace in the guest.")
            with LOCK:
                if self.guest is vm:
                    self.prepared = True
                    self.status = "Ready"
        except Exception as e:
            if self.guest is vm:
                self.failed = str(e)
                logging.exception("Preparing VM")

    def state(self):
        with LOCK:
            vm = self.guest
            if vm.ready and vm.process.poll() is not None:
                vm.ready = False
                vm.error = "Ubuntu stopped. Reset the desktop to restart."
                vm.view = None
            if self.engine.ready and self.engine.child and self.engine.child.poll() is not None:
                self.engine.ready = False
                self.engine.error = "Model stopped. Reload it in settings."
            err = vm.error or self.engine.error or self.failed
            ready = vm.ready and self.engine.ready and self.prepared and not self.closing
            elapsed = (self.finished or time.monotonic()) - self.started if self.started else 0
            return dict(
                ready=ready,
                busy=self.busy,
                engine=self.engine.name,
                model=self.engine.status,
                runId=self.run_id,
                desktopId=self.desktop_id,
                parentId=self.resumed_from["id"] if self.resumed_from else None,
                recording=self.history.mode if self.history else "off",
                repetitionChecks=self.repetition_checks,
                historyError=self.history.error if self.history else "",
                internet=vm.internet,
                networkError=vm.network_error,
                capture="QEMU" if vm.fast_frames else "OSWorld",
                desktop=vm.status,
                view=vm.view,
                error=err,
                quant=self.engine.quant,
                models=self.models,
                paused=self.paused,
                inflight=self.inflight,
                pace=self.pace,
                pending=self.pending,
                step=self.step,
                limit=self.limit,
                task=self.task,
                events=self.events[-300:],
                decisionCount=sum("decision" in e for e in self.events),
                status=self.status if ready else ("Error" if err else "Starting"),
                elapsed=round(elapsed),
                elapsedMs=round(elapsed * 1000),
            )

    def current(self, rev):
        return self.revision == rev and not self.stop.is_set() and not self.paused

    def next_plan(self):
        with self.cv:
            self.cv.wait_for(lambda: not self.paused or self.stop.is_set())
            if not self.stop.is_set():
                return self.revision, self.instruction, self.pace

    def dispatch(self, rev, fn, *args, **kwargs):
        with LOCK:
            if not self.current(rev):
                raise StalePlan
            self.inflight = True
        try:
            started = time.monotonic()
            result = fn(*args, **kwargs)
            if self.history:
                code = result.get("returncode") if isinstance(result, dict) else None
                self.history.add(
                    self.step,
                    "executed",
                    "Shell command" if fn == self.guest.run_bash_script else "Desktop action",
                    returncode=code,
                    durationMs=round((time.monotonic() - started) * 1000),
                )
            return result
        finally:
            with LOCK:
                self.inflight = False

    def review(self, rev, actions):
        with self.cv:
            if not self.current(rev):
                raise StalePlan
            self.pending = dict(id=secrets.token_hex(12), actions=actions)
            self.status = "Review next step"
            if self.history:
                self.history.add(self.step, "control", "Waiting for approval")
            self.cv.wait_for(lambda: self.pending is None or not self.current(rev))
            self.pending = None
            if not self.current(rev):
                raise StalePlan
            self.status = "Using Ubuntu"

    def notify(self, rev, step, phase, text=None, **meta):
        with LOCK:
            if not self.current(rev):
                raise StalePlan
            self.step, self.status = step, phase
            if text:
                self.events.append(dict(step=step, text=text, **meta))
                if self.history:
                    kind = (
                        "retry" if meta.get("retry") else "decision" if "tool" in meta else "notice"
                    )
                    self.history.add(step, kind, text, phase=phase, **meta)

    def work(self):
        try:
            status = run_task(self.engine, self.guest, self.task, self.limit, self)
        except Exception as e:
            status = "Task error"
            if not self.stop.is_set():
                logging.exception("Task error")
                with LOCK:
                    self.events.append(dict(step=self.step, text=str(e)[:350]))
                if self.history:
                    self.history.add(self.step, "error", type(e).__name__)
        if (
            self.history
            and self.history.mode == "screens"
            and not self.stop.is_set()
            and not self.paused
        ):
            try:
                frame = self.guest.screenshot()
                if not self.stop.is_set() and not self.paused:
                    self.history.add(self.step, "final", "Final desktop", image=frame)
            except Exception:
                self.history.add(self.step, "notice", "Final frame unavailable")
        with LOCK:
            self.finished = time.monotonic()
            self.status = "Stopped" if self.stop.is_set() else status
            if self.history:
                self.history.finish(self.status, round(1000 * (self.finished - self.started)))
            self.busy = self.paused = False

    def act(self, op, data):
        with self.cv:
            if self.closing:
                raise ValueError("Shutting down")
            if op in ("/recording", "/forget"):
                if not self.history:
                    raise ValueError("Run history unavailable.")
                try:
                    if op == "/recording":
                        if self.busy:
                            raise ValueError("Change recording between tasks.")
                        self.history.configure(data.get("mode"))
                    else:
                        self.history.delete(data.get("id", ""))
                except OSError as exc:
                    raise ValueError("Could not update run history.") from exc
                return
            if op == "/approve":
                if not self.pending or data.get("id") != self.pending["id"]:
                    raise ValueError("That step is no longer pending.")
                if self.history:
                    self.history.add(self.step, "control", "Batch approved")
                self.pending = None
                self.cv.notify_all()
            elif op in ("/stop", "/power"):
                if self.history:
                    self.history.add(self.step, "control", "Stop requested")
                self.closing = op == "/power"
                self.stop.set()
                self.cv.notify_all()
                if self.busy:
                    self.status = "Stopping"
            elif op == "/reset":
                if self.busy:
                    raise ValueError("Stop the current task first.")
                self.prepared = False
                self.guest.close()
                self.guest = Guest(internet=self.internet)
                self.desktop_id = secrets.token_hex(12)
                self.resumed_from = None
                self.resume_background = ""
                self.guest.fast_frames = not self.engine.official
                self.failed = self.task = self.instruction = ""
                self.recent_file = None
                self.run_id = None
                self.events = []
                self.step = self.started = self.finished = 0
                threading.Thread(target=self.prepare, daemon=True).start()
            elif op == "/repetition":
                if self.busy:
                    raise ValueError("Change repetition checks between tasks.")
                enabled = data.get("enabled")
                if type(enabled) is not bool:
                    raise ValueError("Choose On or Off.")
                try:
                    REPETITION_PREF.write_text("on" if enabled else "off", encoding="utf8")
                except OSError as exc:
                    raise ValueError("Could not save repetition setting.") from exc
                self.repetition_checks = enabled
            elif op == "/network":
                enabled = data.get("enabled")
                if type(enabled) is not bool or not self.guest.ready or self.guest.internet is None:
                    raise ValueError("Internet control is unavailable.")
                try:
                    self.guest.set_internet(enabled)
                    self.internet = enabled
                except (RuntimeError, OSError) as exc:
                    raise ValueError("Could not switch the Ubuntu internet connection.") from exc
                try:
                    NETWORK_PREF.write_text("on" if enabled else "off", encoding="utf-8")
                except OSError as exc:
                    raise ValueError(
                        "Network changed for this session only. Could not save preference."
                    ) from exc
            elif op == "/engine":
                quant = data.get("quant")
                if quant not in self.models or self.engine.official or self.busy:
                    raise ValueError("Switch models between tasks.")
                if not self.engine.ready and not self.engine.error:
                    raise ValueError("Model is still loading.")
                if self.engine.quant == quant and self.engine.ready:
                    return
                if not weights(quant).is_file():
                    raise ValueError("Model file missing. Restore the selected weights first.")
                self.engine.close()
                self.engine = interactive_engine(quant=quant)
                threading.Thread(target=self.engine.start, daemon=True).start()
            elif op == "/pace":
                if data.get("pace") not in ("fast", "follow", "review"):
                    raise ValueError("Unknown pace")
                self.pace = data["pace"]
            elif op in ("/pause", "/resume", "/steer"):
                if not self.busy or self.stop.is_set():
                    raise ValueError("Task is no longer active.")
                if op == "/steer":
                    note = self.prompt(data)
                    self.events.append(dict(step=self.step, tool="user", text=note))
                elif op == "/resume" and not self.paused:
                    return
                if self.history:
                    self.history.add(
                        self.step,
                        "control",
                        note if op == "/steer" else op[1:].capitalize(),
                        operation=op[1:],
                    )
                self.paused = op == "/pause"
                self.pending = None
                self.revision += 1
                self.status = "Paused" if self.paused else "Rechecking desktop"
                edits = [e["text"] for e in self.events if e.get("tool") == "user"]
                if self.resumed_from:
                    self.instruction, self.resume_background = resume_prompts(
                        self.task, self.resumed_from, edits
                    )
                else:
                    self.instruction = (
                        self.task + "\nThe user intervened. Inspect the current desktop. "
                        "Keep completed work and do not repeat it. "
                        "Later instructions take priority.\n" + "\n".join(edits)[-4000:]
                    )
                self.cv.notify_all()
            elif op in ("/run", "/continue"):
                if self.busy or not self.state()["ready"]:
                    raise ValueError("Desktop or model is busy.")
                limit = data.get("limit")
                if limit is not None and (type(limit) is not int or limit < 1):
                    raise ValueError("Enter a positive whole number or leave the limit blank.")
                context = None
                note = ""
                if op == "/continue":
                    if not self.history:
                        raise ValueError("Run history unavailable.")
                    if data.get("desktopId") != self.desktop_id:
                        raise ValueError("Ubuntu changed. Reopen the saved run to continue.")
                    rid = data.get("id", "")
                    try:
                        source = self.history.read(rid)
                        if source["id"] != rid:
                            raise ValueError("Invalid run ID.")
                        context = resume_context(source, data.get("through"), self.desktop_id)
                        task = self.prompt(source)
                    except (OSError, KeyError, TypeError, AttributeError) as exc:
                        raise ValueError("Saved run unavailable.") from exc
                    if data.get("note"):
                        note = self.prompt({"task": data["note"]})
                    self.recent_file = None
                else:
                    task = self.prompt(data)
                self.resumed_from = context
                self.task = task
                self.instruction, self.resume_background = (
                    resume_prompts(task, context, [note]) if context else (task, "")
                )
                self.limit = limit
                self.status = "Rechecking desktop" if context else "Starting task"
                self.busy = True
                self.events = []
                if context:
                    self.events.append(
                        dict(
                            step=0, text=f"Resumed from step {context['step']} on the live desktop."
                        )
                    )
                    if note:
                        self.events.append(dict(step=0, tool="user", text=note))
                self.step = self.finished = 0
                self.started = time.monotonic()
                self.run_id = None
                if self.history:
                    self.history.begin(
                        task,
                        self.engine.name,
                        self.pace,
                        self.limit,
                        self.guest.internet,
                        repetition_checks=self.repetition_checks,
                        desktop_id=self.desktop_id,
                        resumed_from=context,
                    )
                    if self.history.active:
                        self.run_id = self.history.active["id"]
                    if note:
                        self.history.add(0, "control", note, operation="steer")
                self.stop.clear()
                threading.Thread(target=self.work, daemon=True).start()
            else:
                raise ValueError("Unknown action")

    @staticmethod
    def prompt(data):
        task = str(data.get("task", "")).strip()
        if not 1 <= len(task) <= 4000:
            raise ValueError("Use 1 to 4000 characters.")
        return task


voice_lock = threading.Lock()
voice = None


def transcribe(audio):
    import io

    global voice
    with voice_lock:
        if voice is None:
            from faster_whisper import WhisperModel

            voice = WhisperModel(
                str(DESK / "speech"),
                device="cpu",
                cpu_threads=4,
                compute_type="int8",
                local_files_only=True,
            )
        segments, _ = voice.transcribe(
            io.BytesIO(audio),
            language="en",
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return "".join(s.text for s in segments).strip()[:4000]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj, mime="application/json", status=200):
        content = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; connect-src 'self' ws://127.0.0.1:*; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(content)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass

    def do_GET(self):
        if self.headers.get("Host") != URL[7:]:
            return self.reply({}, status=403)
        if self.path == "/":
            page = (ROOT / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self.reply(page.encode(), "text/html; charset=utf-8")
        if self.path in ("/app.js", "/app.css"):
            mime = "text/javascript" if self.path.endswith(".js") else "text/css"
            return self.reply((ROOT / self.path[1:]).read_bytes(), mime + "; charset=utf-8")
        if self.path.startswith(("/novnc/core/", "/novnc/vendor/")) and self.path.endswith(".js"):
            root = (DESK / "novnc/package").resolve()
            script = (root / self.path[7:]).resolve()
            if script.is_relative_to(root) and script.is_file():
                return self.reply(script.read_bytes(), "text/javascript")
            return self.reply({}, status=404)
        if self.path == "/health":
            return self.reply({"service": "Mage OSWorld", "engine": session.engine.name})
        if self.headers.get("X-Session") != TOKEN:
            return self.reply({}, status=403)
        if self.path == "/state":
            return self.reply(session.state())
        if session.history and (self.path == "/runs" or self.path.startswith("/runs/")):
            parts = self.path.split("/")[2:]
            try:
                if not parts:
                    return self.reply(session.history.recent())
                if len(parts) == 1:
                    return self.reply(session.history.read(parts[0]))
                if len(parts) == 2:
                    return self.reply(session.history.frame(*parts), "image/jpeg")
            except (ValueError, OSError):
                pass
            return self.reply({"error": "Saved run unavailable."}, status=404)
        if self.path == "/screen":
            if not session.guest.ready:
                return self.reply(b"", "image/png", 204)
            return self.reply(session.guest.screenshot(local_session()), "image/png")
        self.reply({}, status=404)

    def do_POST(self):
        if (
            self.headers.get("Host") != URL[7:]
            or self.headers.get("Origin") != URL
            or self.headers.get("X-Session") != TOKEN
            or self.headers.get("Content-Type")
            != ("application/octet-stream" if self.path == "/voice" else "application/json")
        ):
            return self.reply({}, status=403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if self.path == "/voice":
                if not 0 < n <= 4000000:
                    raise ValueError("Recording too large.")
                try:
                    return self.reply({"text": transcribe(self.rfile.read(n))})
                except Exception:
                    logging.exception("Voice input")
                    return self.reply(
                        {"error": "Could not transcribe the audio locally."}, status=422
                    )
            if not 0 < n <= 32768:
                raise ValueError("Invalid request size")
            session.act(self.path, json.loads(self.rfile.read(n)))
        except (ValueError, TypeError) as e:
            return self.reply({"error": str(e)}, status=409)
        self.reply({"ok": True})
        if self.path == "/power":
            threading.Thread(target=self.server.shutdown).start()


def stop_demo():
    http = local_session()
    try:
        base = "http://127.0.0.1:7860"
        r = http.get(base + "/health", timeout=(0.25, 2), allow_redirects=False)
        if r.ok and r.json().get("model") == "microsoft/Mage-VL-Cowork":
            http.post(base + "/stop", json={}, timeout=3, allow_redirects=False)
            time.sleep(2)
    except Exception:
        pass


class DashboardServer(ThreadingHTTPServer):
    # Windows can bind a second live listener when SO_REUSEADDR is enabled.
    allow_reuse_address = not WINDOWS


def main(argv=None):
    global session, httpd
    parser = argparse.ArgumentParser()
    parser.add_argument("--official", action="store_true")
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args(argv)
    try:
        httpd = DashboardServer(("127.0.0.1", 7861), Handler)
    except OSError:
        if local_session().get(URL + "/health", timeout=3).json().get("service") == "Mage OSWorld":
            if args.open:
                webbrowser.open(URL)
            raise SystemExit()
        raise
    session = Session(
        args.official,
        internet=interactive_network(),
        history=History(),
        repetition_checks=saved_repetition_checks(),
    )
    session.history.recover()
    try:
        stop_demo()
        session.start()
        if args.open:
            webbrowser.open(URL)
        httpd.serve_forever()
    finally:
        session.stop.set()
        session.guest.close()
        session.engine.close()
        httpd.server_close()
