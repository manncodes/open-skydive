"""Closed-loop tests. A fresh offline OSWorld guest per task, no host input."""

import argparse
import json
import re
import time
from unittest.mock import patch
from benchmarks.writing import CASES, Scenario, observe, sources
from open_skydive.server import Session
from open_skydive.agent import Engine, LOOKUP, NativeAgent
from open_skydive.history import History
from open_skydive.vm import DESK

PAGES = {
    "writer": (
        "Leon Park",
        "Dr. Leon Park",
        "Leon Park is a botanist at Pine Valley Gardens. He studies how orchids survive drought.",
    ),
    "here": (
        "Nora Bell",
        "Dr. Nora Bell",
        "Nora Bell is an astronomer at Riverbend College. She uses radio telescopes to study pulsars.",
    ),
    "researcher": (
        "Staff directory",
        "Dr. Mina Shah",
        "Dr. Mina Shah is a geologist with the Marble Ridge Observatory. "
        "She studies volcanic gases and built the first mobile field lab there in 2019.",
    ),
    "profile": (
        "Research profile",
        "Dr. Inez Hart",
        "Inez Hart is a marine ecologist at Juniper Institute. "
        "Her group uses underwater microphones to track dolphin migration. "
        "She received the Harbor Medal in 2023.",
    ),
    "notice": (
        "Service notice",
        "Cedar Library",
        "The main reading room is closed for repairs. "
        "The temporary reading room opens Monday at 10 am in Birch Hall. "
        "Borrowed books can be returned at the north entrance.",
    ),
}
CASES.update(
    {
        "writer": Scenario("Can you write about Dr. Leon Park here?", (), editor=True),
        "here": Scenario("Can you write about Dr. Nora Bell here?", (), editor=True),
        "researcher": Scenario("Take notes on who Dr. Mina Shah is.", (), editor=True),
        "profile": Scenario(
            "Use the profile visible in Chrome to take short notes on Dr. Inez Hart in Text Editor. Include her workplace, research and award year. Leave the notes visible and unsaved.",
            (),
            editor=True,
        ),
        "notice": Scenario(
            "Read the visible library notice. In Text Editor draft a two-sentence message to readers explaining where and when to read and where to return books. Leave it unsaved.",
            (),
            editor=True,
        ),
        "fault": Scenario(
            "Read ~/Documents/steps.txt and write a one-sentence reminder in ~/Documents/reminder.txt that includes the item, person and date. Leave the original file unchanged.",
            ("reminder.txt",),
            "steps.txt",
            "Bring the blue projector to Noor on Friday.\n",
        ),
        "launch": Scenario(
            "Open Text Editor. Write a one-sentence invitation to a garden party on Friday. Leave the document visible and unsaved.",
            (),
            editor=True,
        ),
    }
)


class Trial(Session):
    def dispatch(self, rev, fn, *args, **kwargs):
        result = super().dispatch(rev, fn, *args, **kwargs)
        self.calls.append([self.step, fn.__name__, result.get("returncode")])
        return result


def setup(vm, key):
    data = sources(key)
    if key in PAGES:
        title, heading, para = PAGES[key]
        data["local.html"] = (
            "<!doctype html><title>" + title + "</title><body style='margin:100px auto;"
            "max-width:920px;font:26px/1.6 sans-serif'><h1>"
            + heading
            + "</h1><p>"
            + para
            + "</p></body>"
        )
    if data:
        create = "from pathlib import Path;import sys,json;d=Path.home()/'Documents';d.mkdir(exist_ok=True);[(d/k).open('x').write(v) for k,v in json.loads(sys.argv[1]).items()]"
        result = vm.execute(["/usr/bin/python3", "-c", create, json.dumps(data)])
        assert result["returncode"] == 0
    if key in PAGES:
        vm.run_bash_script("google-chrome file:///home/user/Documents/local.html >/dev/null 2>&1 &")
        for _ in range(30):
            if PAGES[key][0] in (observe(vm, key)["title"] or ""):
                break
            time.sleep(0.4)
        else:
            raise RuntimeError("Chrome fixture failed to load")
        time.sleep(0.7)
        if key in ("here", "writer"):
            program = "gedit --new-window" if key == "here" else "libreoffice --writer"
            vm.run_bash_script(program + " >/dev/null 2>&1 &")
            for _ in range(20):
                if measure(vm, key)["editor"] == "":
                    break
                time.sleep(0.35)
            else:
                raise RuntimeError("Editor fixture failed to load")


def measure(vm, key):
    state = observe(vm, key)
    if key == "writer" and "LibreOffice Writer" in (state["title"] or ""):
        probe = r"""
import gi,json
gi.require_version('Atspi','2.0')
from gi.repository import Atspi
def children(n):
    for i in range(min(85,n.get_child_count())):
        c=n.get_child_at_index(i)
        if c:yield c
def inspect(n,depth):
    role=n.get_role_name()
    if depth>14 or role in ('menu bar','tool bar','status bar','menu'):return
    if role=='document text':
        print(json.dumps('\n'.join(c.get_text(0,-1) for c in children(n) if c.get_role_name()=='paragraph')))
        raise SystemExit
    for c in children(n):inspect(c,depth+1)
for app in children(Atspi.get_desktop(0)):
    if app.get_name()=='soffice':inspect(app,0)
"""
        output = vm.execute(["timeout", "3", "/usr/bin/python3", "-c", probe], timeout=5)
        if output.get("output", "").strip():
            state["editor"] = json.loads(output["output"])
    return state


def trial(e, root, key):
    d = root / key
    d.mkdir()
    s = Trial(False, history=History(d))
    s.engine = e
    s.guest.log_path = d / "vm.log"
    s.calls = []
    s.limit = 10
    failed = False
    stream = NativeAgent.streamed_completion

    def inject(agent, data):
        nonlocal failed
        if key == "fault" and s.calls and not failed:
            failed = True
            return '</think>\nAction: Continue.\n<tool_call>\n{"name":"bash","arguments":{BAD}}\n</tool_call>'
        return stream(agent, data)

    print("boot", key, flush=True)
    try:
        s.prepare()
        if not s.prepared:
            raise RuntimeError(s.failed or s.guest.error)
        setup(s.guest, key)
        s.busy = True
        s.task = s.instruction = CASES[key].task
        s.history.begin(
            s.task, e.name, s.pace, s.limit, False, repetition_checks=s.repetition_checks
        )
        s.started = time.monotonic()
        with patch.object(NativeAgent, "streamed_completion", inject):
            s.work()
        time.sleep(0.45)
        out = measure(s.guest, key)
        row = dict(
            case=key,
            task=s.task,
            status=s.status,
            steps=s.step,
            seconds=round(s.finished - s.started, 2),
            calls=s.calls,
            injected=failed,
            observed=out,
            events=s.events,
        )
        (d / "result.json").write_text(json.dumps(row, indent=1), encoding="utf8")
        print(key, s.status, s.step, row["seconds"], str(out)[:420], flush=True)
    finally:
        s.guest.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("tag")
    p.add_argument("keys", choices=list(CASES), nargs="+")
    p.add_argument("--ctx", type=int, default=16384)
    args = p.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.tag):
        p.error("Invalid name")
    root = DESK / "trials" / args.tag
    root.mkdir()
    engine = Engine(
        quant="Q5",
        context_size=args.ctx,
        record_capture=True,
        cuda_options=LOOKUP,
        log_path=root / "cuda.log",
    )
    try:
        engine.start()
        if not engine.ready:
            raise RuntimeError(engine.error)
        for key in args.keys:
            trial(engine, root, key)
    finally:
        engine.close()
