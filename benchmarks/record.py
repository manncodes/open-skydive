"""Record Cowork in a fresh offline guest. Only the desktop of the test VM is captured."""

import sys
import time
import json
import base64
import threading
import io
import hashlib
import logging
import re
from open_skydive.server import Session
from open_skydive.agent import Engine, LOOKUP
from open_skydive.history import History
from open_skydive.vm import DESK
from PIL import Image
import av

if len(sys.argv) != 2 or not re.fullmatch(r"[a-z0-9_-]+", sys.argv[1]):
    raise SystemExit("Usage: python -m benchmarks.record NEW_RUN_NAME")
from benchmarks.desktop import idle

idle()
label = sys.argv[1]
root = DESK / "trials" / label
root.mkdir(parents=True)


class Shoot(Session):
    def notify(self, rev, step, phase, text=None, **meta):
        super().notify(rev, step, phase, text, **meta)
        if text:
            print("Step", step, phase, text[:150], flush=True)


s = Shoot(False, history=History(root))
g = s.guest
g.log_path = root / "vm.log"
s.engine = e = Engine(
    quant="Q5",
    context_size=16384,
    record_capture=True,
    cuda_options=LOOKUP,
    log_path=root / "cuda.log",
)


def run(cmd):
    r = g.execute(cmd, timeout=30)
    if r.get("returncode") != 0:
        raise RuntimeError(str(r.get("error", ""))[:600])
    return r["output"].strip()


def py(code, *args):
    return run(["/usr/bin/python3", "-c", code, *args])


def launch(*cmd):
    return int(
        py(
            "import sys,subprocess as s;print(s.Popen(sys.argv[1:],stdin=s.DEVNULL,stdout=s.DEVNULL,stderr=s.DEVNULL,start_new_session=True).pid)",
            *cmd,
        )
    )


def sync():
    checks = []
    for _ in range(4):
        a = time.monotonic()
        guest = float(py("import time;print(time.time())"))
        b = time.monotonic()
        checks.append((b - a, guest - (a + b) / 2))
    return min(checks)[1]


def pull(name, p):
    size = int(run(["stat", "-c", "%s", name]))
    assert 0 < size < 500000000
    digest = run(["sha256sum", name]).split()[0]
    for chunk in (600000, 250000, 100000):
        try:
            with p.open("wb") as f:
                for off in range(0, size, chunk):
                    length = min(size - off, chunk)
                    block = py(
                        'import base64,sys;f=open(sys.argv[1],"rb");f.seek(int(sys.argv[2]));print(base64.b64encode(f.read(int(sys.argv[3]))).decode())',
                        name,
                        str(off),
                        str(length),
                    )
                    part = base64.b64decode(block, validate=True)
                    assert len(part) == length
                    f.write(part)
            assert p.stat().st_size == size and hashlib.sha256(p.read_bytes()).hexdigest() == digest
            with av.open(str(p)) as container:
                st = container.streams.video[0]
                ts = [pkt.pts for pkt in container.demux(st) if pkt.pts is not None]
                print(
                    "Verified",
                    len(ts),
                    "frames",
                    float((ts[-1] - ts[0]) * st.time_base),
                    "seconds",
                    digest,
                )
            return True
        except Exception:
            logging.exception("Transfer failure")
    return False


def snap(name):
    with Image.open(io.BytesIO(g.screenshot())) as im:
        im.save(root / (name + ".png"))


# All desktop activity below is from the same agent. Tasks are user-level goals.
TASKS = [
    "Using the graphical desktop, plan a small photography exhibition called Blue Hour. Create a Blue Hour folder in Documents using Files. In LibreOffice Writer make a short invitation with a centered bold title, a time and a venue. Save it as Invitation.odt in that folder. Then make a budget table in LibreOffice Calc for prints, frames and refreshments with a total. Save it in the same folder. Use only mouse and keyboard, no shell.",
    "Using the GUI, create a 3-slide LibreOffice Impress presentation about Blue Hour, an evening photography exhibition. Include a cover, a program, and an invitation. Pick a template, add the slide titles and a short text on each, then show the slides. Work only with mouse and keyboard.",
    "Use Files to open Pictures. Create a folder called Gallery and inside it create two subfolders called Portraits and Landscapes. Switch to list view, then return to Pictures. Use visible GUI controls only.",
    "In Text Editor, draft a short program for the Blue Hour opening. Include three timed events and one line inviting people to the gallery. Save it as Schedule.txt on the Desktop. Use only graphical controls.",
    "Use Calculator to work out the cost of 32 prints at 14 each plus 85 for framing. Then open LibreOffice Calc and make a two-column breakdown with a header and total. Use mouse and keyboard only.",
    "Use the Files app to go to the Desktop, find Schedule.txt, open it in Text Editor and change the title to Blue Hour Schedule. Save the changes and leave the document visible. GUI only.",
    "Open a new LibreOffice Writer document and create a certificate of appreciation for the Blue Hour volunteers. Center the title, make it large, write two original sentences and add the date. Use the graphical interface.",
    "Open LibreOffice Draw from Applications and use its drawing toolbar to make a simple gallery floor plan with a rectangle for the room and circles for three exhibits. Use the GUI only.",
    "Use the graphical desktop to open Documents and look inside the Blue Hour folder. Switch to list view and sort by name. Find and open the invitation if present. Leave it visible.",
    "Use the GUI to make a new LibreOffice Calc workbook for the gallery guest list. Enter Name, Arrival time and Guest count as headings, enter three fictional guests, then make the header bold.",
    "Open the Calendar app and look at the month of July. Switch to week view, navigate to the following week and return to today. Only use the visible controls.",
    "Using the GUI, make a volunteer rota for a photo show in LibreOffice Writer. Add a heading, then a small table with three shifts, the times and fictional volunteers. Leave it open.",
]


def count():
    return sum(
        sum(
            e["kind"] == "decision" and e.get("tool") in ("bash", "computer_use")
            for e in r["events"]
        )
        for r in runs
    )


def record():
    global runs
    runs = []
    screen = "1920x1080"
    assert "current 1920 x 1080" in run(["xrandr", "--current"])
    snap("start")
    path = "/tmp/desktop.mkv"
    offset = sync()
    pid = launch(
        "ffmpeg",
        "-loglevel",
        "error",
        "-nostdin",
        "-copyts",
        "-f",
        "x11grab",
        "-video_size",
        screen,
        "-draw_mouse",
        "1",
        "-framerate",
        "24",
        "-i",
        ":0",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-threads",
        "2",
        "-crf",
        "16",
        "-tune",
        "zerolatency",
        "-pix_fmt",
        "yuv420p",
        "-vsync",
        "passthrough",
        "-avoid_negative_ts",
        "disabled",
        path,
    )
    time.sleep(1)
    run(["kill", "-0", str(pid)])
    starts = {}
    seq = 0
    t0 = time.monotonic()
    try:
        while count() < 100 and time.monotonic() - t0 < 740:
            if not TASKS:
                break
            task = TASKS.pop(0)
            print("Beginning", count(), task)
            s.act("/run", {"task": task, "limit": 100 - count()})
            starts[s.run_id] = s.history.started + offset
            runs.append(s.history.active)
            (root / "run-starts.json").write_text(json.dumps(starts))
            while s.busy:
                time.sleep(0.15)
                if time.monotonic() - t0 > 740:
                    s.act("/stop", {})
                    break
                control = root / ("steer%d.txt" % seq)
                if control.is_file():
                    note = control.read_text(encoding="utf-8-sig").strip()
                    if note:
                        seq += 1
                        print("Direction", note)
                        if note == "NEXT TASK":
                            s.act("/stop", {})
                        else:
                            s.act("/steer", dict(task=note))
            while s.busy:
                time.sleep(0.1)
            print("Done", s.run_id, s.status, count(), round(time.monotonic() - t0, 2))
            if not s.prepared or s.failed:
                break
    finally:
        time.sleep(1.3)
        run(["kill", "-INT", str(pid)])
        time.sleep(0.7)
        snap("end")
        print("Clock drift", sync() - offset)
        while not pull(path, root / "desktop.mkv"):
            print("Waiting to retry transfer", flush=True)
            time.sleep(15)
        print("Captured", count(), (root / "desktop.mkv").stat().st_size)


try:
    t = threading.Thread(target=e.start)
    t.start()
    s.prepare()
    if not s.prepared:
        raise RuntimeError(s.failed or g.error)
    t.join()
    if not e.ready:
        raise RuntimeError(e.error)
    record()
finally:
    g.close()
    e.close()
