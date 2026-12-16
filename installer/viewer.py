"""Restore the pinned local viewer and dictation assets for Cowork."""

import base64
import hashlib
import io
import tarfile
import requests
from installer.disk import ROOT

NOVNC_SHA512 = (
    "ucEJOx4T2avIRCleodk7YobZj5O2Ga2AeLfQ69A/yjG9HHba2+PDgwSkN3FttrmG+70ZGx21sElNFouK13RzyA=="
)
REV = "0d3d19a32d3338f10357c0889762bd8d64bbdeba"
SPEECH = {
    "config.json": "14B1B421A90349BC551B881461426B561A874049CB9E4C4864F2CA384F6A7CC5",
    "model.bin": "1A5AFAE06A4DB91C975C9A9D78BE5CC110EE4EA022AD57D55492E4550E936B2A",
    "tokenizer.json": "929C5252409436DCE1B38A75D1ABBCB5E132D170D8E324E4E04ED915FA2D22DF",
    "vocabulary.txt": "FF77588746D3A2595D32AB5B69FFD7B95CE2441AC57533CB66FC3EB575A115CF",
}


def get(url):
    r = requests.get(url, timeout=100)
    r.raise_for_status()
    return r.content


def install_viewer():
    archive = get("https://registry.npmjs.org/@novnc/novnc/-/novnc-1.7.0.tgz")
    if hashlib.sha512(archive).digest() != base64.b64decode(NOVNC_SHA512):
        raise ValueError("Bad noVNC checksum")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(ROOT / "novnc", filter="data")
    (ROOT / "speech").mkdir(exist_ok=True)
    for name, digest in SPEECH.items():
        path = ROOT / "speech" / name
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest().upper() == digest:
            continue
        data = get(f"https://huggingface.co/Systran/faster-whisper-tiny.en/resolve/{REV}/{name}")
        if hashlib.sha256(data).hexdigest().upper() != digest:
            raise ValueError("Bad checksum for " + name)
        path.write_bytes(data)
    print("Verified noVNC 1.7.0 and Whisper tiny.en")


if __name__ == "__main__":
    install_viewer()
