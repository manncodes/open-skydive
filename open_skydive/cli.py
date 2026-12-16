"""Launch the packaged desktop, offering setup only when its assets are missing."""

import argparse
import platform
import shutil
import sys

from installer import setup
from open_skydive.runtime import CURL, HOME, WINDOWS


def check_host():
    if sys.platform not in ("win32", "linux") or platform.machine().lower() not in (
        "amd64",
        "x86_64",
    ):
        raise SystemExit("Open Skydive requires x86-64 Windows or Linux.")
    if not WINDOWS and any(
        not shutil.which(tool) for tool in ("curl", "qemu-system-x86_64", "tesseract")
    ):
        raise SystemExit(
            "Install the Ubuntu prerequisites first.\n"
            "sudo apt install curl qemu-system-x86 qemu-utils tesseract-ocr tesseract-ocr-eng"
        )
    if WINDOWS and not shutil.which(CURL):
        raise SystemExit("Setup requires curl.exe on PATH.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="open-skydive",
        description="Start the local Ubuntu desktop. The first launch offers to install it.",
    )
    parser.add_argument("--no-browser", action="store_true", help="Start without opening a tab")
    commands = parser.add_subparsers(dest="command")
    install = commands.add_parser("setup", help="Install desktop assets without launching")
    setup.setup_options(install)
    args = parser.parse_args(argv)
    if args.command == "setup":
        if not args.tests_only:
            check_host()
        setup.install(args)
        return

    check_host()
    if not setup.desktop_installed():
        print(f"Setup will install the model, agent code and Ubuntu disk in {HOME}.")
        print("Allow about 18 GB of downloads and 50 GB of free space for a new desktop.")
        if not sys.stdin.isatty():
            raise SystemExit("Run 'open-skydive setup' first to install without a prompt.")
        try:
            answer = input("Continue? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if answer.strip().lower() not in ("y", "yes"):
            return
        setup.install(install.parse_args([]))

    # The server imports the agent code downloaded during setup.
    from open_skydive import server

    print(f"Open Skydive  {server.URL}", flush=True)
    server.main([] if args.no_browser else ["--open"])
