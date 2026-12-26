#!/usr/bin/env python3
"""apreplay.py - play one game of an American Pinball machine's input trace on a rig (PAD-2376).

    apreplay.py <recording folder | switches.log> [--slot N] [--ctl FILE] [--state FILE] [--game-trace FILE]
                [--clock BLOCK] [--speed K] [--dry]

The feeder is ../replay/boardreplay.py, which says how a replay is fed; this is its line to the rig: the game's input
FIFO, whose `!replay`, `!rstate` and `!rsw` lines py/aprun.py hands the game's board. ../replay/replayrun.sh runs a
whole replay.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "replay"))
from boardreplay import run  # noqa: E402

ORDERS = ("replay", "rstate", "rsw")


class Rig:
    """The running game's input FIFO, held open."""

    def __init__(self, folder):
        # not blocking: a game that has gone has no reader, and says so here
        self.f = os.fdopen(os.open(os.path.join(folder, "input"), os.O_WRONLY | os.O_NONBLOCK), "w")

    def ask(self, line):
        if line.split(" ")[0] in ORDERS:
            self.f.write("!%s\n" % line)
            self.f.flush()
        return "ok"


def main(argv):
    slot = argv[argv.index("--slot") + 1] if "--slot" in argv else os.environ.get("PAD_SLOT", "0")
    here = os.path.join(os.environ.get("AP_ROOT", "/var/tmp/pad_ap"), "rig%s" % slot)
    return run(argv, here, lambda: Rig(here))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
