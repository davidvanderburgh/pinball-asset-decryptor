import os, glob, struct
JAIL = "/var/tmp/jjp_run"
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

anon = []
for line in open("/proc/%s/maps" % best):
    parts = line.split(); a, b = (int(x, 16) for x in parts[0].split("-"))
    perms = parts[1]; path = parts[5] if len(parts) > 5 else ""
    # envelope runtime memory = non-file-backed, not stack/vdso/vvar, below the lib area
    if not path and a < 0x7f0000000000:
        anon.append((a, b, perms))
    if path in ("[heap]",):
        anon.append((a, b, perms + " [heap]"))

print("=== non-file-backed (envelope runtime) regions below the lib area ===")
tot = 0
for a, b, perms in sorted(anon):
    tot += (b - a)
    print("  %#013x-%#013x %s %8dK" % (a, b, perms, (b - a) // 1024))
print("TOTAL envelope runtime memory: %.1f MB across %d regions" % (tot / 1e6, len(anon)))
# where does 0xfcb2050 fall?
t = 0xfcb2050
for a, b, perms in anon:
    if a <= t < b:
        print("0xfcb2050 IS in envelope region %#x-%#x %s" % (a, b, perms)); break
else:
    print("0xfcb2050 not in a listed region (check full maps)")
# full maps line for 0xfcb2050
for line in open("/proc/%s/maps" % best):
    a, b = (int(x, 16) for x in line.split()[0].split("-"))
    if a <= t < b:
        print("0xfcb2050 maps line:", line.strip()); break
