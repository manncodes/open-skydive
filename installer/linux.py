"""Pinned x86-64 Linux llama.cpp binaries. Keep CPU and CUDA libraries separate."""

from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from installer.disk import ROOT, download

RELEASE = "https://github.com/ggml-org/llama.cpp/releases/download/b13327/"
ARCHIVES = {
    "cpu": [
        (
            "llama-b13327-bin-ubuntu-x64.tar.gz",
            24346063,
            "850092dbf9455707a0ac5f574ca9ccd6479afb0b88be11b9f3b17013f18c486f",
        )
    ],
    "cuda": [
        (
            "llama-b13327-bin-ubuntu-cuda-12.8-x64.tar.gz",
            241534129,
            "9834afc15f2931532f71d7302aa25b9f7a1f0f717a86ec0dd18dc95f0bb1c8be",
        ),
        (
            "cudart-llama-b13327-bin-ubuntu-cuda-12.8-x64.tar.gz",
            594373760,
            "aef74a2127a9657092d935dfbfa90d8da6c52b37371ef1c3eb0df79b638be50e",
        ),
    ],
}


def install_llama(backend):
    dest = ROOT / ("llama-b13327-" + backend)
    current = ROOT / "llama"
    if current.exists() and not current.is_symlink():
        raise RuntimeError(f"{current} is an existing directory. Choose a clean XDG_DATA_HOME.")
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            work = Path(tmp)
            for name, size, digest in ARCHIVES[backend]:
                archive = download(
                    "install-cache/" + name, RELEASE + name, size, digest, step=8 * 1024**2
                )
                with tarfile.open(archive, "r:gz") as tar:
                    tar.extractall(work, filter="data")
            folder = next(work.rglob("llama-server")).parent
            for lib in work.rglob("*.so*"):
                if lib.is_file() and lib.parent != folder and not (folder / lib.name).exists():
                    shutil.copy2(lib, folder / lib.name)
            (folder / "backend").write_text(backend)
            subprocess.run([folder / "llama-server", "--version"], check=True)
            folder.rename(dest)
    subprocess.run([dest / "llama-server", "--version"], check=True)
    link = ROOT / ".llama-current"
    link.unlink(missing_ok=True)
    link.symlink_to(dest.name, target_is_directory=True)
    link.replace(current)
