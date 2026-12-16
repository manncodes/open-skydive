"""Replay fixed benchmark frames. Never execute predicted actions."""

import argparse
import json
import statistics
import time
from benchmarks.desktop import CASES, idle
from open_skydive.agent import Engine, new_agent, _extract_hybrid_tool_calls
from open_skydive.vm import DESK

ROOT = DESK / "trials"
WIDE = ("-b", "4096", "-ub", "2048")
K8 = ("-ctk", "q8_0", "-ctv", "q8_0")
NGRAM = (
    "--spec-type",
    "ngram-simple",
    "--spec-ngram-simple-size-n",
    "4",
    "--spec-ngram-simple-size-m",
    "12",
)
PROFILES = {
    "baseline": {},
    "wide": dict(cuda_options=WIDE),
    "kv8": dict(cuda_options=K8),
    "ngram": dict(cuda_options=NGRAM),
    "v8": dict(vision="Q8"),
    "image": dict(cuda_options=("--image-max-tokens", "1344")),
    "q4": dict(quant="Q4"),
    "q4wide": dict(quant="Q4", cuda_options=WIDE),
    "q4kv8": dict(quant="Q4", cuda_options=K8),
    "q4v8": dict(quant="Q4", vision="Q8"),
    "q4ngram": dict(quant="Q4", cuda_options=NGRAM),
    "q5": dict(quant="Q5"),
    "q6": dict(quant="Q6"),
    "bf16": dict(quant="BF16"),
}
STARTS = ("previous", "current", "concise", "both")
# Each list models the screen after a no-op screenshot, then an application launch.
SEQUENCES = {
    "files": ["blank", "blank", "files"],
    "docs": ["blank", "blank", "files"],
    "editor": ["blank", "blank", "editor"],
    "calc": ["blank", "blank"],
    "shell": ["blank", "blank"],
}


def test(profile, engine, case):
    agent = new_agent(engine, 15)
    if profile in STARTS:
        context = agent._instruction_context

        def initial(instruction, previous_actions, *, tool):
            # We have just acquired the current desktop in the driver.
            if previous_actions == "None" and tool == "computer_use":
                if profile in ("previous", "both"):
                    previous_actions = "Step 1: Take a screenshot of the current desktop."
                if profile in ("current", "both"):
                    instruction += (
                        "\nThe attached screenshot is current. Act directly on what is visible."
                    )
                if profile == "concise":
                    instruction += (
                        "\nUse the current screenshot. Choose a direct action and be brief."
                    )
            return context(instruction, previous_actions, tool=tool)

        agent._instruction_context = initial
    for step, label in enumerate(SEQUENCES[case], 1):
        obs = {"screenshot": (ROOT / (label + ".png")).read_bytes()}
        start = time.perf_counter()
        response, actions = agent.predict(CASES[case], obs)
        elapsed = time.perf_counter() - start
        calls = _extract_hybrid_tool_calls(response.split("</think>")[-1])
        timing = engine.timings
        yield dict(
            profile=profile,
            case=case,
            step=step,
            wall=round(elapsed, 3),
            prefill=round(timing["prompt_ms"]),
            input=timing["prompt_n"],
            output=timing["predicted_n"],
            decode=round(timing["predicted_ms"]),
            tps=round(timing["predicted_per_second"], 1),
            tools=[c["arguments"].get("action", c["name"]) for c in calls],
            usable=bool(actions),
        )
        if agent.last_parsed_tool_name == "bash" or "DONE" in actions or "FAIL" in actions:
            break
        if profile in STARTS and actions != ["import time"]:
            break


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument(
        "--profiles",
        nargs="+",
        choices=[*PROFILES, *STARTS],
        default=["baseline", "ngram", "q5", "q4"],
    )
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()
    if not args.tag.replace("-", "").isalnum():
        parser.error("Invalid tag")
    idle()
    with (ROOT / (args.tag + ".jsonl")).open("x") as output:
        for name in args.profiles:
            engine = Engine(**PROFILES.get(name, {}))
            try:
                engine.start()
                if not engine.ready:
                    print("Startup failed", name, engine.error)
                    continue
                rows = []
                for n in range(args.rounds):
                    for case in SEQUENCES:
                        for row in test(name, engine, case):
                            rows.append(row)
                            output.write(json.dumps(row) + "\n")
                            output.flush()
                print(
                    name,
                    len(rows),
                    "turns, median sec",
                    statistics.median(r["wall"] for r in rows),
                    "median t/s",
                    statistics.median(r["tps"] for r in rows),
                    flush=True,
                )
            except Exception as e:
                print("Test failed", name, str(e)[:200], flush=True)
            finally:
                engine.close()
                (ROOT / (args.tag + "-" + name + ".log")).write_bytes(
                    (DESK / "cuda.log").read_bytes()
                )


if __name__ == "__main__":
    main()
