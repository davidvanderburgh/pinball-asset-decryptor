"""PAD-2424: operator settings inside a Williams-style remake's game program.

Cactus Canyon Remake (``pin``, 32-bit ARM) and Tales of the Arabian Nights
Remake (``pp``, 64-bit ARM) are the same framework: the 1990s operator menu
rewritten in C, one record per setting, in tables the program's own symbol
table still names.  A record is::

    i32 id, default, min, max, step
    ptr captions        array of u16 text ids, one per value from min up
    ptr formatter       the function that prints the value
    char name[128 or more]

On a machine with no saved settings, and on a factory reset, the program
copies each record's default into its settings memory, so changing the
default field changes what such a machine starts with.  A short table,
``my_adjustment_table``, replaces whole records of the common table (the
replay and high-score rows) at every start: for those ids the replacement is
the one that counts.

A text id picks the common words (``0x8...``), a second common list
(``0xC...``) or the game's own words, through the same symbols in both games.

The remakes' own rows (lights, coils, sound) may have a blank name in the
record: their names are in the menu's item lists (``items_*``), each entry a
64-character name, a function and the setting's id.  A row that only a
developer menu lists is left out, as the machine's operator never sees it.

Nothing here runs the program or needs a disassembler: the ELF is read with
``struct``.
"""
from __future__ import annotations

import re
import struct

from . import default_settings as DS

RELATIVE = 1027                     # R_AARCH64_RELATIVE
OVERRIDES = "my_adjustment_table"
WORDS = "hook_user_message_pointers"
COMMON = "apple_message_pointers"
COMMON2 = "apple_aux_message_pointers"
FIRST_ID = 0x80                     # the common table starts at this id
MAX_CHOICES = 64

# Rows the machine's own menu keeps out of sight: the parts of a custom coin
# price (they follow Game Pricing), and entries with no value at all.
HIDDEN = {"adj_null_rts", "adj_nsm_stub_name_it", "adj_prot_price_units",
          "adj_prot_printf", "adj_prot_door_copy_value",
          "adj_prot_door_name_it", "adj_prot_door_specifier",
          "adj_prot_pricing_fraction", "adj_prot_pricing_editor",
          # Game Pricing: 0-74, an index into price lists the machine spells
          # out as it goes, so a bare number here would say nothing
          "adj_pricing"}
HIDDEN_NAMES = {"", "NULL", "ERROR", "DUMMY", "RESERVED", "UNUSED",
                "NOT USED", "COLLECTION TEXT", "PRICING EDITOR",
                # the menu copies four slot values along with this one, so its
                # default alone would leave the coin slots as they were
                "COIN DOOR TYPE",
                # a machine with blank memory sets these two from its pricing
                # and ignores their defaults (seen on four games)
                "DOLLAR BILL SLOT", "ALLOW HUNDREDTHS"}
# Values kept as decimal digits in hex (0x1500 is 1500), counted in millions
# of points.
MILLIONS = {"adj_score", "adj_replay_start", "adj_replay_level",
            "adj_replay_auto_or_off"}


# Champions timed in seconds and hundredths, digits in hex too (0x1800: 18.00).
FASTEST = "fastest_time_champion"
# A row whose choices the program words with a pattern, not a text per value.
CHOICES = {"adj_date_mode": ["MONTH FIRST", "DAY FIRST"]}
MENUS, MENU_NAME = "items_", 64
DEV_MENUS = ("develop", "debug", "secret")
PLACEHOLDERS = {"FOO", "TEST", "TEMP"}


class AdjError(ValueError):
    pass


def from_bcd(v):
    """The number *v* spells in hex digits, or None when it isn't one."""
    s = "%x" % v if v >= 0 else "x"
    return int(s) if s.isdigit() else None


def to_bcd(n):
    return int(str(int(n)), 16)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def two_way(labels):
    """True for the captions of a plain off / on switch."""
    return [s.strip().upper() for s in labels] in (["NO", "YES"],
                                                   ["OFF", "ON"])


def shape(row, base, labels, digits=None):
    """Fill in *row*'s value fields.  *base* is the record's (default, min,
    max, step); *labels* its captions or None; *digits* the unit ("" for none) of
    a value kept as decimal digits in hex, None for a plain number.  ``_code`` keeps how the tab's
    number becomes the program's.  False when the record makes no sense."""
    default, lo, hi, step = base
    if lo > hi or step < 0:
        return False
    if labels:
        if not lo <= default <= hi:
            return False
        two = two_way(labels)
        row.update(kind="toggle" if two else "enum", default=default - lo,
                   min=0, max=hi - lo, step=1,
                   labels=None if two else labels, _code=("from", lo))
        return True
    code = None
    if digits is not None:
        nums = [from_bcd(v) for v in base]
        if None in nums:
            return False
        default, lo, hi, step = nums
        if digits:
            row["label"] += " (%s)" % digits
        code = ("bcd", 0)
    row.update(kind="number", default=default, min=lo, max=hi,
               step=step or 1, labels=None, _code=code)
    return True


def encode(row, value):
    """The program's own number for the tab's *value*."""
    kind, base = row.get("_code") or (None, 0)
    return to_bcd(value) if kind == "bcd" else value + base \
        if kind == "from" else value


def unique_names(rows):
    """Give every row its key, from its label: a preset saved on one title
    then finds the same setting on another."""
    seen = {}
    for r in rows:
        key = slug(r["label"])
        n = seen[key] = seen.get(key, 0) + 1
        r["name"] = key if n == 1 else "%s_%d" % (key, n)
    return rows


def wanted(rows, values, log=None):
    """``[(row, value)]`` of the *values* that change something, each pulled
    into its row's range; a name this game doesn't have is skipped."""
    by = {r["name"]: r for r in rows}
    out = []
    for name, value in sorted((values or {}).items()):
        row = by.get(name)
        if row is None:
            if log:
                log("  %s: this game has no such setting, skipped." % name,
                    "info")
            continue
        value = DS.clamp(row, value)
        if value != row["default"]:
            out.append((row, value))
            if log:
                log("  %s: %s" % (row["label"], caption(row, value)), "info")
    return out


def caption(row, value):
    if row["kind"] == "toggle":
        return "On" if value else "Off"
    if row.get("labels"):
        return row["labels"][value]
    return str(value)


class Program:
    """The parts of a little-endian ELF the tables need.  *names*, for a
    program built without any: ``({table: (address, length)}, {function
    address: name})``."""

    def __init__(self, data, names=None):
        self.data = data
        if data[:4] != b"\x7fELF" or data[5:6] != b"\x01" \
                or data[4:5] not in (b"\x01", b"\x02"):
            raise AdjError("This isn't a game program the app knows.")
        self.wide = data[4] == 2
        self.word = 8 if self.wide else 4
        try:
            self._load()
        except (struct.error, IndexError) as e:
            raise AdjError("The game program is damaged (%s)." % e)
        if names:
            self.objects.update(names[0])
            self.functions.update(names[1])

    def _load(self):
        d, wide = self.data, self.wide
        if wide:
            shoff, = struct.unpack_from("<Q", d, 0x28)
            phoff, = struct.unpack_from("<Q", d, 0x20)
            phsize, phnum, shsize, shnum = struct.unpack_from("<4H", d, 0x36)
        else:
            phoff, shoff = struct.unpack_from("<2I", d, 0x1C)
            phsize, phnum, shsize, shnum = struct.unpack_from("<4H", d, 0x2A)
        self.segs = []
        for i in range(phnum):
            at = phoff + i * phsize
            if wide:
                typ, _fl, off, va, _pa, size = struct.unpack_from(
                    "<2I4Q", d, at)
            else:
                typ, off, va, _pa, size = struct.unpack_from("<5I", d, at)
            if typ == 1:
                self.segs.append((va, off, size))
        secs = []
        for i in range(shnum):
            at = shoff + i * shsize
            if wide:
                _n, typ, _f, _a, off, size, link = struct.unpack_from(
                    "<2I4QI", d, at)
            else:
                _n, typ, _f, _a, off, size, link = struct.unpack_from(
                    "<7I", d, at)
            secs.append((typ, off, size, link))
        self.objects, self.functions, self.relocs = {}, {}, {}
        # a stripped program only has the names it shares with libraries
        table = 2 if any(sec[0] == 2 for sec in secs) else 11
        for typ, off, size, link in secs:
            if typ == table:
                self._symbols(off, size, secs[link][1])
            elif typ == 4 and wide:
                for at, info, add in struct.iter_unpack(
                        "<QQq", d[off:off + size - size % 24]):
                    if info & 0xFFFFFFFF == RELATIVE:
                        self.relocs[at] = add

    def _symbols(self, off, size, strings):
        d = self.data
        fmt, step = ("<IBBHQQ", 24) if self.wide else ("<IIIBBH", 16)
        for rec in struct.iter_unpack(fmt, d[off:off + size - size % step]):
            if self.wide:
                name, info, _o, _s, value, length = rec
            else:
                name, value, length, info, _o, _s = rec
            if info & 15 not in (1, 2) or not value:
                continue
            at = strings + name
            text = d[at:d.index(b"\0", at)].decode("latin1")
            if info & 15 == 1:
                self.objects[text] = (value, length)
            else:
                self.functions.setdefault(
                    value if self.wide else value & ~1, text)

    def offset(self, va, need=1):
        for start, off, size in self.segs:
            if start <= va and va + need <= start + size:
                return va - start + off
        raise AdjError("The game program is damaged.")

    def pointer(self, va):
        if self.wide:
            return self.relocs.get(va, 0)
        return struct.unpack_from("<I", self.data, self.offset(va, 4))[0]

    def u16(self, va):
        return struct.unpack_from("<H", self.data, self.offset(va, 2))[0]

    def text(self, va, limit=256):
        at = self.offset(va)
        end = self.data.find(b"\0", at, at + limit)
        return self.data[at:end if end >= 0 else at + limit].decode("latin1")

    def function(self, va):
        return self.functions.get(va if self.wide else va & ~1, "")

    def words(self, text_id):
        """The English text of *text_id*, or None."""
        table = WORDS if not text_id & 0x8000 else \
            COMMON2 if text_id & 0x4000 else COMMON
        if table not in self.objects:
            return None
        if text_id & 0x8000:
            text_id &= 0x3FFF
        head = self.pointer(self.objects[table][0])      # first = English
        if not head or text_id >= self.u16(head):
            return None
        at = self.pointer(self.pointer(head + 8) + text_id * self.word)
        return self.text(at) if at else None


def _menus(prog):
    """``({id: name}, ids only a developer menu lists)`` from the menu's item
    lists.  An indented entry belongs to the one above it: its name is put
    after that one's."""
    names, shown, dev = {}, set(), set()
    size, id_at = (128, 72) if prog.wide else (116, 68)
    for symbol, (base, length) in sorted(prog.objects.items()):
        if not symbol.startswith(MENUS) or length % size:
            continue
        parent = ""
        for at in range(base, base + length, size):
            fn = prog.function(prog.pointer(at + MENU_NAME))
            if not fn.startswith(("item_adj", "item_volume")):
                continue
            raw = prog.text(at, MENU_NAME)
            name = " ".join(raw.split())
            if len(name) < 3 or name in PLACEHOLDERS:
                name = ""
            if not raw.startswith(" "):
                parent = name
            elif name and parent:
                name = parent + " " + name
            number, = struct.unpack_from("<I", prog.data,
                                         prog.offset(at + id_at, 4))
            if any(w in symbol for w in DEV_MENUS):
                dev.add(number)
                continue
            shown.add(number)
            if name:
                names.setdefault(number, name)
    return names, dev - shown


def _overrides(prog):
    """``{id: address of the record that replaces it}``."""
    out = {}
    if OVERRIDES not in prog.objects:
        return out
    at, _size = prog.objects[OVERRIDES]
    step = 2 * prog.word
    for _ in range(256):
        key, record = prog.u16(at), prog.pointer(at + prog.word)
        if key == 0xFFFF and not record:
            break
        out[key] = record
        at += step
    return out


def rows(prog, tables, locked=()):
    """The settings in *prog*'s *tables* (``[(symbol, group)]``), as the
    Default Settings tab shows them.  ``_at`` is the default's place in the
    file.  *locked* names rows this game holds at one value whatever its
    record says; they are left out."""
    size, caps_at, fn_at, name_at = (568, 24, 32, 40) if prog.wide \
        else (552, 20, 24, 28)
    swap = _overrides(prog)
    names, dev = _menus(prog)
    out = []
    for symbol, group in tables:
        if symbol not in prog.objects:
            raise AdjError("This version of the game keeps its settings in a "
                           "way the app doesn't know.")
        base, length = prog.objects[symbol]
        for i in range(length // size):
            at = base + i * size
            number, = struct.unpack_from("<i", prog.data, prog.offset(at, 4))
            if number < 0 or number >= 2 * FIRST_ID and number in dev:
                continue
            if number in swap and number < FIRST_ID + 0x80:
                at = swap[number]
            row = _row(prog, at, group, caps_at, fn_at, name_at,
                       names.get(number, "") if number >= 2 * FIRST_ID
                       else "")
            if row and row["label"].upper() not in locked:
                out.append(row)
    return unique_names(out)


def _row(prog, at, group, caps_at, fn_at, name_at, menu_name):
    values = struct.unpack_from("<4i", prog.data, prog.offset(at + 4, 16))
    fn = prog.function(prog.pointer(at + fn_at))
    name = " ".join(prog.text(at + name_at, 128).split()) or menu_name
    if not fn or fn in HIDDEN or name.upper() in HIDDEN_NAMES:
        return None
    _default, lo, hi, _step = values
    if lo == hi:
        return None
    labels = None
    caps = prog.pointer(at + caps_at)
    if caps and 0 < hi - lo < MAX_CHOICES:
        labels = [prog.words(prog.u16(caps + 2 * k))
                  for k in range(hi - lo + 1)]
        labels = None if None in labels else \
            [" ".join(s.split()).replace("%%", "%") for s in labels]
    elif fn in CHOICES and (lo, hi) == (0, len(CHOICES[fn]) - 1):
        labels = CHOICES[fn]
    digits = "MILLIONS" if fn in MILLIONS else \
        "1/100 SEC." if fn.endswith(FASTEST) else None
    row = {"label": name, "group": group, "help": "",
           "_at": prog.offset(at + 4, 4)}
    if not labels and fn.endswith("_or_off") and digits is None \
            and lo == 0:
        row["help"] = "0 turns it off."
    return row if shape(row, values, labels, digits) else None


def bake(data, tables, values, log=None, names=None, locked=()):
    """``(n, bytes)``: the program with *values* as its defaults."""
    changes = wanted(rows(Program(data, names), tables, locked), values, log)
    out = bytearray(data)
    for row, value in changes:
        struct.pack_into("<i", out, row["_at"], encode(row, value))
    return len(changes), bytes(out)
