"""Start the actual desktop VM configuration with a disposable empty disk."""
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from open_skydive.runtime import DESK, WINDOWS, accelerator
from open_skydive.vm import Guest


def check_boot():
    image_tool = DESK / "qemu/qemu-img.exe" if WINDOWS else "qemu-img"
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        disk = directory / "Ubuntu.qcow2"
        subprocess.run([image_tool, "create", "-f", "qcow2", disk, "32M"], check=True)
        before = disk.read_bytes()
        vm = Guest(log_path=directory / "vm.log", internet=False)
        try:
            vm.start_qemu(directory, accelerator())
            with socket.create_connection(("127.0.0.1", vm.vnc), timeout=5) as sock:
                if sock.makefile("rb").readline(16)[:4] != b"RFB ":
                    raise RuntimeError("Missing VNC greeting")
            with socket.create_connection(("127.0.0.1", vm.ws), timeout=5):
                pass
            time.sleep(2)
            vm.fast_frames = True
            vm.screenshot()
            if not vm.fast_frames:
                raise RuntimeError("Direct display capture failed")
            print("Snapshot disk, VNC, WebSocket listener and QEMU capture ready via", accelerator())
        except Exception:
            print(vm.log_path.read_text(errors="replace")[-1000:])
            raise
        finally:
            vm.close()
        if disk.read_bytes() != before:
            raise RuntimeError("QEMU changed the backing disk")


if __name__ == "__main__":
    check_boot()
