import os, glob, struct
JAIL = "/var/tmp/jjp_run"
GAME_LO, GAME_HI = 0x400000, 0x2a64000
LO, HI = 0xcb6000, 0xcb8400   # .got (direct refs incl __libc_start_main) + .got.plt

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
        return "GAME", ptr
    return None, ptr

mem = open("/proc/%s/mem" % best, "rb", 0)
from collections import Counter
cnt = Counter()
rows = []
va = LO
while va < HI:
    mem.seek(va)
    val = struct.unpack("<Q", mem.read(8))[0]
    tok, off = locate(val)
    if tok and tok != "GAME":   # a library pointer -> needs base+offset fixup
        rows.append("%#x %s %#x" % (va, tok, off))
        cnt[tok] += 1
    elif tok == "GAME":
        cnt["(game-internal, skipped)"] += 1
    va += 8
open("/var/tmp/gottable.txt", "w").write("\n".join(rows) + "\n")
print("GOT slots needing lib fixup:", len(rows), " wrote /var/tmp/gottable.txt")
for k, v in cnt.most_common(12):
    print("  %4d %s" % (v, k))
# is __libc_start_main slot (0xcb6fe0) captured?
print("0xcb6fe0 in table:", any(r.startswith("0xcb6fe0 ") for r in rows))
