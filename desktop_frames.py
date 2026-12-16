"""Read a full, unscaled QEMU screendump using a private Windows memory pipe."""
import _winapi
import io
import os
import msvcrt
import secrets
import threading
from PIL import Image


class FrameReader:
    def __init__(self, vm):
        self.vm = vm

    def capture(self):
        name = r'\\.\pipe\cowork-' + secrets.token_hex(16)
        # Reject remote clients. The QEMU process opens the pipe for writing once.
        pipe = _winapi.CreateNamedPipe(name,
            _winapi.PIPE_ACCESS_INBOUND | _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE,
            8, 1, 0, 1024*1024, 1000, _winapi.NULL)
        fd = msvcrt.open_osfhandle(pipe, os.O_RDONLY | os.O_BINARY)
        result = []
        def receive():
            with os.fdopen(fd,'rb') as reader:
                try:
                    try:
                        _winapi.ConnectNamedPipe(pipe,False)
                    except OSError as error:
                        # This is a fresh, one-use pipe. The writer may already
                        # have sent and closed a small frame before we connect.
                        # Read any buffered bytes and validate the PPM below.
                        if error.winerror not in (_winapi.ERROR_PIPE_CONNECTED,_winapi.ERROR_NO_DATA):
                            raise
                    result.append(reader.read(16*1024*1024))
                except OSError as e:
                    result.append(e)
        worker = threading.Thread(target=receive,daemon=True)
        worker.start()
        try:
            self.vm.qmp("screendump",filename=name)
        except Exception:
            try:
                os.close(os.open(name,os.O_WRONLY | os.O_BINARY))
            except OSError:
                pass
            raise
        finally:
            worker.join(1)
        if not result or not result[0] or isinstance(result[0],Exception):
            raise OSError(f"Failed to read QEMU screen: {result}")
        with Image.open(io.BytesIO(result[0]),formats=["PPM"]) as frame:
            if not 0<frame.width*frame.height<=4000000:
                raise ValueError("Unexpected size of QEMU screen")
            out = io.BytesIO()
            frame.save(out,format="BMP")
            return out.getvalue()

    def close(self):
        pass
