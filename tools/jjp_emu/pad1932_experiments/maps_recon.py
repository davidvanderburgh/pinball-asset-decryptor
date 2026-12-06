import os, glob
JAIL = "/var/tmp/jjp_run"
prologue = bytes.fromhex("f30f1efa31ed4989d15e4889e24883e4f0")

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
    print("no game pid in jail"); raise SystemExit
print("fat game pid", best, "rss_pages", bestrss)

regions = []
for line in open("/proc/%s/maps" % best):
    parts = line.split()
    a, b = (int(x, 16) for x in parts[0].split("-"))
    perms = parts[1]
    path = parts[5] if len(parts) > 5 else ""
    regions.append((a, b, perms, path))

print("=== executable regions (x) ===")
for a, b, perms, path in regions:
    if "x" in perms:
        print("%#013x-%#013x %s %7dK %s" % (a, b, perms, (b - a) // 1024, path))

print("=== all regions overlapping the 0x400000-based image (first 40) ===")
n = 0
for a, b, perms, path in regions:
    if a < 0x3000000:
        print("%#013x-%#013x %s %7dK %s" % (a, b, perms, (b - a) // 1024, path))
        n += 1
        if n >= 40:
            break

print("=== prologue search across readable regions ===")
mem = open("/proc/%s/mem" % best, "rb", 0)
found = []
for a, b, perms, path in regions:
    if "r" not in perms:
        continue
    try:
        mem.seek(a); data = mem.read(b - a)
    except OSError:
        continue
    off = 0
    while True:
        i = data.find(prologue, off)
        if i < 0:
            break
        found.append((a + i, perms, path)); off = i + 1
for addr, perms, path in found:
    print("prologue @ %#x  perms=%s  %s" % (addr, perms, path))
if not found:
    print("prologue NOT found in memory")
