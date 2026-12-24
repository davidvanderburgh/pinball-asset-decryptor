#!/usr/bin/env python3
"""blkwatch.py - says which blocks of the running Blocks modes run on a Spike 3 rig, and pauses and steps them
(PAD-2392).

    blkwatch.py SLOT          # one process for as long as the run is watched

Spike 2's helper (tools/spike2_emu/modes/blkwatch.py) on this slot's folders: the game's /dump, where a watched mode
keeps its file, and the run's switch block, where Pause is asked for. The Pause itself is s3keys.py's: it holds the
game's clock, and the game runs on. A mode stopped at a block waits for as long as the clock is held.
"""
import importlib.util
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_S2 = os.path.join(_HERE, os.pardir, "spike2_emu", "modes", "blkwatch.py")
_spec = importlib.util.spec_from_file_location("spike2_blkwatch", _S2)
S2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S2)

BASE = "/var/tmp/pad-s3/slot%s"


def main():
    sd = BASE % int(sys.argv[1])
    return S2.serve(S2.Rig(os.path.join(sd, "connectivity.up", "dump"), os.path.join(sd, "dump", "padsw")))


if __name__ == "__main__":
    S2.run(main)
