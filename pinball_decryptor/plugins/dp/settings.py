"""PAD-2140: The Big Lebowski's factory default settings and high scores.

Every TBL update carries ``<version>/database/database_default.db``, a
SQLite file whose ``setting`` table holds each operator setting with its
``options`` ("1,10" a range stepped by ``increments``, "1,0;yes,no" values
and their captions, "0,0.5,1" a plain list), its ``default`` and its
``value``.  The game (``game/main.py``) copies that file to
``database.db`` when the machine has none, and the menu's Factory Reset
deletes ``database.db`` and restarts.  So a fresh machine, or one after a
factory reset, starts with what ``database_default.db`` says: writing a new
``default`` and ``value`` there is what the machine then starts with.  A
machine already running keeps its own settings through the update (its
``database.db`` is only migrated by the fixed list of
``database/updates/update_<v>.sql`` scripts).

The high scores a fresh machine shows are not stored anywhere: the attract
mode (``game.modes.attract``) asks the database for the best real games
``UNION ALL`` five made-up ones written into its query: ``'THE' AS
initials, 'Jesus' AS firstname, ...``, best first, their scores set by the
"Default Highscores Level" setting.  That module is Python 2.7 bytecode,
zlib-packed inside the PyInstaller archive at the end of the ``start``
program.  Three letters swapped for three letters keep the bytecode valid,
so the module is repacked with the new initials and the archive's table of
contents is rewritten around its new size.

Alice's Adventures in Wonderland is a native program on its own disk image,
with no settings file to change.
"""

import os
import re
import sqlite3
import struct
import tempfile
import zipfile
import zlib

from ...core import default_settings as DS
from ...core.version_pairing import Layout

DB_REL = "database/database_default.db"
PROGRAM_REL = "start"
ATTRACT = "game.modes.attract"

WHERE = ("These are the settings the game's update ships as its factory "
         "defaults. A fresh machine, or one after a factory reset, starts "
         "with them.")
NOT_THIS_GAME = ("Only The Big Lebowski's update zip (or its extracted "
                 "project folder) has factory settings that can be changed "
                 "here.")
IMAGE_TEXT = ("A disk image can't be read for its settings. Pick the game's "
              "update zip (TBL-v1.15.zip) or its extracted project folder.")
INITIALS_MAX = 3
INITIALS_TIP = ("In the game: \"%s\" (%s).\nUp to %d letters. The game shows "
                "them on its high-score page until someone beats the score. "
                "How high the scores are is the Default Highscores Level "
                "setting.")
#: as the game's attract pages name them
SLOT_DISPLAY = ("Grand Champion", "High Score 1", "High Score 2",
                "High Score 3", "High Score 4")

_DEFAULT_HS = re.compile(
    rb"'([A-Z0-9 ]{3})' AS initials, '([^']*)' AS firstname, "
    rb"'([^']*)' AS lastname, \{score(\d)\}")


# ------------------------------------------------------------------ files
def _version_key(v):
    out = []
    for part in re.split(r"[.\-]", v):
        out.append(int(part) if part.isdigit() else -1)
    return out


def find_version(root):
    """The version folder of project *root* that carries the defaults file
    (the newest one when there are several), or None."""
    best = None
    try:
        names = os.listdir(root)
    except OSError:
        return None
    for n in names:
        if (re.match(r"^\d+(\.\d+)+$", n)
                and os.path.isfile(os.path.join(root, n, DB_REL))):
            if best is None or _version_key(n) > _version_key(best):
                best = n
    return best


class VersionLayout(Layout):
    """PAD-2364: Lebowski's update keeps the game in a folder named after its version (an extract of the machine's
    own disk has none)."""

    def root(self, project):
        return find_version(project) or ""

    def move(self, rel, old, new):
        if old or not new:
            return super().move(rel, old, new)
        top, _s, rest = rel.partition("/")
        return "%s/%s/%s" % (top, new, rest) if top in self.made_dirs else "%s/%s" % (new, rel)


def _zip_version(names):
    best = None
    for n in names:
        n = n.replace("\\", "/")
        if n.endswith("/" + DB_REL):
            v = n[:-len(DB_REL) - 1]
            if "/" not in v and (best is None
                                 or _version_key(v) > _version_key(best)):
                best = v
    return best


def _game_files(path):
    """``(version, database bytes, program bytes or None)``."""
    if os.path.isdir(path):
        ver = find_version(path)
        if ver is None:
            raise ValueError(NOT_THIS_GAME)
        with open(os.path.join(path, ver, DB_REL), "rb") as f:
            db = f.read()
        prog = None
        p = os.path.join(path, ver, PROGRAM_REL)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                prog = f.read()
        return ver, db, prog
    low = path.lower()
    if low.endswith(".img"):
        raise ValueError(IMAGE_TEXT)
    if not low.endswith(".zip"):
        raise ValueError(NOT_THIS_GAME)
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            ver = _zip_version(names)
            if ver is None:
                raise ValueError(NOT_THIS_GAME)
            db = z.read(ver + "/" + DB_REL)
            prog = None
            if ver + "/" + PROGRAM_REL in names:
                prog = z.read(ver + "/" + PROGRAM_REL)
    except zipfile.BadZipFile as e:
        raise ValueError("Couldn't read this zip (%s)." % e)
    return ver, db, prog


class _Db(object):
    """A SQLite file held in memory: opened from a temporary copy."""

    def __init__(self, raw):
        fd, self.path = tempfile.mkstemp(prefix="pad_tbl_", suffix=".db")
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        self.con = sqlite3.connect(self.path)

    def data(self):
        self.con.commit()
        self.con.close()
        with open(self.path, "rb") as f:
            return f.read()

    def close(self):
        try:
            self.con.close()
        except sqlite3.Error:
            pass
        try:
            os.remove(self.path)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ------------------------------------------------------------------ settings
def _groups(con):
    """``{setting id: menu page title}`` from the menu tree (items in
    ``order``, each one's page the nearest item one ``level`` up)."""
    out = {}
    try:
        items = con.execute("SELECT title, type, data, level FROM menuitem "
                            "ORDER BY [order]").fetchall()
    except sqlite3.Error:
        return out
    stack = {}
    for title, kind, data, level in items:
        level = level or 0
        stack[level] = title
        for k in [k for k in stack if k > level]:
            del stack[k]
        if kind == "MenuItemSetting" and str(data or "").isdigit():
            out.setdefault(int(data), stack.get(level - 1) or "Settings")
    return out


def _num(text):
    try:
        f = float(text)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else None


def _row(sid, title, desc, options, inc, units, default, group):
    """One form row, plus ``choices`` (the stored text of each enum value)
    for writing it back.  None for a setting with no options to pick."""
    options = (options or "").strip()
    default = "" if default is None else str(default).strip()
    if not options or not default:
        return None
    unit = (" " + units.strip()) if units and units.strip() else ""
    row = {"name": title, "label": title, "group": group,
           "help": (desc or "").strip(), "id": sid}
    if ";" in options:
        vals, labels = options.split(";", 1)
        vals = [v.strip() for v in vals.split(",")]
        labels = [l.strip() for l in labels.split(",")]
        if len(labels) != len(vals) or default not in vals:
            return None
        row.update(kind="enum", labels=[l[:1].upper() + l[1:] for l in labels],
                   choices=vals)
        row.update(default=vals.index(default), min=0, max=len(vals) - 1,
                   step=1)
        return row
    vals = [v.strip() for v in options.split(",")]
    if len(vals) == 2 and None not in (_num(vals[0]), _num(vals[1])):
        lo, hi, d = _num(vals[0]), _num(vals[1]), _num(default)
        step = _num(inc) if inc not in (None, "") else 1
        if None in (lo, hi, d) or not step or step < 1:
            return None
        row.update(kind="number", default=d, min=lo, max=hi, step=step,
                   units=unit.strip())
        return row
    if default not in vals or len(set(vals)) != len(vals):
        return None
    row.update(kind="enum", labels=[v + unit for v in vals], choices=vals,
               default=vals.index(default), min=0, max=len(vals) - 1, step=1)
    return row


def settings_rows(con):
    groups = _groups(con)
    rows, seen = [], set()
    for (sid, title, desc, options, inc, units, default) in con.execute(
            "SELECT id, title, description, options, increments, units, "
            "[default] FROM setting ORDER BY id"):
        if not title:
            continue
        r = _row(sid, title.strip(), desc, options, inc, units, default,
                 groups.get(sid, "Settings"))
        if r is None:
            continue
        if r["name"] in seen:
            r["name"] = "%s (%d)" % (r["name"], sid)
        seen.add(r["name"])
        rows.append(r)
    return rows


# ------------------------------------------------------------------ program
_COOKIE = b"MEI\014\013\012\013\016"
_ENTRY = struct.Struct("!iiiiBc")


class _Program(object):
    """The PyInstaller archive at the end of TBL's ``start``: its table of
    contents and the PYZ of Python modules in it."""

    def __init__(self, raw):
        self.raw = raw
        c = raw.rfind(_COOKIE)
        if c < 0 or len(raw) - c < 24:
            raise ValueError("This isn't The Big Lebowski's game program.")
        self.cookie = c
        self.pkglen, self.tocpos, self.toclen, _pyv = struct.unpack(
            "!iiii", raw[c + 8:c + 24])
        self.start = len(raw) - self.pkglen
        p = self.start + self.tocpos
        end = p + self.toclen
        self.pyz = None
        while p < end:
            size, pos, ln, uln, _cf, kind = _ENTRY.unpack_from(raw, p)
            if kind == b"z":
                self.pyz = (p, pos, ln)
            p += size
        if self.pyz is None:
            raise ValueError("The game program has no Python modules.")
        _e, pos, ln = self.pyz
        z = raw[self.start + pos:self.start + pos + ln]
        if z[:4] != b"PYZ\0":
            raise ValueError("The game program's modules are unreadable.")
        self.pyz_raw = z
        tp = struct.unpack("!i", z[8:12])[0]
        import marshal
        self.toc = [(n if isinstance(n, str) else n.decode("latin-1"),
                     tuple(v)) for n, v in marshal.loads(z[tp:])]
        self.toc_at = tp

    def module(self, name):
        for n, (_pkg, pos, ln) in self.toc:
            if n == name:
                return zlib.decompress(self.pyz_raw[pos:pos + ln])
        return None

    def replaced(self, name, data):
        """The whole program with module *name* swapped for *data* (its
        new marshalled code)."""
        packed = zlib.compress(data, 9)
        body = bytearray(self.pyz_raw[:self.toc_at])
        new_toc = []
        for n, (pkg, pos, ln) in self.toc:
            if n == name:
                pos, ln = len(body), len(packed)
                body += packed
            new_toc.append((n, (pkg, pos, ln)))
        toc_at = len(body)
        body += _marshal_toc(new_toc)
        body[8:12] = struct.pack("!i", toc_at)
        e, pos, _ln = self.pyz
        raw, s = self.raw, self.start
        # the PYZ is the archive's last entry: the table of contents and
        # the cookie follow it
        if pos + len(self.pyz_raw) != self.tocpos:
            raise ValueError("The game program's layout is new to PAD.")
        toc = bytearray(raw[s + self.tocpos:s + self.tocpos + self.toclen])
        off = e - (s + self.tocpos)
        struct.pack_into("!ii", toc, off + 8, len(body), len(body))
        tocpos = pos + len(body)
        cookie = bytearray(raw[self.cookie:])
        pkglen = tocpos + len(toc) + len(cookie)
        struct.pack_into("!ii", cookie, 8, pkglen, tocpos)
        return bytes(raw[:s + pos]) + bytes(body) + bytes(toc) + bytes(cookie)


def _marshal_toc(toc):
    """Python 2.7 ``marshal`` of PyInstaller's PYZ table of contents:
    a list of ``(name, (ispkg, pos, length))``."""
    out = bytearray(b"[" + struct.pack("<i", len(toc)))
    for name, vals in toc:
        nb = name.encode("latin-1")
        out += b"(" + struct.pack("<i", 2)
        out += b"s" + struct.pack("<i", len(nb)) + nb
        out += b"(" + struct.pack("<i", len(vals))
        for v in vals:
            out += b"i" + struct.pack("<i", int(v))
    return bytes(out)


def default_scores(code):
    """``[(initials, full name, spans)]`` of the five made-up high scores in
    the attract module's code, best first; *spans* are the byte ranges of
    every copy of those initials in the queries."""
    found = {}
    for m in _DEFAULT_HS.finditer(code):
        slot = int(m.group(4))
        ini = m.group(1).decode("ascii")
        name = b" ".join(p for p in (m.group(2), m.group(3)) if p)
        found.setdefault(slot, [ini, name.decode("latin-1"), []])
    if sorted(found) != list(range(5)):
        return []
    by_ini = {}
    for slot, (ini, _n, _s) in found.items():
        by_ini.setdefault(ini, slot)
    if len(by_ini) != 5:
        return []
    pat = re.compile(rb"'(%s)' AS initials" % b"|".join(
        re.escape(i.encode("ascii")) for i in by_ini))
    for m in pat.finditer(code):
        found[by_ini[m.group(1).decode("ascii")]][2].append(m.span(1))
    return [tuple(found[i]) for i in range(5)]


def _slots(prog_raw):
    if not prog_raw:
        return []
    try:
        code = _Program(prog_raw).module(ATTRACT)
    except (ValueError, zlib.error, EOFError):
        return []
    out = []
    for i, (ini, name, _spans) in enumerate(default_scores(code or b"")):
        shown = ini.strip()
        out.append({"label": "HS/%d" % (i + 1), "display": SLOT_DISPLAY[i],
                    "initials": shown, "initials_max": INITIALS_MAX,
                    "name": "", "name_max": 0, "adjustment": None,
                    "initials_tip": INITIALS_TIP % (shown, name,
                                                    INITIALS_MAX)})
    return out


def patch_program(raw, names):
    """``(new program bytes, names written)``; the bytes are None when no
    name changes."""
    prog = _Program(raw)
    code = prog.module(ATTRACT)
    slots = default_scores(code or b"")
    if not slots:
        return None, 0
    buf = bytearray(code)
    n = 0
    for i, (ini, _name, spans) in enumerate(slots):
        want = (names.get("HS/%d" % (i + 1)) or {}).get("initials")
        if want is None:
            continue
        want = re.sub(r"[^A-Z0-9 ]", "", str(want).upper())[:3].strip()
        if not want or want == ini.strip():
            continue
        for a, b in spans:
            buf[a:b] = want.ljust(3).encode("ascii")
        n += 1
    if not n:
        return None, 0
    return prog.replaced(ATTRACT, bytes(buf)), n


# ------------------------------------------------------------------ API
def read(path):
    """:class:`~core.default_settings.Defaults` of The Big Lebowski: its
    update zip or an extracted project folder."""
    ver, db, prog = _game_files(path)
    with _Db(db) as d:
        try:
            rows = settings_rows(d.con)
        except sqlite3.Error as e:
            raise ValueError("Couldn't read the game's settings (%s)." % e)
    for r in rows:
        r.pop("choices", None)
        r.pop("id", None)
    return DS.Defaults(rows, _slots(prog), where=WHERE,
                       title="The Big Lebowski %s" % ver)


def patch_db(raw, values):
    """``(new database bytes, settings written)``."""
    with _Db(raw) as d:
        n = 0
        for r in settings_rows(d.con):
            if r["name"] not in values:
                continue
            v = DS.clamp(r, values[r["name"]])
            if v == r["default"]:
                continue
            text = r["choices"][v] if r["kind"] == "enum" else str(v)
            d.con.execute("UPDATE setting SET [default] = ?, value = ? "
                          "WHERE id = ?", (text, text, r["id"]))
            n += 1
        if not n:
            return None, 0
        return d.data(), n


def bake(source, values, names, log=None):
    """``(n, {relative path: new bytes})`` for TBL project folder *source*:
    its ``database_default.db`` with the new defaults, and its ``start``
    with the new high-score initials."""
    ver = find_version(source)
    if ver is None:
        return 0, {}
    files = {}
    n_set = n_hs = 0
    if values:
        rel = ver + "/" + DB_REL
        with open(os.path.join(source, ver, DB_REL), "rb") as f:
            new, n_set = patch_db(f.read(), values)
        if new is not None:
            files[rel] = new
    p = os.path.join(source, ver, PROGRAM_REL)
    if names and os.path.isfile(p):
        with open(p, "rb") as f:
            new, n_hs = patch_program(f.read(), names)
        if new is not None:
            files[ver + "/" + PROGRAM_REL] = new
    if not files:
        return 0, {}
    if log:
        log("  Default settings: %d setting(s) and %d high-score name(s) "
            "written into %s." % (n_set, n_hs, ", ".join(sorted(files))),
            "info")
    return n_set + n_hs, files
