"""Fresh-VM acceptance tests. Launch only when the interactive service is stopped."""

import argparse
import json
import socket
import time
from open_skydive.server import Session
from open_skydive.agent import Engine, LOOKUP
from open_skydive.vm import DESK

CASES = {
    "files": "Open Files using the dock icon. Leave the Home folder visible. Do nothing else.",
    "editor": "Open Text Editor and type exactly Hello from Cowork in a blank document. Leave the document open and unsaved.",
    "docs": "Use the Files application to open the Documents folder. Leave that folder visible.",
    "shell": "Use bash to create /tmp_workspace/check.txt with just the text COWORK_OK. Confirm its contents with bash.",
    "calc": "Open the Calculator application and leave its window open. Do nothing else.",
}
TEXT_CHECK = """
import gi
gi.require_version("Atspi","2.0")
from gi.repository import Atspi
def children(node):
    return (node.get_child_at_index(i) for i in range(node.get_child_count()))
seen=[]
def verify(node, depth=0):
    if depth>15: return False
    if node.get_role() in [Atspi.Role.TEXT,Atspi.Role.PARAGRAPH] and node.get_text_iface():
        content=node.get_text_iface().get_text(0,-1).strip()
        if content: seen.append(content[:48])
        if content=="Hello from Cowork":
            return True
    return any(verify(child,depth+1) for child in children(node) if child)
d=Atspi.get_desktop(0)
apps=[app for app in children(d) if app and any(n in (app.get_name() or '').lower()
      for n in ['gedit','text-editor','text editor'])]
print("EXACT" if any(verify(app) for app in apps) else "MISSING "+str(([a.get_name() for a in apps],seen[:4])))
"""


def check(vm, case):
    if case == "shell":
        data = vm.run_bash_script("cat /tmp_workspace/check.txt")
        return data["returncode"] == 0 and data["output"].strip() == "COWORK_OK", "file content"
    windows = vm.run_bash_script("wmctrl -lx")["output"].splitlines()
    if case == "editor":
        result = vm.execute(["/usr/bin/python3", "-c", TEXT_CHECK], timeout=8)
        ok = any(
            any(name in w.lower() for name in ("gedit", "text-editor")) and "*" in w
            for w in windows
        )
        return ok and result["output"].strip() == "EXACT", str(
            (result["output"], result["error"][-140:], windows[-2:])
        )
    title = {"files": "home", "docs": "documents", "calc": "calculator"}[case]
    return any(
        title in w.lower().split(None, 4)[-1] and ("nautilus" in w.lower() or case == "calc")
        for w in windows
    ), str(windows[-2:])


def trial(engine, args, case):
    s = Session(False)
    s.engine = engine
    vm = s.guest
    if hasattr(vm, "fast_frames"):
        vm.fast_frames = not args.png
    try:
        start = time.monotonic()
        s.prepare()
        if not s.state()["ready"]:
            raise RuntimeError(s.state()["error"])
        s.limit = args.steps
        s.busy = True
        s.instruction = s.task = CASES[case]
        s.started = time.monotonic()
        s.work()
        elapsed = s.finished - s.started
        time.sleep(0.45)
        ok, evidence = check(vm, case)
        turns = [
            {
                k: event.get(k)
                for k in (
                    "step",
                    "seconds",
                    "decision",
                    "tps",
                    "tool",
                    "tokens",
                    "capture",
                    "prefill",
                    "decode",
                    "cache",
                )
            }
            for event in s.events
            if "decision" in event
        ]
        result = dict(
            test=case,
            model=engine.quant,
            ok=ok,
            elapsed=round(elapsed, 3),
            status=s.status,
            capture="qemu" if vm.fast_frames else "osworld",
            lookup=args.lookup,
            record_capture=args.record_capture,
            steps=s.step,
            boot=round(s.started - start, 1),
            turns=turns,
        )
        if not ok:
            print("Check failed", case, evidence[:340])
        print(case, "OK" if ok else "FAIL", s.status, s.step, round(elapsed, 2), "s", flush=True)
        return result
    finally:
        vm.close()


def idle():
    for port in (7860, 7861, 30001):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                raise SystemExit(f"Port {port} is busy or unavailable.") from exc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--models", nargs="+", default=["Q8"], choices=["Q8", "Q4", "Q5", "Q6", "BF16"]
    )
    parser.add_argument("--cases", nargs="+", default=list(CASES), choices=list(CASES))
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--steps", type=int, default=10)
    parser.add_argument("--png", action="store_true", help="Force the original OSWorld PNG capture")
    parser.add_argument("--record-capture", action="store_true")
    parser.add_argument("--lookup", action="store_true")
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    if not args.tag.replace("-", "").replace("_", "").isalnum():
        parser.error("Invalid tag")
    idle()
    root = DESK / "trials"
    root.mkdir(exist_ok=True)
    path = root / (args.tag + ".jsonl")
    with path.open("x", encoding="utf8") as output:
        for quant in args.models:
            engine = Engine(
                False,
                quant,
                record_capture=args.record_capture,
                cuda_options=LOOKUP if args.lookup else (),
            )
            try:
                engine.start()
                if not engine.ready:
                    raise RuntimeError(engine.error)
                for _ in range(args.rounds):
                    for case in args.cases:
                        row = trial(engine, args, case)
                        output.write(json.dumps(row) + "\n")
                        output.flush()
            finally:
                engine.close()


if __name__ == "__main__":
    main()
