"""Package an uncut guest screen capture. Keep original H.264 packets for the two 1x versions."""

from pathlib import Path
from fractions import Fraction
import sys
import json
import math
import csv
import re
import av
from open_skydive.vm import DESK

if (
    len(sys.argv) != 4
    or not re.fullmatch(r"[a-z0-9_-]+", sys.argv[1])
    or not (0 < float(sys.argv[3]) < 86400)
):
    raise SystemExit("Usage: python -m benchmarks.export RUN NEW_DIRECTORY OPENING_SECONDS")
base = DESK / "trials" / sys.argv[1]
dest = Path(sys.argv[2])
dest.mkdir(parents=True, exist_ok=False)
source = base / "desktop.mkv"


def one_speed(path, cut=None):
    with (
        av.open(str(source)) as inp,
        av.open(str(path), "w", options={"movflags": "faststart"}) as out,
    ):
        src = inp.streams.video[0]
        stream = out.add_stream_from_template(src)
        first = src.start_time
        prev = -1
        for p in inp.demux(src):
            if p.dts is None:
                continue
            t = float((p.pts - first) * src.time_base)
            if cut is not None and t >= cut:
                break
            last = t + float((p.duration or 42) * src.time_base)
            # X11 sometimes stamps two captures in the same millisecond.
            # MP4 needs strictly increasing decode times. Resolve ties by one tick.
            assert p.pts == p.dts
            prev = max(prev + 1, p.pts - first)
            p.pts = prev
            p.dts = prev
            p.stream = stream
            out.mux(p)
        return float(first * src.time_base), last


def accelerate(path, speed, duration):
    rate = 30
    with (
        av.open(str(source)) as inp,
        av.open(str(path), "w", options={"movflags": "faststart"}) as out,
    ):
        src = inp.streams.video[0]
        video = out.add_stream("libx264", rate=rate)
        video.width = src.width
        video.height = src.height
        video.pix_fmt = "yuv420p"
        video.options = {
            "crf": "16",
            "preset": "veryfast",
            "maxrate": "16M",
            "bufsize": "20M",
            "threads": "8",
        }
        t0 = float(src.start_time * src.time_base)
        sequence = inp.decode(video=0)
        curr = next(sequence)
        nxt = next(sequence, None)
        for k in range(math.ceil(duration * rate / speed)):
            t = t0 + k * speed / rate
            while nxt is not None and nxt.time <= t + 1e-6:
                curr = nxt
                nxt = next(sequence, None)
            curr.pts = k
            curr.time_base = Fraction(1, rate)
            curr.pict_type = 0
            for p in video.encode(curr):
                out.mux(p)
        for p in video.encode():
            out.mux(p)


def verify(path, length):
    with av.open(str(path)) as check:
        v = check.streams.video[0]
        assert (v.codec.name, v.width, v.height, v.pix_fmt) == ("h264", 1920, 1080, "yuv420p")
        assert not check.streams.audio
        prev = -1
        for j, f in enumerate(check.decode(video=0)):
            assert f.time >= prev
            prev = f.time
        total = check.duration / 1e6
        assert abs(total - length) < 0.35, (path, total, length)
        print(
            path,
            "duration",
            total,
            "frames",
            j + 1,
            "size",
            round(path.stat().st_size / 1e6, 2),
            "MB",
            flush=True,
        )
        return total


full = dest / "Open-Skydive-original.mp4"
t0, duration = one_speed(full)
print("Original duration", duration, flush=True)
clip = dest / "Open-Skydive-opening-1x.mp4"
t1, length = one_speed(clip, cut=float(sys.argv[3]))
assert t1 == t0
speed = max(2, math.ceil(duration / 110))

starts = json.loads((base / "run-starts.json").read_text())
manifest = []
rows = []
for number, (rid, start) in enumerate(starts.items(), start=1):
    entry = json.loads((base / rid / "run.json").read_text())
    section = dict(
        index=number,
        run=rid,
        goal=entry["task"],
        result=entry["status"],
        start_s=round(start - t0, 3),
        elapsed_s=entry["elapsedMs"] / 1000,
        steering=[],
        decisions=0,
    )
    manifest.append(section)
    events = entry["events"]
    pending = None
    began = None
    for event in events:
        when = round(start - t0 + event["ms"] / 1000, 3)
        kind = event["kind"]
        if kind == "observation":
            began = when
        if kind == "control":
            section["steering"].append([when, event["text"]])
        if kind == "decision" and event.get("tool") in ("computer_use", "bash"):
            section["decisions"] += 1
            pending = dict(
                decision=len(rows) + 1,
                task=number,
                step=event["step"],
                originalSeconds=when,
                fastSeconds=round(when / speed, 3),
                tool=event["tool"],
                observationSeconds=began,
                proposed=event.get("actions", []),
                prefillMs=event.get("prefill"),
                decodeMs=event.get("decode"),
                outputTokens=event.get("tokens"),
                loggedSummary=event["text"],
                execution=[],
            )
            rows.append(pending)
        if kind == "executed":
            if pending is None:
                raise RuntimeError("Executed without a decision")
            proposal = pending["proposed"][len(pending["execution"])]
            pending["execution"].append(
                dict(
                    seconds=when, code=event.get("returncode"), kind=event["text"], action=proposal
                )
            )
if not rows or rows[-1]["originalSeconds"] >= duration:
    raise RuntimeError("Recording does not cover the decision timeline")
fast = dest / f"Open-Skydive-{len(rows)}-decisions-{speed}x.mp4"
print("Making uniform", speed, "x version", flush=True)
accelerate(fast, speed, duration)
verify(fast, duration / speed)
verify(clip, length)
verify(full, duration)
actions = [
    ev for d in rows for ev in d["execution"] if ev["code"] == 0 and ev["kind"] == "Desktop action"
]
inputs = [ev for ev in actions if ev["action"] not in ("Wait", "Screenshot", "Terminate")]
cmds = [
    ev for d in rows for ev in d["execution"] if ev["code"] == 0 and ev["kind"] == "Shell command"
]
span = round(max(x["start_s"] + x["elapsed_s"] for x in manifest) - manifest[0]["start_s"], 3)
summary = dict(
    desktop="Fresh Ubuntu VM, no task files supplied",
    model="Mage-VL-Cowork " + entry["model"],
    speedFactor=speed,
    fullSeconds=round(duration, 3),
    openingSeconds=round(length, 3),
    startToFinishSeconds=span,
    decisions=len(rows),
    decisionsPerSecond=round(len(rows) / span, 3),
    successfulDesktopCalls=len(actions),
    desktopCallsPerSecond=round(len(actions) / span, 3),
    desktopInputs=len(inputs),
    desktopInputsPerSecond=round(len(inputs) / span, 3),
    waits=sum(e["action"] == "Wait" for e in actions),
    inputDefinition="Mouse and keyboard calls returning exit code 0, including typing and double-clicks as one call each. Excludes waits, shell commands and errors. Rates include pauses and retries.",
    openingInputs=sum(e["seconds"] < length for e in inputs),
    successfulShellCalls=len(cmds),
    openingDecisions=sum(r["originalSeconds"] < length for r in rows),
    openingDesktopCalls=sum(e["seconds"] < length for e in actions),
)
print(summary)
print([(s["index"], s["result"], s["decisions"]) for s in manifest])
(dest / "Decisions.json").write_text(
    json.dumps(dict(summary=summary, tasks=manifest, timeline=rows), indent=2), encoding="utf8"
)
with (dest / "Timestamps.csv").open("w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(
        [
            "Decision",
            "Task",
            "Step",
            "Original seconds",
            str(speed) + "x seconds",
            "Tool",
            "Desktop calls (exit 0)",
            "Shell calls (exit 0)",
            "GUI inputs (exit 0)",
            "Waits (exit 0)",
            "Failed calls",
        ]
    )
    for r in rows:
        w.writerow(
            [
                r["decision"],
                r["task"],
                r["step"],
                r["originalSeconds"],
                r["fastSeconds"],
                r["tool"],
                sum(x["code"] == 0 and x["kind"] == "Desktop action" for x in r["execution"]),
                sum(x["code"] == 0 and x["kind"] == "Shell command" for x in r["execution"]),
                sum(x in inputs for x in r["execution"]),
                sum(x["code"] == 0 and x["action"] == "Wait" for x in r["execution"]),
                sum(x["code"] != 0 for x in r["execution"]),
            ]
        )
