#!/usr/bin/env python3
"""PAD-2470 proof on a Spike 3 rig: the game's own memory and the runtime's `lock`, by the game's process id.

  proof_pad2470_s3mem.py <pid> <mode64.so> clock <record>        the game's "the date was set" flag, which a fresh rig lacks
  proof_pad2470_s3mem.py <pid> <mode64.so> hours <open> <close>  the play times in the running game, in minutes
  proof_pad2470_s3mem.py <pid> <mode64.so> read <addr>           one byte of the game
"""
import os
import re
import struct
import subprocess
import sys

pid, so, what, args = sys.argv[1], sys.argv[2], sys.argv[3], [int(a, 0) for a in sys.argv[4:]]


def base(names):
    with open(f"/proc/{pid}/maps") as f:
        for line in f:
            p = line.split()
            if len(p) >= 6 and p[2] == "00000000" and os.path.basename(p[5]) in names:
                return int(p[0].split("-")[0], 16)
    so_names = sorted({os.path.basename(x.split()[5]) for x in open(f"/proc/{pid}/maps") if ".so" in x})
    sys.exit(f"{names} not mapped in {pid}: {so_names}")


with open(f"/proc/{pid}/mem", "r+b", buffering=0) as m:
    if what == "hours":
        syms = subprocess.run(["readelf", "-sW", so], capture_output=True, text=True).stdout
        lock = int(re.search(r"(\w+)\s+\d+ OBJECT\s+LOCAL\s+DEFAULT\s+\d+ lock$", syms, re.M).group(1), 16)
        # struct lock: row (8 bytes), only, edges, open, close, pin, ...
        at = base(("pad_mode.so", "padmode.so", "mode64.so", "mode.so", "s3mode.so", os.path.basename(so))) + lock + 16
        m.seek(at)
        was = struct.unpack("<3i", m.read(12))
        if was[2] != 2580:
            sys.exit(f"not the lock: {was}")
        m.seek(at)
        m.write(struct.pack("<2i", *args))
        print("hours", was[:2], "->", args)
    else:
        at = base(("game",)) + args[0]
        if what == "clock":
            m.seek(at)
            m.write(b"\1")
        m.seek(at)
        print(m.read(1)[0])
