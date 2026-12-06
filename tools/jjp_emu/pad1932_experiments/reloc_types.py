import struct, sys
from collections import Counter
elf = open(sys.argv[1], "rb").read()
phoff = struct.unpack_from("<Q", elf, 0x20)[0]
phentsize, phnum = struct.unpack_from("<HH", elf, 0x36)
loads = []
for i in range(phnum):
    o = phoff + i * phentsize
    pt, = struct.unpack_from("<I", elf, o)
    p_off, p_va, _pa, p_fsz = struct.unpack_from("<QQQQ", elf, o + 8)
    if pt == 1:
        loads.append((p_va, p_off, p_fsz))
def v2o(va):
    for va0, off, sz in loads:
        if va0 <= va < va0 + sz:
            return off + (va - va0)
    return None
TYPES = {1: "64", 5: "COPY", 6: "GLOB_DAT", 7: "JUMP_SLOT", 8: "RELATIVE",
         18: "TPOFF64", 37: "IRELATIVE"}
def dump(name, addr, size):
    o = v2o(addr); n = size // 24
    cnt = Counter(); irel = []; jump_in_envgot = 0; jump_in_2a = 0
    for i in range(n):
        r_off, r_info, r_add = struct.unpack_from("<QQq", elf, o + i * 24)
        typ = r_info & 0xffffffff
        cnt[TYPES.get(typ, typ)] += 1
        if typ == 37:
            irel.append((i, r_off, r_add))
        if typ == 7:
            if 0xcb7000 <= r_off < 0xcb9000: jump_in_envgot += 1
            elif 0x2a00000 <= r_off < 0x2a10000: jump_in_2a += 1
    print("%s: %d entries %s" % (name, n, dict(cnt)))
    print("   JUMP_SLOT -> envelope GOT(0xcb7xxx): %d, -> 0x2a01xxx: %d" % (jump_in_envgot, jump_in_2a))
    if irel:
        print("   IRELATIVE: %d; resolver addends (first 20):" % len(irel))
        for i, off, add in irel[:20]:
            print("      [%d] r_offset=%#x resolver=%#x%s" % (i, off, add, "  <-- 0x557xxx envelope PLT!" if 0x557000 <= add < 0xb36000 else ""))
    return irel

dump("JMPREL(.rela.plt)", 0x553448, 0x12a8)
dump("RELA(.rela.dyn)", 0x552f68, 0x330)
