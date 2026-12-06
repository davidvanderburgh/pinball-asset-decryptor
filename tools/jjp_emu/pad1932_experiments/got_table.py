import os, glob, struct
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
base = {}
for line in open("/proc/%s/maps" % best):
    parts = line.split()
    a, b = (int(x, 16) for x in parts[0].split("-"))
    path = parts[5] if len(parts) > 5 else ""
    regions.append((a, b, path))
    if path:
        base[path] = min(a, base.get(path, a))

def token(path):
    return os.path.basename(path) if path.startswith("/") else path

def locate(ptr):
    for a, b, path in regions:
        if a <= ptr < b and path:
            return token(path), ptr - base[path]
    if GAME_LO <= ptr < GAME_HI:
        return "GAME", ptr            # absolute, stable
    return "ABS", ptr

mem = open("/proc/%s/mem" % best, "rb", 0)
mem.seek(0x557000); code = mem.read(0x4000)
slots = []
i = 0
while i < len(code) - 6:
    if code[i] == 0xff and code[i + 1] == 0x25:
        disp = struct.unpack_from("<i", code, i + 2)[0]
        slots.append(0x557000 + i + 6 + disp)
        i += 16
    else:
        i += 1

from collections import Counter
cnt = Counter()
rows = []
for got in slots:
    mem.seek(got)
    val = struct.unpack("<Q", mem.read(8))[0]
    tok, off = locate(val)
    cnt[tok] += 1
    rows.append("%#x %s %#x" % (got, tok, off))
open("/var/tmp/gottable.txt", "w").write("\n".join(rows) + "\n")
print("slots:", len(slots), " wrote /var/tmp/gottable.txt")
print("tokens:")
for k, v in cnt.most_common():
    print("  %4d %s" % (v, k))
# distinct library tokens the shim must locate at runtime
print("libs to resolve at runtime:", sorted(set(r.split()[1] for r in rows)))
