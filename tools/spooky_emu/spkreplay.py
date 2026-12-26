#!/usr/bin/env python3
"""spkreplay.py - play one game of a Spooky machine's input trace on a rig (PAD-1806).

    spkreplay.py <recording folder | switches.log> [--slot N] [--ctl FILE] [--state FILE] [--game-trace FILE]
                 [--clock BLOCK] [--speed K] [--dry]

The feeder is ../replay/boardreplay.py, which says how a replay is fed; this is its line to the Spooky rig's board
(spkwarden.py, or proc/sppctl.py on a P-ROC game, both through spkctl). spkreplayrun.sh runs a whole replay.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "replay"))
import spkctl  # noqa: E402
from boardreplay import causes, game_events, plan, run, table_switches  # noqa: E402,F401


class Rig:
    """The board's control socket, one connection."""

    def __init__(self, slot):
        self.s = spkctl.connect(slot)

    def ask(self, line):
        return spkctl.ask(self.s, line)


def main(argv):
    slot = argv[argv.index("--slot") + 1] if "--slot" in argv else os.environ.get("PAD_SLOT", "0")
    return run(argv, os.path.join(os.environ.get("SPK_ROOT", "/var/tmp/pad_spooky"), "rig%s" % slot),
               lambda: Rig(slot))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
