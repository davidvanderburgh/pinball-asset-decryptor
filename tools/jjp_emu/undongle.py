#!/usr/bin/env python3
"""Rebuild a JJP game binary that runs WITHOUT the Sentinel USB key.

WHAT THIS IS FOR
----------------
The JJP game binary is Sentinel LDK Envelope-wrapped: ~7,000 of its functions
are AES ciphertext at rest, and the purple USB key holds the AES key that
decrypts them.  The envelope decrypts a function on demand and LEAVES the
plaintext in the process (it does not re-encrypt on return), so a game that has
reached attract has almost all of its code sitting in the clear in RAM.  This
captures that plaintext, writes it back over a copy of the on-disk ELF, and
repoints the entry point past the envelope's loader to the game's own glibc
``_start``.

It does NOT break the encryption or read the key.  It captures code the envelope
ITSELF decrypted, on a machine that HAD the key, for the owner of that key and
that game.

STATUS - WHAT THIS DELIVERS, AND WHAT IT DOES NOT (PAD-1932, closed 2026-12-06)
------------------------------------------------------------------------------
This recovers the game's DECRYPTED CODE and writes an ELF whose entry is the
real ``_start``.  That is genuinely useful for analysis: the output holds the
game's own instructions in the clear, ready for a disassembler.

It does NOT produce a binary that BOOTS the game key-free.  The spliced binary
runs through ld.so, _init and into the game's constructors, then crashes - the
Sentinel loader we bypassed does more than decrypt: it also allocates and
populates the game's runtime data graph (~4 GB across ~213 anonymous regions at
ASLR-random addresses) and stores pointers to it in ~225 envelope GOT slots.
Only the key-bearing loader can build that graph, so a standalone key-free
binary is NOT achievable.  The full account - what was solved, the wall, why the
key cannot be cloned or software-emulated, and the LAN key-share that IS the way
to emulate without the dongle in the PC - is in UNDONGLE_FINDINGS.md beside this
file.

THE DISCRIMINATOR: ENTROPY, NOT PAGE PERMISSIONS
------------------------------------------------
An earlier attempt (unpack.py) overlaid only pages that are read-execute in the
process and kept every writable page as the file's own bytes, to avoid baking
runtime data (globals, heap pointers, ctor-filled objects) into the binary.
That fails on this envelope: it marks EVERY LOAD segment rwx and decrypts code
into those writable-executable pages, so "keep writable pages" skipped almost
all the decrypted code (measured on Guns N' Roses v03.03: it recovered only the
one r-x region, 1.5 MB, and could not even find _start).

The envelope only encrypts CODE; it cannot encrypt data the program writes.  So
on disk the encrypted functions are high-entropy ciphertext and everything else
- data, read-only tables, the unencrypted functions - is ordinary low-entropy
bytes.  Measured on GnR v03.03 the page entropies are cleanly bimodal: 2,027
pages at >= 7.5 bits/byte (the ciphertext, 8.3 MB) and a clean gap below 7.0.

So the rule is per page, over every PT_LOAD byte:

* disk page is high-entropy (ciphertext)  -> it is an encrypted function; take
  the plaintext from /proc/<pid>/mem.
* disk page is low-entropy                -> data or an already-plaintext
  function; KEEP the file's bytes (data keeps its initial values, plaintext
  code is identical in memory anyway).

Reading /proc/<pid>/mem as root is safe and does not trip the envelope's
anti-debug gate (it is a read, not a ptrace); see swdump.py.  The binary is
ET_EXEC non-PIE (base 0x400000), so a virtual address is the same file offset in
every run and the splice-back is a straight copy.

A function that never executed before the dump is still ciphertext in memory
too; such a page is reported as a RESIDUAL.  Reaching attract decrypts almost
everything; exercise more of the game (start a ball, run the modes) to shrink
the residual before dumping if any remain.

USAGE
-----
    # with the game running (started WITH the key, warmed to attract):
    python3 undongle.py --pid $(fat game pid) \\
        --elf /var/tmp/jjp_<slug>/root/jjpe/gen1/<Game>/game \\
        --out /var/tmp/<Game>.free
"""

import argparse
import math
import os
import struct
import sys
from collections import Counter

PAGE = 0x1000
#: Shannon entropy (bits/byte) at or above which a disk page is treated as
#: encrypted ciphertext.  AES output sits at ~7.99; ordinary code/data is well
#: below 7.0 on this binary, so 7.5 lands squarely in the empty gap between.
DEFAULT_THRESHOLD = 7.5
#: glibc _start prologue (endbr64; xor ebp,ebp; mov r9,rdx; pop rsi; mov rdx,rsp;
#: and rsp,~15) - distinctive enough that one match is the original entry.
PROLOGUE = bytes.fromhex("f30f1efa31ed4989d15e4889e24883e4f0")


def page_entropy(buf):
    """Shannon entropy of *buf* in bits per byte (0 for empty)."""
    n = len(buf)
    if not n:
        return 0.0
    return -sum((c / n) * math.log2(c / n) for c in Counter(buf).values())


def read_maps(pid):
    """[(start, end, perms)] for every mapping of *pid*, in order."""
    regions = []
    with open("/proc/%s/maps" % pid) as fh:
        for line in fh:
            parts = line.split()
            a, b = (int(x, 16) for x in parts[0].split("-"))
            regions.append((a, b, parts[1]))
    return regions


def perms_at(regions, vaddr):
    """The mapping permissions covering *vaddr*, or None if unmapped."""
    for a, b, perms in regions:
        if a <= vaddr < b:
            return perms
    return None


def loads_of(elf):
    """[(p_vaddr, p_offset, p_filesz)] for each PT_LOAD in the ELF image."""
    phoff = struct.unpack_from("<Q", elf, 0x20)[0]
    phentsize, phnum = struct.unpack_from("<HH", elf, 0x36)
    out = []
    for i in range(phnum):
        o = phoff + i * phentsize
        if struct.unpack_from("<I", elf, o)[0] != 1:        # PT_LOAD
            continue
        p_offset, p_vaddr, _p_paddr, p_filesz = struct.unpack_from("<QQQQ", elf, o + 8)
        out.append((p_vaddr, p_offset, p_filesz))
    return out


def find_oep(elf, loads):
    """The original glibc _start: the first PROLOGUE match in a PT_LOAD."""
    for p_vaddr, p_offset, p_filesz in loads:
        idx = elf[p_offset:p_offset + p_filesz].find(PROLOGUE)
        if idx >= 0:
            return p_vaddr + idx
    return None


def rebuild(pid, elf_path, threshold=DEFAULT_THRESHOLD, verbose=True):
    """Return (elf bytearray with decrypted code spliced in, loads, stats).

    Overlays every high-entropy (ciphertext) page from the live process and
    keeps every other page as the file's own bytes.  Does not repoint the entry
    - the caller does that, so a test can inspect the splice on its own.
    """
    with open(elf_path, "rb") as fh:
        elf = bytearray(fh.read())
    if elf[:4] != b"\x7fELF":
        raise SystemExit("undongle: %s is not an ELF" % elf_path)

    regions = read_maps(pid)
    mem = open("/proc/%s/mem" % pid, "rb", 0)
    loads = loads_of(elf)

    stat = dict(overlaid=0, kept=0, residual=0, residual_pages=0, enc_pages=0)
    for p_vaddr, p_offset, p_filesz in loads:
        done = 0
        while done < p_filesz:
            chunk = min(PAGE, p_filesz - done)
            fo, va = p_offset + done, p_vaddr + done
            disk = bytes(elf[fo:fo + chunk])
            done += chunk
            if page_entropy(disk) < threshold:
                stat["kept"] += chunk                        # data / plaintext code
                continue
            stat["enc_pages"] += 1                            # encrypted function page
            perms = perms_at(regions, va)
            data = b""
            if perms and "r" in perms:
                try:
                    mem.seek(va)
                    data = mem.read(chunk)
                except OSError:
                    data = b""
            if len(data) == chunk and page_entropy(data) < threshold:
                elf[fo:fo + chunk] = data                     # decrypted plaintext
                stat["overlaid"] += chunk
            else:
                # never decrypted (not faulted in, or still ciphertext in RAM):
                # a function this run never reached.  Left as the file's bytes.
                stat["residual"] += chunk
                stat["residual_pages"] += 1
    return elf, loads, stat


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Rebuild a dongle-free JJP game from a running, decrypted process.")
    ap.add_argument("--pid", type=int, required=True,
                    help="the fat (renderer) game process, warmed to attract")
    ap.add_argument("--elf", required=True, help="the on-disk game binary")
    ap.add_argument("--out", required=True, help="the key-free binary to write")
    ap.add_argument("--entry", type=lambda x: int(x, 0), default=None,
                    help="override the reconstructed entry point")
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                    help="entropy (bits/byte) at/above which a disk page is ciphertext")
    args = ap.parse_args(argv)

    elf, loads, stat = rebuild(args.pid, args.elf, args.threshold)
    e_entry = struct.unpack_from("<Q", elf, 0x18)[0]

    oep = args.entry or find_oep(elf, loads)
    if oep is None:
        raise SystemExit("undongle: could not find the original _start - too many "
                         "functions still encrypted (warm the game more), or pass "
                         "--entry once you have it from oep analysis")
    struct.pack_into("<Q", elf, 0x18, oep)

    with open(args.out, "wb") as fh:
        fh.write(elf)
    os.chmod(args.out, 0o755)

    print("encrypted pages:   %d (%.1f MB)" % (stat["enc_pages"], stat["enc_pages"] * PAGE / 1e6))
    print("decrypted overlaid: %.1f MB" % (stat["overlaid"] / 1e6))
    print("kept from file:     %.1f MB" % (stat["kept"] / 1e6))
    print("RESIDUAL (still encrypted): %d pages (%.0f KB)%s"
          % (stat["residual_pages"], stat["residual"] / 1e3,
             " - warm the game more" if stat["residual_pages"] else " - full coverage"))
    print("entry: %#x (envelope) -> %#x (original _start)" % (e_entry, oep))
    print("wrote %s (%d bytes)" % (args.out, len(elf)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
