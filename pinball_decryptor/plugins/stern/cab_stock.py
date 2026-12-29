"""The game's own expression light shows, read off its program (PAD-1063; docs/plans/pad1040_expression_shows.md).

BEN (Discord): "does the existing Stern expression lighting patterns show up? Or is it just for user added ones?"
David: bring them in.

Led Zeppelin and Rush keep a show for each of their songs IN the game program, as frames: the class ExpressionLights
looks up the request a channel is playing in a table of rows ``{u16 request, u16 0, u32 period ms, u32 frames,
u32 ORIGINAL frames, u32 REMIX frames}`` (Led Zeppelin LE 1.22: 20 rows at 0x56952c, 25 ms a frame, two requests a
song), and paints frame ``song position / period``: one RGB byte triple for each blade pixel, ``EXPRESSIVE LIGHTING
n`` being pixel n - 1 (L 1..48, R 49..96). The speaker lights are no frames of their own: speaker n is the average of
a few blade pixels (``speakers[n - 1]``, four or eight, the sum shifted as the game does). The operator's EXPRESSION
LIGHTS MODE picks the set: 1 ORIGINAL SHOWS, 2 REMIX SHOWS, 3 ALL SHOWS (either, at random). The game dims both by
its brightness settings after (90% as shipped), as it does the card's own shows.

The two pointers are zero in the file: a static initialiser fills them, so it is run here (unicorn, calls skipped)
as :func:`.lampmap.shot_lamps` runs the cshot builder. The frames are the program's own, so a card's show plays them
from the game's memory (``cabshow.cfg`` ``songs`` / ``songspk``, pad_mode_runtime.c "SONG SHOWS"): nothing of the
game's is copied onto the card. Emulator-proven on Led Zeppelin LE 1.22: three snapshots of the game's own show are
these frames exactly, blades and speakers, at 90%.
"""
import re
import struct
from ...core import pad_temp

ROW = 0x14
#: a row as the file has it (the two pointers zero, or already in the file); a lookahead, so a match one byte early
#: cannot swallow the table's start
_ROW_RE = re.compile(rb"(?=(?:[\x01-\xff][\x00-\x1f]|\x00[\x01-\x1f])\x00\x00[\x0a-\x64]\x00\x00\x00..[\x00-\x04]\x00"
                     rb".{8})", re.S)
SETS = ("original", "remix")
SET_WORDS = {"original": "Original", "remix": "Remix"}


def _rows_at(elf, off):
    """The rows from file offset *off* on: [(request, period, frames, original, remix)]."""
    out = []
    while off + ROW <= len(elf.b):
        req, z, per, n, a, b = struct.unpack_from("<HHIIII", elf.b, off)
        if not (req and z == 0 and 10 <= per <= 100 and 200 <= n <= 300000):
            break
        if (a or b) and (elf.off(a) is None or elf.off(b) is None):
            break
        out.append((req, per, n, a, b))
        off += ROW
    return out


def find_table(elf):
    """``(table va, rows)`` of the program's song shows, or ``(None, [])``: the first run of three rows or more."""
    for m in _ROW_RE.finditer(elf.b):
        off = m.start()
        if off % 4:
            continue
        rows = _rows_at(elf, off)
        if len(rows) < 3:
            continue
        for foff, va, fsz, _m, _f in elf.loads:
            if foff <= off < foff + fsz:
                return va + off - foff, rows
    return None, []


def _builders(elf, lo, hi):
    """The functions that build an address in [lo, hi) with movw/movt: their entries (a push with lr before)."""
    from .lampmap import _movt, _movw
    w = elf.words
    out = []
    for k in range(1, len(w)):
        top = _movt(w[k])
        if top is None or top != (lo >> 16) and top != ((hi - 1) >> 16):
            continue
        rd = (w[k] >> 12) & 15
        for j in range(k - 1, max(0, k - 12), -1):
            low = _movw(w[j], rd)
            if low is not None:
                if lo <= (low | top << 16) < hi:
                    a = k
                    while a > 0 and not ((w[a] & 0xFFFF0000) == 0xE92D0000 and w[a] & 0x4000):
                        a -= 1
                    fn = elf.tva + 4 * a
                    if fn not in out:
                        out.append(fn)
                break
    return out


def _run_init(elf, fn, table, n):
    """Run the function at *fn* (calls skipped, each returning 0); the rows' (original, remix) after, or None."""
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UcError
        from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
    except ImportError:
        return None
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for off, va, fsz, msz, _f in elf.loads:
        lo = va & ~0xFFF
        mu.mem_map(lo, ((va + msz + 0xFFF) & ~0xFFF) - lo)
        mu.mem_write(va, elf.b[off:off + fsz])
    mu.mem_map(0x90000000, 0x100000)
    mu.mem_map(0xA0000000, 0x1000)
    mu.reg_write(UC_ARM_REG_SP, 0x900F0000)
    mu.reg_write(UC_ARM_REG_LR, 0xA0000000)
    steps = [0]

    def on_code(uc, addr, _size, _u):
        steps[0] += 1
        if addr == 0xA0000000 or steps[0] > 200000:
            uc.emu_stop()
            return
        ins = struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]
        if ((ins & 0x0F000000) == 0x0B000000 and ins >> 28 != 0xF) or (ins & 0x0FFFFFF0) == 0x012FFF30:
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, addr + 4)

    mu.hook_add(UC_HOOK_CODE, on_code)
    try:
        mu.emu_start(fn, 0xA0000000)
    except UcError:
        pass
    raw = bytes(mu.mem_read(table, n * ROW))
    out = [struct.unpack_from("<II", raw, k * ROW + 12) for k in range(n)]
    if not all(a and b and elf.off(a) is not None and elf.off(b) is not None for a, b in out):
        return None
    return out


def _stride(rows, ptrs):
    """The bytes of a frame: the arrays lie end to end, so the gap from one row's frames to the next is its frames
    times the stride (the most common such stride; 0 when none fits)."""
    starts = sorted({p for pair in ptrs for p in pair})
    frames = {}
    for (_r, _p, n, _a, _b), pair in zip(rows, ptrs):
        for p in pair:
            frames[p] = n
    votes = {}
    for a, b in zip(starts, starts[1:]):
        if (b - a) % frames[a] == 0 and (b - a) // frames[a] % 3 == 0:
            s = (b - a) // frames[a]
            votes[s] = votes.get(s, 0) + 1
    return max(votes, key=votes.get) if votes else 0


def _speaker_groups(elf, fn, pixels):
    """The blade pixels each speaker light averages, off the show's own code (the function at *fn*): a dataflow of
    its byte loads, adds, shifts and stores off one base; [] when it cannot be read."""
    try:
        import capstone
        from capstone import arm as A
    except ImportError:
        return []
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    md.detail = True
    off = elf.off(fn)
    if off is None:
        return []
    regs, stores = {}, {}
    for ins in md.disasm(elf.b[off:off + 0x2000], fn):
        if ins.address != fn and ins.mnemonic == "push":
            break                                       # the next function
        ops = ins.operands
        m = ins.mnemonic
        if m == "ldrb" and len(ops) == 2 and ops[1].type == A.ARM_OP_MEM and ops[1].mem.index == 0:
            regs[ops[0].reg] = {(ops[1].mem.base, ops[1].mem.disp)}
        elif m == "add" and len(ops) == 3 and ops[1].type == A.ARM_OP_REG and ops[2].type == A.ARM_OP_REG:
            a, b = regs.get(ops[1].reg), regs.get(ops[2].reg)
            regs[ops[0].reg] = (a | b) if a and b else set()
        elif m == "lsr" and len(ops) in (2, 3) and ops[1].type == A.ARM_OP_REG:     # capstone 5: the shift on op 1
            regs[ops[0].reg] = set(regs.get(ops[1].reg) or ())
        elif m == "strb" and len(ops) == 2 and ops[1].type == A.ARM_OP_MEM and ops[1].mem.index == 0:
            src = regs.get(ops[0].reg)
            if src and len(src) >= 4:
                stores[(ops[1].mem.base, ops[1].mem.disp)] = src
        elif ops and ops[0].type == A.ARM_OP_REG and m not in ("str", "strh", "cmp", "cmn", "tst", "push"):
            regs.pop(ops[0].reg, None)
    if not stores:
        return []
    base = {b for b, _d in stores}
    if len(base) != 1:
        return []
    base = base.pop()
    srcs = [d for s in stores.values() for b, d in s if b == base]
    p0, s0 = min(srcs), min(d for _b, d in stores)
    groups = {}
    for (_b, d), src in stores.items():
        j, c = divmod(d - s0, 3)
        px = {(s - p0) // 3 for _b, s in src}
        if {(s - p0) % 3 for _b, s in src} != {c} or max(px) >= pixels:
            return []
        groups.setdefault(j, set()).update(px)
    if sorted(groups) != list(range(len(groups))):
        return []
    return [sorted(groups[j]) for j in range(len(groups))]


def read(elf):
    """The game's own song shows: ``{"table", "rows": [{"row", "request", "period", "frames", "original",
    "remix"}], "pixels", "speakers"}``, or None when the program keeps none (*elf*: a :class:`.lampmap.Elf` or the
    program's bytes). PAD-2150: a 64-bit program's bytes are read by :func:`read_a64`."""
    from . import lampmap as _LM
    if isinstance(elf, (bytes, bytearray, memoryview)):
        if bytes(elf[:5]) == b"\x7fELF\x02":
            return read_a64(elf)
        elf = _LM.Elf(elf)
    table, rows = find_table(elf)
    if table is None:
        return None
    n = len(rows)
    ptrs = [(a, b) for _r, _p, _n, a, b in rows] if all(a and b for _r, _p, _n, a, b in rows) else None
    fns = _builders(elf, table, table + n * ROW)
    for fn in fns:
        if ptrs is None:
            ptrs = _run_init(elf, fn, table, n)
    if ptrs is None:
        return None
    stride = _stride(rows, ptrs)
    if not stride:
        return None
    pixels = stride // 3
    for (_r, _p, frames, _a, _b), pair in zip(rows, ptrs):
        for p in pair:
            if elf.off(p + frames * stride - 1) is None:
                return None
    speakers = []
    for fn in fns:
        speakers = _speaker_groups(elf, fn, pixels)
        if speakers:
            break
    return {"table": table, "pixels": pixels, "speakers": speakers,
            "rows": [{"row": k, "request": r, "period": per, "frames": nf, "original": a, "remix": b}
                     for k, ((r, per, nf, _x, _y), (a, b)) in enumerate(zip(rows, ptrs))]}


# ---- PAD-2150: a Spike 3 program's (64-bit ARM, a PIE) ----
#
# AC/DC Remastered keeps Led Zeppelin's ExpressionLights, 64-bit: rows of 24 bytes ``{u32 period ms, u32 frames, u64
# ORIGINAL frames, u64 REMIX frames}`` (0.87: 22 at 0x89b2b8, row 0 empty, 50 ms a frame), found through a list of
# ``{u16 request, u16 0, s32 row}`` (21 at 0x752390, a request a song). A frame is 96 RGB pixels (the blades, ``CABINET
# L-IN ... n`` / ``R-IN ... n`` being pixel n - 1); each of its 40 speaker lights shows ONE pixel, the u32 list right
# after the ids (``SPEAKER L 1..20`` then ``SPEAKER R 1..20``); the outer strips show none. The two pointers are zero in
# the file: a static constructor fills them, so the one of ``.init_array`` that touches the table is run here.

ROW64 = 24
#: a row as the file has it: the period, the frames, the two pointers zero
_ROW64_RE = re.compile(rb"(?=[\x0a-\x64]\x00\x00\x00..[\x00-\x07]\x00\x00{16})", re.S)


def _rows64_at(prog, off):
    """The 24-byte rows from file offset *off* on: [(period, frames)] (an all-zero row is row 0's, kept as (0, 0))."""
    out = []
    while off + ROW64 <= len(prog.raw):
        per, n, a, b = struct.unpack_from("<IIQQ", prog.raw, off)
        if (per, n, a, b) == (0, 0, 0, 0) and not out:
            out.append((0, 0))
        elif 10 <= per <= 100 and 200 <= n <= 300000 and not a and not b:
            out.append((per, n))
        else:
            break
        off += ROW64
    return out


def _va_of(prog, off):
    for va, foff, fsz in prog.segs:
        if foff <= off < foff + fsz:
            return va + off - foff
    return None


def _find_table64(prog):
    """``(table va, [(period, frames)])``: the first run of three rows or more (an empty row 0 before it counted)."""
    for m in _ROW64_RE.finditer(prog.raw):
        off = m.start()
        if off % 8:
            continue
        head = off - ROW64 if off >= ROW64 and not any(prog.raw[off - ROW64:off]) else off
        rows = _rows64_at(prog, head)
        if sum(1 for p, _n in rows if p) < 3:
            continue
        va = _va_of(prog, head)
        if va is not None:
            return va, rows
    return None, []


def _find_ids(prog, rows):
    """``(va, [(request, row)])`` of the list naming every non-empty row once, or ``(None, [])``."""
    want = sorted(k for k, (p, _n) in enumerate(rows) if p)
    n = len(want)
    one = struct.pack("<i", want[0])
    at = 0
    while True:
        at = prog.raw.find(b"\x00\x00" + one, at + 1)
        if at < 0:
            return None, []
        for k in range(n):                    # the entry naming want[0] may sit anywhere in the list
            start = at - 2 - 8 * k
            if start < 0 or start % 4:
                continue
            got = [struct.unpack_from("<HHi", prog.raw, start + 8 * j) for j in range(n)]
            if all(z == 0 and req for req, z, _r in got) and sorted(r for _q, _z, r in got) == want:
                va = _va_of(prog, start)
                if va is not None:
                    return va, [(req, r) for req, _z, r in got]


def _speaker_map(prog, after, pixels):
    """The pixel each speaker light shows: the run of distinct u32 below *pixels* just after the ids (8 bytes of
    padding at most: the longest such run), or []."""
    o = prog.off(after)
    best = []
    for pad in (0, 4, 8):
        out = []
        q = o + pad
        while q + 4 <= len(prog.raw):
            v = struct.unpack_from("<I", prog.raw, q)[0]
            if v >= pixels or v in out:
                break
            out.append(v)
            q += 4
        if len(out) > len(best):
            best = out
    return best if len(best) >= 4 else []


def _init_array(prog):
    """The static constructors' addresses (``DT_INIT_ARRAY`` / ``DT_INIT_ARRAYSZ``, each slot relocated)."""
    raw = prog.raw
    phoff = struct.unpack_from("<Q", raw, 0x20)[0]
    phentsize, phnum = struct.unpack_from("<HH", raw, 0x36)
    for i in range(phnum):
        t, _f, off, _va, _pa, fsz, _m, _a = struct.unpack_from("<IIQQQQQQ", raw, phoff + i * phentsize)
        if t != 2:                             # PT_DYNAMIC
            continue
        tags = {}
        for q in range(off, off + fsz - 15, 16):
            tag, val = struct.unpack_from("<qQ", raw, q)
            if tag == 0:
                break
            tags[tag] = val
        arr, size = tags.get(25), tags.get(27)
        if arr is None or not size:
            return []
        return [prog.rel[arr + 8 * k] for k in range(size // 8) if arr + 8 * k in prog.rel]
    return []


def _code_refs(prog, lo, hi):
    """The code addresses that make an address in [lo, hi) with ``adrp`` + ``add`` / a load or store."""
    raw = prog.raw
    phoff = struct.unpack_from("<Q", raw, 0x20)[0]
    phentsize, phnum = struct.unpack_from("<HH", raw, 0x36)
    out = []
    page_lo, page_hi = lo & ~0xFFF, hi
    for i in range(phnum):
        t, fl, off, va, _pa, fsz, _m, _a = struct.unpack_from("<IIQQQQQQ", raw, phoff + i * phentsize)
        if t != 1 or not fl & 1:
            continue
        words = memoryview(raw[off:off + fsz - fsz % 4]).cast("I")
        nw = len(words)
        for k in range(nw):
            w = words[k]
            if w & 0x9F000000 != 0x90000000:
                continue
            imm = ((w >> 29) & 3) | (((w >> 5) & 0x7FFFF) << 2)
            if imm & (1 << 20):
                imm -= 1 << 21
            pc = va + 4 * k
            page = (pc & ~0xFFF) + (imm << 12)
            if not page_lo <= page < page_hi:
                continue
            rd = w & 31
            for j in range(k + 1, min(k + 8, nw)):
                w2 = words[j]
                if (w2 >> 5) & 31 != rd:
                    continue
                if w2 & 0xFFC00000 == 0x91000000:
                    a = page + ((w2 >> 10) & 0xFFF)
                elif w2 & 0xFFC00000 in (0xF9400000, 0xF9000000, 0xB9400000, 0xB9000000):
                    a = page + ((w2 >> 10) & 0xFFF) * (8 if w2 & 0x40000000 else 4)
                else:
                    continue
                if lo <= a < hi:
                    out.append(va + 4 * j)
                break
    return out


def _run_init64(prog, fn, table, n, stores=None):
    """Run the constructor at *fn* (calls skipped, each returning 0, the relocations applied); the rows' (original,
    remix) after, or None. *stores*: a list that takes every 2-byte store, (address, value) in order (PAD-2643)."""
    try:
        from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UcError
        from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_X0
    except ImportError:
        return None
    raw = prog.raw
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    phoff = struct.unpack_from("<Q", raw, 0x20)[0]
    phentsize, phnum = struct.unpack_from("<HH", raw, 0x36)
    mapped = []
    for i in range(phnum):
        t, _f, off, va, _pa, fsz, msz, _a = struct.unpack_from("<IIQQQQQQ", raw, phoff + i * phentsize)
        if t != 1:
            continue
        lo, hi = va & ~0xFFF, (va + msz + 0xFFF) & ~0xFFF
        for mlo, mhi in mapped:                # two segments may share a page
            if lo < mhi and hi > mlo:
                lo = max(lo, mhi)
        if hi > lo:
            mu.mem_map(lo, hi - lo)
            mapped.append((lo, hi))
        mu.mem_write(va, raw[off:off + fsz])
    for slot, value in prog.rel.items():
        try:
            mu.mem_write(slot, struct.pack("<Q", value & 0xFFFFFFFFFFFFFFFF))
        except UcError:
            pass
    stack, stop = 0x7F000000000, 0x7F100000000
    mu.mem_map(stack, 0x100000)
    mu.mem_map(stop, 0x1000)
    mu.reg_write(UC_ARM64_REG_SP, stack + 0xF0000)
    mu.reg_write(UC_ARM64_REG_LR, stop)
    steps = [0]

    def on_code(uc, addr, _size, _u):
        steps[0] += 1
        if addr == stop or steps[0] > 400000:
            uc.emu_stop()
            return
        ins = struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]
        if (ins & 0xFC000000) == 0x94000000 or (ins & 0xFFFFFC1F) == 0xD63F0000:      # bl / blr
            uc.reg_write(UC_ARM64_REG_X0, 0)
            uc.reg_write(UC_ARM64_REG_PC, addr + 4)

    mu.hook_add(UC_HOOK_CODE, on_code)
    if stores is not None:
        mu.hook_add(UC_HOOK_MEM_WRITE,
                    lambda _uc, _acc, a, size, v, _u: stores.append((a, v & 0xFFFF)) if size == 2 else None)
    try:
        mu.emu_start(fn, stop)
    except UcError:
        pass
    got = bytes(mu.mem_read(table, n * ROW64))
    return [struct.unpack_from("<QQ", got, k * ROW64 + 8) for k in range(n)]


def read_a64(raw):
    """A 64-bit program's song shows (*raw*: its bytes, or a :class:`.spike3_requests.Program`): :func:`read`'s
    shape with ``"arch": "a64"`` and ``"ids"`` / ``"n_ids"`` (AC/DC Remastered's request list) or ``"reqs"``
    (Fallout's requests in row order, :func:`_read_rows_a64`), or None when it keeps none."""
    from .spike3_requests import Program
    prog = raw if isinstance(raw, Program) else Program(bytes(raw))
    return _read_listed_a64(prog) or _read_rows_a64(prog)


def _read_listed_a64(prog):
    """AC/DC Remastered's layout: the rows found through the list of requests beside them."""
    table, rows = _find_table64(prog)
    if table is None:
        return None
    ids, pairs = _find_ids(prog, rows)
    if ids is None:
        return None
    n = len(rows)
    ctors = sorted(set(_init_array(prog)))
    ptrs = None
    for ref in _code_refs(prog, table, table + n * ROW64):
        fn = max((c for c in ctors if c <= ref), default=None)
        if fn is None:
            continue
        got = _run_init64(prog, fn, table, n)
        if got and all(a and b for k, (a, b) in enumerate(got) if rows[k][0]):
            ptrs = got
            break
    if ptrs is None:
        return None
    full = [(rows[k][1], ptrs[k]) for k in range(n) if rows[k][0]]
    stride = _stride([(0, 0, nf, 0, 0) for nf, _p in full], [p for _n, p in full])
    if not stride:
        return None
    pixels = stride // 3
    for nf, pair in full:
        for p in pair:
            if prog.off(p + nf * stride - 1) is None:
                return None
    speakers = [[p] for p in _speaker_map(prog, ids + 8 * len(pairs), pixels)]
    return {"arch": "a64", "table": table, "ids": ids, "n_ids": len(pairs), "pixels": pixels, "speakers": speakers,
            "rows": [{"row": k, "table_row": r, "request": req, "period": rows[r][0], "frames": rows[r][1],
                      "original": ptrs[r][0], "remix": ptrs[r][1]} for k, (req, r) in enumerate(pairs)]}


# ---- PAD-2643: Fallout's ----
#
# Fallout keeps a show for each of seven songs, one set only (no Remix), in rows of 24 bytes ``{u32 period ms, u32
# frames, u64 A, u64 B}`` (LE 0.82 and 0.83: 7 at 0x195aed8, 25 ms a frame) whose pointers the FILE carries, as
# relocations. Its painter plays B when a row has it: a frame of 184 RGB pixels, cabinet light n being pixel n - 1 (the
# outer strips 97..144 have pixels of their own) and pixels 144..183 the 40 speaker lights, in an order of their own
# (_WIDE_SPK). A alone (LE 0.81's first
# five rows) is a frame of the 144 cabinet pixels, each speaker pixel the average of two of them. The request each row
# belongs to is in no list: a static constructor builds ``{u16 request, vector of rows}`` elements of 32 bytes from
# immediates, one a row and in the rows' order, so it is run here and its stores are read.

WIDE_PX = 184
CAB_PX = 144
REQ_STEP = 0x20
#: the frame pixel of each speaker light, L 1..L 20 then R 1..R 20: a side's bottom ring (1..12), then its top
#: one (13..20), each run the other way round than the lights are numbered. Measured on the emulator (LE 0.83, the
#: game's own painting; the song of request 0x67 lights every one apart).
_WIDE_SPK = [144 + (9 - k) % 12 for k in range(12)] + [168 + (6 - k) % 8 for k in range(8)] + \
            [156 + (9 - k) % 12 for k in range(12)] + [176 + (6 - k) % 8 for k in range(8)]
#: the two cabinet pixels speaker pixel 144 + k averages in a frame of the cabinet's pixels alone (the painter's own sums)
_NARROW_SPK = [(k, 47 - k) for k in range(20)] + [(95 + k, 48 - k) for k in range(20)]


def _find_rows64(prog):
    """``[(table va, [(period, frames, A, B)])]``: each run of three rows or more whose pointers are relocated and
    whose frames lie in the file."""
    def row(va):
        o = prog.off(va)
        if o is None or o + ROW64 > len(prog.raw):
            return None
        per, n = struct.unpack_from("<II", prog.raw, o)
        a, b = prog.rel.get(va + 8, 0), prog.rel.get(va + 16, 0)
        if not (10 <= per <= 100 and 100 <= n <= 300000 and (a or b)):
            return None
        for p, px in ((a, CAB_PX), (b, WIDE_PX)):
            if p and (prog.off(p) is None or prog.off(p + n * px * 3 - 1) is None):
                return None
        return per, n, a, b

    out, done = [], set()
    for slot in sorted(prog.rel):
        for va in (slot - 8, slot - 16):
            if va in done:
                continue
            rows, at = [], va
            while at not in done:
                r = row(at)
                if r is None:
                    break
                done.add(at)
                rows.append(r)
                at += ROW64
            if len(rows) >= 3:
                out.append((va, rows))
    return out


def _built_requests(prog, table, n):
    """The song request of each of the *n* rows at *table*, off the constructor that builds the game's list of them:
    its 2-byte stores, one every :data:`REQ_STEP` bytes; [] when they are not exactly one a row."""
    ctors = sorted(set(_init_array(prog)))
    fns = []
    for ref in _code_refs(prog, table, table + n * ROW64):
        fn = max((c for c in ctors if c <= ref), default=None)
        if fn is not None and fn not in fns:
            fns.append(fn)
    for fn in fns:
        stores = []
        if _run_init64(prog, fn, table, n, stores) is None:
            return []
        put = {a: v for a, v in stores if v}
        for a in sorted(put):
            if a - REQ_STEP in put:
                continue
            got = []
            while a in put:
                got.append(put[a])
                a += REQ_STEP
            if len(got) == n and len(set(got)) == n:
                return got
    return []


def _read_rows_a64(prog):
    """Fallout's layout (above): :func:`read`'s shape with ``"reqs"``, the requests in row order; no Remix."""
    for table, rows in _find_rows64(prog):
        reqs = _built_requests(prog, table, len(rows))
        if reqs:
            return {"arch": "a64", "table": table, "reqs": reqs, "sets": ["original"], "pixels": WIDE_PX,
                    "speakers": [[p] for p in _WIDE_SPK],
                    "rows": [{"row": k, "request": req, "period": per, "frames": n, "original": b or a, "remix": 0,
                              "narrow": not b} for k, (req, (per, n, a, b)) in enumerate(zip(reqs, rows))]}
    return None


def _widened(raw):
    """Frames of the cabinet's pixels alone, with the speaker lights the painter works out put after them."""
    out = bytearray()
    for o in range(0, len(raw), CAB_PX * 3):
        fr = raw[o:o + CAB_PX * 3]
        out += fr
        for i, j in _NARROW_SPK:
            out += bytes((fr[3 * i + c] + fr[3 * j + c]) >> 1 for c in range(3))
    return bytes(out)


def sets_of(stock):
    """The sets of shows the game has: Original and Remix, or Fallout's one."""
    return list((stock or {}).get("sets") or SETS)


def frames(elf, stock, row, which="original"):
    """The frames of *row*'s show in set *which*: bytes, ``frames * pixels * 3`` of them (R, G, B a pixel)."""
    from . import lampmap as _LM
    r = stock["rows"][row]
    # parity: dispatch, Spike 3 reads show frames with its own program reader
    if stock.get("arch") == "a64":           # PAD-2150
        from .spike3_requests import Program
        prog = elf if isinstance(elf, Program) else Program(bytes(elf))
        o = prog.off(r[which if which in sets_of(stock) else "original"])
        if r.get("narrow"):                  # PAD-2643
            return _widened(prog.raw[o:o + r["frames"] * CAB_PX * 3])
        return prog.raw[o:o + r["frames"] * stock["pixels"] * 3]
    if isinstance(elf, (bytes, bytearray, memoryview)):
        elf = _LM.Elf(elf)
    o = elf.off(r[which if which in SETS else "original"])
    return elf.b[o:o + r["frames"] * stock["pixels"] * 3]


def speaker_colour(frame, group):
    """A speaker light's (R, G, B) for one frame (bytes), as the game averages its blade pixels."""
    sh = max(0, len(group).bit_length() - 1)
    return tuple(sum(frame[3 * i + c] for i in group) >> sh for c in range(3))


def songs(stock):
    """The game's shows a song at a time: ``[{"req", "period", "frames", "ms"}]``, one for each pair of frames (Led
    Zeppelin plays each song by two requests over the same frames: the first is kept)."""
    out, seen = [], set()
    for r in (stock or {}).get("rows", ()):
        key = (r["original"], r["remix"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"req": r["request"], "period": r["period"], "frames": r["frames"],
                    "ms": r["period"] * r["frames"]})
    return out


def request_slots(card, requests, log=None):
    """``{request: slot}``: the sound slot (record) each song request of *card* plays first, off its request table
    and play tables (reads the card's program and sound bank: seconds). A request it cannot place is left out."""
    import shutil
    import tempfile
    from . import engine as E
    from .mode_write import request_sids
    log = log or (lambda *a: None)
    work = pad_temp.mkdtemp(prefix="pad_cabstock_")
    try:
        parts = E._linux_partitions(card)
        with open(E._lp(card), "rb") as disk_f:
            gr, img, _r, _fw, _img = E._extract_inputs(disk_f, parts, work, log)
            params = E._params_for(gr, img, log, None)
            sites = E._card_descriptor_sites(gr, img, log, card_key=E._card_sites_key(disk_f, gr, img))
            plays = E._sound_id_plays(params, sites, E._desc_key_mask(params, sites))
        with open(gr, "rb") as f:
            elf = f.read()
        with open(img, "rb") as f:
            head = f.read(1 << 16)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    out = {}
    for req in requests:
        for sid in request_sids(elf, head, req):
            idxs = plays.get(sid) or []
            if idxs and idxs[0] is not None:
                out[req] = idxs[0]
                break
    return out


def request_slots_a64(card, requests, log=None):
    """PAD-2150: :func:`request_slots` for a Spike 3 card: the record each song request plays first, off the
    program's request lists and ``image.bin`` / the music banks' descriptors (never the sound bodies)."""
    import os
    from . import mode_write as MW, spike3_card, spike3_modes as S3M, spike3_requests as S3R
    from .ext4 import Ext4Reader
    from .info import container_counts
    out = {}
    vol = spike3_card.open_games(card)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        _state, target = S3M.card_state(reader)
        node = S3M.game_program(reader, target) if target else None
        if node is None:
            return out
        game_dir = os.path.dirname(target)

        def look(name):
            return MW.lookup(reader, "%s/%s" % (game_dir, name) if game_dir else name)
        img = look("image.bin")
        if img is None:
            return out
        imgf = S3M._NodeFile(reader, img)
        lists = S3R.request_table(S3R.Program(bytes(reader.read_file_bytes(node))),
                                  container_counts(imgf.read(0x100))[0]) or []
        want = {req: list(lists[req]) for req in requests if 0 <= req < len(lists)}
        banks = {}
        for sids in want.values():
            for sid in sids:
                nn = sid >> 16
                if nn and nn not in banks:
                    bn = look("image-sc%02d.bin" % nn)
                    if bn is not None:
                        banks[nn] = S3M._NodeFile(reader, bn)
        plays = S3R.song_plays(imgf, banks)
        for req, sids in want.items():
            for sid in sids:
                idxs = plays.get(sid) or []
                if idxs and idxs[0] is not None:
                    out[req] = idxs[0]
                    break
    finally:
        vol.close()
    return out


def pixel_of(name, pixels=0):
    """The frame pixel a cabinet light shows (blade n: n - 1), ``("speaker", n - 1)`` for a speaker light, or None.
    *pixels*: a frame's (Fallout's 184 hold the outer strips too)."""
    from .lampmap import cabinet_role
    got = cabinet_role(name)
    if got is None:
        return None
    from .lampmap import cabinet_strip
    role, side, num = got
    if role == "blade":
        # PAD-2150: a Spike 3 cabinet's inner strips are the frame's pixels; its outer strips are in no frame, the
        # game copies inner pixels onto them (AC/DC Remastered's rig run: L-OUT 97..120 shows pixels 0..23, R-OUT
        # 121..144 pixels 95 down to 72), as the runtime's cab_src_of
        if cabinet_strip(name) == "OUT" and pixels < CAB_PX:
            if side == "L" and 97 <= num <= 120:
                return ("blade", num - 97)
            if side == "R" and 121 <= num <= 144:
                return ("blade", 216 - num)
            return None
        return ("blade", num - 1)
    if side == "R" and (name or "").startswith("SPEAKER R "):
        return ("speaker", num - 1 + SPIKE3_LEFT_SPEAKERS)      # PAD-2150: the left ring's first
    return ("speaker", num - 1)


def bake(data, pixels, speakers, lights):
    """PAD-2683: a show's frames (*data*, :func:`frames`) as this cabinet's lights show them: a list of one bytes object a
    frame, R, G, B for each of *lights* ({name}) in their order. The same colors as the runtime's cab_game_colour and the
    page's gameColour give; a light the show does not reach is dark."""
    size = pixels * 3
    n = len(data) // size if size else 0
    data = bytes(data[:n * size])
    row = len(lights) * 3
    out = bytearray(n * row)
    for k, light in enumerate(lights):
        at = pixel_of(light.get("name"), pixels)
        if at is None:
            continue
        kind, i = at
        if kind == "blade":
            if not 0 <= i < pixels:
                continue
            for c in range(3):
                out[k * 3 + c::row] = data[i * 3 + c::size]
            continue
        group = speakers[i] if 0 <= i < len(speakers or ()) else ()
        if not group:
            continue
        for c in range(3):
            cols = [data[p * 3 + c::size] for p in group]
            out[k * 3 + c::row] = cols[0] if len(cols) == 1 else bytes(sum(v) // len(cols) for v in zip(*cols))
    return [bytes(out[f * row:(f + 1) * row]) for f in range(n)]


#: PAD-2150: AC/DC Remastered's speaker lights in its frames: the left ring's 20 (SPEAKER L 1..20), then the right's
#: (the runtime counts the port's SPEAKER L lights for the same)
SPIKE3_LEFT_SPEAKERS = 20
