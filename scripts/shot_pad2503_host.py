"""The app's server for scripts/shot_pad2503.py: the machine is a stand-in that shows a real picture taken from a
rig, through the protocols the app reads it by (the tests' X server, or drm_screen's stream)."""
import json
import os
import sys

SPEC = json.loads(os.environ["PAD2503"])
sys.path.insert(0, SPEC["repo"])
from PIL import Image  # noqa: E402
from pinball_decryptor.core import machine_scan, phone_firewall, remote_send  # noqa: E402
from pinball_decryptor.webui import host, phone_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)
PICTURE = Image.open(SPEC["picture"]).convert("RGB")


def _bgrx(w, h):
    return PICTURE.resize((w, h), Image.BILINEAR).convert("RGBA").tobytes("raw", "BGRA")


class Stream:
    """drm_screen's program at the machine's end."""

    def settimeout(self, t):
        pass

    shutdown_write = close = lambda self: None

    def exec_command(self, command):
        w, h = PICTURE.size if " 32768 " in command else (PICTURE.width // 2, PICTURE.height // 2)
        self.one = b"frame %d %d 32 %d bgr\n" % (w, h, w * 4) + _bgrx(w, h)
        self.left = self.one

    def recv(self, n):
        import time
        if not self.left:
            time.sleep(0.1)
            self.left = self.one
        got, self.left = self.left[:n], self.left[n:]
        return got


class Spike3:
    host = "192.168.1.40"

    def __init__(self):
        self.t = self

    def open_session(self):
        return Stream()

    def sh(self, script, timeout=30, check=True):
        return "drm\nnone\n"

    def close(self):
        pass


def connect(address):
    if SPEC["spike3"]:
        return Spike3()
    sys.path.insert(0, SPEC["branch"])
    from tests import test_pad2503_screen_everywhere as T

    class X(T.XServer):
        def picture(self, wid, w, h):
            if wid not in self.pixmaps or self.pixmaps[wid][2] != 16:
                return _bgrx(w, h)
            import numpy as np
            a = np.asarray(PICTURE.resize((w, h), Image.BILINEAR)).astype("<u2")
            return ((a[:, :, 0] >> 3 << 11) | (a[:, :, 1] >> 2 << 5) | (a[:, :, 2] >> 3)).astype("<u2").tobytes()
    return T.PC(X(size=PICTURE.size, window=PICTURE.size))


remote_send.connect = connect
if __name__ == "__main__":
    sys.exit(host.main(sys.argv[1:]))
