#!/usr/bin/env python3
"""PAD-2470 proof: this rig's own game memory (guestmem.py takes any rig's game, this only PAD_SLOT's).

  proof_pad2470_mem.py clock <record>   the game's "the date was set" record, which a fresh rig lacks and a machine has
  proof_pad2470_mem.py read <addr>      one word
"""
import os
import struct
import subprocess
import sys

slot = os.environ["PAD_SLOT"]
args = sys.argv[1:]


def mine(pid):
    def text(name):
        try:
            with open(f"/proc/{pid}/{name}", "rb") as f:
                return f.read()
        except OSError:
            return b""
    return (f"PAD_SLOT={slot}\0".encode() in text("environ") + b"\0" or f"/padslots/{slot}/".encode() in
            text("mountinfo") + os.readlink(f"/proc/{pid}/root").encode() + b"/" + text("maps"))


def base_of(pid):               # guestmem.py's guest_base: the game file's first mapping, less its link address
    with open(f"/proc/{pid}/maps") as f:
        for line in f:
            p = line.split()
            if len(p) >= 6 and p[2] == "00000000" and os.path.basename(p[5]) == "game":
                return int(p[0].split("-")[0], 16) - 0x8000
    return 0


pids = []
for cmd in (["pgrep", "-x", "game"], ["pgrep", "-f", "^[^ ]*(arm-binfmt|qemu-arm)[^ /]*( |$)"]):
    pids += [int(p) for p in subprocess.run(cmd, capture_output=True, text=True).stdout.split() if int(p) not in pids]
own = [p for p in pids if mine(p)]
if not own:
    sys.exit(f"no game of slot {slot} among {pids}")
base = base_of(own[0])
with open(f"/proc/{own[0]}/mem", "r+b", buffering=0) as m:
    at = base + int(args[1], 0)
    if args[0] == "clock":
        m.seek(at)
        m.write(struct.pack("<IBBBB", 1, 1, 0, 0xfe, 0))
        m.seek(at)
        print("clock record", m.read(8).hex())
    else:
        m.seek(at)
        print(struct.unpack("<I", m.read(4))[0])
