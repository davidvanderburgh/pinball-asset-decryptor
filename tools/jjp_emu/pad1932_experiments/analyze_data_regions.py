import os, glob, struct
JAIL = "/var/tmp/jjp_run"
GAME_LO, GAME_HI = 0x400000, 0x2a64000
LO, HI = 0xcb6000, 0xcb8400

best = None; bestrss = -1
for d in glob.glob("/proc/[0-9]*"):
    pid = d.split("/")[-1]
    try:
        if open(d + "/comm").read().strip() != "game": continue
        if os.readlink(d + "/root") != JAIL: continue
        rss = int(open(d + "/statm").read().split()[1])
    except (OSError, ValueError): continue
    if rss > bestrss: best, bestrss = pid, rss
if not best:
    print("no game pid"); raise SystemExit
print("fat pid", best)

regions = []
for line in open("/proc/%s/maps" % best):
    parts = line.split(); a, b = (int(x, 16) for x in parts[0].split("-"))
    perms = parts[1]; path = parts[5] if len(parts) > 5 else ""
    regions.append((a, b, perms, path))

def region_of(ptr):
    for a, b, perms, path in regions:
        if a <= ptr < b:
            return (a, b, perms, path)
    return None

mem = open("/proc/%s/mem" % best, "rb", 0)
from collections import Counter, defaultdict
targets = defaultdict(list)   # region -> list of (got_slot, target)
nonlib = 0
va = LO
while va < HI:
    mem.seek(va); val = struct.unpack("<Q", mem.read(8))[0]
    if val == 0:
        va += 8; continue
    r = region_of(val)
    if r is None:
        targets[("UNMAPPED", 0, "", "")].append((va, val)); nonlib += 1
    else:
        a, b, perms, path = r
        # a "data" slot = points to anon (no path) or heap/stack, NOT a lib/game-file
        if (not path) or path in ("[heap]", "[stack]") or path.startswith("[anon"):
            targets[r].append((va, val)); nonlib += 1
    va += 8
print("data-pointer (anon/heap) GOT slots:", nonlib)
print("=== distinct target regions ===")
for (a, b, perms, path), lst in sorted(targets.items(), key=lambda kv: kv[0][0] if isinstance(kv[0][0], int) else 0):
    if not isinstance(a, int):
        print("  UNMAPPED targets <- %d slots  e.g. %#x" % (len(lst), lst[0][1])); continue
    aslr = "ASLR" if a >= 0x7f0000000000 else ("FIXED-low" if a < 0x100000000 else "mid")
    print("  region %#013x-%#013x %s %-10s %7dK  %-9s <- %d slots  e.g. target %#x" %
          (a, b, perms, path or "(anon)", (b - a) // 1024, aslr, len(lst), lst[0][1]))
