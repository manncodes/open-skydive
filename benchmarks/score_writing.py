"""Read-only scoring. Check the printed writing for quality and meaning as well."""

import json
import re
import sys
import html
from pathlib import Path
from benchmarks.writing import CASES, sources, DESK


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def lines(text):
    return [
        re.sub(r"^[-*#\d.) ]+", "", line).strip().casefold()
        for line in text.splitlines()
        if line.strip()
    ]


def repeated_passage(text, width=12):
    """Screen for repeated clauses, including copies across line breaks."""
    tokens = re.findall(r"\w+", text.casefold())
    seen = {}
    for i in range(len(tokens) - width + 1):
        fragment = tuple(tokens[i : i + width])
        if i - seen.setdefault(fragment, i) >= width:
            return True
    return False


def grade(key, sample):
    c = CASES[key]
    files = sample.get("files", {})
    ok = {}

    def read(name):
        text, n, _ = files.get(name, ["", 0, None])
        return text.strip() if len(text.encode()) == n else ""

    for p, value in sources(key).items():
        ok["unchanged " + p] = read(p) == value.strip() and files[p][0] == value
    for p in c.outputs:
        ok[p] = bool(read(p))
    first = read(c.outputs[0]) if c.outputs else (sample.get("editor") or "").strip()
    t = first.casefold()
    if c.editor:
        title = sample.get("title") or ""
        # Toolbar focus may hide the editor text from AT-SPI. For saved files
        # check the bytes, full folder and unmodified active document title.
        if c.outputs:
            p = Path(c.outputs[0])
            ok["active file"] = (
                title.strip('"') == f"{p.name} (~/Documents/{p.parent.as_posix()}) - gedit"
            )
            if sample.get("editor") is not None:
                ok["visible text"] = sample["editor"].strip() == first
        else:
            ok["focused"] = bool(
                t and "gedit" in title.lower() and (sample.get("editor") or "").strip() == first
            )
    parts = sentences(t)
    ok["no obvious loop"] = (
        len(parts) == len(set(parts))
        and len(lines(t)) == len(set(lines(t)))
        and not repeated_passage(t)
    )
    ok["no tool syntax"] = not re.search(
        r"</?(think|tool_call)>|computer\.do|corrected final artifact", t
    )
    if key == "story":
        ok["unsaved"] = "*" in title and "untitled" in title.lower()
        ok["3 sentences"] = len(parts) == 3 and all(s[-1] in ".!?" for s in parts)
        ok["kite story"] = "kite" in t and len(t.split()) >= 12
    elif key == "handoff":
        ok["two sentences"] = len(parts) == 2
        ok["labels"] = "label" in t
        ok["owner and deadline"] = (
            "priya" in t and "fri" in t and bool(re.search(r"\b(?:10|ten)\b", t))
        )
    elif key == "sales":
        ok["winner and total"] = bool("mug" in t and re.search(r"\b(?:15|fifteen)\b", t))
        ok["recommendation"] = len(t.split()) >= 7 and bool(
            re.search("stock|order|replenish|buy|purchase", t)
        )
    elif key == "event":
        items = lines(read(c.outputs[1]))
        ok["invitation"] = (
            all(x in t for x in ("saturday", "picnic", "lake")) and len(t.split()) >= 6
        )
        ok["packing list"] = len(items) == len(set(items)) == 4 and all(items)
    elif key == "repair":
        ok["club identified"] = "photograph" in t
        ok["corrected facts"] = (
            "thur" in t
            and bool(re.search(r"room\s+9\b", t))
            and bool(re.search(r"\b(?:6(?::00)?\s*p\.?m|18:00)", t))
        )
        ok["removed outdated details"] = not re.search(
            r"tue|room\s+4\b|\b(?:5(?::00)?\s*p\.?m|17:00)", t
        )
        ok["new wording"] = not any(
            line in t
            for source in sources(key).values()
            for line in sentences(source.casefold())
            if len(line.split()) >= 8
        )
    elif key == "poem":
        ok["four different lines"] = len(lines(t)) == len(set(lines(t))) == 4
        ok["related to winter rain"] = (
            bool(re.search("rain|drizzl|shower|sleet|drop", t)) and len(t.split()) >= 8
        )
    elif key == "museum":

        def content(tag):
            return [
                " ".join(html.unescape(re.sub("<[^>]*>", " ", x)).split())
                for x in re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", t, re.S)
            ]

        names = content("title")
        title = (sample.get("title") or "").lower()
        ok["page name"] = len(names) == 1 and bool(names[0]) and names == content("h1")
        ok["loaded in browser"] = bool(
            names and names[0] and names[0] in title and re.search("chrome|chromium|firefox", title)
        )
        items = content("li")
        ok["three exhibits"] = bool(
            content("ul") and len(items) == len(set(items)) == 3 and all(items)
        )
        ok.pop("no obvious loop")  # Identical title and heading are required.
    return [name for name, value in ok.items() if not value]


def score(row):
    key = row["case"]
    samples = row["samples"]
    problems = grade(key, samples[-1])
    first = next((s["step"] for s in samples if not grade(key, s)), None)
    status = row["status"]
    said_done = status == "Agent reported success"

    def state(s):
        return s.get("editor"), s.get("files")

    revisions = sum(
        state(a) != state(b)
        for a, b in zip(samples, samples[1:])
        if first is not None
        and a["step"] >= first
        and not ("probe_error" in a or "probe_error" in b)
    )
    return dict(
        case=key,
        steps=row["steps"],
        first_match=first,
        changed_after_match=revisions,
        extra_turns=max(0, row["steps"] - first - 1) if first is not None and said_done else None,
        status=status,
        misses=problems,
        success=said_done and not problems,
        seconds=row["elapsed"],
    )


if __name__ == "__main__":
    for tag in sys.argv[1:]:
        directory = DESK / "trials" / tag
        for p in sorted(directory.glob("*.json")):
            row = json.loads(p.read_text(encoding="utf8"))
            print(tag, score(row))
            state = row["samples"][-1]
            if CASES[row["case"]].browser:
                print(state.get("title"))
            for file in CASES[row["case"]].outputs:
                if file in state.get("files", {}):
                    print(file, repr(state["files"][file][0][:700]))
            if state.get("editor") is not None:
                print(state.get("title"), repr(state["editor"][:600]))
