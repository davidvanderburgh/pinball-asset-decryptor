"""PAD-1989: a clip of its own for one moment of a mode, where the game picks the clip from a
table it shares with other moments.

:mod:`.clip_modes` gives a mode its own copy of a clip by moving the places that *name* the
clip. Some moments name no clip at all: Godzilla's Planet X hurry-up collect (the scoop shot
while the hurry-up runs) calls the same picker the stage jackpots call, and that picker hands
back a random row of the Planet X award table (``planetx_award1`` to ``planetx_award4``,
``planetx_victoryaward1/2`` after a won Planet X). The row's clip is what plays.

So the moment gets its own clip this way, in the game program:

* the award table gets a row more: a copy of the table goes in the extension segment with a
  new last row (a clone of the first one, naming the moment's own clip), and the start-up code
  that copies the table into the award list copies the longer one;
* the collect's call to the picker becomes ``mov r0, #<new row>``, so the collect always plays
  the new row, while the stage jackpots still pick from the stock rows.

Everything is found by pattern (:func:`find`), never by address, so each Godzilla build (LE,
Pro, Premium, 1.15, 1.16, a custom build of one of them) gets it where its code has the same
shape, and a card a build already patched reads back as patched (:attr:`Site.own`).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

#: the moments the app knows: key -> what it is about
PX_COLLECT = "planetx_hurryup_collect"
#: the first row of the table the moment's clip comes from, and the name its own clip gets
PX_FIRST = "planetx_award1"
PX_PREFIX = "planetx_"
PX_OWN = "planetx_hurryup_jackpot"
#: one row of the award table: name, scene, ..., the sound at +0x24
ROW = 44
#: bytes of the program after the stock table that the start-up code reads past its end (the
#: next static's words, read as table + size + 0..0x20): the copy carries them along
TAIL = 0x40

#: ``label`` names it in the app, ``what`` says when it happens, ``shared`` what it plays
#: without a clip of its own
MOMENTS = {PX_COLLECT: {"first": PX_FIRST, "own": PX_OWN,
                        "label": "Planet X Hurry Up jackpot",
                        "what": "the scoop shot while the Planet X hurry-up runs",
                        "shared": "one of the Planet X jackpot clips at random"}}


def _spec(mode):
    from .clip_modes import MOMENT
    key = mode[len(MOMENT):] if isinstance(mode, str) and mode.startswith(MOMENT) else mode
    return MOMENTS.get(key)


def moment_label(mode):
    """``moment:planetx_hurryup_collect`` -> ``Planet X Hurry Up jackpot``."""
    spec = _spec(mode)
    return spec["label"] if spec else str(mode)


def moment_own(mode):
    """The name the moment's own clip gets (None for no such moment)."""
    spec = _spec(mode)
    return spec["own"] if spec else None


def moment_spec(mode):
    return _spec(mode)


class MomentError(ValueError):
    pass


@dataclass
class Site:
    """Where the game program does the moment (:func:`find`); file offsets unless named VA."""
    table_va: int = 0          # the table the start-up code copies (the stock one, or a copy)
    stock_va: int = 0          # the stock table, in the program's own data
    rows: int = 0              # rows of table_va
    names: list = field(default_factory=list)   # each row's clip name
    lit_off: int = 0           # the literal word that holds table_va
    size_offs: list = field(default_factory=list)   # the two ``mov rN, #rows*ROW``
    picker_va: int = 0
    collect_off: int = 0       # the collect's ``bl picker`` (or the ``mov r0, #row`` a build wrote)
    own: str = ""              # the clip the collect plays when a build patched it

    @property
    def stock_rows(self):
        return self.rows - 1 if self.own else self.rows


def _segs(raw):
    from . import progreloc
    return progreloc.load_segments(raw)


def _u32(raw, off):
    return struct.unpack_from("<I", raw, off)[0]


def _bl_target(w, va):
    if (w & 0xff000000) != 0xeb000000:
        return None
    imm = w & 0xffffff
    if imm & 0x800000:
        imm -= 0x1000000
    return (va + 8 + (imm << 2)) & 0xffffffff


def _mov_imm(w):
    """``(rd, imm)`` of an unconditional ``mov rd, #imm``, else None."""
    if (w & 0xffef0000) != 0xe3a00000:
        return None
    rot = ((w >> 8) & 15) * 2
    v = w & 0xff
    return (w >> 12) & 15, ((v >> rot) | (v << (32 - rot))) & 0xffffffff if rot else v


def encode_mov(rd, imm):
    """``mov rd, #imm`` (A32), or None when *imm* has no rotated-byte form."""
    for rot in range(16):
        v = ((imm << (2 * rot)) | (imm >> (32 - 2 * rot))) & 0xffffffff if rot else imm
        if v < 0x100:
            return 0xe3a00000 | (rd << 12) | (rot << 8) | v
    return None


def _ldr_lit(w, va):
    """``(rt, literal VA)`` of an unconditional ``ldr rt, [pc, #imm]``, else None."""
    if (w & 0xff7f0000) != 0xe51f0000:
        return None
    imm = w & 0xfff
    return (w >> 12) & 15, va + 8 + (imm if w & (1 << 23) else -imm)


class _Prog:
    def __init__(self, raw):
        from . import progreloc
        self.raw = bytes(raw)
        if self.raw[:4] != b"\x7fELF" or self.raw[4] != 1:
            raise MomentError("not a 32-bit ARM game program")
        self.segs = _segs(self.raw)
        self.off2va, self.va2off = progreloc.seg_maps(self.segs)
        self.code = [(va, o, fs) for va, o, fs, _ms, fl in self.segs if fl & progreloc.PF_X]

    def word_at(self, va):
        o = self.va2off(va)
        return None if o is None or o + 4 > len(self.raw) else _u32(self.raw, o)

    def cstr(self, va, cap=96):
        o = self.va2off(va) if va else None
        if o is None:
            return None
        end = self.raw.find(b"\0", o, o + cap)
        if end < 0:
            return None
        try:
            s = self.raw[o:end].decode("ascii")
        except UnicodeDecodeError:
            return None
        return s if s.isprintable() else None

    def words(self, value, code_only=False):
        """The VAs of every aligned word equal to *value*."""
        key = struct.pack("<I", value)
        segs = self.code if code_only else [(va, o, fs) for va, o, fs, _m, _f in self.segs]
        for va, o, fs in segs:
            i = self.raw.find(key, o, o + fs)
            while i >= 0:
                if (i - o) % 4 == 0:
                    yield va + (i - o)
                i = self.raw.find(key, i + 1, o + fs)

    def insns(self):
        for va, o, fs in self.code:
            for i in range(0, fs - 3, 4):
                yield va + i, o + i, _u32(self.raw, o + i)


def _strings(prog, text):
    key = b"\0" + text.encode("ascii") + b"\0"
    i = prog.raw.find(key)
    while i >= 0:
        va = prog.off2va(i + 1)
        if va is not None:
            yield va
        i = prog.raw.find(key, i + 1)


def _tables(prog, first):
    """``[(table VA, [row names])]``: each run of ROW-byte rows whose first row names *first*
    and every row a ``planetx_`` clip."""
    out = []
    for sva in _strings(prog, first):
        for tva in prog.words(sva):
            names = []
            while True:
                s = prog.cstr(prog.word_at(tva + ROW * len(names)) or 0)
                if not s or not s.startswith(PX_PREFIX):
                    break
                names.append(s)
            if len(names) >= 2:
                out.append((tva, names))
    return out


def _init_of(prog, tva, rows):
    """``(literal file offset, [the two size movs' file offsets])`` of the start-up code that
    copies the *rows*-row table at *tva*, or None."""
    size = rows * ROW
    for lva in prog.words(tva, code_only=True):
        for back in range(4, 4096, 4):
            ld = prog.word_at(lva - back)
            got = _ldr_lit(ld, lva - back) if ld is not None else None
            if not got or got[1] != lva:
                continue
            at = lva - back
            movs = []
            for d in range(-0x40, 0x44, 4):
                w = prog.word_at(at + d)
                m = _mov_imm(w) if w is not None else None
                if m and m[1] == size:
                    movs.append(prog.va2off(at + d))
            if len(movs) == 2:
                return prog.va2off(lva), movs
    return None


def _picker(prog):
    """The VA of the award picker: ``ldrb rX, [r0, #flag]``, then a random pick of 4 and one of
    2 through the same call (stock rows, victory rows)."""
    found = []
    for va, _o, w in prog.insns():
        if (w & 0xfff00000) != 0xe5d00000 or (w >> 16) & 15 != 0:
            continue
        seen = {}
        for d in range(4, 0x80, 4):
            m = _mov_imm(prog.word_at(va + d) or 0)
            if not m or m[0] != 1 or m[1] not in (2, 4):
                continue
            for e in range(4, 0x14, 4):
                t = _bl_target(prog.word_at(va + d + e) or 0, va + d + e)
                if t is not None:
                    seen.setdefault(m[1], set()).add(t)
                    break
        if set(seen) == {2, 4} and seen[2] & seen[4]:
            found.append(va)
    return found[0] if len(found) == 1 else None


def _calls(prog, target):
    return [(va, o) for va, o, w in prog.insns() if _bl_target(w, va) == target]


def _award_before(prog, va):
    """``(award call target, its r1)`` of the ``bl`` within 8 instructions before *va* and the
    ``mov r1, #k`` before that, or None."""
    for d in range(4, 0x24, 4):
        t = _bl_target(prog.word_at(va - d) or 0, va - d)
        if t is None:
            continue
        k = _r1_before(prog, va - d)
        return None if k is None else (t, k)
    return None


def _r1_before(prog, va):
    """The *k* of the ``mov r1, #k`` within 8 instructions before *va*, or None."""
    for e in range(4, 0x24, 4):
        m = _mov_imm(prog.word_at(va - e) or 0)
        if m and m[0] == 1:
            return m[1]
    return None


def find(raw, moment=PX_COLLECT):
    """The :class:`Site` of *moment* in the game program *raw*. Raises :class:`MomentError`
    (in words) when this program has no such moment, or not exactly one."""
    spec = MOMENTS.get(moment)
    if spec is None:
        raise MomentError("the app knows no moment %r" % moment)
    prog = _Prog(raw)
    tables = _tables(prog, spec["first"])
    if not tables:
        raise MomentError("the game program has no Planet X award table")
    inits = [(tva, names, _init_of(prog, tva, len(names))) for tva, names in tables]
    inits = [t for t in inits if t[2]]
    if len(inits) != 1:
        raise MomentError("the game program's start-up code for the Planet X awards was not "
                          "found (%d candidates)" % len(inits))
    tva, names, (lit_off, size_offs) = inits[0]
    picker = _picker(prog)
    if picker is None:
        raise MomentError("the game program's Planet X award picker was not found")
    site = Site(table_va=tva, rows=len(names), names=names, lit_off=lit_off,
                size_offs=size_offs, picker_va=picker)
    calls = [(va, o, _award_before(prog, va)) for va, o in _calls(prog, picker)]
    award = {a[0] for _va, _o, a in calls if a}
    zero = [(va, o) for va, o, a in calls if a and a[1] == 0]
    if len(zero) == 1 and len(award) == 1:
        site.collect_off = zero[0][1]
    elif not zero and len(award) == 1:
        # a card a build patched: the collect is a ``mov r0, #last row`` after the award call
        want = encode_mov(0, len(names) - 1)
        (target,) = award
        hits = []
        for va, o in _calls(prog, target):
            if _r1_before(prog, va) != 0:
                continue
            for d in range(4, 0x24, 4):
                if prog.word_at(va + d) == want:
                    hits.append(prog.va2off(va + d))
                    break
        if len(hits) != 1:
            raise MomentError("the game program's Planet X hurry-up collect was not found")
        site.collect_off = hits[0]
        site.own = names[-1]
    else:
        raise MomentError("the game program's Planet X hurry-up collect was not found "
                          "(%d candidates)" % len(zero))
    stock = [t for t, n in tables if t != tva and n == names[:-1]] if site.own else [tva]
    site.stock_va = stock[0] if stock else 0
    return site


def plan(raw, site, own, base_va, blob):
    """``(writes, checks)`` that make the collect of *site* play *own*: the longer table (and
    *own*'s name) appended to *blob* (a bytearray mapped at *base_va*), the start-up code and
    the collect pointed at it. ``checks`` are ``(file offset, bytes)`` the patched program must
    read back. A *site* a build patched already gets only its last row's name moved."""
    prog = _Prog(raw)
    rows = site.stock_rows
    src = site.stock_va or site.table_va
    so = prog.va2off(src)
    if so is None:
        raise MomentError("the stock Planet X award table could not be read")
    stock = prog.raw[so:so + rows * ROW]
    tail = prog.raw[so + rows * ROW:so + rows * ROW + TAIL]
    name_va = base_va + len(blob)
    blob.extend(own.encode("latin1") + b"\0")
    blob.extend(bytes(-len(blob) % 4))
    new_row = bytearray(stock[:ROW])
    struct.pack_into("<I", new_row, 0, name_va)
    table_va = base_va + len(blob)
    blob.extend(stock + bytes(new_row) + tail)
    blob.extend(bytes(-len(blob) % 4))
    size = (rows + 1) * ROW
    writes = [(site.lit_off, struct.pack("<I", table_va))]
    for o in site.size_offs:
        rd, _imm = _mov_imm(_u32(prog.raw, o))
        enc = encode_mov(rd, size)
        if enc is None:
            raise MomentError("the longer Planet X award table's size does not fit the code")
        writes.append((o, struct.pack("<I", enc)))
    writes.append((site.collect_off, struct.pack("<I", encode_mov(0, rows))))
    return writes, list(writes)


def unplan(raw, site):
    """``(writes, checks)`` that put the collect of a patched *site* back to the stock pick."""
    if not site.own:
        return [], []
    prog = _Prog(raw)
    if not site.stock_va:
        raise MomentError("the stock Planet X award table could not be found to go back to")
    rows = site.stock_rows
    writes = [(site.lit_off, struct.pack("<I", site.stock_va))]
    for o in site.size_offs:
        rd, _imm = _mov_imm(_u32(prog.raw, o))
        writes.append((o, struct.pack("<I", encode_mov(rd, rows * ROW))))
    cva = prog.off2va(site.collect_off)
    imm = ((site.picker_va - cva - 8) >> 2) & 0xffffff
    writes.append((site.collect_off, struct.pack("<I", 0xeb000000 | imm)))
    return writes, list(writes)
