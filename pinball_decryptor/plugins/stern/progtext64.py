"""The 64-bit half of :mod:`.progtext` (PAD-2732): the words inside a Stern Spike 3 game
program (an AArch64 ELF).  :mod:`.progtext` lists and plans the edits; this module finds what
points at each string, moves those references, and finds room for longer text.

**References.**  A 64-bit program's pointers are all relocations, so nothing is guessed at:
a pointer in the data is a RELATIVE relocation holding the string's address, and code makes it
with ``adrp`` + ``add``.  A string nothing refers to is not offered: on these programs those
are nearly all data that happens to read as text.

**What stays at its own length.**  A line is *fixed* when one of its references can't be moved
(:func:`.stock_scan64.retarget_check`), when code reads its bytes directly, or when its length
is written beside the reference (a ``mov`` of it, or the word after the pointer): longer text
would be cut short there.  Shorter text in a line whose length is written down is padded with
spaces, not NULs, as the game goes on taking the old number of letters.

**Room for longer text.**  Between the program's third and fourth load segments are 16 to 48 KB
of zeros on every Spike 3 title (the linker starts the last segment on a fresh 64 KB).  The
third segment is made longer over them (its two sizes in the program header), so the file keeps
its size and no program header is used.  The zeros after the FIRST segment are the color
profile's (:func:`.shader_profile.patch64`).
"""

import struct

import numpy as np

from .stock_scan64 import KIND_ADRP, KIND_REL, R_RELATIVE

KIND_LOAD = "load"
_RELA = np.dtype([("o", "<u8"), ("i", "<u8"), ("a", "<i8")])
#: how many instructions either side of an address its length may be put in a register
_LEN_BEFORE, _LEN_AFTER = 6, 9


def is_elf64(raw):
    """Whether *raw* is a 64-bit ARM program."""
    return len(raw) > 0x40 and bytes(raw[:6]) == b"\x7fELF\x02\x01" \
        and struct.unpack_from("<H", raw, 18)[0] == 183


def _loads(raw):
    """``[(program header's file offset, file offset, VA, file size, memory size)]`` of the
    load segments, in address order."""
    phoff = struct.unpack_from("<Q", raw, 0x20)[0]
    phent, phnum = struct.unpack_from("<HH", raw, 0x36)
    out = []
    for i in range(phnum):
        at = phoff + i * phent
        typ, _f, off, va, _pa, fsz, msz = struct.unpack_from("<IIQQQQQ", raw, at)
        if typ == 1:
            out.append((at, off, va, fsz, msz))
    return sorted(out, key=lambda s: s[2])


def load_ranges(raw):
    """``[(file_lo, file_hi)]`` of the load segments."""
    return sorted((o, o + n) for _at, o, _va, n, _m in _loads(raw) if n)


def seg_funcs(raw):
    """``(off2va, va2off)`` over the load segments."""
    segs = _loads(raw)

    def off2va(off):
        for _at, o, va, n, _m in segs:
            if o <= off < o + n:
                return va + off - o
        return None

    def va2off(va):
        for _at, o, v, n, _m in segs:
            if v <= va < v + n:
                return o + va - v
        return None
    return off2va, va2off


def _relatives(raw):
    """``(addresses held, pointers' VAs, relocations' file offsets)``, sorted by address."""
    from .stock_scan64 import _elf64
    _l, rela = _elf64(raw)
    if rela is None:
        z = np.zeros(0, dtype=np.int64)
        return z, z, z
    off, size = rela
    r = np.frombuffer(raw, dtype=_RELA, count=size // 24, offset=off)
    k = np.nonzero((r["i"] & 0xFFFFFFFF) == R_RELATIVE)[0]
    to = r["a"][k].astype(np.int64)
    order = np.argsort(to, kind="stable")
    return to[order], r["o"][k][order].astype(np.int64), off + 24 * k[order].astype(np.int64)


def _length_said(raw, use_off, n):
    """Whether code around the instruction at *use_off* puts the number *n* in a register."""
    for o in range(max(0, use_off - 4 * _LEN_BEFORE), min(len(raw) - 3, use_off + 4 * _LEN_AFTER), 4):
        w = struct.unpack_from("<I", raw, o)[0]
        if (w & 0x7FE00000) == 0x52800000 and (w >> 5) & 0xFFFF == n:
            return True
    return False


def census(raw, spans):
    """``{span file offset: [reference]}`` for the ``(file offset, text)`` *spans* something in
    the program refers to: :func:`.progreloc.reference_census`'s records (``kind``, ``delta``,
    ``offs``, ``va``) with ``at`` (the VA of the pointer or first instruction), ``rela`` (a
    pointer's relocation), ``fixed`` (why it can't go to a longer copy, or "") and ``counted``
    (the string's length is written beside it)."""
    from .stock_scan64 import Program64, retarget_check
    prog = Program64(raw)
    to, at, rec = _relatives(raw)
    pairs = prog._addr_pairs()
    uses = np.bincount(pairs[0]) if len(pairs[0]) else np.zeros(0, dtype=np.int64)
    out = {}
    for off, text in spans:
        va = prog.off2va(off)
        if va is None:
            continue
        n = len(text)
        refs = []
        i, j = np.searchsorted(to, va, "left"), np.searchsorted(to, va + n, "left")
        for v, a, r in zip(to[i:j].tolist(), at[i:j].tolist(), rec[i:j].tolist()):
            o = prog.va2off(a)
            if o is None:
                continue
            counted = o + 16 <= len(raw) and \
                struct.unpack_from("<Q", raw, o + 8)[0] == n - (v - va)
            refs.append({"kind": KIND_REL, "delta": v - va, "offs": [o], "va": v, "at": a,
                         "rela": r, "counted": counted,
                         "fixed": "the line's length is kept beside it" if counted else ""})
        for v, a, u, k in prog.address_range(va, va + n):
            oa, ou = prog.va2off(a), prog.va2off(u)
            ref = {"kind": KIND_ADRP, "delta": v - va, "offs": [oa] if a == u else [oa, ou],
                   "va": v, "at": a, "counted": False}
            if k not in (0, 3):
                ref.update(kind=KIND_LOAD, fixed="the game reads the line's letters in its code")
            else:
                ref["counted"] = _length_said(raw, ou, n - (v - va))
                ref["fixed"] = ("the line's length is written in the game's code" if ref["counted"]
                                else retarget_check(raw, ref))
                if not ref["fixed"] and uses[(oa - prog.va2off(prog.tlo)) // 4] > 1:
                    ref["fixed"] = "the game program uses that address's page for something else too"
            refs.append(ref)
        if refs:
            out[off] = refs
    return out


def reference_value(raw, ref):
    """The address *ref* gives in *raw*."""
    if ref["kind"] == KIND_REL:
        return struct.unpack_from("<q", raw, ref["rela"] + 16)[0]
    from . import stock_scan64
    return stock_scan64.reference_value(raw, ref)


def retarget_writes(raw, ref, new_va):
    """``[(file offset, bytes)]`` that make *ref* give *new_va*."""
    if ref["kind"] == KIND_REL:
        old = struct.unpack_from("<q", raw, ref["rela"] + 16)[0]
        out = [(ref["rela"] + 16, struct.pack("<q", new_va))]
        if struct.unpack_from("<q", raw, ref["offs"][0])[0] == old:
            out.append((ref["offs"][0], struct.pack("<q", new_va)))
        return out
    from . import stock_scan64
    return stock_scan64.retarget_writes(raw, ref, new_va)


def room(raw):
    """``{"base_va", "capacity", "used", "at", "phdr"}``: the zeros after the third load
    segment, as :func:`.progtext.plan_writes`'s *reloc* (*at* the file offset of its start,
    *phdr* the segment's program header), or None when this program has none."""
    segs = _loads(raw)
    if len(segs) < 4:
        return None
    ph, off, va, fsz, msz = segs[2]
    _p, noff, nva, _nf, _nm = segs[3]
    if fsz != msz:
        return None
    # not into the page the next segment starts on: that page is mapped over
    size = min(noff - off, (nva & ~0xFFF) - va) - fsz
    pad = -(va + fsz) & 15
    if size - pad < 64 or any(raw[off + fsz:off + fsz + size]):
        return None
    return {"base_va": va + fsz, "capacity": size, "used": pad, "at": off + fsz, "phdr": ph}


def place(raw, reloc, blob):
    """``[(file offset, bytes)]`` that put *blob* (planned with *reloc*, :func:`room`) in the
    program and make its segment reach over it."""
    if not blob:
        return []
    new = struct.unpack_from("<Q", raw, reloc["phdr"] + 0x20)[0] + reloc["used"] + len(blob)
    return [(reloc["at"] + reloc["used"], bytes(blob)),
            (reloc["phdr"] + 0x20, struct.pack("<QQ", new, new))]


def patch(raw, edits, log=None, longer=True, why=""):
    """``(program, edits applied)``: the 64-bit game program *raw* with *edits* (``{original:
    replacement}``) in it, at its own size.  *longer* False keeps every line within its own
    length (the Write tab's option), and *why* says so in the log."""
    from . import progtext
    reloc = room(raw) if longer else None
    if longer and reloc is None:
        why = "this game program has no free space for longer text"
    writes, n, blob = progtext.plan_writes(raw, edits, log, reloc=reloc, no_grow_why=why)
    if not writes:
        return raw, n
    out = bytearray(raw)
    for off, body in list(writes) + place(raw, reloc or {}, blob):
        out[off:off + len(body)] = body
    if len(out) != len(raw):
        raise ValueError("the text edits changed the game program's size")
    return bytes(out), n
