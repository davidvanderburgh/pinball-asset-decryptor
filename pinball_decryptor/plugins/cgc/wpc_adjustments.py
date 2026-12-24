"""PAD-2424: operator settings in a Williams WPC-95 game ROM.

Medieval Madness, Attack from Mars and Monster Bash remakes run the original
ROM, and its operator menu is two tables, the standard adjustments and the
game's own.  A table is a count byte (one more than its settings), the record
size (12), an empty record, then one record per setting, big-endian::

    u16 default, min, max
    u16 step            or, when the next byte is a page, the captions there
    u8  captions page   0 for a plain number
    u16 formatter, u8 page      the routine that prints the value

A factory reset, and a machine with no saved settings, copies each default
into the settings memory.  The replay and high-score rows start from a second
set of eleven records instead (the game's own scores), found through an index
of ``u8 key, u16 address`` entries right before them, key 0x80 + the setting's
place in the standard table.

Names are tables of texts, one per language with English first, entry 0
"NULL": a u16 count, a 2, the 16-bit pointers, then the texts.  A caption is a text id: ``0x8...`` in page
0x3C's table, ``0xC...`` in page 0x3D's, and anything else in the game's own
word table.

Everything is found by its structure, so no address is written down here.
"""
from __future__ import annotations

import re
import struct

from ...core import adj_records as R
from . import wpc_text

PAGE = 0x4000
_HEAD = re.compile(rb"(.)\x0c\0{7}\x01\0\x90.\xff", re.S)
_WORDS = (b"1 CREDIT", b"1/2 CRED.", b"CRED./COIN")
_CODES = re.compile(r"\s*#[0-9A-F]{4}#/?")
SWAPS = 11
MAX_CHOICES = 64

# The parts of a custom coin price: they only count with Game Pricing on
# Custom, and a country's jumpers replace the pricing at a reset.
_HIDDEN = {"GAME PRICING", "LEFT UNITS", "CENTER UNITS", "RIGHT UNITS",
           "4TH SLOT UNITS", "UNITS / CREDIT", "UNITS / BONUS",
           "BONUS CREDITS", "MINIMUM UNITS", "LEFT SLOT VALUE",
           "CENTR SLOT VALUE", "RIGHT SLOT VALUE", "4TH SLOT VALUE",
           "L. SLOT CRED. VAL.", "C. SLOT CRED. VAL.", "R. SLOT CRED. VAL.",
           "4TH SLOT CRD. VAL.",
           "BASE COIN SIZE", "CREDIT FRACTION", "NSM STUB ONLY"}
_SCORES = ("REPLAY START", "REPLAY LEVEL 1", "REPLAY BOOST",
           "BACKUP CHAMPION")


class Rom:
    """One ROM image's tables."""

    def __init__(self, data):
        self.data = data
        if not wpc_text.is_wpc_rom(data):
            raise R.AdjError("This isn't a game ROM the app knows.")
        self.first = 0x40 - len(data) // PAGE       # the first page's number
        self._word_table = None

    def u16(self, at):
        return struct.unpack_from(">H", self.data, at)[0]

    def place(self, page, address):
        """File offset of CPU *address* with *page* switched in."""
        if not self.first <= page < 0x40 or not PAGE <= address < 2 * PAGE:
            raise R.AdjError("The game ROM is damaged.")
        return (page - self.first) * PAGE + address - PAGE

    def _text(self, table, i):
        """Entry *i* of the pointer table at *table* (same page), or None."""
        d, top = self.data, table - table % PAGE
        at = table + 2 * i
        if at + 2 > top + PAGE:
            return None
        address = self.u16(at)
        if not PAGE <= address < 2 * PAGE:
            return None
        at = top + address - PAGE
        end = d.find(b"\0", at, at + 64)
        if end < 0 or any(not 32 <= c < 127 for c in d[at:end]):
            return None
        return d[at:end].decode("ascii")

    def _own_words(self):
        """The game's own word table: the first texts after
        its empty entry 0 are always the same."""
        d = self.data
        at = d.find(_WORDS[0] + b"\0")
        while at >= 0:
            top = at - at % PAGE
            key = struct.pack(">H", PAGE + at - top)
            p = d.find(key, top, top + PAGE)
            while p >= 0:
                # an empty entry 0 comes first, right behind the table's 2
                if d[p - 3] == 2 and all(self._text(p, k) == w.decode()
                       for k, w in enumerate(_WORDS)):
                    return p - 2
                p = d.find(key, p + 1, top + PAGE)
            at = d.find(_WORDS[0] + b"\0", at + 1)
        return -1

    def words(self, number):
        """The text of id *number*, or None."""
        kind = number >> 14
        if kind in (2, 3):
            text = self._text(self.place(0x3A + kind, PAGE + 4),
                              number & 0x3FFF)
        else:
            if self._word_table is None:
                self._word_table = self._own_words()
            if self._word_table < 0:
                return None
            text = self._text(self._word_table, number)
        if text is None:
            return None
        text = " ".join(_CODES.sub("", text).split())
        return text if text and "%" not in text else None

    def tables(self):
        """``[(offset of the first record, count)]``, standard first."""
        out = []
        for m in _HEAD.finditer(self.data):
            count, at = m.group(1)[0] - 1, m.end()
            if count > 2 and at + 12 * count <= len(self.data) and all(
                    self._sane(at + 12 * i) for i in range(count)):
                out.append((at, count))
        if len(out) != 2:
            raise R.AdjError("This ROM keeps its settings in a way the app "
                             "doesn't know.")
        # the standard table is the one with a Replay Start
        out.sort(key=lambda t: "REPLAY START" not in self.names(t[1]))
        return out

    def _sane(self, at):
        _d, lo, hi, _s, page, fn, fn_page = struct.unpack_from(
            ">4HBHB", self.data, at)
        return lo <= hi and fn >= PAGE and (
            page == 0 or self.first <= page < 0x40) and (
            fn_page == 0xFF or self.first <= fn_page < 0x40)

    def names(self, count):
        """The English names of a table of *count* settings: the first one in
        the ROM with that many, its texts packed right behind it."""
        d = self.data
        for m in re.finditer(rb"NULL\0", d):
            at = m.start() - 2 * (count + 1)
            if at < 3 or not self._heads(at, count + 1) or \
                    self.u16(at) != PAGE + m.start() % PAGE:
                continue
            names = [self._text(at, i + 1) for i in range(count)]
            if None not in names:
                return [" ".join(t.split()) for t in names]
        raise R.AdjError("This ROM names its settings in a way the app "
                         "doesn't know.")

    def _heads(self, at, count):
        """Is *at* the first pointer of a table of *count* texts?"""
        return self.data[at - 3:at] == struct.pack(">HB", count, 2)

    def swaps(self, standard):
        """``{place in the standard table (from 1): record offset}`` of the
        rows the game starts from its own records."""
        d = self.data
        names = self.names(standard[1])
        champion = names.index("BACKUP CHAMPION") + 1 \
            if "BACKUP CHAMPION" in names else 0
        start = names.index("REPLAY START") + 1
        for m in re.finditer(re.escape(bytes([0x80 + champion])), d):
            for back in range(SWAPS):
                at = m.start() - 3 * back
                if at < 0:
                    break
                got = self._index(at)
                if got and champion in got and start in got:
                    return got
        return {}

    def _index(self, at):
        """The eleven index entries at *at*, when their records follow them."""
        d, top = self.data, at - at % PAGE
        first = at + 3 * SWAPS
        if first + 12 * SWAPS > top + PAGE:
            return None
        out = {}
        for i in range(SWAPS):
            key, address = struct.unpack_from(">BH", d, at + 3 * i)
            rec = top + address - PAGE
            if key < 0x80 or (rec - first) % 12 or not \
                    first <= rec < first + 12 * SWAPS or not self._sane(rec):
                return None
            out[key - 0x80] = rec
        return out if len(set(out.values())) == SWAPS else None


def rows(rom):
    """The settings of *rom* as the tab shows them; ``_at`` is where the
    default is."""
    standard, game = rom.tables()
    names = rom.names(standard[1])
    # the routines that print a score: their values are digits in hex
    score = {struct.unpack_from(">HB", rom.data, standard[0] + 12 * i + 9)
             for i, n in enumerate(names) if n in _SCORES}
    # Attack from Mars scores in billions
    unit = "100 MILLIONS" if b"ATTACK FROM MARS" in rom.data else "MILLIONS"
    # Medieval Madness turns this one down itself on a blank memory
    unkept = {"GI POWER SAVER"} if b"MEDIEVAL MADNESS" in rom.data else set()
    swap = rom.swaps(standard)
    if not swap:
        raise R.AdjError("This ROM keeps its score settings in a way the app "
                         "doesn't know.")
    out = []
    for (base, count), group in ((standard, "Standard"), (game, "Game")):
        for i, name in enumerate(rom.names(count)):
            at = base + 12 * i
            if base == standard[0]:
                at = swap.get(i + 1, at)
            row = _row(rom, at, name, group, score, unit)
            if row and name not in unkept:
                out.append(row)
    return R.unique_names(out)


def _row(rom, at, name, group, score, unit):
    default, lo, hi, step, page, fn, fn_page = struct.unpack_from(
        ">4HBHB", rom.data, at)
    if lo == hi or name.upper() in _HIDDEN | R.HIDDEN_NAMES:
        return None
    labels, digits = None, None
    if page:
        step = 1
        if hi - lo < MAX_CHOICES:
            caps = rom.place(page, struct.unpack_from(">H", rom.data,
                                                      at + 6)[0])
            labels = [rom.words(rom.u16(caps + 2 * k))
                      for k in range(hi - lo + 1)]
            labels = None if None in labels else labels
    elif name == "DATE STYLE" and (lo, hi) == (0, 1):
        labels = R.CHOICES["adj_date_mode"]
    elif (fn, fn_page) in score:
        digits = unit
    elif "CHAMP" in name and None not in map(R.from_bcd, (default, lo, hi)):
        digits = ""
    row = {"label": name, "group": group, "help": "", "_at": at}
    return row if R.shape(row, (default, lo, hi, step), labels, digits) \
        else None


def read(data):
    return rows(Rom(bytes(data)))


def bake(data, values, log=None):
    """``(n, bytes)``: the ROM with *values* as its defaults, its checksum
    made good again."""
    changes = R.wanted(read(data), values, log)
    out = bytearray(data)
    for row, value in changes:
        struct.pack_into(">H", out, row["_at"], R.encode(row, value))
    if changes and not wpc_text.balance(out):
        raise R.AdjError("the ROM's checksum can't be balanced")
    return len(changes), bytes(out)
