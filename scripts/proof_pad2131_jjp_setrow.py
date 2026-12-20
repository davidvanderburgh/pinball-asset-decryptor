#!/usr/bin/env python3
"""PAD-2131 proof: set the Prolonged Competition row in a running JJP game, as the operator's press on CUSTOM CODE
leaves: the value of the row's AdjustmentCustom (jjpmodes.c cc_rows[i].adj).
    python3 proof_pad2131_jjp_setrow.py <pid> <0|1> [<row key>, comp by default]
The row is found through /proc/<pid>/maps, nm on jjpmodes.so and /proc/<pid>/mem."""
import struct
import subprocess
import sys

SIZE, KEY, ADJ = 1352, 64, 1344       # sizeof cc_row_t, offsetof key, offsetof adj (x86-64)
pid, val = int(sys.argv[1]), int(sys.argv[2])
ROW = (sys.argv[3] if len(sys.argv) > 3 else "comp").encode()   # PAD-2164: any CUSTOM CODE row by its key (idle)
root = "/proc/%d/root" % pid
maps = []
for ln in open("/proc/%d/maps" % pid):
    f = ln.split()
    if len(f) >= 6 and f[5].startswith("/"):
        lo = int(f[0].split("-")[0], 16)
        maps.append((lo, int(f[2], 16), f[5], f[0]))
bases, ranges = {}, {}
for lo, off, path, rng in maps:
    if off == 0 and path not in bases:
        bases[path], ranges[path] = lo, rng


def real(path):
    return "/proc/%d/map_files/%s" % (pid, ranges[path])


def syms(path, dyn):
    out = subprocess.run(["nm"] + (["-D"] if dyn else []) + ["--defined-only", real(path)],
                         capture_output=True, text=True).stdout
    got = {}
    for ln in out.splitlines():
        f = ln.split()
        if len(f) == 3:
            got[f[2]] = int(f[0], 16)
    return got


def etype(path):
    with open(real(path), "rb") as f:
        return struct.unpack("<H", f.read(18)[16:18])[0]


mem = open("/proc/%d/mem" % pid, "rb", buffering=0)


def rd(a, n):
    mem.seek(a)
    return mem.read(n)


so = [p for p in bases if p.endswith("jjpmodes.so")]
if not so:
    sys.exit("SETROW: jjpmodes.so not mapped")
s = syms(so[0], False)
b = bases[so[0]]
rows, n = b + s["cc_rows"], struct.unpack("<i", rd(b + s["ncc"], 4))[0]
adj = 0
for i in range(n):
    r = rows + i * SIZE
    key = rd(r + KEY, 24).split(b"\0")[0]
    a = struct.unpack("<Q", rd(r + ADJ, 8))[0]
    if key == ROW:
        adj = a
    if a:
        w = struct.unpack("<64i", rd(a, 256))
        print("DUMP %-10s %s" % (key.decode(), " ".join("%d" % x if -99 < x < 99 else "." for x in w)))
if not adj:
    sys.exit("SETROW: no %s row with an Adjustment (%d rows)" % (ROW.decode(), n))
# gdb cannot attach to the jailed game, but /proc/<pid>/mem can be written. The row's value sits in three 64-bit
# fields of its Adjustment object (offsets 24, 88 and 120; 104 is the highest value), found by comparing rows
# whose values are known (co-op 1, handicap 3). Writing them is what a press on the row leaves in memory.
VALS, TOP = (24, 88, 120), 104
top = struct.unpack("<q", rd(adj + TOP, 8))[0]
if not 0 <= val <= top:
    sys.exit("SETROW: %d is above the row's top value %d" % (val, top))
with open("/proc/%d/mem" % pid, "r+b", buffering=0) as w:
    for o in VALS:
        w.seek(adj + o)
        w.write(struct.pack("<q", val))
got = [struct.unpack("<q", rd(adj + o, 8))[0] for o in VALS]
print("SETROW " + ROW.decode() + ": adj %x set to %d in memory (fields now %s, top %d)" % (adj, val, got, top))
