"""Exercise real QMP, a VGA framebuffer, OCR and native llama.cpp without a guest disk."""

import io
import argparse
import subprocess
import time
from PIL import Image
from installer.linux import install_llama
from open_skydive.frames import FrameReader
from open_skydive.runtime import DESK, qemu_binary
from open_skydive.vm import Guest


def capture():
    guest = Guest()
    guest.process = subprocess.Popen(
        [
            qemu_binary(),
            "-accel",
            "tcg",
            "-machine",
            "q35",
            "-m",
            "128",
            "-nodefaults",
            "-display",
            "none",
            "-device",
            "VGA",
            "-net",
            "none",
            "-qmp",
            "stdio",
            "-no-reboot",
            "-boot",
            "menu=on",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        guest.read_qmp("QMP")
        guest.qmp("qmp_capabilities")
        time.sleep(2)
        frame = FrameReader(guest).capture()
        with Image.open(io.BytesIO(frame)) as image:
            assert image.width >= 320 and image.height >= 200
            print("QEMU frame", image.size, image.format, flush=True)
        return frame
    finally:
        guest.close()


def predict(frame):
    """Read one real QEMU observation with the Q4 model. Never execute the proposal."""
    from installer.__main__ import GGUF
    from installer.disk import download
    from installer.quantize import URL
    from open_skydive.agent import Engine, LOOKUP, new_agent, _extract_hybrid_tool_calls

    for filename in ("Mage-VL-Cowork-Q4_K_M.gguf", "mmproj-Mage-VL-Cowork-BF16.gguf"):
        download(filename, URL + filename, *GGUF[filename])
    engine = Engine(quant="Q4", context_size=8192, record_capture=True, cuda_options=LOOKUP)
    try:
        engine.start()
        if not engine.ready or not engine.cpu:
            raise RuntimeError(engine.error or "Expected CPU inference")
        agent = new_agent(engine, 1)
        start = time.monotonic()
        # The interactive controller installs a cancellation callback. Supplying
        # one here also selects its streamed generation and bounded repair path.
        def validate():
            if time.monotonic() - start > 540:
                raise TimeoutError("CPU prediction exceeded nine minutes")

        def trace(kind, message, **meta):
            print("Controller", kind, message, flush=True)

        agent.validate = validate
        agent.trace = trace
        agent.task = "Read the current boot screen. Report what you see and finish without interacting with the desktop."
        response, actions = agent.predict(agent.task, {"screenshot": frame})
        calls = _extract_hybrid_tool_calls(response.split("</think>")[-1])
        if not calls or not actions:
            raise RuntimeError("Model returned no actionable tool call")
        labels = [c["arguments"].get("action", c["name"]) for c in calls]
        print(
            "Q4 inference on CPU",
            labels,
            round(time.monotonic() - start, 2),
            "seconds. No input dispatched.",
        )
    finally:
        engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model",
        action="store_true",
        help="Download Q4 and the vision projector for one CPU prediction",
    )
    args = parser.parse_args()
    if (DESK / "llama/backend").exists() and (DESK / "llama/backend").read_text().strip() != "cpu":
        parser.error(
            "Use a separate XDG_DATA_HOME for CPU tests to preserve your installed backend"
        )
    install_llama("cpu")
    frame = capture()
    text = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng"], input=frame, capture_output=True, check=True
    ).stdout
    print("OCR output length", len(text))
    if args.model:
        predict(frame)
