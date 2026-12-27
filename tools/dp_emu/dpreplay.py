#!/usr/bin/env python3
"""dpreplay.py - play one game of a Dutch Pinball machine's input trace on a rig (PAD-2376: The Big Lebowski).

    dpreplay.py <recording folder | switches.log> [--slot N] [--ctl FILE] [--state FILE] [--game-trace FILE]
                [--clock BLOCK] [--speed K] [--dry]

The feeder is ../replay/boardreplay.py, which says how a replay is fed; this is its line to the rig: the pipe PAD's
runtime in the game reads (../proc_modes/padmodes_dp.py, SwitchFeed). ../replay/replayrun.sh runs a whole replay.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "replay"))
from boardreplay import run  # noqa: E402

ORDERS = ("replay", "rstate", "rsw")


class Rig:
    """The pipe into the running game, held open."""

    def __init__(self, folder):
        # not blocking: a game that has gone has no reader, and says so here
        self.f = os.fdopen(os.open(os.path.join(folder, "switches"), os.O_WRONLY | os.O_NONBLOCK), "w")

    def ask(self, line):
        if line.split(" ")[0] in ORDERS:
            self.f.write(line + "\n")
            self.f.flush()
        return "ok"


def main(argv):
    slot = argv[argv.index("--slot") + 1] if "--slot" in argv else os.environ.get("PAD_SLOT", "0")
    here = os.path.join(os.environ.get("DP_ROOT", "/var/tmp/pad_dp"), "rig%s" % slot)
    return run(argv, here, lambda: Rig(here))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
