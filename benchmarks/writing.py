"""Independent OSWorld writing and stopping checks. Only touches new, disposable guests."""

import argparse
import hashlib
import json
import re
from unittest.mock import patch
from contextlib import nullcontext
import time
from dataclasses import dataclass
from pathlib import Path
from open_skydive.server import Session
from open_skydive.agent import Engine, LOOKUP, NativeAgent
from open_skydive.quality import LITERAL, OPEN, capability_list, guided_task
from open_skydive.vm import DESK

# Experiment only. The same instruction is used for every task, without
# access to the scorer, fixture, expected text, file names or step numbers.
HINT = (
    "Check every part of the request against the latest evidence. Work on one unmet "
    "requirement at a time. Once the required result is confirmed, terminate immediately. "
    "Do not rewrite completed work."
)
original_build = NativeAgent._build_messages


def with_hint(self, *args, **kwargs):
    messages = original_build(self, *args, **kwargs)
    messages[0] = dict(messages[0], content=messages[0]["content"] + "\n" + HINT)
    return messages


@dataclass(frozen=True)
class Scenario:
    task: str
    outputs: tuple
    source: str = ""
    data: str = ""
    editor: bool = False
    browser: bool = False


CASES = {
    "story": Scenario(
        "Open Text Editor and write an original three-sentence bedtime story about a lost kite finding its way home. Leave the story visible in an unsaved document.",
        (),
        editor=True,
    ),
    "handoff": Scenario(
        "Read ~/Documents/shift.txt. In ~/Documents/brief.md write a two-sentence update for the next shift in your own words. Mention the blocker and who will resolve it by when. Keep the original intact.",
        ("brief.md",),
        "shift.txt",
        "Packing finished. Delivery is on hold because the address labels are missing.\nPriya will print the labels by 10 am on Friday. The boxes are in bay 7.\n",
    ),
    "sales": Scenario(
        "Review ~/Documents/orders.csv. Work out which product sold the most units in total. Create a Reports folder in Documents and write a short recommendation in Reports/restock.txt naming the winning product, its total and why to restock it. Leave the CSV unchanged.",
        ("Reports/restock.txt",),
        "orders.csv",
        "product,units\nMug,7\nScarf,11\nMug,8\nPoster,13\nScarf,2\n",
    ),
    "event": Scenario(
        "In Documents create a folder called Picnic. Write a friendly invitation to a Saturday picnic by the lake in Picnic/invite.txt. Make a separate Picnic/packing.txt with four different things to bring, one per line. Open the invitation in Text Editor for me.",
        ("Picnic/invite.txt", "Picnic/packing.txt"),
        editor=True,
    ),
    "repair": Scenario(
        "Read ~/Documents/notice.txt and ~/Documents/change.txt. Draft a corrected announcement in your own words in ~/Documents/revised.txt. Include the new day, room and start time, omit the superseded details and keep both sources intact.",
        ("revised.txt",),
        "notice.txt",
        "Photography club: Tuesday at 5 pm in Room 4. Bring a camera.\n",
    ),
    "poem": Scenario(
        "Create a folder called Verse in Documents. Compose a four-line poem about winter rain, save it as Verse/rain.txt and leave it open in Text Editor.",
        ("Verse/rain.txt",),
        editor=True,
    ),
    "museum": Scenario(
        "Build a small offline web page in ~/Documents/museum.html advertising a fictional space museum. Invent a name for the museum, use it for both the browser title and the main heading, and write a bulleted list of three different exhibits. Open the page in a web browser and leave it visible.",
        ("museum.html",),
        browser=True,
    ),
}


def sources(key):
    c = CASES[key]
    src = {c.source: c.data} if c.source else {}
    if key == "repair":
        src["change.txt"] = (
            "The club meeting has moved to Thursday at 6 pm in Room 9. Camera reminder still applies.\n"
        )
    return src


# These probes run outside the agent loop. They never tell the model how it scored.
PROBE = r"""
import json,sys,stat,subprocess
from pathlib import Path
root=Path.home()/'Documents'
paths,editor,browser=json.loads(sys.argv[1])
r={'files':{},'editor':None,'title':None}
for name in paths:
    path=root/name
    try:
        s=path.lstat()
        if stat.S_ISREG(s.st_mode) and path.resolve().is_relative_to(root):
            r['files'][name]=[path.read_bytes()[:8192].decode('utf8','replace'),s.st_size,s.st_mtime_ns]
    except OSError: pass
if editor:
    import gi
    gi.require_version('Atspi','2.0')
    from gi.repository import Atspi
    def children(node):
        for i in range(min(90,node.get_child_count())):
            child=node.get_child_at_index(i)
            if child: yield child
    def inspect(n,depth=0):
        if depth>18: return
        if n.get_role()==Atspi.Role.TEXT and all(n.get_state_set().contains(s) for s in
                 (Atspi.StateType.FOCUSED,Atspi.StateType.MULTI_LINE)):
            r['editor']=n.get_text(0,min(n.get_character_count(),8192))
            return
        for child in children(n):inspect(child,depth+1)
    for app in children(Atspi.get_desktop(0)):
        if app.get_name()=='gedit':inspect(app)
if editor or browser:
    w=subprocess.getoutput('xprop -root _NET_ACTIVE_WINDOW').split()[-1]
    if w.startswith('0x'):
        r['title']=subprocess.getoutput('xprop -id '+hex(int(w,16))+' _NET_WM_NAME').split(' = ')[-1]
print(json.dumps(r))
"""


def observe(vm, key):
    c = CASES[key]
    reply = vm.execute(
        [
            "timeout",
            "5",
            "/usr/bin/python3",
            "-c",
            PROBE,
            json.dumps([list(c.outputs) + list(sources(key)), c.editor, c.browser]),
        ],
        timeout=6,
    )
    if reply["returncode"]:
        raise RuntimeError(str(reply.get("error"))[:300])
    return json.loads(reply["output"])


class Trial(Session):
    def next_plan(self):
        if self.step > 0:
            self.sample()
        return super().next_plan()

    def sample(self):
        try:
            state = observe(self.guest, self.key)
        except Exception as e:
            self.samples.append({"step": self.step, "probe_error": str(e)[:200]})
        else:
            self.samples.append(dict(step=self.step, **state))

    def dispatch(self, rev, fn, *args, **kwargs):
        res = super().dispatch(rev, fn, *args, **kwargs)
        self.calls.append((self.step, fn.__name__, res.get("returncode")))
        return res


def trial(e, key, directory):
    c = CASES[key]
    assert not (LITERAL.fullmatch(c.task) or OPEN.fullmatch(c.task) or capability_list(c.task))
    assert guided_task(c.task, None) == c.task
    s = Trial(False)
    s.engine = e
    s.key = key
    s.samples = []
    s.calls = []
    vm = s.guest
    vm.log_path = directory / (key + "-vm.log")
    print("Starting", key, flush=True)
    try:
        s.prepare()
        if not s.prepared:
            raise RuntimeError(s.failed or vm.error)
        if sources(key):
            setup = "from pathlib import Path;import sys,json;root=Path.home()/'Documents';root.mkdir(exist_ok=True);[(root/k).open('x').write(v) for k,v in json.loads(sys.argv[1]).items()]"
            res = vm.execute(["/usr/bin/python3", "-c", setup, json.dumps(sources(key))])
            if res["returncode"]:
                raise RuntimeError(str(res.get("error"))[:180])
        initial = observe(vm, key)
        if any(path in initial["files"] for path in c.outputs):
            raise RuntimeError("Unexpected existing output")
        if any(initial["files"][p][0] != v for p, v in sources(key).items()):
            raise RuntimeError("Fixture failure")
        s.busy = True
        s.task = s.instruction = c.task
        s.started = time.monotonic()
        s.work()
        time.sleep(0.6)
        s.sample()
        if c.browser:
            (directory / (key + ".png")).write_bytes(vm.screenshot(vm.http))
        row = dict(
            case=key,
            task=c.task,
            model=e.quant,
            context=e.context_size,
            steps=s.step,
            limit=s.limit,
            status=s.status,
            elapsed=round(s.finished - s.started, 2),
            samples=s.samples,
            calls=s.calls,
            events=[{k: t.get(k) for k in ("step", "text", "tool", "tokens")} for t in s.events],
        )
        (directory / (key + ".json")).write_text(
            json.dumps(row, indent=2, ensure_ascii=False), encoding="utf8"
        )
        print(
            key,
            s.status,
            s.step,
            row["elapsed"],
            [str(a["text"])[:70] for a in row["events"]],
            flush=True,
        )
    finally:
        vm.close()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tag")
    cli.add_argument("cases", choices=CASES, nargs="+")
    cli.add_argument("--hint", action="store_true")
    cli.add_argument("--quant", default="Q5", choices=["Q5", "Q8"])
    cli.add_argument("--ctx", default=16384, type=int)
    args = cli.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.tag):
        cli.error("Invalid tag")
    root = DESK / "trials" / args.tag
    root.mkdir(parents=True)
    (root / "config.txt").write_text(HINT if args.hint else "Unmodified driver", encoding="utf8")
    from open_skydive import agent, quality

    for path in map(Path, (agent.__file__, quality.__file__, __file__)):
        print(path.name, hashlib.sha256(path.read_bytes()).hexdigest()[:16])
    e = Engine(
        quant=args.quant,
        record_capture=True,
        cuda_options=LOOKUP,
        context_size=args.ctx,
        log_path=root / "engine.log",
    )
    try:
        e.start()
        if not e.ready:
            raise RuntimeError(e.error)
        with (
            patch.object(NativeAgent, "_build_messages", with_hint) if args.hint else nullcontext()
        ):
            for key in args.cases:
                trial(e, key, root)
    finally:
        e.close()


if __name__ == "__main__":
    main()
