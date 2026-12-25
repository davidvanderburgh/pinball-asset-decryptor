"""s1grow.py - grow a Spike 1 game program by a segment of PAD's code, and turn the game's calls to some of its own
functions into calls to ours (PAD-1677, epic PAD-1654).

A Spike 1 game program is a STATIC armel ELF (ARMv5TE, no PT_INTERP): no preload can load into it. So PAD's code goes
into the program itself, as Spike 2's grown game program does (stern/progreloc.py): a new PT_LOAD segment, its bytes
appended at the end of the file, mapped at a fixed address above the program's bss through the program header the
game does not need (PT_GNU_STACK; without it the kernel gives the process its default stack). The game keeps its
symbol table, so:

  * the blob (our code, linked at that address) is linked with every symbol it leaves undefined resolved to the
    game's own: its libc (open, read, memset, ...), ARMv5's division helpers (__aeabi_uidiv, ...), and the game's own
    C++ functions by their mangled names (a C declaration with an asm label);
  * each hook ``their=ours`` retargets every BL and B in the program's text whose target is the game's function
    ``their`` to the blob's ``ours`` (A32: cond 101L imm24, +-32 MB); the blob calls the game's function itself.

    python s1grow.py link <blob.o...> --game <game> --base 0x500000 -o blob.elf
    python s1grow.py grow <game> <blob.elf> --hook THEIR=OURS [...] -o <grown game>

Pure Python (struct only), so it runs in the rig's distro and on Windows alike; linking needs zig (pip install ziglang).
"""
import argparse
import os
import struct
import subprocess
import sys

PT_LOAD, PT_GNU_STACK = 1, 0x6474E551
SHT_SYMTAB = 2
PAGE = 0x8000                                   # the program's own PT_LOAD alignment


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def phdrs(raw):
    """[(offset of the header, type, p_offset, vaddr, filesz, memsz, flags, align)]"""
    phoff, phentsize, phnum = u32(raw, 28), struct.unpack_from("<H", raw, 42)[0], struct.unpack_from("<H", raw, 44)[0]
    out = []
    for i in range(phnum):
        o = phoff + i * phentsize
        t, off, va, _pa, fs, ms, fl, al = struct.unpack_from("<8I", raw, o)
        out.append((o, t, off, va, fs, ms, fl, al))
    return out


def symbols(raw):
    """{name: value} of the ELF32's symbol table (defined symbols only)."""
    shoff, shentsize, shnum = u32(raw, 32), struct.unpack_from("<H", raw, 46)[0], struct.unpack_from("<H", raw, 48)[0]
    secs = [struct.unpack_from("<10I", raw, shoff + i * shentsize) for i in range(shnum)]
    out = {}
    for s in secs:
        if s[1] != SHT_SYMTAB:
            continue
        strtab = secs[s[6]]
        for k in range(s[5] // 16):
            st_name, st_value, _sz, info, _o, shndx = struct.unpack_from("<IIIBBH", raw, s[4] + k * 16)
            if shndx == 0 or st_value == 0:
                continue
            a = strtab[4] + st_name
            name = raw[a:raw.index(b"\0", a)].decode("latin-1")
            if name and (name not in out or (info >> 4) == 1):     # a global wins over a local of the same name
                out[name] = st_value
    return out


def undefined(obj_paths):
    """The symbols the blob's objects leave undefined (nm -u through zig's llvm tools is not always there: read them)."""
    defined, undef = set(), set()
    for p in obj_paths:
        raw = open(p, "rb").read()
        shoff, shentsize, shnum = u32(raw, 32), struct.unpack_from("<H", raw, 46)[0], struct.unpack_from("<H", raw, 48)[0]
        secs = [struct.unpack_from("<10I", raw, shoff + i * shentsize) for i in range(shnum)]
        for s in secs:
            if s[1] != SHT_SYMTAB:
                continue
            strtab = secs[s[6]]
            for k in range(1, s[5] // 16):
                st_name, _v, _sz, info, _o, shndx = struct.unpack_from("<IIIBBH", raw, s[4] + k * 16)
                a = strtab[4] + st_name
                name = raw[a:raw.index(b"\0", a)].decode("latin-1")
                if not name or (info & 0xF) == 4:             # STT_FILE
                    continue
                (undef if shndx == 0 else defined).add(name)
    return sorted(undef - defined)


def base_for(game, floor=0x500000, step=0x100000):
    """Where the blob goes in ``game``: above the program's end, on a megabyte, never below ``floor`` (0x500000, where
    Game of Thrones LE's went; Ghostbusters LE's program ends past it). The heap follows the highest segment, ours."""
    with open(game, "rb") as f:
        raw = f.read()
    top = max(va + ms for (_o, t, _off, va, _fs, ms, _fl, _al) in phdrs(raw) if t == PT_LOAD)
    return max(floor, (top + step - 1) // step * step)


def link(objs, game, base, out, entry=None, run=None, gnu=False, x=None):
    """Link the blob's objects at ``base`` with what they leave undefined resolved to the game's own symbols.
    ``run(args)`` runs the linker with ``args`` (default: zig's ld.lld through the zig wheel); ``gnu``: the linker is
    GNU ld (PAD-2119: PAD-Runtime's arm-linux-gnueabihf-ld, one segment from ``base`` with -N); ``x`` maps a path for
    the linker's side (the executor's) when it runs elsewhere."""
    x = x or (lambda p: p)
    graw = open(game, "rb").read()
    gsyms = symbols(graw)
    need = undefined(objs)
    missing = [n for n in need if n not in gsyms]
    if missing:
        raise SystemExit("s1grow: the game program has none of: %s" % ", ".join(missing))
    if gnu:
        args = ["-N", "-static", "--no-dynamic-linker", "-Ttext=%#x" % base, "-o", x(out)] + [x(o) for o in objs]
    else:
        args = ["-m", "armelf", "-static", "--no-pie", "-Ttext=%#x" % base, "--image-base=%#x" % base, "-z",
                "max-page-size=%#x" % PAGE, "-o", x(out)] + [x(o) for o in objs]
    args += ["--defsym=%s=%#x" % (n, gsyms[n]) for n in need]
    args += ["-e", entry or "0"]
    if run is None:
        subprocess.run([sys.executable, "-m", "ziglang", "ld.lld"] + args, check=True)
    else:
        run(args)
    return {n: gsyms[n] for n in need}


def grow(game, blob, hooks, out, entry=None):
    """``game`` with ``blob`` as a segment of its own and its calls turned into the blob's (``hooks``). ``entry``: a
    symbol of the blob the program starts at, in place of its own ``_start`` (PAD-2514's boot menu)."""
    raw = bytearray(open(game, "rb").read())
    braw = open(blob, "rb").read()
    hs = phdrs(raw)
    if any(u32(raw, o + 4) == 0 and False for o, *_ in hs):
        pass
    stack = [h for h in hs if h[1] == PT_GNU_STACK]
    if not stack:
        raise SystemExit("s1grow: no PT_GNU_STACK header to make the new segment of (already grown?)")
    loads = [h for h in hs if h[1] == PT_LOAD]
    top = max(va + ms for (_o, _t, _off, va, _fs, ms, _fl, _al) in loads)
    bl = [h for h in phdrs(braw) if h[1] == PT_LOAD]
    if not bl:
        raise SystemExit("s1grow: the blob has no loadable segment")
    lo = min(va for (_o, _t, _off, va, _fs, _ms, _fl, _al) in bl)
    hi = max(va + ms for (_o, _t, _off, va, _fs, ms, _fl, _al) in bl)
    fhi = max(va + fs for (_o, _t, _off, va, fs, _ms, _fl, _al) in bl)
    if lo < top or lo % PAGE:
        raise SystemExit("s1grow: the blob's base %#x must be page-aligned and above the program's end %#x" % (lo, top))
    image = bytearray(fhi - lo)
    for (_o, _t, off, va, fs, _ms, _fl, _al) in bl:
        image[va - lo:va - lo + fs] = braw[off:off + fs]
    seg_off = (len(raw) + PAGE - 1) & ~(PAGE - 1)
    raw += b"\0" * (seg_off - len(raw)) + image
    o = stack[0][0]
    struct.pack_into("<8I", raw, o, PT_LOAD, seg_off, lo, lo, len(image), hi - lo, 7, PAGE)   # RWX
    # the calls retargeted: every A32 BL / B in the game's executable segments whose target is a hooked function
    gsyms, bsyms = symbols(bytes(raw)), symbols(braw)
    done = {}
    for spec in hooks:
        theirs, ours = spec.split("=", 1)
        inside, _, callee = theirs.rpartition(":")          # "caller:callee=ours": only the calls inside ``caller``
        for name in (inside, callee):
            if name and name not in gsyms:
                raise SystemExit("s1grow: the game program has no %s" % name)
        t, to = gsyms[callee], bsyms[ours]
        lo_pc = gsyms[inside] if inside else 0
        hi_pc = min((v for v in gsyms.values() if v > lo_pc), default=1 << 32) if inside else 1 << 32
        n = 0
        for (_o, ty, off, va, fs, _ms, fl, _al) in loads:
            if not fl & 1:
                continue
            for i in range(0, fs - 3, 4):
                w = u32(raw, off + i)
                if (w & 0x0E000000) != 0x0A000000 or (w >> 28) == 0xF:
                    continue
                imm = w & 0x00FFFFFF
                if imm & 0x800000:
                    imm -= 0x1000000
                pc = va + i
                if pc + 8 + (imm << 2) != t or not lo_pc <= pc < hi_pc:
                    continue
                d = (to - (pc + 8)) >> 2
                if not -0x800000 <= d < 0x800000:
                    raise SystemExit("s1grow: %#x is out of BL range of %#x" % (to, pc))
                struct.pack_into("<I", raw, off + i, (w & 0xFF000000) | (d & 0x00FFFFFF))
                n += 1
        # and every word in the program's loaded bytes holding its address: a function reached through a pointer (a
        # device table's packer, a callback) is called through ours the same way
        for (_o, ty, off, va, fs, _ms, fl, _al) in loads if not inside else ():
            for i in range(0, fs - 3, 4):
                if u32(raw, off + i) == t:
                    struct.pack_into("<I", raw, off + i, to)
                    n += 1
        done[theirs] = n
        if not n:
            raise SystemExit("s1grow: no call to %s in the program" % theirs)
    if entry:
        struct.pack_into("<I", raw, 24, bsyms[entry])                 # e_entry
    open(out, "wb").write(bytes(raw))
    os.chmod(out, 0o755)
    return {"base": lo, "size": len(image), "memsz": hi - lo, "file_off": seg_off, "calls": done}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("link")
    a.add_argument("objs", nargs="+")
    a.add_argument("--game", required=True)
    a.add_argument("--base", default="0x500000")
    a.add_argument("--entry")
    a.add_argument("-o", required=True)
    b = sub.add_parser("grow")
    b.add_argument("game")
    b.add_argument("blob")
    b.add_argument("--hook", action="append", default=[])
    b.add_argument("-o", required=True)
    args = ap.parse_args()
    if args.cmd == "link":
        print(link(args.objs, args.game, int(args.base, 0), args.o, args.entry))
    else:
        print(grow(args.game, args.blob, args.hook, args.o))


if __name__ == "__main__":
    main()
