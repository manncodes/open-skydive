"""Per-user runtime layout shared by setup, benchmarks and the controller."""

import os
from pathlib import Path
import shutil
import subprocess

WINDOWS = os.name == "nt"
if WINDOWS:
    HOME = Path(os.environ["LOCALAPPDATA"]) / "Mage-VL-Cowork"
else:
    HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "open-skydive"
DESK = HOME / "desktop"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CURL = "curl.exe" if WINDOWS else "curl"


def llama(name):
    return DESK / "llama" / (name + ".exe" if WINDOWS else name)


def qemu_binary():
    if WINDOWS:
        return str(DESK / "qemu/qemu-system-x86_64.exe")
    path = shutil.which("qemu-system-x86_64")
    if not path:
        raise RuntimeError("Install qemu-system-x86 on the Linux host.")
    return path


def accelerator():
    if WINDOWS:
        return "whpx"
    return "kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg"
