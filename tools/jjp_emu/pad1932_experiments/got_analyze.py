import os, glob, struct
from collections import Counter
JAIL = "/var/tmp/jjp_run"
GAME_LO, GAME_HI = 0x400000, 0x2a64000

best = None; bestrss = -1
for d in glob.glob("/proc/[0-9]*"):
    pid = d.split("/")[-1]
    try:
        if open(d + "/comm").read().strip() != "game":
            continue
        if os.readlink(d + "/root") != JAIL:
            continue
        rss = int(open(d + "/statm").read().split()[1])
    except (OSError, ValueError):
        continue
    if rss > bestrss:
        best, bestrss = pid, rss
if not best:
    print("no game pid"); raise SystemExit
print("fat pid", best)

regions = []
for line in open("/proc/%s/maps" % best):
    parts = line.split()
    a, b = (int(x, 16) for x in parts[0].split("-"))
    regions.append((a, b, parts[1], parts[5] if len(parts) > 5 else ""))

def classify(ptr):
    if GAME_LO <= ptr < GAME_HI:
        return "GAME"
    for a, b, perms, path in regions:
        if a <= ptr < b:
            return (path.split("/")[-1] if path else "anon")
    return "UNMAPPED"

mem = open("/proc/%s/mem" % best, "rb", 0)
def rd(addr, n):
    mem.seek(addr); return mem.read(n)

# scan the envelope PLT (starts at INIT 0x557000) for 16-byte ff25 stubs
code = rd(0x557000, 0x4000)
slots = []
i = 0
while i < len(code) - 6:
    if code[i] == 0xff and code[i + 1] == 0x25:
        disp = struct.unpack_from("<i", code, i + 2)[0]
        got = 0x557000 + i + 6 + disp
        slots.append((0x557000 + i, got))
        i += 16
    else:
        i += 1
print("PLT stubs (ff25) found:", len(slots))

cnt = Counter()
samples = []
got_min = got_max = None
for pltaddr, got in slots:
    try:
        val = struct.unpack("<Q", rd(got, 8))[0]
    except OSError:
        val = -1
    c = classify(val) if val >= 0 else "READERR"
    cnt[c] += 1
    got_min = got if got_min is None else min(got_min, got)
    got_max = got if got_max is None else max(got_max, got)
    if len(samples) < 20:
        samples.append((hex(pltaddr), hex(got), hex(val), c))
print("GOT slot range the PLT reads: %#x .. %#x" % (got_min or 0, got_max or 0))
print("resolved target classes:")
for k, v in cnt.most_common():
    print("  %5d -> %s" % (v, k))
print("samples (plt, gotslot, value, class):")
for s in samples:
    print("  ", s)
# the fault slot
print("fault slot 0xcb71f0 =", hex(struct.unpack("<Q", rd(0xcb71f0, 8))[0]),
      classify(struct.unpack("<Q", rd(0xcb71f0, 8))[0]))
