"""Small, task-scoped checks for the interactive Ubuntu driver."""

from collections import Counter
import hashlib
import json
import re

# Only resolve simple unambiguous requests. Keep the rest of the task intact.
NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,100}\.(?:txt|md|csv|log)"
OPEN = re.compile(
    rf"(?:please |(?:can|could|would) you (?:please )?)?"
    rf"(?:open|show(?: me)?|double[- ]click(?: on)?) (?:the )?"
    rf"(?:(?:file |desktop file )?[`]?['\"*]?((?:(?:~|/home/user)/Desktop/)?{NAME})['\"*`]?"
    rf"|((?:that|this|the last) (?:text )?(?:file|document)|it))"
    r"(?: (?:on|from) (?:the |my )?desktop)?[.?!]?",
    re.I,
)
CAPABILITIES = re.compile(
    r"\b(?:your (?:actions|capabilities)|(?:actions|things) (?:that )?you can"
    r"|what you can do|available (?:desktop )?actions)\b",
    re.I,
)
WRITING = re.compile(r"\b(?:make|write|save|create|list|put|type|record|document|draft)\b", re.I)
LITERAL = re.compile(
    r'(?:please )?type (?:exactly )?"([^"]+)"'
    r"(?: (?:in|into) (?:the |this |a )?(?:blank |open )?(?:document|editor|text editor))?"
    r"(?:[.,]? (?:and )?leave (?:it|the document) (?:open and )?unsaved)?[.!]?",
    re.I,
)
REPETITION = re.compile(
    r"\b(?:repeat(?:ed|ing)?|duplicate|twice|thrice|"
    r"(?:\d+|three|four|five|six|seven|eight|nine|ten) times)\b",
    re.I,
)


def open_request(task, recent):
    m = OPEN.fullmatch(task.strip())
    if not m:
        return None
    return m[1].split("/")[-1] if m[1] else recent


def capability_list(task):
    return (
        not LITERAL.fullmatch(task)
        and WRITING.search(task)
        and CAPABILITIES.search(task)
        and not re.search(
            r"\b(?:verbatim|exactly|copy|quote|repeat|including duplicates)\b", task, re.I
        )
    )


def guided_task(task, recent):
    request = OPEN.fullmatch(task)
    if request and request[2] and recent and re.fullmatch(NAME, recent, re.I):
        return (
            task + f" The last file was ~/Desktop/{recent}."
            " If the file is already open, terminate successfully now."
            " Otherwise double-click its visible desktop icon directly."
            " Do not open Files or search when the icon is visible."
        )
    if capability_list(task):
        return (
            "Your local tools can click and scroll, type, use shortcuts, take screenshots, "
            "open apps, edit documents, manage files and run commands. "
            "List each capability once in plain language.\n" + task
        )
    if (
        re.search(r"\b(their|his|her|its|this (?:person|company|author|researcher))\b", task, re.I)
        and re.search(r"\b(web|website|profile|browser|online|homepage|site)\b", task, re.I)
        and re.search(r"\b(open|visit|find|search|look up|navigate)\b", task, re.I)
        and "\n" not in task
        and "://" not in task
        and not re.search(
            r"\b(type|copy|quote|exactly|verbatim|write|draft|send|summari[sz]e|download|compare|"
            r"read|explain|extract|save|fill|buy|sign|don['’]t|never|not|without)\b",
            task,
            re.I,
        )
    ):
        return (
            task + "\nBefore navigating, identify who the user means from the current page. "
            "Search for their name and the requested site together. Stop when the requested page opens."
        )
    return task


def repeated_text(text, task):
    """Look for a loop in prose, without penalizing short code lines or quoted data."""
    allow = re.sub(
        r"\b(?:no|never|avoid|do not|don't|without) (?:repeating|repeat|duplicate)\b",
        "",
        task,
        flags=re.I,
    )
    if len(text) < 40 or REPETITION.search(allow):
        return False
    lines = [
        re.sub(r"^(?:[-*] )?\d+[.)] +", "", x.strip())
        for x in text.replace("\\n", "\n").splitlines()
        if x.strip()
    ]
    counts = Counter()
    for i, line in enumerate(lines):
        if len(line) < 10 or line in task:
            continue
        counts[line] += 1
        if counts[line] >= 4 and (
            lines[i - 3 : i + 1] == [line] * 4
            or lines[max(0, i - 15) : i + 1].count(line) >= 6
            or counts[line] >= max(8, len(lines) * 0.25)
        ):
            return True
    return False


# Only collect metadata about regular text files in the guest. Never pipe
# file names, model output or task text into an interpreter.
_DESKTOP = r"""
from pathlib import Path
import json,stat
files={}
for p in (Path.home()/'Desktop').iterdir():
    if p.suffix.lower() not in ('.txt','.md','.csv','.log'): continue
    try: s=p.lstat()
    except OSError: continue
    if stat.S_ISREG(s.st_mode): files[p.name]=(s.st_ino,s.st_mtime_ns,s.st_size)
print(json.dumps(files))
"""


def desktop_files(vm):
    try:
        files = json.loads(vm.execute(["/usr/bin/python3", "-c", _DESKTOP], timeout=3)["output"])
        return {n: v for n, v in files.items() if re.fullmatch(NAME, n, re.I)}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def changed_file(before, after):
    if before is None or after is None:
        return None
    changed = [n for n in after if after[n] != before.get(n)]
    return changed[0] if len(changed) == 1 else None


# Only stop automatically for a simple request for an unformatted capabilities
# list. A compound task, count, requested format or further action needs the agent.
_SINGLE_LIST = re.compile(
    r"(?:please )?(?:make|create|write)(?: me)? a (?:text )?file (?:named|called) "
    r"([A-Za-z0-9_][A-Za-z0-9_.-]{0,100}\.txt) on (?:my |the )?desktop "
    r"(?:listing|with a list of|containing a list of) (?:the )?"
    r"(?:your capabilities|(?:actions|things) you can (?:take|do|perform))"
    r"(?: (?:on|in) (?:this |the )?(?:computer|desktop|ubuntu|vm))?[.!]?",
    re.I,
)


def verified_list(vm, task, actions):
    match = _SINGLE_LIST.fullmatch(task)
    if not match or len(actions) != 1:
        return None
    name = match[1]
    # Compare the actual bytes to a complete, quoted here-document. Do not
    # reinterpret shell expansions or send arbitrary guest file contents back.
    body = re.search(r"<<\s*'(\w+)'\s*\n(.+?\n)\1(?:\n|$)", actions[0]["command"], re.S)
    if not body:
        return None
    text = body[2]
    parts = [x.strip().casefold() for x in re.split(r"[\n,;]", text) if x.strip()]
    terms = (
        "click",
        "scroll",
        "typ",
        "shortcut",
        "screenshot",
        "app",
        "document",
        "file",
        "command",
    )
    if (
        len(parts) < 3
        or len(set(parts)) != len(parts)
        or sum(word in text.lower() for word in terms) < 3
        or re.search(
            r"computer[._]|\btool_call\b|</?think>|shell route|corrected final artifact", text, re.I
        )
    ):
        return None
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        result = vm.execute(
            ["timeout", "2", "sha256sum", "--", "/home/user/Desktop/" + name], timeout=3
        )
        if result.get("returncode") == 0 and result["output"].startswith(digest + " "):
            return name
    except (OSError, KeyError, TypeError):
        pass


def editor_showing(vm, name):
    if not name:
        return False
    try:
        result = vm.run_bash_script(
            "id=$(xprop -root _NET_ACTIVE_WINDOW | awk '{print $NF}'); "
            'xprop -id "$id" WM_CLASS _NET_WM_NAME',
            timeout=2,
        )
        lines = result["output"].splitlines()
        return (
            'WM_CLASS(STRING) = "gedit", "Gedit"' in lines
            and f'_NET_WM_NAME(UTF8_STRING) = "{name} (~/Desktop) - gedit"' in lines
        )
    except (OSError, KeyError, TypeError):
        return False


# A focused editor can confirm literal input without sending its contents to the host.
_TEXT_MATCH = """
import gi,sys
gi.require_version("Atspi","2.0")
from gi.repository import Atspi
def children(node):
    for i in range(min(100,node.get_child_count())):
        child=node.get_child_at_index(i)
        if child: yield child
def matches(node,depth=0):
    if depth>18: return False
    if node.get_role()==Atspi.Role.TEXT and all(node.get_state_set().contains(s) for s in
            (Atspi.StateType.FOCUSED,Atspi.StateType.EDITABLE,Atspi.StateType.MULTI_LINE)):
        if len(sys.argv)>2 and sys.argv[2]=="insert":
            if node.get_character_count(): return False
            node.insert_text(0,sys.argv[1],len(sys.argv[1].encode("utf-8")))
        return node.get_character_count()==len(sys.argv[1]) and node.get_text(0,-1)==sys.argv[1]
    return any(matches(child,depth+1) for child in children(node))
print(any(matches(app) for app in children(Atspi.get_desktop(0)) if app.get_name()=="gedit"))
"""


def editor_command(literal, *, insert=False):
    return ["timeout", "3", "/usr/bin/python3", "-c", _TEXT_MATCH, literal] + (
        ["insert"] if insert else []
    )


def text_matches(vm, literal):
    try:
        result = vm.execute(editor_command(literal), timeout=4)
        return result["output"].strip() == "True"
    except (OSError, KeyError, TypeError):
        return False
