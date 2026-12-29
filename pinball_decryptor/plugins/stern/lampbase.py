"""Where a Spike 2 build keeps its base lights (PAD-2609).

The game mixes its lights bottom to top: first one BASE slot per light, always there, then the slots of every lamp
layer in its list (port ``lamp_layers``). A light no layer holds shows its base slot. The
runtime reads what the game shows on an insert, so it needs both.

Two lines, read out of each build's own program (never a recipe's):

* ``data lamp_base``        the global holding the pointer to the base slots (40 bytes a light, as a layer's are)
* ``data lamp_base_blink``  the flag that turns blinking base slots (their +0x21 set) on and off together. Early
                            builds ask a function instead; they get no line, and such a slot reads as lit

The way there: the routine that mixes the lights is the caller of the getter of the layer list's head.
"""
from . import portgen

NAMES = ("lamp_base", "lamp_base_blink")
_SPAN = 220             # instructions of the mixing routine read


def _getters(elf, heads):
    """the functions that only return the active list's head: load the heads' address, ``ldr r0, [r, #4]``, ``bx lr``"""
    out = []
    for kind, i, j in portgen.refs_to(elf, heads):
        k = (j if kind == "movw" else i) + 1
        if k + 1 < len(elf.words) and elf.words[k] & 0xFFF0FFFF == 0xE5900004 and elf.words[k + 1] == 0xE12FFF1E:
            out.append(elf.va(i))
    return out


def _walk(elf, start):
    """(the globals the routine loads, {instruction: its registers' known constants})"""
    W, reg, loads, at = elf.words, {}, [], {}
    for i in range(start, min(start + _SPAN, len(W))):
        w = W[i]
        at[i] = dict(reg)
        rd, rn, imm = w >> 12 & 15, w >> 16 & 15, w & 0xFFF
        if w & 0x0FF00000 == 0x03000000:                                    # movw
            reg[rd] = portgen.movw_imm(w)
        elif w & 0x0FF00000 == 0x03400000:                                  # movt
            reg[rd] = reg.get(rd, 0) & 0xFFFF | portgen.movw_imm(w) << 16
        elif w & 0x0FFF0000 == 0x059F0000:                                  # ldr rd, [pc, #n]
            reg[rd] = elf.word(elf.va(i) + 8 + imm)
        elif w & 0x0FF00000 == 0x05900000:                                  # ldr rd, [rn, #n]
            if reg.get(rn):
                loads.append(reg[rn] + imm)
            reg.pop(rd, None)
        elif w & 0x0F000000 == 0x0B000000:                                  # bl
            for r in (0, 1, 2, 3, 12, 14):
                reg.pop(r, None)
        elif w & 0x0C000000 == 0 or w & 0x0C100000 == 0x04100000:           # any other result
            reg.pop(rd, None)
    return loads, at


def _blink(elf, at, base):
    """the flag a blinking slot (``ldrb r, [slot, #0x21]``, ``cmp``, ``bne``) is tested against, or None"""
    W = elf.words
    for i in at:
        if W[i] & 0x0FF00FFF != 0x05D00021:
            continue
        for j in range(i + 1, i + 6):
            if W[j] & 0xFF000000 == 0x1A000000:
                to = j + 2 + ((W[j] & 0xFFFFFF ^ 0x800000) - 0x800000)
                for k in range(to, to + 3):
                    known = at.get(k, {}).get(W[k] >> 16 & 15) if W[k] & 0x0FF00000 == 0x05900000 else None
                    if known and base < known + (W[k] & 0xFFF) < base + 0x1000:
                        return known + (W[k] & 0xFFF)
                break
    return None


def find(elf, heads, count):
    """``(base, blink)`` for the program whose ``lamp_layers`` is *heads* and ``light_count`` *count*; ``(None, None)``
    when the way there is not exactly the one above."""
    starts = {portgen.func_start(elf, i) for g in _getters(elf, heads) for i in portgen.bl_callers(elf, g)} - {None}
    if len(starts) != 1:
        return None, None
    loads, at = _walk(elf, starts.pop())
    # the record's first word is the base slots, and its second or third (by build) the mixed result; the light count,
    # loaded here too, can sit right before the record (Godzilla LE 1.17)
    have = set(loads) - {count}
    base = min((a for a in have if a + 4 in have or a + 8 in have), default=None)
    if base is None:
        return None, None
    return base, _blink(elf, at, base)


def lines(elf, heads, count):
    """the port lines of *elf*, or a comment saying there are none"""
    return lines_of(*find(elf, heads, count))


def lines_of(base, blink):
    """the port lines of these two addresses (:func:`find`'s, or a Spike 3 program's: s3port.lamp_base, PAD-2635)"""
    if base is None:
        return ["# data lamp_base            NOT PLACED: the routine that mixes the lights was not found"]
    out = ["#   lamp_base: the base slots, under every lamp layer (lampbase.py, from this build's own program)",
           "data lamp_base              0x%08x" % base]
    if blink:
        out.append("data lamp_base_blink        0x%08x" % blink)
    return out
