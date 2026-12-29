"""What a Spike 2 or Spike 3 machine has counted: its audits, as its service menu shows them (PAD-2603, PAD-2628).

**The records** are in the settings store :mod:`.machine_settings` reads (``/data/nv/<title>/NVM/<generation>``):
u16 count at 0x3c, 40 bytes each, ``SHA1(caption)[20] | u16 id | u16 index | u32 a | u32 b | u32 c | u16 check |
u16 0``.  The check is the inverted sum of the bytes of a, b and c.  The menu prints a + b.  Its
"Lifetime" figures, average score, power-ons and earnings (meter clicks at the country's rate) need more than this
store holds.

**Their names** are in the game program: a table of 28-byte rows ``fn | caption* | ram* | help* | u16 type, u16 id |
u32 | u32 flags`` whose first row is "INVALID".  A row with id 0 has no record: the program works it out from others
(:data:`COMPUTED`).  Ids differ from title to title, so everything here goes by caption.  A Spike 3 program's rows are
48 bytes, the same fields with 64-bit pointers; its records are a Spike 2's.

A reading is ``{key: figure}``, *key* being the first 16 hex digits of the caption's SHA1, so a count whose name this
app has not seen yet is still kept, and named once the title's own list has been read.  :func:`report` works on any
such figures: a machine's totals, or what was counted between two readings.
"""
import hashlib
import io
import re
import struct
import tarfile

from .machine_settings import _AUDIT_LEN, newest_generation, sections

#: a row of the name table, and which of its fields are fn, caption*, type, id and flags
_ROW, _ROW_WIDE = struct.Struct("<IIIIHHII"), struct.Struct("<QQQQHHIII")
#: a row's figure: how the menu prints it
COUNT, PERCENT, CLOCK, HOURS, MONEY, SCORE, PER_GAME = 1, 2, 3, 4, 5, 6, 7
_HIDDEN = 2                             # flags: the menu's list skips the row
_STORE = re.compile(r"^nv/([A-Za-z0-9_.-]+)/NVM/([0-9a-fA-F]+)$")

#: said under the figures: the latest games can be missing
LATE = ("The latest games can be missing, because the machine doesn't save its counts after every game. To get them, "
        "open and leave its service menu, then read again.")

_REGULAR = "HIDDEN AUD for AU_TOTAL_REGULAR_PLAYS"
_TOURNAMENT = "HIDDEN AUD for AU_TOTAL_TOURNAMENT_PLAYS"
_BALL_TIME = "HIDDEN AUD for AU_BALL_TIME_VP"
_GAME_TIME = "HIDDEN AUD for AU_GAME_TIME_VP"
_SLOTS = ["COINS THROUGH %s SLOT" % s for s in ("LEFT", "RIGHT", "CENTER", "FOURTH", "FIFTH", "SIXTH")]
#: a row type of 8 and up is a title's own.  These print a time: {(caption, type): how many of the count are a second};
#: every other one prints the count
_TIMES = {("TOP MAGNET ON", 8): 1000, ("SPINNING MAGNET ON", 8): 1000, ("SPINNING DISC ON", 8): 1000,     # Beatles
          ("MECHSUIT MBALL TIME", 13): 1}                                                                 # Deadpool
_REPLAYS = ["REPLAY %d AWARDS" % n for n in (1, 2, 3, 4)]

#: the audits every Spike 2 and Spike 3 title has, in the menu's order, for a machine whose title's own list is not read yet
STANDARD = (
    [("TOTAL PAID CREDITS", 1), ("FREE GAME PERCENTAGE", 2), ("AVERAGE BALL TIME", 3), ("AVERAGE GAME TIME", 3)]
    + [(c, 1) for c in _SLOTS]
    + [("TOTAL COINS", 1), ("METER CLICKS", 1), ("TOTAL BALLS PLAYED", 1), ("TOTAL EXTRA BALLS", 1),
       ("EXTRA BALL PERCENTAGE", 2)]
    + [(c, 1) for c in _REPLAYS]
    + [("TOTAL REPLAYS", 1), ("REPLAY PERCENTAGE", 2), ("TOTAL SPECIALS", 1), ("SPECIAL PERCENTAGE", 2),
       ("TOTAL MATCHES", 1), ("HIGH SCORE AWARDS", 1), ("HIGH SCORE PERCENT", 2), ("TOTAL FREE PLAYS", 1),
       ("TOTAL PLAYS", 1), ("TOTAL COMPETITION MODE PLAYS", 1), ("TOTAL CHALLENGE MODE PLAYS", 1),
       ("TOTAL COOPERATIVE MODE PLAYS", 1), ("TOTAL DJ MIXER USES", 1), ("TOTAL PLAYS ENDED", 1),
       ("SERVICE CREDITS", 1), ("FRACTIONAL CREDITS REMOVED", 1), ("BALL SEARCH STARTED", 1), ("LOST BALL FEEDS", 1),
       ("LOST BALL GAME STARTS", 1), ("LEFT DRAINS", 1), ("CENTER DRAINS", 1), ("RIGHT DRAINS", 1),
       ("TILTS WARNINGS", 1), ("TILTS", 1), ("TOTAL BALLS SAVED", 1), ("LEFT FLIPPER USED", 1),
       ("RIGHT FLIPPER USED", 1)]
    + [("%d PLAYER GAMES" % n, 1) for n in (1, 2, 3, 4)]
    + [("%s MINUTE GAMES" % t, 1) for t in (
        "0 - 1", "1 - 1.5", "1.5 - 2", "2 - 2.5", "2.5 - 3", "3 - 3.5", "3.5 - 4", "4 - 5", "5 - 6", "6 - 8",
        "8 - 10", "10 - 15", "15+")])


def key(caption):
    return hashlib.sha1(caption.encode("latin-1")).hexdigest()[:16]


# ------------------------------------------------------------------ the store
def parse_audits(data):
    """``{key: figure}`` of one generation of a settings store.  A record that fails its check is left out.
    ValueError for a file that is not one."""
    d = bytes(data or b"")
    if len(d) < 0x40 or d[:4] != b"MAP0":
        raise ValueError("not a settings store")
    n_audits, n_adj = struct.unpack_from("<HH", d, 0x3C)
    at, _adj, _spike3 = sections(d, n_audits, n_adj)
    out = {}
    for i in range(n_audits):
        p = at + i * _AUDIT_LEN
        if p + _AUDIT_LEN > len(d):
            break
        a, b, _c, check = struct.unpack_from("<IIIH", d, p + 24)
        if check == ~sum(d[p + 24:p + 36]) & 0xFFFF:
            out[d[p:p + 20].hex()[:16]] = (a + b) & 0xFFFFFFFF
    return out


def read_tar(raw, game=""):
    """``{title: {key: figure}}`` of a settings backup's tar: each game's newest store that reads."""
    out = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        stores = {}
        for m in t.getmembers():
            hit = _STORE.match(m.name) if m.isfile() else None
            if hit:
                stores.setdefault(hit.group(1), {})[hit.group(2)] = m
        for title, gens in stores.items():
            while gens:
                gen = newest_generation(gens)
                try:
                    got = parse_audits(t.extractfile(gens.pop(gen)).read())
                except ValueError:
                    continue
                if got:
                    out[title] = got
                    break
    return out


# ------------------------------------------------------------------ the names
def audit_table(elf):
    """The game program's own list, in the menu's order: ``[[caption, type, hidden?, computed?]]``, or [] when it has
    none this reads."""
    from .adjustments import _load_segments, is_wide
    e = bytes(elf)
    loads = _load_segments(e, wide_ok=True)
    wide = is_wide(e)
    row, word = (_ROW_WIDE, "<Q") if wide else (_ROW, "<I")
    step = row.size

    def caption(at):
        return text(struct.unpack_from(word, e, at + struct.calcsize(word))[0])

    def off(va):
        return next((po + va - pv for po, pv, n in loads if pv <= va < pv + n), None)

    def text(va):
        o = off(va)
        end = e.find(b"\0", o, o + 120) if o is not None else -1
        s = e[o:end].decode("latin-1") if end >= 0 else ""
        return s if s.isprintable() else ""

    best = []
    at = e.find(b"\0TOTAL PLAYS\0") + 1
    va = next((pv + at - po for po, pv, n in loads if po <= at < po + n), None) if at else None
    if va is None:
        return []
    for m in re.finditer(re.escape(struct.pack(word, va)), e):
        first = m.start() - struct.calcsize(word)
        while first >= 0 and caption(first) not in ("", "INVALID"):
            first -= step
        if first < 0 or caption(first) != "INVALID":
            continue
        rows, p = [], first + step
        while p + step <= len(e):
            fn, cap, _ram, _help, kind, rid, _sub, flags = row.unpack_from(e, p)[:8]
            name = text(cap)
            if not name or not 0 < kind < 32 or flags > 0xFF:   # another table follows with nothing between
                break
            rows.append([name, kind, bool(flags & _HIDDEN), bool(fn and not rid)])
            p += step
        if len(rows) > len(best):
            best = rows
    return best


def _spike3_programs(image):
    """``(title, program bytes)`` of the games on a Spike 3 card image, each by the folder of its settings store.  Raises
    what an unreadable card raises (without the user's own key nothing on it reads)."""
    from . import mode_write as MW, spike3_card
    from .ext4 import Ext4Reader
    vol = spike3_card.open_games(image)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        for name, _child, _kind in reader._iter_dir(reader.read_inode(2)):
            node = None if name in (".", "..", "game") else MW.lookup(reader, name + "/game")
            if node is not None and (node["mode"] & 0xF000) == 0x8000:
                data = bytes(reader.read_file_bytes(node))
                if data[:4] == b"\x7fELF":
                    yield name, data
    finally:
        vol.close()


def card_tables(image):
    """``{title: audit_table}`` of every game on a card image that has one.  Two builds of one title on a multi-boot
    card count into the same store: the second adds the rows the first doesn't have."""
    from . import multiimage, spike3
    out = {}
    # parity: dispatch, each era keeps its games' programs its own way
    for title, elf in (_spike3_programs if spike3.is_spike3_card(image) else multiimage.game_programs)(image):
        rows = audit_table(elf)
        if rows:
            have = out.setdefault(title, [])
            names = {r[0] for r in have}
            have += [r for r in rows if r[0] not in names]
    return out


# ------------------------------------------------------------------ the report
def _pct(n, d):
    return 100 * n // d if d else 0


def _computed():
    def g(v, *names):
        return sum(v.get(n, 0) for n in names)

    def plays(v):
        return g(v, _REGULAR, _TOURNAMENT)

    def free(v):
        return g(v, *_REPLAYS, "TOTAL SPECIALS", "TOTAL MATCHES", "HIGH SCORE AWARDS")

    def of_plays(*names):
        return lambda v: _pct(g(v, *names), g(v, _REGULAR))

    return {
        "TOTAL PLAYS": plays,
        "TOTAL COINS": lambda v: g(v, *_SLOTS),
        "TOTAL REPLAYS": lambda v: g(v, *_REPLAYS),
        "TOTAL FREE PLAYS": free,
        "FREE GAME PERCENTAGE": lambda v: _pct(free(v), g(v, _REGULAR)),
        "EXTRA BALL PERCENTAGE": of_plays("TOTAL EXTRA BALLS"),
        "REPLAY PERCENTAGE": of_plays(*_REPLAYS),
        "SPECIAL PERCENTAGE": of_plays("TOTAL SPECIALS"),
        "HIGH SCORE PERCENT": of_plays("HIGH SCORE AWARDS"),
        "AVERAGE BALL TIME": lambda v: g(v, _BALL_TIME) // max(1, g(v, "TOTAL BALLS PLAYED")),
        "AVERAGE GAME TIME": lambda v: g(v, _GAME_TIME) // max(1, plays(v)),
        "CENTER DRAINS": lambda v: max(0, g(v, "TOTAL BALLS PLAYED") - g(v, "LEFT DRAINS", "RIGHT DRAINS")),
    }


#: the rows the program works out from other counts
COMPUTED = _computed()
#: the figures at the top of the report: ``(caption, what the app calls it)``
HEADLINE = [("TOTAL PLAYS", "Games played"), ("TOTAL COINS", "Coins"), ("AVERAGE BALL TIME", "Average ball time"),
            ("AVERAGE GAME TIME", "Average game time")]


def standard_table():
    return [[c, k, False, c in COMPUTED] for c, k in STANDARD]


def report(figures, table=None):
    """``{"rows": [{"name", "value", "kind"}], "left_out": [caption], "unnamed": n}``: *figures* as the menu lists
    them.  *left_out*: rows of the menu that are not in the settings store; *unnamed*: counts that are not zero and
    that *table* has no name for."""
    table = table or standard_table()
    known = {n: figures[key(n)] for n in
             {r[0] for r in table} | {r[0] for r in standard_table()} | {_REGULAR, _TOURNAMENT, _BALL_TIME, _GAME_TIME}
             if key(n) in figures}
    rows, left_out = [], []
    for name, kind, hidden, computed in table:
        if hidden:
            continue
        if (name, kind) in _TIMES:
            rows.append({"name": name, "value": known.get(name, 0) // _TIMES[name, kind], "kind": HOURS})
        elif not computed:
            rows.append({"name": name, "value": known.get(name, 0), "kind": kind})
        elif name in COMPUTED:
            rows.append({"name": name, "value": COMPUTED[name](known), "kind": kind})
        else:
            left_out.append(name)
    named = {key(n) for n in known}
    return {"rows": rows, "left_out": left_out, "plays": COMPUTED["TOTAL PLAYS"](known),
            "unnamed": sum(1 for k, v in figures.items() if v and k not in named)}
