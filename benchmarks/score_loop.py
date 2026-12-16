"""Offline checks on benchmarks.loop artifacts. Never imported by the driver."""

import json
import re
import sys
from open_skydive.vm import DESK
from benchmarks.loop import sources


def checks(row):
    result = row["observed"]
    files = result["files"]
    key = row["case"]
    text = (result.get("editor") or "").lower()

    def has(*words):
        return all(word in text for word in words)

    tests = {"agent stopped": row["status"] == "Agent reported success"}
    if sources(key):
        tests["inputs unchanged"] = all(
            files.get(p, [None])[0] == v for p, v in sources(key).items()
        )
    if key in ("launch", "profile", "notice", "here"):
        tests["visible unsaved draft"] = bool(
            text and "*untitled" in (result["title"] or "").lower()
        )
    if key == "profile":
        tests.update(
            workplace=has("juniper"), research=has("dolphin", "migration"), award=has("2023")
        )
    if key == "here":
        tests.update(
            name=has("nora", "bell"),
            subject=has("pulsar") or has("astronom"),
            institution=has("riverbend"),
        )
    if key == "writer":
        tests.update(
            name=has("leon", "park"),
            research=has("orchid", "drought"),
            workplace=has("pine valley"),
            unsaved="untitled" in (result["title"] or "").lower(),
        )
    if key == "notice":
        tests.update(
            when=has("monday", "10"), location=has("birch hall"), returns=has("north entrance")
        )
    if key == "launch":
        tests["event and day"] = has("garden", "friday") and any(
            x in text for x in ("join", "invit", "welcome", "come")
        )
    if key == "fault":
        text = files.get("reminder.txt", [""])[0].lower()
        tests["fault injected"] = row["injected"]
        tests["reminder details"] = has("blue projector", "noor", "friday")
    if key == "repair":
        text = files.get("revised.txt", [""])[0].lower()
        tests["new details"] = has("photography", "thursday", "room 9") and bool(
            re.search(r"\b6(?::00)?\s*p", text)
        )
        tests["no superseded details"] = not re.search(r"tuesday|room 4|\b5(?::00)?\s*p", text)
    return tests


def summarize(path):
    row = json.loads(path.read_text(encoding="utf8"))
    tests = checks(row)
    return dict(
        task=row["case"],
        steps=row["steps"],
        seconds=row["seconds"],
        status=row["status"],
        retries=sum(bool(e.get("retry")) for e in row["events"]),
        incomplete=[name for name, ok in tests.items() if not ok],
    )


if __name__ == "__main__":
    for tag in sys.argv[1:]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", tag):
            raise SystemExit("Use a trial directory name.")
        for path in sorted((DESK / "trials" / tag).glob("*/result.json")):
            print(tag, json.dumps(summarize(path)))
