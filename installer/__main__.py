"""Install per-user runtime assets for Open Skydive."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from installer.disk import ROOT, download, install_disk
from installer.quantize import URL, build
from open_skydive.runtime import WINDOWS, CURL, qemu_binary

HERE = Path(__file__).resolve().parent
CACHE = ROOT / "install-cache"
AGENTS = "https://raw.githubusercontent.com/microsoft/Mage/ebe8581c2b28581ee204e94685b23dc5f65b3437/mage_vl_cowork/osworld_eval/mm_agents/"
MODEL = "https://huggingface.co/microsoft/Mage-VL-Cowork/resolve/6fbe7f91da477c1c73790dbb1f08d001b8626be1/"
SEVEN = "https://github.com/ip7z/7zip/releases/download/26.06/"
QEMU = "qemu-w64-setup-20261213.exe"
QEMU_SHA512 = "ab1bfb3038718415ca20fe1243ed5af6cd5aabd9a20884af003a2398361ce57a238e05377b80a1b0e077886bb26d8dbd162f40b9bd582b0c3b0f2b8cbca73bee"
DISK_SHA256 = "6bf667a852b3c307f61d9f09c42559351f45e0607e428b4997becf534cf4d313"
GGUF = {
    "mmproj-Mage-VL-Cowork-BF16.gguf": (
        662990720,
        "093dc87b664d40ba0f2983c97cbb4e7fd066f46cb5fb31021cc944aaf756797b",
    ),
    "Mage-VL-Cowork-Q8_0.gguf": (
        4693672640,
        "9e4e8cffa71d938bcabc8f7642476560d8bed757ff5e15caf4a8a45d3f59651e",
    ),
    "Mage-VL-Cowork-Q4_K_M.gguf": (
        2716070080,
        "21bed9d46de020df340f94cb0a7090b8de7600b59ba9ce8a892f3df55c9a18da",
    ),
}


def matches(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return (
            hashlib.file_digest(stream, "sha512" if len(digest) == 128 else "sha256").hexdigest()
            == digest
        )


def fetch(path, url, digest):
    if matches(path, digest):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    print("Fetching", path.name)
    subprocess.run(
        [
            CURL,
            "-fsSL",
            "--retry",
            "5",
            "--connect-timeout",
            "30",
            "--max-time",
            "1200",
            "--proto",
            "=https",
            "-o",
            str(temp),
            url,
        ],
        check=True,
    )
    if not matches(temp, digest):
        raise ValueError(f"Checksum mismatch for {path.name}. Download was not installed.")
    temp.replace(path)
    return path


def agent_assets():
    for name, sha in json.loads((HERE / "assets.lock.json").read_text()).items():
        url = (MODEL if name.startswith("model/") else AGENTS) + Path(name).name
        fetch(ROOT.parent / name, url, sha)


def qemu():
    # Extract both installers like archives. Neither installer runs.
    reduced = fetch(
        CACHE / "7zr.exe",
        SEVEN + "7zr.exe",
        "e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc",
    )
    seven = fetch(
        CACHE / "7z2606-x64.exe",
        SEVEN + "7z2606-x64.exe",
        "9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec",
    )
    installer = fetch(CACHE / QEMU, "https://qemu.weilnetz.de/w64/" + QEMU, QEMU_SHA512)
    for exe, archive, folder in [
        (reduced, seven, CACHE / "seven"),
        (CACHE / "seven/7z.exe", installer, ROOT / "qemu"),
    ]:
        subprocess.run([exe, "x", "-y", "-bso0", f"-o{folder}", archive], check=True)
    binary = ROOT / "qemu/qemu-system-x86_64.exe"
    if not matches(binary, "eb707cb52de285593b7c40f86276564520e238b492844e5ddd93b8b569f4240c"):
        raise RuntimeError("Unexpected QEMU binary")
    subprocess.run([binary, "--version"], check=True)


def cuda():
    for item in json.loads((HERE / "llama.lock.json").read_text()):
        archive = download(
            "install-cache/" + item["name"],
            item["browser_download_url"],
            item["size"],
            item["digest"].removeprefix("sha256:"),
            step=8 * 1024**2,
        )
        with ZipFile(archive) as z:
            z.extractall(ROOT / "llama")
    subprocess.run([ROOT / "llama/llama-server.exe", "--version"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--backend",
        choices=["cpu", "cuda"],
        default="cuda" if WINDOWS else "cpu",
        help="Linux inference backend. Windows uses CUDA.",
    )
    parser.add_argument(
        "--tests-only",
        action="store_true",
        help="Just fetch the agent and processor used by unit tests",
    )
    parser.add_argument("--extra-quants", action="store_true", help="Also install Q4 and Q8")
    args = parser.parse_args()
    if WINDOWS and args.backend != "cuda":
        parser.error("The Windows runtime uses CUDA.")
    agent_assets()
    if args.tests_only:
        return
    if WINDOWS:
        qemu()
        cuda()
    else:
        from installer.linux import install_llama

        subprocess.run([qemu_binary(), "--version"], check=True)
        install_llama(args.backend)
    subprocess.run([sys.executable, "-B", "-m", "installer.viewer"], check=True)
    for name, (size, sha) in GGUF.items():
        if args.extra_quants or name.startswith("mmproj"):
            download(name, URL + name, size, sha)
    q5 = ROOT / "Mage-VL-Cowork-Q5_K_M.gguf"
    if not q5.exists():
        build("Q5_K_M")
    if q5.stat().st_size != 3156922560:
        raise RuntimeError("Unexpected Q5 file size. Check the quantizer log before continuing.")
    with q5.open("rb") as stream:
        print("Local Q5 SHA-256", hashlib.file_digest(stream, "sha256").hexdigest())
    install_disk()
    if not matches(ROOT / "Ubuntu.qcow2", DISK_SHA256):
        raise RuntimeError("Unexpected Ubuntu disk. Check your existing disk before replacing it.")
    (ROOT / "trials").mkdir(exist_ok=True)
    print("Verified desktop assets in", ROOT)


if __name__ == "__main__":
    main()
