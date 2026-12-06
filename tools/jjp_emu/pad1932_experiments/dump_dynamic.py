import struct, sys
elf = open(sys.argv[1], "rb").read()
phoff = struct.unpack_from("<Q", elf, 0x20)[0]
phentsize, phnum = struct.unpack_from("<HH", elf, 0x36)
loads = []; dyn = None
for i in range(phnum):
    o = phoff + i * phentsize
    pt, = struct.unpack_from("<I", elf, o)
    p_off, p_va, _pa, p_fsz = struct.unpack_from("<QQQQ", elf, o + 8)
    if pt == 1:
        loads.append((p_va, p_off, p_fsz))
    elif pt == 2:
        dyn = (p_off, p_fsz, p_va)
def v2o(va):
    for va0, off, sz in loads:
        if va0 <= va < va0 + sz:
            return off + (va - va0)
    return None
TAGS = {0:"NULL",1:"NEEDED",2:"PLTRELSZ",3:"PLTGOT",4:"HASH",5:"STRTAB",6:"SYMTAB",
        7:"RELA",8:"RELASZ",9:"RELAENT",10:"STRSZ",11:"SYMENT",12:"INIT",13:"FINI",
        20:"PLTREL",21:"DEBUG",22:"TEXTREL",23:"JMPREL",24:"BIND_NOW",25:"INIT_ARRAY",
        26:"FINI_ARRAY",27:"INIT_ARRAYSZ",28:"FINI_ARRAYSZ",30:"FLAGS",
        0x6ffffef5:"GNU_HASH",0x6ffffff0:"VERSYM",0x6ffffffe:"VERNEED",
        0x6fffffff:"VERNEEDNUM",0x6ffffff9:"RELACOUNT",0x6ffffffb:"FLAGS_1"}
off, fsz, va = dyn
print("PT_DYNAMIC vaddr %#x fileoff %#x size %#x" % (va, off, fsz))
p = off
strtab_va = strsz = None
entries = []
while p < off + fsz:
    tag, val = struct.unpack_from("<Qq", elf, p); p += 16
    entries.append((tag, val))
    if tag == 5: strtab_va = val
    if tag == 10: strsz = val
    if tag == 0: break
for tag, val in entries:
    print("  %-14s %#x" % (TAGS.get(tag, hex(tag)), val))
# resolve NEEDED names
if strtab_va is not None:
    so = v2o(strtab_va)
    print("NEEDED libraries:")
    for tag, val in entries:
        if tag == 1 and so is not None:
            end = elf.index(b"\0", so + val)
            print("   ", elf[so + val:end].decode("latin1", "replace"))
