"""Exercise real QMP, a VGA framebuffer, OCR and native llama.cpp without a guest disk."""
import io
import subprocess
import time
from PIL import Image
from installer.linux import install_llama
from open_skydive.frames import FrameReader
from open_skydive.runtime import qemu_binary
from open_skydive.vm import Guest


def capture():
    guest=Guest()
    guest.process=subprocess.Popen([
        qemu_binary(),"-accel","tcg","-machine","q35","-m","128",
        "-nodefaults","-display","none","-device","VGA","-net","none",
        "-qmp","stdio","-no-reboot","-boot","menu=on"
    ], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        guest.read_qmp("QMP")
        guest.qmp("qmp_capabilities")
        time.sleep(2)
        frame=FrameReader(guest).capture()
        with Image.open(io.BytesIO(frame)) as image:
            assert image.width >= 320 and image.height >= 200
            print("QEMU frame",image.size, image.format,flush=True)
        return frame
    finally:
        guest.close()


if __name__ == "__main__":
    install_llama("cpu")
    frame = capture()
    text = subprocess.run(["tesseract","stdin","stdout","-l","eng"],
                          input=frame,capture_output=True,check=True).stdout
    print("OCR output length",len(text))
