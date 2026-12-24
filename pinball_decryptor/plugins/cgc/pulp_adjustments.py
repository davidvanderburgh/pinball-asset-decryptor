"""PAD-2424: operator settings in Pulp Fiction's game program.

Pulp Fiction is Chicago Gaming's own game (``pin``, 32-bit ARM, no symbol
table) on the display of an early solid-state machine, so its menu words are
cells of eight characters: a table of them starts with a blank cell and
``WELCOME``.  The settings are one table of 28-byte records in number order::

    u16 default, number, min, max, step, scale, kind, flags, word1, word2
    u32 captions        address of one u32 word number per choice, or 0
    u32 spare

``word1`` and ``word2`` are the two cells of the setting's name.  Kind 1 is a
choice between words, 2 seconds, 3 percent, 4 tenths of a second.  A machine
with no saved settings, and a factory reset, starts from the defaults here.
"""
from __future__ import annotations

import re
import struct

from ...core import adj_records as R

_WORDS = b"       \0WELCOME\0"
_REC = struct.Struct("<10H2I")
# The coin prices: a preset is a number into price lists with no names, and the
# rest are the parts of a custom one.
HIDDEN = {"PRICING PRESET", "SET CUSTOM", "CURR TYPE"}
_HIDDEN_STARTS = ("UNITS ", "BONUS 1", "BONUS 2")
UNITS = {2: "SECONDS", 3: "%", 4: "1/10 SEC."}


class Pulp:
    def __init__(self, data):
        self.data = data
        if data[:6] != b"\x7fELF\x01\x01":
            raise R.AdjError("This isn't a game program the app knows.")
        phoff, = struct.unpack_from("<I", data, 0x1C)
        size, count = struct.unpack_from("<2H", data, 0x2A)
        self.segs = []
        for i in range(count):
            typ, off, va, _pa, length = struct.unpack_from(
                "<5I", data, phoff + i * size)
            if typ == 1:
                self.segs.append((va, off, length))
        self.cells = data.find(_WORDS)
        self.base, self.count = self._table()
        if self.cells < 0 or self.count < 20:
            raise R.AdjError("This version of the game keeps its settings in "
                             "a way the app doesn't know.")

    def _table(self):
        """The longest run of records numbered 0, 1, 2..."""
        best = (0, 0)
        d = self.data
        for m in re.finditer(rb"(?=\0\0.{24}..\x01\0)", d, re.S):
            at = m.start() - 2
            if at < 0 or at % 4 or at + 2 * _REC.size > len(d):
                continue
            n = 0
            while at + (n + 1) * _REC.size <= len(d):
                rec = _REC.unpack_from(d, at + n * _REC.size)
                if rec[1] != n or rec[2] > rec[3] or rec[6] > 15:
                    break
                n += 1
            if n > best[1]:
                best = (at, n)
        return best

    def word(self, number):
        at = self.cells + 8 * number
        raw = self.data[at:at + 8]
        if len(raw) < 8 or raw[7] or any(c and not 32 <= c < 127
                                         for c in raw):
            return None
        return " ".join(raw.split(b"\0")[0].decode("ascii").split())

    def captions(self, address, n):
        for va, off, size in self.segs:
            if va <= address and address + 4 * n <= va + size:
                words = [self.word(w) for w in struct.unpack_from(
                    "<%dI" % n, self.data, address - va + off)]
                return words if all(words) else None
        return None


def read(data):
    """The settings as the tab shows them; ``_at`` is where the default is."""
    game = Pulp(bytes(data))
    out = []
    for i in range(game.count):
        at = game.base + i * _REC.size
        default, _n, lo, hi, step, _scale, kind, _flags, w1, w2, caps, _x = \
            _REC.unpack_from(data, at)
        name = " ".join(w for w in (game.word(w1), game.word(w2)) if w)
        if lo == hi or not name or "UNUSED" in name or \
                name in HIDDEN or name.startswith(_HIDDEN_STARTS) or \
                name.endswith(" UNITS"):
            continue
        labels = game.captions(caps, hi - lo + 1) \
            if kind == 1 and caps and hi - lo < R.MAX_CHOICES else None
        if kind in UNITS:
            name += " (%s)" % UNITS[kind]
        row = {"label": name, "group": "Settings", "help": "", "_at": at}
        if R.shape(row, (default, lo, hi, step), labels):
            out.append(row)
    return R.unique_names(out)


def bake(data, values, log=None):
    """``(n, bytes)``: the program with *values* as its defaults."""
    changes = R.wanted(read(data), values, log)
    out = bytearray(data)
    for row, value in changes:
        struct.pack_into("<H", out, row["_at"], R.encode(row, value))
    return len(changes), bytes(out)
