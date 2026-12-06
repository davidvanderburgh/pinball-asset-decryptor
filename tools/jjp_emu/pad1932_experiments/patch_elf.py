#!/usr/bin/env python3
"""Inject a freestanding payload + DT_PREINIT_ARRAY into a non-PIE ELF.

  patch_elf.py <in.elf> <payload.bin> <payload_vaddr> <entry_vaddr> <out.elf>

Appends payload.bin as a new RWX PT_LOAD at payload_vaddr, writes a 1-entry
preinit_array (= entry_vaddr) and a relocated+extended .dynamic (old entries +
DT_PREINIT_ARRAY/SZ) into the same segment, adds the new PT_LOAD program header,
and repoints PT_DYNAMIC. ld.so then runs entry_vaddr before any library init.
"""
import struct, sys

inp, payload_path, pvaddr_s, entry_s, outp = sys.argv[1:6]
PVADDR = int(pvaddr_s, 0)
ENTRY = int(entry_s, 0)
elf = bytearray(open(inp, "rb").read())
payload = open(payload_path, "rb").read()

e_phoff = struct.unpack_from("<Q", elf, 0x20)[0]
e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 0x36)
assert e_phentsize == 56

# locate PT_DYNAMIC phdr and PT_LOAD list
dyn_phdr_off = None
dyn_voff = dyn_foff = None
for i in range(e_phnum):
    o = e_phoff + i * e_phentsize
    p_type, p_flags = struct.unpack_from("<II", elf, o)
    p_off, p_vaddr, p_paddr, p_filesz, p_memsz = struct.unpack_from("<QQQQQ", elf, o + 8)
    if p_type == 2:  # PT_DYNAMIC
        dyn_phdr_off = o
        dyn_foff, dyn_fsz = p_off, p_filesz

# read old DYNAMIC entries (until DT_NULL)
old = []
p = dyn_foff
while True:
    tag, val = struct.unpack_from("<Qq", elf, p); p += 16
    if tag == 0:
        break
    old.append((tag, val))

# free-space check for an 11th phdr at e_phoff + 10*56
new_phdr_off = e_phoff + e_phnum * e_phentsize
if any(elf[new_phdr_off:new_phdr_off + 56]):
    sys.exit("no free space for a new phdr at %#x (not zero)" % new_phdr_off)

def align(x, a):
    return (x + a - 1) & ~(a - 1)

# append the new segment at a page-aligned file offset
seg_foff = align(len(elf), 0x1000)
elf += b"\x00" * (seg_foff - len(elf))
# payload at PVADDR
elf += payload
# preinit_array (8 bytes) at 8-aligned
pa_foff = align(len(elf), 8)
elf += b"\x00" * (pa_foff - len(elf))
pa_vaddr = PVADDR + (pa_foff - seg_foff)
elf += struct.pack("<Q", ENTRY)
# new DYNAMIC after it
dn_foff = align(len(elf), 8)
elf += b"\x00" * (dn_foff - len(elf))
dn_vaddr = PVADDR + (dn_foff - seg_foff)
new_dyn = list(old) + [(32, pa_vaddr), (33, 8), (0, 0)]   # PREINIT_ARRAY, PREINIT_ARRAYSZ, NULL
dyn_bytes = b"".join(struct.pack("<Qq", t, v) for t, v in new_dyn)
elf += dyn_bytes
seg_end_foff = len(elf)
seg_vsize = seg_end_foff - seg_foff

# new PT_LOAD phdr (RWX)
struct.pack_into("<II", elf, new_phdr_off, 1, 7)
struct.pack_into("<QQQQQ", elf, new_phdr_off + 8,
                 seg_foff, PVADDR, PVADDR, seg_vsize, seg_vsize)
struct.pack_into("<Q", elf, new_phdr_off + 48, 0x1000)   # p_align
# bump e_phnum
struct.pack_into("<H", elf, 0x38, e_phnum + 1)
# repoint PT_DYNAMIC
struct.pack_into("<QQ", elf, dyn_phdr_off + 8, dn_foff, dn_vaddr)   # p_offset, p_vaddr
struct.pack_into("<Q", elf, dyn_phdr_off + 8 + 16, dn_vaddr)        # p_paddr
struct.pack_into("<QQ", elf, dyn_phdr_off + 8 + 24, len(dyn_bytes), len(dyn_bytes))  # filesz, memsz

open(outp, "wb").write(elf)
print("patched -> %s" % outp)
print("  new PT_LOAD vaddr=%#x foff=%#x size=%#x (RWX)" % (PVADDR, seg_foff, seg_vsize))
print("  preinit_array @ %#x -> entry %#x" % (pa_vaddr, ENTRY))
print("  DYNAMIC relocated -> %#x (%d entries)" % (dn_vaddr, len(new_dyn)))
