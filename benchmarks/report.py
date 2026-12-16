"""Recompute the reported rates from timing data alone. No VM or GPU required."""

import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from statistics import mean, median

EXAMPLE = Path(__file__).resolve().parent / "data" / "blue-hour.csv"
INPUTS = {"click", "double", "triple", "move", "drag", "type", "keypress", "scroll"}


def desktop_results(path=EXAMPLE.with_name("desktop.csv")):
    """Compare complete five-task suites. Do not pad the sample with isolated retests."""
    tasks = {"files", "editor", "docs", "shell", "calc"}
    suites = defaultdict(dict)
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["suite"] == "recheck":
                continue
            key = row["quant"], int(row["suite"])
            if row["task"] in suites[key] or row["passed"] not in {"0", "1"}:
                raise ValueError(f"Bad result for {key}")
            suites[key][row["task"]] = Decimal(row["seconds"]), int(row["passed"])

    times = defaultdict(list)
    passed = defaultdict(int)
    for (quant, run), observations in sorted(suites.items()):
        if set(observations) != tasks:
            raise ValueError(f"Incomplete suite for {quant} run {run}")
        times[quant].append(sum(t for t, _ in observations.values()))
        passed[quant] += sum(ok for _, ok in observations.values())
    return {q: (len(ts), median(ts), passed[q], len(ts) * len(tasks)) for q, ts in times.items()}


def extract(path):
    """Keep numeric timings and counts. Omit prompts, names, positions and text."""
    run = json.loads(path.read_text(encoding="utf-8"))
    tasks = {task["index"]: task for task in run["tasks"]}
    for turn in run["timeline"]:
        task = tasks[turn["task"]]
        calls = turn["execution"]
        gui = [c for c in calls if c["kind"] == "Desktop action" and c["code"] == 0]
        kinds = [c["action"].split()[0].lower() for c in gui]
        unexpected = set(kinds) - INPUTS - {"wait", "screenshot", "terminate"}
        if unexpected:
            raise ValueError(f"Unclassified desktop actions: {unexpected}")
        solo = len(turn["proposed"]) == len(calls) == 1 and kinds == ["click"]
        yield dict(
            decision=turn["decision"],
            task=turn["task"],
            start_ms=round(task["start_s"] * 1000),
            end_ms=round((task["start_s"] + task["elapsed_s"]) * 1000),
            observation_ms=round(turn["observationSeconds"] * 1000),
            decision_ms=round(turn["originalSeconds"] * 1000),
            single_click_end_ms=round(gui[0]["seconds"] * 1000) if solo else "",
            prefill_ms=turn.get("prefillMs"),
            decode_ms=turn.get("decodeMs"),
            output_tokens=turn.get("outputTokens"),
            inputs=sum(k in INPUTS for k in kinds),
            waits=kinds.count("wait"),
            shell_ok=sum(c["kind"] == "Shell command" and c["code"] == 0 for c in calls),
            failed=sum(c["code"] != 0 for c in calls),
        )


def load(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [{k: int(v) if v else "" for k, v in r.items()} for r in csv.DictReader(stream)]


def summarize(rows):
    if not rows or [r["decision"] for r in rows] != list(range(1, len(rows) + 1)):
        raise ValueError("Expected a nonempty, consecutive series starting at decision 1")
    duration = (max(r["end_ms"] for r in rows) - min(r["start_ms"] for r in rows)) / 1000
    if duration <= 0:
        raise ValueError("Invalid session duration")
    for r in rows:
        if not r["start_ms"] <= r["observation_ms"] <= r["decision_ms"] <= r["end_ms"]:
            raise ValueError(f"Invalid timing at decision {r['decision']}")
        if r["single_click_end_ms"] != "" and not (
            r["decision_ms"] <= r["single_click_end_ms"] <= r["end_ms"] and r["inputs"] == 1
        ):
            raise ValueError(f"Invalid single click at decision {r['decision']}")
    clicks = [r for r in rows if r["single_click_end_ms"] != ""]
    totals = {k: sum(r[k] for r in rows) for k in ("inputs", "waits", "shell_ok", "failed")}
    result = dict(
        tasks=len({r["task"] for r in rows}),
        seconds=duration,
        decisions=len(rows),
        decision_hz=len(rows) / duration,
        input_hz=totals["inputs"] / duration,
        clicks=len(clicks),
        **totals,
    )
    if clicks:
        times = [r["single_click_end_ms"] - r["observation_ms"] for r in clicks]
        result.update(
            mean_ms=mean(times),
            median_ms=median(times),
            planning_ms=mean(r["decision_ms"] - r["observation_ms"] for r in clicks),
            execution_ms=mean(r["single_click_end_ms"] - r["decision_ms"] for r in clicks),
        )
        if all(
            r.get("decode_ms") and r.get("prefill_ms") != "" and r.get("output_tokens")
            for r in clicks
        ):
            result.update(
                decode_ms=mean(r["decode_ms"] for r in clicks),
                prefill_ms=mean(r["prefill_ms"] for r in clicks),
                tokens_per_s=1000
                * sum(r["output_tokens"] for r in clicks)
                / sum(r["decode_ms"] for r in clicks),
            )
            result["other_ms"] = result["planning_ms"] - result["prefill_ms"] - result["decode_ms"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path, default=EXAMPLE)
    parser.add_argument(
        "--from-export", type=Path, help="Read Decisions.json produced by benchmarks.export"
    )
    parser.add_argument(
        "--write-csv", type=Path, help="Write a new metrics-only CSV without private text"
    )
    args = parser.parse_args()
    rows = list(extract(args.from_export)) if args.from_export else load(args.csv)
    s = summarize(rows)
    if args.write_csv:
        with args.write_csv.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(
        "{tasks} tasks in {seconds:.3f}s | {decisions} decisions ({decision_hz:.3f} Hz)".format(**s)
    )
    print(
        "{inputs} GUI inputs ({input_hz:.3f} Hz) | excluded {waits} waits, {shell_ok} shell calls and {failed} failed calls".format(
            **s
        )
    )
    if s["clicks"]:
        print(
            "{clicks} single-click turns | mean {mean_ms:.0f} ms | median {median_ms:.0f} ms".format(
                **s
            )
        )
        print(
            "Observation to decision {planning_ms:.0f} ms | decision to return {execution_ms:.0f} ms".format(
                **s
            )
        )
    if "tokens_per_s" in s:
        print(
            "Within planning: {prefill_ms:.0f} ms prefill | {decode_ms:.0f} ms decode | {other_ms:.0f} ms other".format(
                **s
            )
        )
        print("Aggregate decode rate on these turns: {tokens_per_s:.1f} tokens/s".format(**s))
    if not args.from_export and args.csv == EXAMPLE:
        print("\nWindows desktop suites | runs | median | checks")
        results = desktop_results()
        for q, (runs, seconds, passed, total) in results.items():
            elapsed = seconds.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            print(f"{q} | {runs} | {elapsed} s | {passed}/{total}")
        print(f"Q5 reduction in median time vs Q8: {1 - results['Q5'][1] / results['Q8'][1]:.1%}")


if __name__ == "__main__":
    main()
