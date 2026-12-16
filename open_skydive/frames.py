"""Capture a full QEMU frame using a Windows pipe or a private Linux temp file."""

import io
import os
import tempfile
from pathlib import Path

if os.name == "nt":
    import _winapi
    import msvcrt
import secrets
import threading
from PIL import Image


class FrameReader:
    def __init__(self, vm):
        self.vm = vm

    def capture(self):
        if os.name == "nt":
            data = self._pipe()
        else:
            # QEMU and this process run as the same user. Use RAM when available.
            shared = "/dev/shm" if os.access("/dev/shm", os.W_OK) else None
            with tempfile.TemporaryDirectory(prefix="open-skydive-", dir=shared) as directory:
                path = Path(directory) / "frame.ppm"
                self.vm.qmp("screendump", filename=str(path))
                with path.open("rb") as frame:
                    data = frame.read(16 * 1024 * 1024)
        with Image.open(io.BytesIO(data), formats=["PPM"]) as frame:
            if not 0 < frame.width * frame.height <= 4000000:
                raise ValueError("Unexpected size of QEMU screen")
            out = io.BytesIO()
            frame.save(out, format="BMP")
            return out.getvalue()

    def _pipe(self):
        name = r"\\.\pipe\cowork-" + secrets.token_hex(16)
        # Reject remote clients. The QEMU process opens the pipe for writing once.
        pipe = _winapi.CreateNamedPipe(
            name,
            _winapi.PIPE_ACCESS_INBOUND | _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE,
            8,
            1,
            0,
            1024 * 1024,
            1000,
            _winapi.NULL,
        )
        fd = msvcrt.open_osfhandle(pipe, os.O_RDONLY | os.O_BINARY)
        result = []

        def receive():
            with os.fdopen(fd, "rb") as reader:
                try:
                    try:
                        _winapi.ConnectNamedPipe(pipe, False)
                    except OSError as error:
                        # This is a fresh, one-use pipe. The writer may already
                        # have sent and closed a small frame before we connect.
                        # Read any buffered bytes and validate the PPM below.
                        if error.winerror not in (
                            _winapi.ERROR_PIPE_CONNECTED,
                            _winapi.ERROR_NO_DATA,
                        ):
                            raise
                    result.append(reader.read(16 * 1024 * 1024))
                except OSError as e:
                    result.append(e)

        worker = threading.Thread(target=receive, daemon=True)
        worker.start()
        try:
            self.vm.qmp("screendump", filename=name)
        except Exception:
            try:
                os.close(os.open(name, os.O_WRONLY | os.O_BINARY))
            except OSError:
                pass
            raise
        finally:
            worker.join(1)
        if not result or not result[0] or isinstance(result[0], Exception):
            raise OSError(f"Failed to read QEMU screen: {result}")
        return result[0]

    def close(self):
        pass
