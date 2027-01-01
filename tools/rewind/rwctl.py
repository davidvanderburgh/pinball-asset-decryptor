#!/usr/bin/env python3
"""rwctl.py - ask a run's rewind daemon (rwgroup.c), whatever window or key it came from (PAD-2735).

    rwctl.py <control file>          what it says: on, how far back one can go, the last freeze
    rwctl.py <control file> back     go back about ten seconds; exit 0 once the game has, 1 when it could not
    rwctl.py --stream <tools/*_emu>  for a window: a line of JSON at every change, `back` on stdin goes back; the
                                     rig's status.sh names the control file (rewind=...)

The control file lies in the rig folder (`rewind`) for as long as the run does. Windows use Ctl below.
"""
import json
import mmap
import os
import select
import struct
import subprocess
import sys
import time

MAGIC = 0x444E5752
NAMES = ("magic", "on", "req", "gen", "none", "back_ms", "avail_ms", "busy", "snaps", "freeze_us", "pid")
SIZE = 64


class Ctl:
    """The control block. A new run makes a new file: it is opened afresh when that happens."""

    def __init__(self, path):
        self.path, self.m, self.ino = path, None, None

    def _map(self):
        try:
            st = os.stat(self.path)
            if self.m is None or self.ino != (st.st_dev, st.st_ino):
                with open(self.path, "r+b") as f:
                    self.m = mmap.mmap(f.fileno(), SIZE)
                self.ino = (st.st_dev, st.st_ino)
        except (OSError, ValueError):
            self.m = None
        return self.m

    def state(self):
        """{name: value}; on is 0 when there is no daemon."""
        m = self._map()
        v = dict(zip(NAMES, struct.unpack_from("<%dI" % len(NAMES), m, 0))) if m else dict.fromkeys(NAMES, 0)
        if v["magic"] != MAGIC or not v["pid"]:
            v["on"] = 0
        return v

    def press(self):
        """Ask for ten seconds back. False when nobody is there to do it."""
        v = self.state()
        if not v["on"]:
            return False
        struct.pack_into("<I", self.m, 8, (v["req"] + 1) & 0xFFFFFFFF)
        return True

    def back(self, wait=8.0):
        """Press, and wait for the answer: how many seconds it went, 0 when there was nothing to go back to."""
        was = self.state()
        if not self.press():
            return 0
        end = time.time() + wait
        while time.time() < end:
            v = self.state()
            if v["gen"] != was["gen"]:
                return v["back_ms"] / 1000.0
            if v["none"] != was["none"]:
                return 0
            time.sleep(0.01)
        return 0


def named(rig):
    """The control file this rig's status.sh names, or ""."""
    try:
        out = subprocess.run(["bash", os.path.join(rig, "status.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, errors="replace", timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return next((ln[7:].strip() for ln in out.splitlines() if ln.startswith("rewind=")), "")


def stream(rig):
    """Until stdin closes. The file is looked for again after a run's Rewind has gone (a save, a new game)."""
    c, said, look, text = None, None, 0.0, b""
    while True:
        v = c.state() if c else None
        if not (v and v["on"]) and time.monotonic() >= look:
            path = named(rig)
            c = Ctl(path) if path else None
            v = c.state() if c else None
            look = time.monotonic() + 2.0
        now = {k: v[k] if v else 0 for k in ("on", "gen", "none", "back_ms", "pid")}
        now["ready"] = int(bool(v and v["avail_ms"]))
        if now != said:
            said = now
            print(json.dumps(now), flush=True)
        if select.select([0], [], [], 0.05)[0]:
            got = os.read(0, 4096)
            if not got:
                return 0
            text += got
            while b"\n" in text:
                line, text = text.split(b"\n", 1)
                if line.strip() == b"back" and c:
                    c.press()


def main(a):
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 2
    if a[0] == "--stream":
        try:
            return stream(a[1])
        except BrokenPipeError:
            return 0
    c = Ctl(a[0])
    if a[1:] == ["back"]:
        s = c.back()
        print("back %.1f s" % s if s else "nothing to go back to")
        return 0 if s else 1
    print(" ".join("%s=%d" % (k, v) for k, v in c.state().items() if k != "magic"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
