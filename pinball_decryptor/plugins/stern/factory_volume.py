"""The volume a Spike 2 machine actually comes up at — which is NOT the
``AD_SOUND_MASTER_VOLUME_SETTING`` compiled default.

A tester reported three times that staging Master Volume = 24 still left his
machine's first-boot Guided Setup showing 30.  The firmware says why.  Its
master-volume getter is::

    mov  r0, #17                 ; AD_SOUND_MASTER_VOLUME_SETTING
    bl   get_adjustment          ; stored value, or the compiled default
    uxtb r4, r0
    cmp  r4, #0x3f               ; 63
    bls  done                    ; <= 63 -> use it
    movw r3, #...  / movt r3, #...
    ldrb r4, [r3]                ; else: the title's built-in volume
    bl   set_master_volume       ; ...and store THAT

and the operator menu's "reset the volumes" step reads the same byte and writes
it straight into the master volume.  Two consequences:

* Stern ships the compiled default as **64 on every one of the 34 vendor cards
  checked**, and 64 is one past the 63 the getter accepts — so the shipped
  default never survives, and a fresh machine always lands on the built-in
  byte instead (30 on Led Zeppelin, 10 on Godzilla and Jaws, 24 on John Wick,
  13 on Deadpool...).  That 30 is the number the tester kept seeing.
* Patching only the compiled default therefore fixes the first boot but not a
  later factory reset, which re-reads the byte.

So a "default master volume" that means anything has to move both, which is
what :func:`patched_bytes` does (the compiled default is
:mod:`.adjustments`' job).

Finding the byte is generic — no per-title addresses.  The adjustment id comes
from the title's own name table, the ``cmp #63`` and the ``ldrb`` off a
``movw``/``movt`` pair are the getter's shape, and the hunt **refuses to guess**
(:func:`find` returns ``None`` unless exactly one candidate matches and its
current value is a plausible volume), on the same reasoning as
:mod:`.menu_visibility`: writing a wrong byte into the game program is worse
than leaving the volume alone.

SPIKE 3 (PAD-2154).  The 64-bit program has the same getter and the same
byte (all nine Spike 3 titles ship the compiled default as 64 too)::

    mov  w0, #16                 ; AD_SOUND_MASTER_VOLUME_SETTING
    bl   get_adjustment
    and  w19, w0, #0xff
    cmp  w19, #0x3f
    b.hi fallback                ; > 63 -> the built-in byte
    ...
  fallback:
    adrp x1, <page> ; ldr x1, [x1, #<slot>]   ; a pointer filled at load time
    ldrb w19, [x1]

so :func:`find` reads either kind of program; the pointer is the
``R_AARCH64_RELATIVE`` relocation at ``<page> + <slot>``.
"""
import re
import struct

# The adjustment whose compiled default this byte overrules.
ADJUSTMENT = "AD_SOUND_MASTER_VOLUME_SETTING"
# The getter clamps to 0..63; the setter does the same on the way in, so this
# is the whole usable range of a Spike 2 master volume.
MAX_VOLUME = 0x3f

_MOV_R0_IMM = 0xE3A00000        # mov r0, #imm8
_CMP_IMM_MASK = 0xFFF00FFF      # cmp rN, #imm8, any rN
_CMP_63 = 0xE350003F            # cmp rN, #0x3f
_MOVW = 0x03000000
_MOVT = 0x03400000
_LDRB_MASK = 0x0FF00000
_LDRB = 0x05D00000              # ldrb rD, [rN, #imm12]

# How far past the `mov r0, #id` / `cmp` the rest of the shape may sit.  The
# compiler schedules a couple of unrelated instructions in between on some
# builds, but never more than a handful.
_CMP_WINDOW = 8
_LOAD_WINDOW = 10


def _u32s(data, off, count):
    return memoryview(data)[off:off + count * 4].cast("I")


def find(table):
    """Locate the title's built-in master volume.

    Returns ``{"va", "offset", "value"}`` — the address in the game ELF, its
    file offset, and the volume the machine will come up at — or ``None`` when
    this build doesn't match the known shape (an unfamiliar firmware, or more
    than one candidate).  *table* is an
    :class:`~.adjustments.AdjustmentTable`; its ``data`` is the ELF searched.
    """
    vol_id = table.by_name.get(ADJUSTMENT)
    data = table.data
    if len(data) > 5 and data[4] == 2:     # Spike 3's 64-bit program
        return _find64(data, vol_id) if vol_id is not None else None
    if vol_id is None or vol_id > 0xff:
        # >255 can't be a bare `mov r0, #imm8`, so the shape below can't be
        # matched -- no title has needed it, and guessing at the alternative
        # encodings would be guessing.
        return None
    po, _pv, fsz = table._loads[0]
    end = po + (fsz & ~3)
    pattern = struct.pack("<I", _MOV_R0_IMM | vol_id)
    hits = []
    for m in re.finditer(re.escape(pattern), data[po:end]):
        off = po + m.start()
        if off % 4:
            continue                       # inside some other instruction
        spot = _match(table, data, off, end)
        if spot is not None and spot not in hits:
            hits.append(spot)
    if len(hits) != 1:                     # nothing, or ambiguous: refuse
        return None
    return hits[0]


# AArch64 encodings the 64-bit getter is made of
_A64_MOVZ_W0 = 0x52800000       # mov w0, #imm16
_A64_CMP_63 = 0x7100FC1F        # cmp wN, #0x3f (wN at bits 5-9)
_A64_BHI = 0x54000008           # b.hi <imm19>
_A64_ADRP = 0x90000000
_A64_LDR_X = 0xF9400000         # ldr xT, [xN, #imm12 * 8]
_A64_LDRB = 0x39400000          # ldrb wT, [xN, #imm12]


def _find64(data, vol_id):
    """:func:`find` on a Spike 3 (AArch64) program: every ``mov w0, #id`` whose call's result is
    checked with ``cmp #0x3f`` and ``b.hi``, followed to the ``adrp``/``ldr``/``ldrb`` that
    loads the built-in byte.  Exactly one byte, or None."""
    if not 0 < vol_id < 0x10000:
        return None
    from .stock_scan64 import Program64
    prog = Program64(data)
    w = prog.tw
    import numpy as np
    want = _A64_MOVZ_W0 | (vol_id << 5)
    hits = []
    for i in np.nonzero(w == want)[0].tolist():
        seq = w[i + 1:i + 1 + _CMP_WINDOW].tolist()
        try:
            k = next(j for j, x in enumerate(seq) if (x & 0xFC000000) == 0x94000000)   # bl
        except StopIteration:
            continue
        for j in range(k + 1, len(seq)):
            if (seq[j] & 0xFFFFFC1F) != _A64_CMP_63:
                continue
            for m in range(j + 1, min(j + 4, len(seq))):
                if (seq[m] & 0xFF00001F) == _A64_BHI:
                    off = (seq[m] >> 5) & 0x7FFFF
                    if off & 0x40000:
                        off -= 1 << 19
                    tgt = prog.tlo + 4 * (i + 1 + m) + 4 * off
                    spot = _tail64(prog, tgt, data)
                    if spot is not None and spot not in hits:
                        hits.append(spot)
                    break
            break
    return hits[0] if len(hits) == 1 else None


def _tail64(prog, va, data):
    """The built-in byte the ``adrp``/``ldr``/``ldrb`` run at *va* loads, as a spot."""
    page = {}
    slot = {}
    for k in range(_LOAD_WINDOW):
        x = prog.word(va + 4 * k)
        if x is None:
            return None
        if (x & 0x9F000000) == _A64_ADRP:
            immlo, immhi = (x >> 29) & 3, (x >> 5) & 0x7FFFF
            imm = (immhi << 2) | immlo
            if imm & (1 << 20):
                imm -= 1 << 21
            page[x & 31] = ((va + 4 * k) & ~0xFFF) + (imm << 12)
        elif (x & 0xFFC00000) == _A64_LDR_X and ((x >> 5) & 31) in page:
            addr = page[(x >> 5) & 31] + ((x >> 10) & 0xFFF) * 8
            slot[x & 31] = prog.ptr(addr)
        elif (x & 0xFFC00000) == _A64_LDRB and ((x >> 10) & 0xFFF) == 0 \
                and slot.get((x >> 5) & 31):
            addr = slot[(x >> 5) & 31]
            if prog.in_text(addr) or not prog.writable_file(addr):
                return None                # not the data byte
            off = prog.va2off(addr)
            if off is None or data[off] > MAX_VOLUME:
                return None
            return {"va": addr, "offset": off, "value": data[off]}
    return None


def _match(table, data, off, end):
    """The ``cmp #63`` + ``ldrb`` tail of the getter starting at *off*, as a
    ``{"va", "offset", "value"}`` spot, or ``None``."""
    words = _u32s(data, off, min(_CMP_WINDOW + _LOAD_WINDOW + 1,
                                 (end - off) // 4))
    for i in range(1, min(_CMP_WINDOW + 1, len(words))):
        if (words[i] & _CMP_IMM_MASK) != _CMP_63:
            continue
        pend = {}
        for j in range(i + 1, min(i + 1 + _LOAD_WINDOW, len(words))):
            w = words[j]
            op = w & 0x0FF00000
            rd = (w >> 12) & 0xf
            if op == _MOVW:
                pend[rd] = ((w >> 4) & 0xf000) | (w & 0xfff)
            elif op == _MOVT and rd in pend:
                pend[rd] = ((((w >> 4) & 0xf000) | (w & 0xfff)) << 16) \
                    | pend[rd]
            elif op == _LDRB and (w & 0xfff) == 0:
                addr = pend.get((w >> 16) & 0xf)
                if addr is not None:
                    return _spot(table, addr)
        return None                        # right cmp, wrong tail
    return None


def _spot(table, addr):
    """Validate *addr* as the built-in volume byte and describe it."""
    off = table._off(addr)
    if off is None:
        return None
    loads = table._loads
    if len(loads) > 1:
        po, _pv, fsz = loads[0]
        if po <= off < po + fsz:
            return None                    # in the code segment: not data
    value = table.data[off]
    if value > MAX_VOLUME:
        return None                        # not a volume this firmware accepts
    return {"va": addr, "offset": off, "value": value}


def patched_bytes(elf_bytes, spot, value):
    """*elf_bytes* with the built-in volume at *spot* set to *value*.

    One byte, so the card's ``.sidx`` refresh and every other patch are
    unaffected.  Raises ``ValueError`` outside 0..63 — the firmware would
    reject anything else and fall back to what it shipped with.
    """
    value = int(value)
    if not 0 <= value <= MAX_VOLUME:
        raise ValueError("master volume %d out of range [0, %d]"
                         % (value, MAX_VOLUME))
    buf = bytearray(elf_bytes)
    buf[spot["offset"]] = value
    return bytes(buf)
