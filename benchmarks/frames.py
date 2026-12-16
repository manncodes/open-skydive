"""Compare capture paths on an isolated VM. Only saves synthetic test fixtures."""

import io
import statistics
import time
from PIL import Image, ImageChops
from open_skydive.vm import Guest, DESK
from open_skydive.frames import FrameReader
from benchmarks.desktop import idle
from mm_agents.mage_gui_agent import encode_jpeg95


def compare(vm, client, label, rounds):
    raw, legacy, errors, jpegs = [], [], [], 0
    for i in range(rounds):
        t = time.perf_counter()
        b = client.capture()
        jpg = encode_jpeg95(b)
        raw.append(time.perf_counter() - t)
        t = time.perf_counter()
        a = vm.screenshot()
        jpegs += int(encode_jpeg95(a) == jpg)
        legacy.append(time.perf_counter() - t)
        x, y = (Image.open(io.BytesIO(f)).convert("RGB") for f in (a, b))
        box = ImageChops.difference(x, y).getbbox()
        if box:
            errors.append(box)
        if i == rounds - 1:
            (DESK / "trials" / f"{label}.png").write_bytes(a)
    print(
        label,
        x.size,
        "median ms",
        *(round(1000 * statistics.median(r), 1) for r in (legacy, raw)),
        "identical JPEG",
        jpegs,
        "/",
        rounds,
        "different bboxes",
        errors[:2],
        flush=True,
    )


def main():
    idle()
    (DESK / "trials").mkdir(exist_ok=True)
    vm = Guest()
    try:
        vm.boot()
        assert vm.ready, vm.error
        client = FrameReader(vm)
        try:
            compare(vm, client, "blank", 12)
            for cmd, name in [
                ("nautilus --new-window ~", "files"),
                ("gedit --new-window", "editor"),
            ]:
                vm.run_bash_script(cmd + " </dev/null >/dev/null 2>&1 &")
                time.sleep(2)
                compare(vm, client, name, 8)
            print(vm.run_bash_script("wmctrl -lx")["output"][-270:])
        finally:
            client.close()
    finally:
        vm.close()


if __name__ == "__main__":
    main()
