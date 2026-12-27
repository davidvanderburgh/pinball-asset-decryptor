#!/usr/bin/env python3
"""s3speed.py - a Spike 3 rig's game speed (PAD-2151).

    s3speed.py SLOT            the speed in effect
    s3speed.py SLOT K          ask for K (0.1 to 64; 1 = the game's own), wait until the game has taken it up

s3speed.so, preloaded into the game by s3run.sh, is ../replay/padspeed.c built for the 64-bit guest; the control
block and what is in it are ../replay/replayclock.py's. The slot's block is <slot>/speed, bound at /run/padspeed in the
game. A replay pauses by HOLD, not by stopping the process (SIGSTOP): the kernel would run the game's watchdog timer
on, and the game ends itself when it is let go.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "replay"))
import replayclock  # noqa: E402
from replayclock import HOLD, MAGIC, OFF_NOW, OFF_PAUSED, OFF_REQ, SPEEDS, GameClock  # noqa: E402,F401

BASE = "/var/tmp/pad-s3/slot%s"


def path(slot):
    return os.path.join(BASE % slot, "speed")


class Block(replayclock.Block):
    """The slot's control block."""

    def __init__(self, slot_or_path):
        super().__init__(slot_or_path if os.sep in str(slot_or_path) else path(slot_or_path))


def main(argv):
    if not argv:
        print(__doc__.strip().splitlines()[2])
        return 2
    return replayclock.main(argv, Block(argv[0]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
