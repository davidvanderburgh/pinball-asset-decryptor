"""The app for shot_pad2617.py: a stand-in controller and a stand-in machine, both worked from files it writes.

pad.txt      the controls held now ("lt a"), or "tap x": down for one look only, about 4 ms
machine.txt  open | closed | full (the press can't be written down)
"""
import json
import os
import sys
import time

SPEC = json.loads(os.environ["PAD2617"])
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.core import gamepad, remote_send  # noqa: E402
from pinball_decryptor.webui import gamepad_card, host  # noqa: E402


def read(name, default=""):
    try:
        with open(os.path.join(SPEC["dir"], name), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


class Pad:
    name, rumbles, tapped = SPEC.get("pad", "Xbox controller"), True, ""

    def open(self):
        return read("pad.txt") != "gone"

    def read(self):
        now = read("pad.txt")
        if now == "gone":
            return None
        if now.startswith("tap "):
            if now == self.tapped:
                return set()
            self.tapped = now
            return {now.split()[1]}
        return set(now.split())

    def rumble(self, low, high):
        pass

    def close(self):
        pass


class Machine:
    def sh(self, script, timeout=20, check=True):
        how = read("machine.txt", "open")
        time.sleep(0.35)
        if script.startswith("read u") and "> /" in script and "plat runtime" not in script:
            return (1 if how == "full" else 0), ""
        if SPEC["maker"] == "stern":
            return 0, "up 5000\ncard on\n4990 %s\n" % ("ffff7fffffffffff" if how == "closed" else "ffffffffffffffff")
        if SPEC["maker"] == "cgc":
            return 0, "up 5000\nplat cgc\ncard on\n4990 %s\n" % ("fffeffffffffffff" if how == "closed" else "ffffffffffffffff")
        return 0, ("up 5000\nplat runtime\npad1 4990 %s back minus plus enter start left right\n"
                   % ("closed" if how == "closed" else "open"))

    def close(self):
        pass


gamepad.backends = lambda: [Pad()]
if SPEC.get("pad"):
    gamepad_card.GamepadCardMixin._pad_quiet = lambda self: False
remote_send.connect = lambda address, **kw: Machine()

if __name__ == "__main__":
    sys.exit(host.main(sys.argv[1:]))
