#!/usr/bin/env python3
"""pbioreplay.py - play one game of a Pinball Brothers machine's input trace on a rig (PAD-2376).

    pbioreplay.py <recording folder | switches.log> [--slot N] [--ctl FILE] [--state FILE] [--game-trace FILE]
                 [--clock BLOCK] [--speed K] [--dry]

The feeder is ../replay/boardreplay.py, which says how a replay is fed; this is its line to the rig: the control
socket of the game's boards (pbioboard.py), whose `replay`, `rstate` and `rsw` orders move the switches as the machine's
did. ../replay/replayrun.sh runs a whole replay.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "replay"))
import pbioctl  # noqa: E402
from boardreplay import run  # noqa: E402


class Rig:
    """The running game's boards, one connection for the whole replay."""

    def __init__(self, slot):
        self.s = pbioctl.connect(slot)

    def ask(self, line):
        return pbioctl.ask(self.s, line)


def main(argv):
    slot = argv[argv.index("--slot") + 1] if "--slot" in argv else os.environ.get("PAD_SLOT", "0")
    here = os.path.join(os.environ.get("PBIO_ROOT", "/var/tmp/pad_pbio"), "rig%s" % slot)
    return run(argv, here, lambda: Rig(slot))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
