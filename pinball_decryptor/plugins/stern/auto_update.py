"""Stern's AUTOMATIC software update, turned off in a Spike 2 game program PAD writes.

Simon (2026-12-16): a Godzilla on a PAD card restarted itself every 10.7 minutes, 26 times, after Insider Connected
downloaded Stern's 1.17. The game program does it, not Stern's start-up script: each time its download manager finds a
finished download (``/connectivity/.swdl_tod``) it reads the operator's UPDATE AUTO/MANUAL adjustment
(``AD_SOFTWARE_UPDATE_AUTO_MANUAL``: Stern's default 1 installs automatically), writes
``/connectivity/update/UPDATE_REQUESTED`` and asks for a restart. PAD's update guard (PAD-1585, core/update_guard.py)
refuses the install at the power-up and drops the flag, the game asks again ten minutes later, and so on.

Simon: "Block + both notices", "Press Install twice". So a Write changes the ONE comparison there, ``cmp rN, #1``
(is the adjustment 1, install automatically?), to ``cmp rN, #255``, a value the adjustment never has: the game takes
the branch it takes when the operator chose manual updates. The operator's setting is left as it is, the menu shows it
as it is, and the other ways to ask for an install (INSTALL in the service menu, "Download and install") are
untouched: they are a person choosing it, which the guard then asks to confirm.

Godzilla LE 1.16 (the proof): the function at 0x501648 reads .swdl_tod, then ``mov r0,#50; bl adjustment;
cmp r0,#1; beq <write UPDATE_REQUESTED + restart>`` at 0x5016c0; the comparison is at file offset 0x4f96c8.

Everything here is bytes in / bytes out. :func:`site` finds it (None on a program that does not have it, or has it
in a shape this does not know: the Write then leaves the program alone and says so).
"""
from __future__ import annotations

import struct

#: the operator adjustment that chooses automatic or manual updates
ADJUSTMENT = "AD_SOFTWARE_UPDATE_AUTO_MANUAL"
#: its value for "install updates automatically" (Stern's default)
AUTO_INSTALL = 1
#: the value the changed comparison tests for: the adjustment's range is 0-2, so never equal
NEVER = 0xff
#: the download manager's "finished download" file: the function that asks for the install names it
DOWNLOAD_MARK = b"/connectivity/.swdl_tod"
#: how far after the mark's address the comparison may sit (bytes of code)
REACH = 0x200

#: what a Write says
DONE_TEXT = ("Stern's automatic update install is off in the game program: a downloaded Stern update waits for "
             "the operator (INSTALL in the service menu, twice) instead of restarting the machine.")


def _loads(elf):
    """``[(file offset, vaddr, size, flags)]`` of a 32-bit little-endian ELF's PT_LOAD segments."""
    if len(elf) < 0x34 or elf[:4] != b"\x7fELF" or elf[4] != 1 or elf[5] != 1:
        return []
    phoff, = struct.unpack_from("<I", elf, 0x1c)
    phent, phnum = struct.unpack_from("<HH", elf, 0x2a)
    out = []
    for i in range(phnum):
        b = phoff + i * phent
        if b + 32 > len(elf):
            break
        p_type, off, va, _pa, fsz, _msz, flags = struct.unpack_from("<7I", elf, b)
        if p_type == 1:
            out.append((off, va, fsz, flags))
    return out


def _va_of(loads, off):
    for o, v, fsz, _fl in loads:
        if o <= off < o + fsz:
            return v + off - o
    return None


def _imm16(w):
    return ((w >> 4) & 0xf000) | (w & 0xfff)


def _mark_refs(elf, loads, target):
    """File offsets of the movt that completes a movw/movt pair building *target* in executable segments."""
    lo, hi = target & 0xffff, target >> 16
    out = []
    for o, _v, fsz, flags in loads:
        if not flags & 1:
            continue
        end = o + fsz - 4
        k = o
        while k < end:
            w, = struct.unpack_from("<I", elf, k)
            if (w & 0x0ff00000) == 0x03000000 and _imm16(w) == lo:          # movw rd, #lo
                rd = (w >> 12) & 0xf
                for j in range(k + 4, min(k + 32, end), 4):
                    w2, = struct.unpack_from("<I", elf, j)
                    if (w2 & 0x0ff00000) == 0x03400000 and ((w2 >> 12) & 0xf) == rd:
                        if _imm16(w2) == hi:
                            out.append(j)
                        break
            k += 4
    return out


def _cmp_imm(w):
    """``(rn, imm)`` for an unconditional ``cmp rn, #imm`` (imm 0-255, no rotation), else None."""
    if (w & 0xfff0ff00) == 0xe3500000:
        return (w >> 16) & 0xf, w & 0xff
    return None


def _adjustment_index(elf):
    from .adjustments import AdjustmentTable
    try:
        e = AdjustmentTable(elf).get(ADJUSTMENT)
    except Exception:                                   # noqa: BLE001 - not a program this knows
        return None
    if not e or e.get("max") is None or not (AUTO_INSTALL <= e["max"] < NEVER):
        return None
    return e["id"]


def site(elf):
    """The automatic-install comparison of the Spike 2 game program *elf*: ``{'off': file offset, 'word': its four
    bytes as they are, 'state': 'open' (cmp #1) or 'off' (cmp #255, a Write turned it off)}``, or None when the
    program has no such check or more than one place looks like it (left alone)."""
    elf = bytes(elf)
    loads = _loads(elf)
    if not loads:
        return None
    idx = _adjustment_index(elf)
    if idx is None or idx > 0xff:
        return None
    s = elf.find(b"\0" + DOWNLOAD_MARK + b"\0")
    if s < 0:
        return None
    mark = _va_of(loads, s + 1)
    if mark is None:
        return None
    mov = 0xe3a00000 | idx                              # mov r0, #idx: the adjustment asked for
    found = set()
    for ref in _mark_refs(elf, loads, mark):
        end = min(ref + REACH, len(elf) - 12)
        for k in range(ref, end, 4):
            if struct.unpack_from("<I", elf, k)[0] != mov:
                continue
            bl, = struct.unpack_from("<I", elf, k + 4)
            if (bl & 0xff000000) != 0xeb000000:          # bl <adjustment getter>
                continue
            c = _cmp_imm(struct.unpack_from("<I", elf, k + 8)[0])
            br, = struct.unpack_from("<I", elf, k + 12)
            # cmp r0, #1 then beq: "is it install automatically" - the branch that asks for the install
            if c and c[0] == 0 and c[1] in (AUTO_INSTALL, NEVER) and (br & 0xff000000) == 0x0a000000:
                found.add(k + 8)
    if len(found) != 1:
        return None
    off = found.pop()
    word = elf[off:off + 4]
    return {"off": off, "word": word, "state": "open" if word[0] == AUTO_INSTALL else "off"}


def turned_off(word):
    """The comparison *word* (four bytes) changed to test for :data:`NEVER`."""
    return bytes([NEVER]) + bytes(word[1:4])


def overlay(elf):
    """``({file offset: bytes}, site)``: the change a Write makes to the program *elf* (empty when it is already off
    or the program has no such check; *site* None then too for the latter)."""
    s = site(elf)
    if s is None or s["state"] == "off":
        return {}, s
    return {s["off"]: turned_off(s["word"])}, s


def guard_line(card_path, size, s):
    """The line the update guard's list (``update_guard.PROGRAMS``) carries for a program whose check is off: the
    program's path on the machine, its size and where the changed comparison is with its bytes as hex, so the guard
    can see on the machine itself that the game it guards will not ask for installs by itself."""
    word = turned_off(s["word"]) if s["state"] == "open" else s["word"]
    return "%s %d %d %s" % (card_path, size, s["off"], word.hex())
