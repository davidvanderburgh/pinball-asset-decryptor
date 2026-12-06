import struct, sys, json
GAME = sys.argv[1]
elf = open(GAME, "rb").read()
phoff = struct.unpack_from("<Q", elf, 0x20)[0]
phentsize, phnum = struct.unpack_from("<HH", elf, 0x36)
loads = []
dynoff = None
for i in range(phnum):
    o = phoff + i * phentsize
    pt, = struct.unpack_from("<I", elf, o)
    p_off, p_va, _pa, p_fsz = struct.unpack_from("<QQQQ", elf, o + 8)
    if pt == 1:
        loads.append((p_va, p_off, p_fsz))
    elif pt == 2:
        dynoff = p_off
def v2o(va):
    for va0, off, sz in loads:
        if va0 <= va < va0 + sz:
            return off + (va - va0)
    return None
# read DYNAMIC
SYMTAB = STRTAB = HASH = SYMENT = None
p = dynoff
while True:
    tag, val = struct.unpack_from("<Qq", elf, p); p += 16
    if tag == 0: break
    elif tag == 4: HASH = val
    elif tag == 5: STRTAB = val
    elif tag == 6: SYMTAB = val
    elif tag == 11: SYMENT = val
ho = v2o(HASH)
nbucket, nchain = struct.unpack_from("<II", elf, ho)
so, to = v2o(SYMTAB), v2o(STRTAB)
nsyms = nchain
print("dynsym count:", nsyms, "SYMENT", SYMENT)
name2idx = {}
idx2name = {}
imports = []
for i in range(nsyms):
    o = so + i * SYMENT
    st_name = struct.unpack_from("<I", elf, o)[0]
    st_info = elf[o + 4]
    st_shndx = struct.unpack_from("<H", elf, o + 6)[0]
    if st_name == 0:
        continue
    end = elf.index(b"\0", to + st_name)
    nm = elf[to + st_name:end].decode("latin1", "replace")
    idx2name[i] = nm
    if nm not in name2idx:
        name2idx[nm] = i
    if st_shndx == 0:   # undefined -> an import
        imports.append(nm)
imports = sorted(set(imports))
json.dump(name2idx, open("/var/tmp/game_name2idx.json", "w"))
open("/var/tmp/imports.txt", "w").write("\n".join(imports) + "\n")
print("imports (undefined):", len(imports))
print("wrote /var/tmp/game_name2idx.json and /var/tmp/imports.txt")
# sanity: a few known names -> index
for n in ("inet_ntop", "getenv", "memcpy", "pthread_create", "clock_gettime", "al_create_display"):
    print("  ", n, "->", name2idx.get(n))
