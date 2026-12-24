#!/usr/bin/env python3
"""blkwatch.py - says which blocks of the running Blocks modes run, and pauses and steps them (PAD-2338).

    tryit.sh watch            # one process for as long as the run is watched

Reads each ``/dump/blk_<slug>`` a watched build writes (sdk/blk_watch.h has the layout). What it prints and the commands
it takes are every emulator's: tools/blkwatch_core.py.

Freezing is the emulator's own Pause (PAD-204): one press more in the switch block, which padglhost serves. It is a
TOGGLE, so what is wanted is kept until the block says it is so, and pressed again only after a second and a half.
"""
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, os.pardir))
sys.path.insert(0, os.path.join(_HERE, os.pardir, os.pardir))
import padsw                                                     # noqa: E402
from blkwatch_core import (Files, Watcher, _pread, _pwrite, parse, run, serve,      # noqa: E402,F401
                           CTL, FAST_S, MAGIC, NONE, POLL_S, PRESS_S)


class Rig(Files):
    """The running game, as files: its watch files and its switch block."""

    def __init__(self, dump, sw):
        Files.__init__(self, dump)
        self.sw = sw

    def paused(self):
        head = _pread(self.sw, 4)
        if len(head) < 4 or struct.unpack("<I", head)[0] != padsw.MAGIC:
            return None
        d = _pread(self.sw, 4, padsw.OFF_PAUSED)
        return bool(struct.unpack("<I", d)[0]) if len(d) == 4 else None

    def press(self):
        d = _pread(self.sw, 4, padsw.OFF_PAUSE_REQ)
        if len(d) == 4:
            _pwrite(self.sw, struct.pack("<I", (struct.unpack("<I", d)[0] + 1) & 0xFFFFFFFF), padsw.OFF_PAUSE_REQ)

    def turn(self, _on):
        self.press()


def main():
    return serve(Rig(os.path.dirname(padsw.PATH), padsw.PATH))


if __name__ == "__main__":
    run(main)
