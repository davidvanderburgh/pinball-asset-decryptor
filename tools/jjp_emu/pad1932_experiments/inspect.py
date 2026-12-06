import sys, math
from collections import Counter
def ent(b):
    n = len(b)
    return -sum((c/n)*math.log2(c/n) for c in Counter(b).values()) if n else 0.0
free = open("/var/tmp/GnR.free", "rb").read()
disk = open(sys.argv[1], "rb").read()
# LOAD 0x557000 maps at file offset 0x157000
def f_off(vaddr):
    return 0x157000 + (vaddr - 0x557000)
for name, va in [("fault @0x5573e0", 0x5573e0), ("_start @0x5f73e0", 0x5f73e0)]:
    off = f_off(va)
    page = off & ~0xfff
    print(name, "fileoff", hex(off))
    print("  GnR.free:", free[off:off+40].hex())
    print("  stock   :", disk[off:off+40].hex())
    print("  page entropy  free=%.2f  stock=%.2f" % (ent(free[page:page+4096]), ent(disk[page:page+4096])))
    print("  identical to stock? ", free[page:page+4096] == disk[page:page+4096])
