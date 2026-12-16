"""Run quality checks on an isolated snapshot and a private model server."""

import argparse
import time
import threading
from unittest.mock import patch
from open_skydive.server import Session
from open_skydive.agent import Engine, LOOKUP, new_agent, _extract_hybrid_tool_calls, target_point
from open_skydive.quality import text_matches, editor_showing, guided_task
from open_skydive.vm import DESK

WRITE = "Make a text file called actions.txt on the Desktop listing the actions you can take on this computer."
FOLLOW = "Can you show me that file?"
TEXT = "Build #12: Save 50% & check A+B!"


def replay(quant):
    """Compare raw first predictions on fixed screenshots. No action is run."""
    root = DESK / "trials"
    tasks = [
        ("editor", f'Type exactly "{TEXT}" into this blank document. Leave it unsaved.'),
        ("desktop-actions", FOLLOW),
        ("desktop-actions", guided_task(FOLLOW, "actions.txt")),
        ("desktop-actions", "Open actions.txt on the desktop."),
        (
            "blank",
            "Use bash to write a list of 6 different things you can do on Ubuntu to ~/Desktop/actions.txt.",
        ),
        ("blank", WRITE),
    ]
    e = Engine(
        quant=quant,
        record_capture=True,
        cuda_options=LOOKUP,
        context_size=8192,
        log_path=root / "quality-replay.log",
    )
    try:
        e.start()
        if not e.ready:
            raise RuntimeError(e.error)
        post = e.http.post

        def cold(*args, **kwargs):
            kwargs["json"]["cache_prompt"] = False
            return post(*args, **kwargs)

        with patch.object(e.http, "post", cold):
            for image, task in tasks:
                a = new_agent(e, 15)
                obs = a._make_current_step_input(
                    {"screenshot": (root / (image + ".png")).read_bytes()}
                )
                response = a.call_llm({"messages": a._build_messages(task, obs)}, a.model)
                calls = _extract_hybrid_tool_calls(response.rsplit("</think>", 1)[-1])
                arguments = [c["arguments"] for c in calls if isinstance(c.get("arguments"), dict)]
                typed = [arg.get("text") for arg in arguments if arg.get("action") == "type"]
                print(
                    quant,
                    task[:60],
                    e.timings.get("predicted_n"),
                    "tokens",
                    [arg.get("action", "shell") for arg in arguments],
                    target_point(calls),
                    "exact" if typed == [TEXT] else "mismatch" if typed else "",
                )
    finally:
        e.close()


def run(s, task):
    s.started = time.monotonic()
    s.limit = 5
    s.events = []
    s.instruction = s.task = task
    s.busy = True
    s.work()
    print(
        task[:30],
        s.status,
        s.step,
        round(s.finished - s.started, 2),
        s.recent_file,
        [(e.get("tool"), e.get("point"), e.get("text", "")[:100]) for e in s.events],
    )
    return s.status


def suite(quant):
    results = {}
    root = DESK / "trials"
    root.mkdir(exist_ok=True)
    s = Session(False)
    s.engine = Engine(
        quant=quant,
        record_capture=True,
        cuda_options=LOOKUP,
        context_size=8192,
        log_path=root / "quality-engine.log",
    )
    vm = s.guest
    vm.log_path = root / "quality-vm.log"
    thread = threading.Thread(target=s.engine.start)
    try:
        thread.start()
        s.prepare()
        thread.join()
        if not s.state()["ready"]:
            raise RuntimeError(s.state()["error"])
        saved = run(s, WRITE)
        out = vm.run_bash_script("head -c 6000 ~/Desktop/actions.txt")
        rows = out["output"].strip().splitlines()
        print("saved", len(rows), len(set(rows)), repr(out["output"][:350]))
        results["write"] = (
            saved == "File verified"
            and bool(rows)
            and len(rows) == len(set(rows))
            and s.recent_file == "actions.txt"
        )
        if not rows:
            print("No original file. Seeding fixture for independent follow-up test.")
            vm.run_bash_script("printf 'Sample text\\n' > ~/Desktop/actions.txt")
        if not s.recent_file:
            print("Seeding reference for independent follow-up test.")
            s.recent_file = "actions.txt"
        time.sleep(1)
        opened = run(s, FOLLOW)
        results["direct"] = (
            opened == "File open"
            and s.step == 1
            and editor_showing(vm, "actions.txt")
            and "nautilus" not in vm.run_bash_script("wmctrl -lx")["output"].lower()
        )
        print(
            "correct window",
            editor_showing(vm, "actions.txt"),
            "file manager",
            "nautilus" in vm.run_bash_script("wmctrl -lx")["output"].lower(),
        )
        results["already_open"] = (
            run(s, "Open actions.txt on the desktop.") == "File open"
            and len(s.events) == 1
            and s.events[0].get("tool") == "verified"
        )
        for key, text in [
            ("exact", TEXT),
            ("multiline", "Caf\u00e9 \u2014 line one\nSecond line: 50% & $5\nDone."),
        ]:
            vm.run_bash_script("gedit --new-window --new-document >/dev/null 2>&1 &")
            time.sleep(1)
            if not text_matches(vm, ""):
                raise RuntimeError("No blank document in focus")
            status = run(s, f'Type exactly "{text}" into this blank document. Leave it unsaved.')
            results[key] = bool(status == "Text verified" and text_matches(vm, text))
        print(quant, results)
        return all(results.values())
    finally:
        vm.close()
        thread.join()
        s.engine.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("quant", choices=["Q5", "Q8", "BF16"])
    cli.add_argument(
        "--replay", action="store_true", help="Use the saved synthetic frames, without a VM"
    )
    args = cli.parse_args()
    if args.replay:
        replay(args.quant)
    elif not suite(args.quant):
        raise SystemExit(1)
