import struct, sys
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

JMPREL, PLTRELSZ = 0x553448, 0x12a8
RELA, RELASZ = 0x552f68, 0x330
SYMTAB, SYMENT, STRTAB = 0x429d20, 0x18, 0x4ae848
so, to = v2o(SYMTAB), v2o(STRTAB)

def symname(idx):
    e = so + idx * SYMENT
    st_name = struct.unpack_from("<I", elf, e)[0]
    end = elf.index(b"\0", to + st_name)
    return elf[to + st_name:end].decode("latin1", "replace")

def st_value(idx):
    return struct.unpack_from("<Q", elf, so + idx * SYMENT + 8)[0]

jo = v2o(JMPREL)
n = PLTRELSZ // 24
print("=== JMPREL (.rela.plt): %d entries ===" % n)
named = 0
for i in range(n):
    r_off, r_info, r_add = struct.unpack_from("<QQq", elf, jo + i * 24)
    sym, typ = r_info >> 32, r_info & 0xffffffff
    nm = symname(sym) if sym else "-"
    if nm not in ("-", ""):
        named += 1
    if i < 16 or i >= n - 3:
        print("  [%3d] off=%#x type=%d sym=%d  %s" % (i, r_off, typ, sym, nm))
print("  ... %d/%d entries carry a real symbol name" % (named, n))

ro = v2o(RELA)
m = RELASZ // 24
print("=== RELA (.rela.dyn): %d entries ===" % m)
for i in range(m):
    r_off, r_info, r_add = struct.unpack_from("<QQq", elf, ro + i * 24)
    sym, typ = r_info >> 32, r_info & 0xffffffff
    print("  off=%#x type=%d sym=%d %s add=%#x" % (r_off, typ, sym, symname(sym) if sym else "-", r_add))
