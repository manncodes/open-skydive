"""Fetch the OSWorld disk to a per-user installation outside the repository."""

import concurrent.futures as futures
import hashlib
import shutil
import subprocess
import zipfile

from open_skydive.runtime import CURL, DESK as ROOT

ROOT.mkdir(exist_ok=True, parents=True)


def download(name, url, size, digest, *, step=64 * 1024**2):
    target = ROOT / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size == size:
        with target.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                return target
    partial = target.with_suffix(target.suffix + ".part")
    with partial.open("ab") as out:
        out.truncate(size)

    def fetch(start):
        end = min(start + step, size) - 1
        tmp = ROOT / f"{name}.{start}.chunk"
        subprocess.run(
            [
                CURL,
                "-fsSL",
                "--retry",
                "6",
                "--retry-all-errors",
                "--connect-timeout",
                "20",
                "--max-time",
                "180",
                "--speed-limit",
                "1024",
                "--speed-time",
                "35",
                "--proto",
                "=https",
                "--range",
                f"{start}-{end}",
                url,
                "-o",
                str(tmp),
            ],
            check=True,
        )
        if tmp.stat().st_size != end - start + 1:
            raise RuntimeError(f"Unexpected range length at {start}")
        with partial.open("r+b") as out, tmp.open("rb") as src:
            out.seek(start)
            shutil.copyfileobj(src, out, 1024**2)
        tmp.unlink()
        return end - start + 1

    with futures.ThreadPoolExecutor(6) as pool:
        count = 0
        for n in pool.map(fetch, range(0, size, step)):
            count += n
            print(f"{name}  {count / size:.1%}", flush=True)
    with partial.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise RuntimeError(f"Bad checksum for {name}")
    partial.replace(target)
    print("Verified", name, flush=True)
    return target


def install_disk():
    if not (ROOT / "Ubuntu.qcow2").exists():
        archive = download(
            "Ubuntu.qcow2.zip",
            "https://huggingface.co/datasets/xlangai/ubuntu_osworld/resolve/a5d9c3eaae98eebf6e3a0beb84e7e47cf72ae133/Ubuntu.qcow2.zip",
            12273896463,
            "b795b6cd4c69b252c1b4f10150a347795555032501b60fd031751ed09b896712",
        )
        with zipfile.ZipFile(archive) as z:
            print(z.namelist(), flush=True)
            (disk,) = [
                n for n in z.namelist() if n.endswith(".qcow2") and not n.startswith("__MACOSX")
            ]
            temp = ROOT / "Ubuntu.tmp"
            with z.open(disk) as src, temp.open("wb") as out:
                shutil.copyfileobj(src, out, 4 * 1024**2)
            temp.replace(ROOT / "Ubuntu.qcow2")
            print("OSWorld desktop disk ready", flush=True)


if __name__ == "__main__":
    install_disk()
