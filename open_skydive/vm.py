"""OSWorld's Ubuntu guest. There is deliberately no execution fallback to the host."""

import io
import logging
import json
import shlex
import socket
import secrets
import subprocess
import threading
import time
import requests
from PIL import Image

from open_skydive.runtime import DESK, HIDDEN, accelerator, qemu_binary

# The interactive desktop gets a second QEMU NIC. Keep this link down until
# Ubuntu has installed the outbound rules. The control NIC is always isolated.
WAN_RULES = """table inet cowork_egress {
  chain output {
    type filter hook output priority 0; policy accept;
    oifname "lo" accept
    ip saddr 10.0.2.15 tcp sport 5000 accept
    ct state established,related accept
    udp sport 68 udp dport 67 accept
    ip daddr 10.0.3.3 udp dport 53 accept
    ip daddr 10.0.3.3 tcp dport 53 accept
    ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 224.0.0.0/3 } reject
    meta nfproto ipv6 reject
  }
}
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def local_session():
    http = requests.Session()
    http.trust_env = False
    return http


class Guest:
    def __init__(self, *, log_path=None, internet=None):
        # None keeps the original single-NIC setup for offline benchmarks.
        self.want_internet = internet
        self.internet = None
        self.network_error = ""
        self.log_path = log_path or DESK / "vm.log"
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.http = local_session()
        self.monitor = threading.Lock()
        self.capture = threading.Lock()
        self.fast_frames = False
        self.controller = self
        self.vnc = free_port()
        self.ws = free_port()
        self.password = secrets.token_urlsafe(9)[:8]
        self.view = None
        self.stopped = threading.Event()
        self.ready = False
        self.error = ""
        self.status = "Starting Ubuntu"
        self.process = None

    def boot(self):
        try:
            if not (DESK / "Ubuntu.qcow2").is_file():
                raise RuntimeError("The OSWorld disk has not finished downloading.")
            # No shared drives or clipboard. VNC and OSWorld bind to loopback.
            accel = accelerator()
            args = [
                qemu_binary(),
                "-accel",
                accel,
                "-machine",
                "q35",
                "-smp",
                "4",
                "-m",
                "5120",
                "-nodefaults",
                "-display",
                "none",
                "-device",
                "VGA,vgamem_mb=32",
                "-vnc",
                (
                    f"127.0.0.1:{self.vnc - 5900},websocket=127.0.0.1:{self.ws},"
                    "password=on,power-control=off,share=force-shared"
                ),
                "-device",
                "qemu-xhci",
                "-device",
                "usb-tablet",
                "-boot",
                "c",
                "-drive",
                "file=Ubuntu.qcow2,format=qcow2,if=virtio,snapshot=on",
                "-netdev",
                f"user,id=isolated,restrict=on,ipv6=off,hostfwd=tcp:127.0.0.1:{self.port}-:5000",
                "-device",
                "e1000,netdev=isolated",
                "-qmp",
                "stdio",
                "-no-reboot",
            ]
            if self.want_internet is not None:
                args.extend(
                    [
                        "-S",
                        "-netdev",
                        "user,id=wan,net=10.0.3.0/24,ipv6=off",
                        "-device",
                        "e1000,id=wan0,netdev=wan,mac=52:54:00:12:34:57",
                    ]
                )
            with self.log_path.open("wb") as log:
                self.process = subprocess.Popen(
                    args,
                    cwd=DESK,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    creationflags=HIDDEN,
                )
            if self.stopped.is_set():
                self.close()
                return
            self.read_qmp("QMP")
            self.qmp("qmp_capabilities")
            if self.want_internet is not None:
                self.qmp("set_link", name="wan0", up=False)
                self.qmp("cont")
            self.qmp("set_password", protocol="vnc", password=self.password)
            self.view = dict(port=self.ws, password=self.password)
            deadline = time.monotonic() + (900 if accel == "tcg" else 300)
            while not self.stopped.is_set() and time.monotonic() < deadline:
                self.check()
                try:
                    with self.http.get(
                        self.url + "/screenshot", timeout=4, allow_redirects=False
                    ) as r:
                        if r.ok and r.content.startswith((b"\x89PNG", b"\xff\xd8")):
                            break
                except requests.RequestException:
                    pass
                self.stopped.wait(1)
            else:
                raise RuntimeError("Ubuntu did not start its OSWorld desktop service in time.")
            self.status = "Preparing workspace"
            if self.want_internet is not None:
                self.prepare_network()
            result = self.run_bash_script("xrandr --current | head -40")
            if "1920x1080" in result.get("output", "") and "current 1920 x 1080" not in result.get(
                "output", ""
            ):
                self.run_bash_script("xrandr -s 1920x1080")
            self.stopped.wait(1)
            self.check()
            self.ready = True
            self.status = "Ready"
            print("OSWorld ready", self.port, flush=True)
        except Exception as e:
            if not self.stopped.is_set():
                self.error = str(e)
                self.status = "Desktop error"
                import traceback

                traceback.print_exc()

    def prepare_network(self):
        # OSWorld's stock guest sudo account. No Windows network settings change.
        setup = "nft -f - <<'RULES'\n" + WAN_RULES + "RULES\n"
        result = self.run_bash_script(
            "printf 'password\\n' | sudo -S -p '' /bin/bash -c " + shlex.quote(setup)
        )
        if result.get("returncode") != 0:
            self.network_error = "Internet unavailable. Could not prepare Ubuntu network rules."
            logging.error("Guest network configuration: %s", result.get("error", "")[:400])
            return
        self.internet = False
        if self.want_internet:
            self.set_internet(True)

    def set_internet(self, enabled):
        if type(enabled) is not bool or self.internet is None:
            raise ValueError("Internet control is unavailable.")
        if self.internet != enabled:
            self.qmp("set_link", name="wan0", up=enabled)
            self.internet = enabled

    def check(self):
        if self.stopped.is_set() or not self.process or self.process.poll() is not None:
            raise RuntimeError("The desktop has stopped. See vm.log or reset the desktop.")

    def read_qmp(self, key):
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError("QEMU stopped. Check the installation's desktop/vm.log.")
            packet = json.loads(line)
            if "error" in packet:
                raise RuntimeError(str(packet["error"]))
            if key in packet:
                return packet[key]

    def qmp(self, op, **kwargs):
        with self.monitor:
            self.check()
            req = {"execute": op, "arguments": kwargs}
            self.process.stdin.write(json.dumps(req).encode() + b"\n")
            self.process.stdin.flush()
            return self.read_qmp("return")

    def screenshot(self, client=None):
        # The guest endpoint writes to a single shared file. Never request two
        # frames concurrently and retry only image acquisition, never input.
        with self.capture:
            if self.fast_frames and client is None:
                try:
                    from open_skydive.frames import FrameReader

                    return FrameReader(self).capture()
                except (ImportError, OSError, ValueError, RuntimeError, EOFError):
                    self.fast_frames = False
                    logging.warning(
                        "Direct capture failed. Returning to OSWorld PNG.", exc_info=True
                    )
            for attempt in range(3):
                self.check()
                try:
                    r = (client or self.http).get(
                        self.url + "/screenshot", timeout=8, allow_redirects=False
                    )
                    r.raise_for_status()
                    with Image.open(io.BytesIO(r.content), formats=["PNG", "JPEG"]) as frame:
                        frame.verify()
                    return r.content
                except (requests.RequestException, OSError, SyntaxError, ValueError):
                    if attempt == 2:
                        raise
                    self.stopped.wait(0.15)

    def execute(self, argv, timeout=30):
        self.check()
        r = self.http.post(
            self.url + "/execute",
            json={"command": argv, "shell": False},
            timeout=timeout + 5,
            allow_redirects=False,
        )
        r.raise_for_status()
        return r.json()

    def run_bash_script(self, script, timeout=30, working_dir=None):
        # This OSWorld image's /run_bash_script fails on an undefined
        # _append_event. Use its /execute route directly, never replay a command.
        if working_dir:
            script = "cd -- " + shlex.quote(working_dir) + " && " + script
        return self.execute(
            ["timeout", "-k", "3", str(int(timeout)), "/bin/bash", "-lc", script], timeout
        )

    def close(self):
        self.ready = False
        self.stopped.set()
        if self.process and self.process.poll() is None:
            # Power off the disposable overlay, including any running guest jobs.
            try:
                self.process.stdin.write(b'{"execute":"quit"}\n')
                self.process.stdin.flush()
                self.process.wait(timeout=4)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait(timeout=5)
        self.view = None
