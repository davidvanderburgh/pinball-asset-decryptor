"""The switch and coil names a Data East game carries, read from its display chip (PAD-2812).

As on Whitestar (:mod:`.whitestar_switches`) the display board draws the switch test: a table
of pointers, row n switch n, with the texts in the same 16 KB bank, which the display's CPU
sees at 0x4000.  The 128x16 display has a Z80, low byte first, and the 128x32 one a 6809, high
byte first.  Read in all 12 games looked at.  The 192x64 one has a 68000, so its pointers are
taken to be whole addresses; no such game was there to check.

There are two kinds of ball trough.  Three-ball games have an outhole, where a drained ball
lands and a coil kicks it into the trough.  Six-ball games have a seventh switch, empty at
rest: the lock-out coil lets one ball roll onto it and the next coil kicks it to the lane.
"""

import re
import struct

from .sam_switches import BallPath, SwitchMap

BANK = 0x4000
SWITCHES = 64
EJECT, GAME_ON = 2, 23
#: the usual places, for a game whose table can't be read
THREE = SwitchMap(trough=(13, 12, 11), lane=14, path=BallPath(EJECT, 3, outhole=10, outhole_kick=1, game_on=GAME_ON))
SIX = SwitchMap(trough=(14, 13, 12, 11, 10, 9), lane=16, path=BallPath(EJECT, 3, lock_out=1, release=15, game_on=GAME_ON))

#: the rows of the coil table, up to the last one looked at: the left and right half of coils
#: 1 to 8 in turn, then 9, then 11 and up (10 is the relay that picks the half)
COIL_ROWS = {**{2 * n: n + 1 for n in range(8)}, 16: 9, **{k: k - 6 for k in range(17, 23)}}
KNOCKER_ROW = 14


class _Texts:
    """The texts of a display program and the pointers to them."""

    def __init__(self, data, rows):
        self.data = data
        self.fmt, self.step = {16: ("<H", 2), 32: (">H", 2)}.get(rows, (">I", 4))

    def _bank(self, at):
        return 0 if self.step == 4 else at & ~(BANK - 1)

    def at(self, place, bank):
        """The text the pointer at *place* leads to, or None."""
        if place < bank or place + self.step > len(self.data):
            return None
        p = struct.unpack_from(self.fmt, self.data, place)[0]
        if self.step == 2:
            if not BANK <= p < 2 * BANK:
                return None
            p += bank - BANK
        raw, zero, _ = self.data[p:p + 41].partition(b"\0")
        return (" ".join(raw.decode("ascii").split())
                if zero and all(32 <= c < 127 for c in raw) else None)

    def tables(self, text, row, rows):
        """Every list of *rows* texts that has one matching *text* (a pattern) on row *row*."""
        for m in re.finditer(text + rb"\0", self.data):
            bank = self._bank(m.start())
            # the pointer is to the start of the text, which can have more in front ("COIL: ")
            for start in range(m.start(), max(bank, m.start() - 12) - 1, -1):
                p = start if self.step == 4 else start - bank + BANK
                ref = struct.pack(self.fmt, p)
                end = len(self.data) if self.step == 4 else bank + BANK
                at = self.data.find(ref, bank, end)
                while at >= 0:
                    first = at - self.step * row
                    yield first, [self.at(first + self.step * k, bank) for k in range(rows)]
                    at = self.data.find(ref, at + 1, end)


def _coils(texts, near):
    """``{coil: name}`` from the table of coil names, the one closest to *near*: Lethal
    Weapon 3's chip has Star Wars' as well."""
    found = [(abs(at - near), rows) for at, rows in texts.tables(rb"KNOCKER", KNOCKER_ROW, max(COIL_ROWS) + 1)
             if None not in rows]
    return {COIL_ROWS[k]: t for k, t in enumerate(min(found)[1]) if k in COIL_ROWS} if found else {}


def _path(coils, usual, **own):
    def coil(word, default):
        return next((n for n, t in sorted(coils.items()) if word in t), default)
    path = dict(vars(usual.path), **own)
    if coils:
        path["launch"] = coil("LAUNCH", 0)
        if path["lock_out"]:
            path["lock_out"] = coil("LOCK OUT", path["lock_out"])
    return BallPath(**path)


def read(data, rows):
    """The :class:`.sam_switches.SwitchMap` of a game with *rows* rows of dots, from its
    display program."""
    texts = _Texts(data, rows)
    for at, table in texts.tables(rb"PLUMB(?: BOB)? TILT", 1, SWITCHES + 1):
        names = {n: t for n, t in enumerate(table) if n and t}
        lane = next((n for n, t in names.items() if t == "SHOOTER LANE"), None)
        if lane is None or len(names) < SWITCHES // 2:
            continue
        first = lane                                        # the trough is the run of switches below the lane
        while "TROUGH" in names.get(first - 1, ""):
            first -= 1
        balls = list(range(first, lane))
        if len(balls) < 2:
            continue
        outhole = next((n for n, t in names.items() if t == "OUTHOLE"), 0)
        coils = _coils(texts, at)
        if outhole:
            return SwitchMap(names, tuple(reversed(balls)), lane, True, _path(coils, THREE, outhole=outhole))
        return SwitchMap(names, tuple(reversed(balls[:-1])), lane, True, _path(coils, SIX, release=balls[-1]))
    return THREE if rows == 16 else SIX


def flippers(names):
    """``{the game's own number: PinMAME's}`` of the two flippers.  PinMAME sets the
    game's switch itself, from its own."""
    out = {}
    for n, text in names.items():
        if re.match(r"(LEFT|LFT|LT) (FLIPPER|END OF STROKE)\b", text):
            out.setdefault(84, n)
        elif re.match(r"(RIGHT|RITE|RGT|RT) (FLIPPER|END OF STROKE)\b", text):
            out.setdefault(82, n)
    return {n: pin for pin, n in out.items()}
