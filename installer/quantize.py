"""Build optional intermediate GGUFs from the verified BF16 source, never from Q8."""

import argparse
import hashlib
import subprocess
from installer.disk import ROOT, download
from open_skydive.runtime import llama

SOURCE = "Mage-VL-Cowork-BF16.gguf"
SHA = "582ee5086a5f9fb353fb2f9ecf19c1ec76feaa4ce8e8ec68eb42e313a71681ef"
URL = "https://huggingface.co/ggml-org/Mage-VL-Cowork-GGUF/resolve/bd54c175044fb33eeb70fbb58242233c61f6a390/"


def build(mode):
    target = ROOT / f"Mage-VL-Cowork-{mode}.gguf"
    if target.exists():
        raise FileExistsError(f"{target} already exists.")
    download(SOURCE, URL + SOURCE, 8829199040, SHA)
    part = target.with_suffix(".gguf.partial")
    with (ROOT / f"quantize-{mode}.log").open("w") as log:
        subprocess.run(
            [str(llama("llama-quantize")), SOURCE, part.name, mode, "6"],
            cwd=ROOT,
            stdout=log,
            stderr=log,
            check=True,
        )
    with part.open("rb") as file:
        print(mode, part.stat().st_size, hashlib.file_digest(file, "sha256").hexdigest())
    part.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["Q5_K_M", "Q6_K"])
    build(parser.parse_args().mode)
