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

# distinct lib paths and their load base (min mapping start)
base = {}
regions = []
for line in open("/proc/%s/maps" % best):
    parts = line.split()
    a, b = (int(x, 16) for x in parts[0].split("-"))
    path = parts[5] if len(parts) > 5 else ""
    regions.append((a, b, path))
    if path.startswith("/") and ".so" in path:
        base[path] = min(a, base.get(path, a))

def lib_symbols(path, b):
    try:
        d = open(path, "rb").read()
    except OSError:
        return {}
    e_shoff = struct.unpack_from("<Q", d, 0x28)[0]
    shentsize, shnum = struct.unpack_from("<HH", d, 0x3a)
    secs = []
    for i in range(shnum):
        o = e_shoff + i * shentsize
        sh_type = struct.unpack_from("<I", d, o + 4)[0]
        sh_off = struct.unpack_from("<Q", d, o + 0x18)[0]
        sh_size = struct.unpack_from("<Q", d, o + 0x20)[0]
        sh_link = struct.unpack_from("<I", d, o + 0x28)[0]
        sh_ent = struct.unpack_from("<Q", d, o + 0x38)[0]
        secs.append((sh_type, sh_off, sh_size, sh_link, sh_ent))
    out = {}
    for st, so, ss, sl, se in secs:
        if st != 11 or se == 0:           # SHT_DYNSYM
            continue
        stro = secs[sl][1]
        for i in range(ss // se):
            o = so + i * se
            st_name = struct.unpack_from("<I", d, o)[0]
            st_shndx = struct.unpack_from("<H", d, o + 6)[0]
            st_value = struct.unpack_from("<Q", d, o + 8)[0]
            if st_shndx == 0 or st_value == 0:
                continue
            end = d.index(b"\0", stro + st_name)
            nm = d[stro + st_name:end].decode("latin1", "replace")
            out.setdefault(b + st_value, nm)
    return out

addr2name = {}
for path, b in base.items():
    addr2name.update(lib_symbols(path, b))
print("library symbols indexed:", len(addr2name))

mem = open("/proc/%s/mem" % best, "rb", 0)
mem.seek(0x557000)
code = mem.read(0x4000)
slots = []
i = 0
while i < len(code) - 6:
    if code[i] == 0xff and code[i + 1] == 0x25:
        disp = struct.unpack_from("<i", code, i + 2)[0]
        slots.append(0x557000 + i + 6 + disp)
        i += 16
    else:
        i += 1

import bisect
sorted_addrs = sorted(addr2name)
# which lib an address is in
def lib_of(ptr):
    for a, b, path in regions:
        if a <= ptr < b:
            return path.split("/")[-1] if path else "anon"
    return "?"

hits = miss = 0
lines = []
misses = []
for got in slots:
    mem.seek(got)
    val = struct.unpack("<Q", mem.read(8))[0]
    nm = addr2name.get(val)
    if nm:
        hits += 1
        lines.append("%#x %s" % (got, nm))
    else:
        miss += 1
        j = bisect.bisect_right(sorted_addrs, val) - 1
        near = addr2name[sorted_addrs[j]] if j >= 0 else "?"
        delta = val - sorted_addrs[j] if j >= 0 else -1
        lines.append("%#x ???%#x" % (got, val))
        misses.append((hex(got), hex(val), lib_of(val), near, delta))
open("/var/tmp/gotmap.txt", "w").write("\n".join(lines) + "\n")
print("GOT slots:", len(slots), "resolved:", hits, "unresolved:", miss)
print("wrote /var/tmp/gotmap.txt")
print("=== the %d unresolved (got, val, lib, nearest symbol, +offset) ===" % len(misses))
for m in misses:
    print("  %s = %s  %s  near=%s +%d" % m)
