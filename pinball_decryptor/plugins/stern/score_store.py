"""The high score tables a Stern machine has saved: read, and written back the way the game does (PAD-2715 Spike 2,
PAD-2798 Spike 3).

Pure: bytes in, bytes out.  The machine's side is :mod:`.machine_scores`.

**The live table** is ``/data/nv/<title>/LKRAM/<generation>``: ``NFI2``, then at 44 a section ``NSEC`` (u32 length at
+4, CRC32 at +12 of everything from +20 to the end) holding blocks ``tag[4] | u32 length | u32 id | ...``.  The score
block is ``NMEM`` with id 0xee0420dd (Spike 3: 0x6ce092eb): u32 row size, u32 row count, the rows.  Row 0 is no score.  The same block
``tools/spike2_emu/codeselect/scores.c`` carries between the games of a multi-boot card.

- a 96-byte row: initials at 32, u64 score at 72, u16 check at 88
- an 88-byte row (The Beatles, Star Wars Home Edition): initials at 32, u32 score at 80, u16 check at 84
- Spike 3's Star Wars Home Edition: a 96-byte row with its u64 score at 80, and nothing at 72

The check is the inverted sum of the bytes before it.  A row that fails it makes the game reset that table.

**The copy** a game update carries the scores over from is in ``NVM/<generation>`` (:mod:`.machine_settings`): u16 row
count at 0x40, u32 offsets of the rows and of their end at 0x84 and 0x88 (Spike 3: u64 at 0xB8 and 0xC0, the end
rounded up to 16), each ``SHA1(title)[20] | u32 row index | the
row``.  It is also the only place that says which row is which table.

Beside each file is ``<generation>.crc32``, the file's CRC32; the game passes over a generation whose CRC does not hold.
"""
import collections
import re
import struct
import zlib

_SEC, _BLOCKS = 44, 64
SCORE_ID, SPIKE3_ID = 0xEE0420DD, 0x6CE092EB
#: the initials end at a NUL; what is after it is left over from the last ones typed there (a factory line has up to 4)
_INITIALS, _INITIALS_ROOM = 32, 8
#: row size: (where the score is, its struct, where the check is)
_ROWS = {96: (72, "<Q", 88), 88: (80, "<I", 84)}

#: a row of the table: its place, its title in the game's words ("" when unknown), its initials and score
Row = collections.namedtuple("Row", "index title initials score")


class StoreError(ValueError):
    """The file is not a score table this reads; nothing may be written from it."""


def crc_of(data):
    """What the ``.crc32`` beside a generation holds."""
    return struct.pack("<I", zlib.crc32(data) & 0xFFFFFFFF)


def check_file(d, what):
    """Raise :class:`StoreError` unless *d* is a whole, undamaged live file (``LKRAM/<generation>``), a *what*."""
    if len(d) < _BLOCKS or d[:4] != b"NFI2" or d[_SEC:_SEC + 4] != b"NSEC":
        raise StoreError("not a " + what)
    if _SEC + 8 + struct.unpack_from("<I", d, _SEC + 4)[0] != len(d):
        raise StoreError("the %s is cut short" % what)
    if struct.unpack_from("<I", d, _SEC + 12)[0] != zlib.crc32(d[_BLOCKS:]) & 0xFFFFFFFF:
        raise StoreError("the %s is damaged" % what)


def seal(d):
    """The changed live file *d* (a bytearray) with its section CRC made right, as bytes."""
    struct.pack_into("<I", d, _SEC + 12, zlib.crc32(d[_BLOCKS:]) & 0xFFFFFFFF)
    return bytes(d)


def blocks(d):
    """``[(id, where its data starts, where it ends)]`` of a live file's blocks."""
    out, at = [], _BLOCKS
    while at + 12 <= len(d):
        size, ident = struct.unpack_from("<II", d, at + 4)
        if size < 4 or at + 8 + size > len(d):
            break
        out.append((ident, at + 12, at + 8 + size))
        at += 8 + size
    return out


def _check(row, at):
    return ~sum(row[:at]) & 0xFFFF


class Table:
    """The score rows of a machine: the live file, and the copy an update reads."""

    def __init__(self, live, copy):
        self.live, self.copy = bytearray(live), bytearray(copy)
        self._read_live()
        self._read_copy()

    def _read_live(self):
        d = self.live
        check_file(d, "score file")
        at = _BLOCKS
        while at + 20 <= len(d):
            size, ident = struct.unpack_from("<II", d, at + 4)
            if d[at:at + 4] == b"NMEM" and ident in (SCORE_ID, SPIKE3_ID):
                break
            at += 8 + size
        else:
            raise StoreError("the score file has no score table")
        self.row, self.count = struct.unpack_from("<II", d, at + 12)
        if self.row not in _ROWS or at + 20 + self.row * self.count > min(len(d), at + 8 + size) or self.count < 2:
            raise StoreError("the score table has a layout this app doesn't know")
        self.at, self.wide = at + 20, ident == SPIKE3_ID
        self._score, self._word, self._sum = _ROWS[self.row]
        rows = [self.raw(i) for i in range(1, self.count)]
        if self.wide and not any(any(r[72:80]) for r in rows) and any(any(r[80:88]) for r in rows):
            self._score = 80
        for i in range(1, self.count):
            r = self.raw(i)
            if struct.unpack_from("<H", r, self._sum)[0] != _check(r, self._sum):
                raise StoreError("row %d of the score table is damaged" % i)

    def _read_copy(self):
        d = self.copy
        if len(d) < 0x8C or d[:4] != b"MAP0":
            raise StoreError("not a settings store")
        n = struct.unpack_from("<H", d, 0x40)[0]
        step = 24 + self.row
        if self.wide:
            start, end = struct.unpack_from("<QQ", d, 0xB8) if len(d) >= 0xC8 else (0, 0)
            whole = 0 <= end - start - n * step < 16
            end = start + n * step
        else:
            start, end = struct.unpack_from("<II", d, 0x84)
            whole = end - start == n * step
        if not n or end > len(d) or not whole:
            raise StoreError("the settings store has a layout this app doesn't know")
        self.keys, self._copy_at = {}, {}
        for p in range(start, end, step):
            i = struct.unpack_from("<I", d, p + 20)[0]
            if not 0 < i < self.count or i in self.keys:
                raise StoreError("the settings store and the score file don't match")
            self.keys[i] = bytes(d[p:p + 20])
            self._copy_at[i] = p + 24

    # ---- read
    def raw(self, i):
        p = self.at + i * self.row
        return bytes(self.live[p:p + self.row])

    def line(self, i, names=None):
        r = self.raw(i)
        return Row(i, (names or {}).get(self.keys.get(i), ""),
                    r[_INITIALS:_INITIALS + _INITIALS_ROOM].split(b"\0")[0].decode("latin-1"),
                    struct.unpack_from(self._word, r, self._score)[0])

    def lines(self, names=None):
        """Every score the game keeps (the rows its settings store names), in the store's order."""
        return [self.line(i, names) for i in self.keys]

    # ---- write
    def _put(self, i, row):
        row = bytearray(row)
        struct.pack_into("<H", row, self._sum, _check(row, self._sum))
        p = self.at + i * self.row
        self.live[p:p + self.row] = row
        p = self._copy_at[i]
        # a young Spike 3 store names its rows before it has copied any: what is still blank there stays so
        if not self.wide or any(self.copy[p:p + self.row]):
            self.copy[p:p + self.row] = row

    def _blank(self, initials, score):
        text = initials.encode("latin-1")
        if len(text) >= _INITIALS_ROOM or score >> (8 * struct.calcsize(self._word)):
            raise StoreError("that line doesn't fit the score table")
        row = bytearray(self.row)
        row[_INITIALS:_INITIALS + len(text)] = text
        struct.pack_into(self._word, row, self._score, score)
        return row

    def rename(self, i, initials):
        """Give row *i* other initials."""
        self._put(i, self._blank(initials, self.line(i).score))

    def remove(self, ladder, at, factory):
        """Take line *at* out of *ladder* (its lines, best first, each the rows of its players): the ones below move up
        and the last becomes *factory* (``[(initials, score)]``, one a player), never better than the line before it."""
        up = self.line(ladder[0][0]).score < self.line(ladder[-1][0]).score         # a table of times: less is better
        for a, b in zip(ladder[at:], ladder[at + 1:]):
            for to, src in zip(a, b):
                self._put(to, self.raw(src))
        most = self.line(ladder[-2][0]).score if len(ladder) > 1 else None
        for i, (initials, score) in zip(ladder[-1], factory):
            self._put(i, self._blank(initials, score if most is None else (max if up else min)(score, most)))

    def files(self):
        """``(live, copy)``, the files to write."""
        return seal(self.live), bytes(self.copy)


# ------------------------------------------------------------------ what the rows are called
_PLAYER = re.compile(r" P([1-9])$")
_RANK = re.compile(r"^(.*\S)\s*#\s*(\d+)$")
_TOP = "GRAND CHAMPION"


def ladders(rows):
    """``[(name, [line, best first])]`` in the store's order, a line being the row indexes of its players.  "X #1",
    "X #2" .. are one ladder with "X GRAND CHAMPION" at its top; anything else is a single champion.  A team's line is a
    row for each of its players: the same title with more spaces before it, or with P1, P2 .. after it."""
    lines = {}
    for r in rows:
        title = " ".join(r.title.split())
        lines.setdefault(_PLAYER.sub("", title) or "Score table %d" % r.index, []).append(r.index)
    ranked = {_RANK.match(t).group(1) for t in lines if _RANK.match(t)}
    out = {}
    for title, players in lines.items():
        m = _RANK.match(title)
        name, rank = (m.group(1), int(m.group(2))) if m else (title, 0)
        if title.endswith(_TOP) and title[:-len(_TOP)] + "HIGH SCORE" in ranked:
            name = title[:-len(_TOP)] + "HIGH SCORE"
        out.setdefault(name, []).append((rank, tuple(players)))
    got = []
    for name, those in out.items():
        those = [players for _rank, players in sorted(those)]
        if len({len(p) for p in those}) == 1:
            got.append((name, those))
        else:                                   # not a shape known here: no line of it moves into another
            got += [(name, [p]) for p in those]
    return got


#: a record of the program's own board (:mod:`.high_scores`), the same on every Spike 2 build: where the number of the
#: setting that holds its score is, and the function that prints a figure that is not a score (a count, a time)
_RECORD, _SETTING, _PRINTS = 36, 26, 12
#: the same on Spike 3, whose programs are 64-bit
_RECORD3, _SETTING3, _PRINTS3 = 0x40, 0x32, 0x18
#: Spike 3's Star Wars Home Edition puts the record's name in the table, every other game its initials
_BY_NAME = ("star_wars_elg",)
#: these two keep the settings of their scores in tenths (a fresh store: grand champion 500,000,000, its setting 50,000,000)
_TENTHS = ("star_wars_le", "star_wars_pro")


def program_board(program, title=""):
    """What a game program (*title*: its folder's name) says of its score tables: ``{key: [title, initials, setting,
    default, times]}``.  *key* is the hex SHA1 the store files the row under.  The factory line is *initials* with the
    figure of the setting whose key is *setting* ("": *default*), *times* it.  ValueError when it has none this reads."""
    from .adjustments import AdjustmentTable, menu_label
    from .high_scores import HighScoreDefaults
    from .machine_settings import caption_key
    table = AdjustmentTable(program, wide_ok=True)
    board = HighScoreDefaults(program, table)
    record, where, prints = (_RECORD3, _SETTING3, _PRINTS3) if table.wide else (_RECORD, _SETTING, _PRINTS)

    def setting(r):
        return struct.unpack_from("<H", program, r["offset"] + where)[0]
    # the number counts only where it says the same as the captions of the main table do
    main = [r for r in board.rows if r["adjustment"] and re.match(r"GRAND CHAMPION$|HIGH SCORE #\d$", r["label"])]
    numbered = board.stride == record and main and all(setting(r) == table.by_name[r["adjustment"]] for r in main)
    captions = [menu_label(table, i) for i in range(table.count)]
    out = {}
    for r in board.rows:
        i = setting(r) if numbered else table.by_name.get(r["adjustment"] or "", -1)
        if not 0 <= i < table.count or not r["initials"]:
            continue
        times = 1
        if title in _TENTHS and not struct.unpack_from("<I", program, r["offset"] + prints)[0]:
            times = 10
        # no setting (number 0): the game starts it at 0; a caption two settings share says nothing about either
        said = captions[i] if i and captions.count(captions[i]) == 1 else None
        out.setdefault(caption_key(r["label"]).hex(), [
            r["label"], (r["name"] if title in _BY_NAME else "") or r["initials"], caption_key(said).hex() if said else "",
            table.entry(i)["default"] & 0xFFFFFFFF if i else 0, times])
    return out


def factory(board, copy):
    """``{key: (initials, score)}``: the line the game itself puts in each table when it is reset (*board*:
    :func:`program_board`; *copy*: the settings store, where the operator may have changed the score)."""
    from .machine_settings import parse_store
    live = {k.hex(): v["live"] for k, v in parse_store(copy).items()}
    return {key: (initials, live.get(setting, default) * times)
            for key, (_title, initials, setting, default, times) in board.items()}
