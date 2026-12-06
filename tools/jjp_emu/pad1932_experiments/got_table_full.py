import os, glob, struct
JAIL = "/var/tmp/jjp_run"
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

regions = []; base = {}
for line in open("/proc/%s/maps" % best):
    parts = line.split(); a, b = (int(x, 16) for x in parts[0].split("-"))
    path = parts[5] if len(parts) > 5 else ""
    regions.append((a, b, path))
    if path: base[path] = min(a, base.get(path, a))

def classify(val):
    # external shared library (ASLR) or vdso -> base+offset (resolved at runtime)
    for a, b, path in regions:
        if a <= val < b and path:
            if path == "[vdso]":
                return ("LIB", "[vdso]", val - base[path])
            if path.endswith(".so") or ".so." in path:
                return ("LIB", os.path.basename(path), val - base[path])
    # everything else (game code/data pointer, 0, a .data constant, heap) ->
    # bake the exact value; game is non-PIE so game pointers are stable, and
    # .data constants must be preserved verbatim (do NOT zero them).
    return ("ABS", val)

mem = open("/proc/%s/mem" % best, "rb", 0)
from collections import Counter
cnt = Counter(); rows = []
va = LO
while va < HI:
    mem.seek(va); val = struct.unpack("<Q", mem.read(8))[0]
    c = classify(val)
    if c[0] == "LIB":
        rows.append("%#x %s %#x" % (va, c[1], c[2])); cnt[c[1]] += 1
    else:
        rows.append("%#x @ABS %#x" % (va, val))
        cnt["@ABS " + ("0" if val == 0 else ("heap?" if 0x6000000 <= val < 0xa000000 else "data/game")) ] += 1
    va += 8
open("/var/tmp/gottable.txt", "w").write("\n".join(rows) + "\n")
print("fill rows:", len(rows))
for k, v in cnt.most_common(16): print("  %5d %s" % (v, k))
