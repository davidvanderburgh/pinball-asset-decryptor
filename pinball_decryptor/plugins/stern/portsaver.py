"""Port lines for the game's own ball save, read from the game's own code (PAD-2743, MODE_SDK.md "A ball save").

Every Spike 2 and Spike 3 framework serves through one routine (``site multiball_serve``) and keeps the save in the
record that routine loads: +0 the countdown in ticks (62 a second), +4 the grace after it. The routine starts a process
that lives while either is left, or while balls are still to be served. For each ball it gives back, that process arms
the auto plunger if the game's own flag says so:

    Spike 2   bl <arm>          arm: push {r3, lr} ; the record ; is there a plunger ; mov r0, #flag ; bl <test> ; ...
    Spike 3   mov w0, #flag ; bl <test> ; tbz w0, #0 ; adrp x1 ; mov w2, #0x1f80 ...     (the same, written in place)

  data  multiball_record      the record
  site  ball_save_serve       that one call. A mode's save counts the balls given back there, and keeps the launch from
                              the ball when the player is to launch it (an answer of 0 is "do not launch")
  value ball_save_launch_flag the flag it asks for

Godzilla LE 1.17: record 0x7b8750, the process 0x3e544c, its call 0x3e58ac of 0x3e308c, flag 14. Read-only (bytes in,
lines out).
"""
import struct

from ...core.lazy_import import lazy_module

np = lazy_module("numpy")          # loaded on first use: the Modes tab's files are imported at startup (PAD-797)

RECORD, SITE, FLAG = "multiball_record", "ball_save_serve", "ball_save_launch_flag"
#: how many words of the process are looked through for its call
SPAN = 0x300


def _imm(w):
    return ((w >> 4) & 0xF000) | (w & 0xFFF)


def _pair(a, i, reg):
    """The address ``movw reg ; movt reg`` at *i* loads, or None."""
    if i + 1 < len(a) and a[i] & 0xFFF0F000 == 0xE3000000 | reg << 12 and a[i + 1] & 0xFFF0F000 == 0xE3400000 | reg << 12:
        return _imm(a[i + 1]) << 16 | _imm(a[i])
    return None


def _bl(a, i, tva):
    t = a[i] & 0xFFFFFF
    return tva + 4 * i + 8 + 4 * (t - ((t & 0x800000) << 1))


def find(e):
    """``(record, call, flag)`` or ``(None, why)`` for a parsed Spike 2 program (:class:`.portgen.Elf`)."""
    arr, tva = e.arr, e.tva
    # ldrh r4, [r5, #trough] ; cmp r4, #0 ; beq ; ldrh r4, [r5, #plunger], the record's address loaded just before
    hits = np.flatnonzero((arr & 0xFFFFF0F0) == 0xE1D540B0)
    got = []
    for i in hits.tolist():
        a = [int(w) for w in arr[i - 2:i + 70]]
        rec = _pair(a, 0, 5)
        if rec is None or a[3] != 0xE3540000 or a[4] >> 24 != 0x0A or a[5] & 0xFFFFF0F0 != 0xE1D540B0:
            continue
        for j in range(6, len(a) - 2):
            proc = _pair(a, j, 1)
            if proc is not None and 0xE3A02D7E in a[j:j + 4]:
                got.append((rec, proc))
                break
    if len(set(got)) != 1:
        return None, "the serve was not found (%d)" % len(set(got))
    rec, proc = got[0]
    p = (proc - tva) // 4
    calls = []
    for i in range(p, min(p + SPAN, len(arr) - 1)):
        if int(arr[i]) >> 24 != 0xEB:
            continue
        t = (_bl([int(arr[i])], 0, tva + 4 * i) - tva) // 4
        if not 0 <= t < len(arr) - 16:
            continue
        b = [int(w) for w in arr[t:t + 16]]
        if b[0] == 0xE92D4008 and _pair(b, 1, 3) == rec and b[6] & 0xFFFFFF00 == 0xE3A00000 and 0xE3A02D7E in b:
            calls.append((tva + 4 * i, b[6] & 0xFF))
    if len(calls) != 1:
        return None, "the save's launch was not found (%d)" % len(calls)
    return (rec,) + calls[0], ""


def _adrp_add(a, i, pc, reg):
    """The address ``adrp reg ; add x, reg, #offset`` loads, the adrp at *i* and the add within three words of it."""
    w = a[i]
    if w & 0x9F00001F != 0x90000000 | reg:
        return None
    imm = ((w >> 5) & 0x7FFFF) << 2 | (w >> 29) & 3
    page = (pc & ~0xFFF) + ((imm - ((imm & 0x100000) << 1)) << 12)
    for x in a[i + 1:i + 4]:
        if x & 0xFFC003E0 == 0x91000000 | reg << 5:
            return page + ((x >> 10) & 0xFFF)
    return None


def find_a64(e):
    """:func:`find` for a parsed Spike 3 program (:class:`.screen_time._Elf64`)."""
    arr, tva = e.arr, e.tva
    # ldrh w6, [x21, #trough] ; mov w19, #0 ; cbz w6 ; ldrh w7, [x21, #plunger] ; cbz w7
    at = np.flatnonzero((arr[:-5] & 0xFFC003FF) == 0x794002A6)
    at = at[(arr[at + 1] == 0x52800013) & ((arr[at + 3] & 0xFFC003FF) == 0x794002A7)]
    got = set()
    for i in at.tolist():
        a = [int(w) for w in arr[i - 2:i + 80]]
        rec = _adrp_add(a, 0, tva + 4 * (i - 2), 20)
        if rec is None:
            continue
        for j in range(3, len(a) - 4):
            proc = _adrp_add(a, j, tva + 4 * (i - 2 + j), 1)
            if proc is not None and 0x5283F002 in a[j:j + 4]:            # mov w2, #0x1f80
                got.add((rec, proc))
                break
    if len(got) != 1:
        return None, "the serve was not found (%d)" % len(got)
    rec, proc = got.pop()
    p = (proc - tva) // 4
    calls = []
    for i in range(p, min(p + SPAN, len(arr) - 8)):
        a = [int(w) for w in arr[i:i + 8]]
        if (a[0] & 0xFFE0001F == 0x52800000 and a[1] & 0xFC000000 == 0x94000000 and a[2] & 0xFFF8001F == 0x36000000
                and a[3] & 0x9F00001F == 0x90000001 and 0x5283F002 in a[3:7]):
            calls.append((tva + 4 * (i + 1), (a[0] >> 5) & 0xFFFF))
    if len(calls) != 1:
        return None, "the save's launch was not found (%d)" % len(calls)
    return (rec,) + calls[0], ""


def lines(data):
    """([port lines], why-not) for a Spike 2 or Spike 3 program's bytes, or a parsed :class:`.portgen.Elf` or
    :class:`.screen_time._Elf64`."""
    from . import portgen as G
    from .screen_time import _Elf64
    if not hasattr(data, "arr"):
        kind = {b"\x7fELF\x01": G.Elf, b"\x7fELF\x02": _Elf64}.get(bytes(data[:5]))
        if kind is None:
            return [], "not a game program"
        try:
            data = kind(bytes(data))
        except (G.PortgenError, ValueError, struct.error, IndexError) as exc:
            return [], "could not read this build (%s)" % exc
    try:
        got, why = (find_a64 if isinstance(data, _Elf64) else find)(data)     # each era has its own reader
    except (IndexError, ValueError, TypeError, struct.error) as exc:           # a build of another shape
        return [], "could not read this build (%s)" % exc
    if got is None:
        return [], why
    rec, call, flag = got
    word = getattr(data, "word", None) or data.u32
    return ["data %-20s 0x%08x" % (RECORD, rec),
            "site %-20s 0x%08x 0x%08x 0x%08x" % (SITE, call, word(call), word(call + 4)),
            "value %s %d" % (FLAG, flag)], ""


HEAD = "# ---- PAD-2743: the game's own ball save (portsaver.py): its record, and the call that gives a ball back ----"


def _keys(text):
    return {tuple(x.split()[:2]) for x in text.splitlines() if x and not x.startswith("#")}


def lacks(text):
    """The port *text* names no ball save call, or not the record or the flag that go with it."""
    return not {("data", RECORD), ("site", SITE), ("value", FLAG)} <= _keys(text)


def missing(text, found):
    """Of the lines *found*, those the port *text* does not have yet."""
    have = _keys(text)
    return [x for x in found if tuple(x.split()[:2]) not in have]
