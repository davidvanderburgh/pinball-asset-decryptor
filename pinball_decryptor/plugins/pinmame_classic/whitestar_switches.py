"""The switch names a Sega or Stern Whitestar game carries, read from its display chip (PAD-2809).

The display board draws the switch test, so the names are in its chip: a table of 2-byte
big-endian pointers, row 0 "NONE" and row n switch n, with the texts in the same 16 KB
bank, which the display's CPU sees at 0x4000.  Read in all 14 games looked at.

The trough is numbered from the far end, and its last switch is the one over the
kicker ("VUK OPTO"), which is where a ball leaves it.
"""

import re
import struct

from .sam_switches import SwitchMap

BANK = 0x4000
SWITCHES = 64
#: Stern's usual places, for a game whose table can't be read
USUAL_TROUGH = (14, 13, 12, 11)
USUAL_LANE = 16

_BALL = re.compile(r"\d-BALL TROUGH #\s*(\d+)")
#: not South Park's "UNDERTROUGH SVUK", which is under the playfield
_VUK = re.compile(r"\d-BALL TROUGH\b.*\bVUK\b")


def _rows(data, at, bank):
    """The texts of the table that starts at *at*; None for a row that is not one."""
    out = []
    for n in range(SWITCHES + 1):
        p = struct.unpack_from(">H", data, at + 2 * n)[0] if at + 2 * n + 2 <= len(data) else 0
        raw = data[bank + p - BANK:bank + p - BANK + 41] if BANK <= p < 2 * BANK else b""
        text, zero, _ = raw.partition(b"\0")
        out.append(" ".join(text.decode("ascii").split())
                   if zero and all(32 <= c < 127 for c in text) else None)
    return out


def _tables(data):
    """Every list of texts with the trough's first ball in it, from its "NONE" on."""
    for m in re.finditer(rb"\d-BALL TROUGH #\s*1\b", data):
        bank = m.start() & ~(BANK - 1)
        ref = struct.pack(">H", m.start() - bank + BANK)
        at = data.find(ref, bank, bank + BANK)
        while at >= 0:
            for back in range(1, SWITCHES + 1):
                if at - 2 * back < bank:
                    break
                rows = _rows(data, at - 2 * back, bank)
                if rows[0] == "NONE":
                    yield rows
                    break
            at = data.find(ref, at + 1, bank + BANK)


def read(data):
    """The :class:`.sam_switches.SwitchMap` of a game's display chip (its bytes)."""
    for rows in _tables(data):
        names = {n: t for n, t in enumerate(rows) if n and t}
        balls = {n: int(m.group(1)) for n, m in ((n, _BALL.match(t)) for n, t in names.items()) if m}
        lane = next((n for n, t in names.items() if t == "SHOOTER LANE"), None)
        if "START BUTTON" not in names.values() or lane is None or not balls:
            continue
        vuk = [n for n, t in names.items() if _VUK.match(t) and n not in balls]
        trough = sorted(balls, key=balls.get, reverse=True)
        return SwitchMap(names, tuple(vuk + trough), lane, True)
    return SwitchMap(trough=USUAL_TROUGH, lane=USUAL_LANE)
