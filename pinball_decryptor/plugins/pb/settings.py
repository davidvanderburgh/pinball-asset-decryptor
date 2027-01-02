"""PAD-2140: Pinball Brothers factory default settings and high scores.

Alien, ABBA and Queen run on FreeWPC: their rules program ``pinprog`` (an
x86-64 Linux ELF, not position-independent) carries every operator
adjustment as a compiled table of 32-byte records::

    struct adjustment {
        const char *name;                 /* "BALLS/GAME" */
        struct adjustment_value *values;  /* {U8 min, max, step; render fn} */
        U8 factory_default;
        U8 *nvram;                        /* the live value */
    };

one table per menu (standard, pricing, high scores, feature, ...), each ended
by a NULL name.  On a fresh machine - or when a factory reset, or a bad
checksum, throws the stored settings away - the program copies each
``factory_default`` into the live value.  So writing a new default byte
into ``pinprog`` is what the machine then starts with.

The high scores a fresh machine starts with are two more arrays:
``default_high_score_initials[5][3]`` (grand champion first) and the
scores, five 5-byte BCD numbers right after them.

Queen ships its symbols, Alien doesn't, so both are found by shape: a record
is real when its name is an upper-case caption, its value block sits in the
file, its render function in the code and its live value in writable data.  The
table is named by a caption it holds ("BALLS/GAME" is the standard table).

Five rows are left out: a machine's country preset overrides LANGUAGE,
CLOCK STYLE, DATE STYLE, DIGIT SEPARATOR and PRICING TYPE whatever the
program says, so a default written there would not show.

Every edit is in place and the same size; the file never moves.
"""

import os
import re
import struct
import tarfile

from ...core import default_settings as DS

PROGRAM = "pinprog"

WHERE = ("These are the defaults compiled into the game program. A fresh "
         "machine, or one after a factory reset, starts with them.")
INITIALS_MAX = 3
INITIALS_TIP = ("In the game: \"%s\".\nUp to %d letters. The game shows them "
                "on its high-score pages until someone beats the score.")

#: The machine's country preset sets these itself.
LOCALE_ROWS = frozenset(("LANGUAGE", "CLOCK STYLE", "DATE STYLE",
                         "DIGIT SEPARATOR", "PRICING TYPE"))

#: A table is named by a caption it holds; the biggest table no caption
#: names is the game's own feature menu.
_TABLE_KEYS = (("BALLS/GAME", "Standard"), ("FREE PLAY", "Pricing"),
               ("HIGH SCORE TABLE", "High Scores"),
               ("COLUMN WIDTH", "Printer"), ("EXPO MODE", "Debug"))

_CAPTION = re.compile(rb"^[A-Z0-9][A-Z0-9 ./%#'&()!?,:+\-]{1,39}$")
_REC = struct.Struct("<QQB7xQ")
_PT_LOAD, _PF_X, _PF_W = 1, 1, 2

SLOT_DISPLAY = ("Grand Champion", "High Score 1", "High Score 2",
                "High Score 3", "High Score 4")


# ------------------------------------------------------------------ ELF
class _Elf(object):
    def __init__(self, raw):
        if raw[:4] != b"\x7fELF" or raw[4] != 2:
            raise ValueError("This isn't a Pinball Brothers game program.")
        self.raw = raw
        phoff = struct.unpack_from("<Q", raw, 0x20)[0]
        n = struct.unpack_from("<H", raw, 0x38)[0]
        self.segs = []
        for i in range(n):
            t, fl, off, va, _pa, fs, ms, _al = struct.unpack_from(
                "<IIQQQQQQ", raw, phoff + i * 56)
            if t == _PT_LOAD:
                self.segs.append((off, va, fs, ms, fl))

    def fo(self, va):
        for off, v, fs, _ms, _fl in self.segs:
            if v <= va < v + fs:
                return off + va - v
        return None

    def va(self, fo):
        for off, v, fs, _ms, _fl in self.segs:
            if off <= fo < off + fs:
                return v + fo - off
        return None

    def is_code(self, va):
        return any(v <= va < v + fs and fl & _PF_X
                   for _off, v, fs, _ms, fl in self.segs)

    def is_writable(self, va):
        return any(v <= va < v + ms and fl & _PF_W
                   for _off, v, _fs, ms, fl in self.segs)

    def cstr(self, va, limit=48):
        o = self.fo(va)
        if o is None:
            return None
        end = self.raw.find(b"\0", o, o + limit)
        return None if end < 0 else self.raw[o:end]


# ------------------------------------------------------------------ tables
def _record(elf, off):
    """``(caption, default, min, max, step, render, default offset)`` of
    the adjustment record at file offset *off*, or None."""
    if off + _REC.size > len(elf.raw):
        return None
    name, vals, dflt, nv = _REC.unpack_from(elf.raw, off)
    cap = elf.cstr(name)
    if cap is None or not (cap == b"" or _CAPTION.match(cap)):
        return None
    vo = elf.fo(vals)
    if vo is None or vo + 16 > len(elf.raw):
        return None
    lo, hi, step = elf.raw[vo], elf.raw[vo + 1], elf.raw[vo + 2]
    render = struct.unpack_from("<Q", elf.raw, vo + 8)[0]
    if not step or hi < lo or not elf.is_code(render) or not elf.is_writable(nv):
        return None
    return (cap.decode("ascii"), dflt, lo, hi, step, render, off + 16)


def _tables(elf):
    """Every adjustment table: ``[[record, ...], ...]`` in file order."""
    out = []
    for off, _v, fs, _ms, fl in elf.segs:
        if fl & _PF_X:
            continue
        k, end = off - off % 8, off + fs - _REC.size
        while k < end:
            run, j = [], k
            while j < end:
                r = _record(elf, j)
                if r is None:
                    break
                run.append(r)
                j += _REC.size
            if len([r for r in run if r[0]]) >= 3:
                out.append(run)
                k = j
            else:
                k += 8
    return out


def _render_words(elf, render):
    """``{0: ..., 1: ...}`` for a YES/NO or ON/OFF value printer, else None:
    the first two strings the function points at say which."""
    o = elf.fo(render)
    if o is None:
        return None
    code, seen = elf.raw[o:o + 0x30], []
    for i in range(len(code) - 3):
        v = struct.unpack_from("<I", code, i)[0]
        if v > 0x400000:
            s = elf.cstr(v, 8)
            if s in (b"YES", b"NO", b"ON", b"OFF"):
                seen.append(s)
        if len(seen) == 2:
            break
    pair = set(seen)
    if pair == {b"YES", b"NO"}:
        return {0: "No", 1: "Yes"}
    if pair == {b"ON", b"OFF"}:
        return {0: "Off", 1: "On"}
    return None


def adjustments(raw):
    """``[(row, default offset)]`` of a ``pinprog``: the tab's rows, each
    with the file offset of its factory-default byte."""
    elf = _Elf(raw)
    tables = _tables(elf)
    named, rest = {}, []
    for t in tables:
        caps = {r[0] for r in t}
        group = next((g for key, g in _TABLE_KEYS if key in caps), None)
        if group and group not in named:
            named[group] = t
        else:
            rest.append(t)
    if "Standard" not in named:
        raise ValueError("This game program has no adjustment table the app "
                         "knows.")
    # the game's own menu: the biggest table left whose live values sit
    # beside the standard ones (the NOT USED spares share a caption)
    if rest:
        feat = max(rest, key=lambda t: len({r[0] for r in t}))
        if len({r[0] for r in feat}) >= 5:
            named["Feature"] = feat
            rest.remove(feat)
    named["Other"] = [r for t in rest for r in t]
    order = ("Standard", "Pricing", "Feature", "High Scores", "Printer",
             "Debug", "Other")
    rows, seen = [], set()
    for group in order:
        for cap, dflt, lo, hi, step, render, doff in named.get(group, ()):
            if not cap or cap == "NOT USED" or cap in LOCALE_ROWS:
                continue
            name = "%s/%s" % (group, cap)
            if name in seen:
                continue
            seen.add(name)
            base = {"name": name, "label": cap,
                    "group": group, "help": "", "status": None,
                    "default": dflt, "min": lo, "max": hi, "step": step}
            words = _render_words(elf, render) if (lo, hi) == (0, 1) else None
            if words:
                row = dict(base, kind="enum", labels=words)
            else:
                row = dict(base, kind="number", labels=None)
            rows.append((row, doff))
    return rows


# ------------------------------------------------------------------ scores
def _bcd(b):
    return all((c >> 4) <= 9 and (c & 15) <= 9 for c in b)


def high_scores(raw):
    """``(initials offset, [(initials, score)] * 5)`` of a ``pinprog``: the
    15 letters of ``default_high_score_initials`` then five 5-byte BCD
    scores, best first.  None when the program has none."""
    elf = _Elf(raw)
    pat = re.compile(rb"[A-Z0-9 ]{15}\x00")
    for off, _v, fs, _ms, fl in elf.segs:
        if fl & _PF_X:
            continue
        for m in pat.finditer(raw, off, off + fs):
            o = m.start()
            if o % 16:
                continue
            sc = raw[o + 16:o + 41]
            if len(sc) < 25 or not _bcd(sc):
                continue
            nums = [int(sc[i:i + 5].hex()) for i in range(0, 25, 5)]
            # a real table has no score of 0 (ABBA 1.45 has other data of this shape before it, PAD-2798)
            if not all(nums) or nums != sorted(nums, reverse=True):
                continue
            ini = raw[o:o + 15].decode("ascii")
            return o, [(ini[i:i + 3], nums[i // 3])
                       for i in range(0, 15, 3)]
    return None


def _slots(raw):
    found = high_scores(raw)
    if not found:
        return []
    out = []
    for i, (ini, score) in enumerate(found[1]):
        shown = ini.strip()
        out.append({"label": "HSTD/%d" % (i + 1), "display": SLOT_DISPLAY[i],
                    "initials": shown, "initials_max": INITIALS_MAX,
                    "name": "", "name_max": 0, "adjustment": None,
                    "score_text": "{:,}".format(score),
                    "initials_tip": INITIALS_TIP % (shown, INITIALS_MAX)})
    return out


# ------------------------------------------------------------------ reading
def find_program(root):
    """The ``pinprog`` of project folder *root* (``game/<title>/pinprog``),
    or None."""
    best = None
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root).replace("\\", "/")
        if rel == ".":
            dirnames[:] = [d for d in dirnames
                           if d not in ("text", ".orig", "logs", "build")]
        if rel.count("/") >= 2:
            dirnames[:] = []
        if PROGRAM in filenames:
            p = os.path.join(dirpath, PROGRAM)
            if best is None or len(p) < len(best):
                best = p
    return best


def _program_bytes(path):
    if os.path.isdir(path):
        p = find_program(path)
        if p is None:
            raise ValueError("This folder has no game program (%s)."
                             % PROGRAM)
        with open(p, "rb") as f:
            return f.read()
    if path.lower().endswith(".iso"):
        raise ValueError("A restore image can't be read in place. Extract "
                         "it first, then pick the project folder.")
    with open(path, "rb") as f:
        head = f.read(4)
    if head == b"\x7fELF":
        with open(path, "rb") as f:
            return f.read()
    try:
        with tarfile.open(path, "r:*") as tar:
            for m in tar:
                if m.isfile() and m.name.rsplit("/", 1)[-1] == PROGRAM:
                    return tar.extractfile(m).read()
    except tarfile.TarError as e:
        raise ValueError("Couldn't read this update file (%s)." % e)
    raise ValueError("This update file carries no game program, so it has "
                     "no defaults to change. Pick the game's full update.")


def read(path):
    """:class:`~core.default_settings.Defaults` of a Pinball Brothers game:
    its ``.upd``, a project folder, or the ``pinprog`` itself."""
    raw = _program_bytes(path)
    rows = [r for r, _o in adjustments(raw)]
    return DS.Defaults(rows, _slots(raw), where=WHERE)


# ------------------------------------------------------------------ writing
def patch(raw, values, names):
    """``(new bytes, settings written, names written)`` of program *raw*."""
    buf = bytearray(raw)
    n_set = 0
    for row, doff in adjustments(raw):
        if row["name"] not in (values or {}):
            continue
        v = DS.clamp(row, values[row["name"]])
        if v == row["default"]:
            continue
        buf[doff] = v
        n_set += 1
    n_hs = 0
    found = high_scores(raw) if names else None
    if found:
        o, slots = found
        for i, (ini, _score) in enumerate(slots):
            want = (names.get("HSTD/%d" % (i + 1)) or {}).get("initials")
            if want is None:
                continue
            want = re.sub(r"[^A-Z0-9 ]", "", str(want).upper())[:3].strip()
            if not want or want == ini.strip():
                continue
            buf[o + 3 * i:o + 3 * i + 3] = want.ljust(3).encode("ascii")
            n_hs += 1
    return bytes(buf), n_set, n_hs


def bake(source, values, names, log=None, programs=None):
    """``(n, {relative path: new bytes})`` for PB project folder *source*.
    *programs* (``{rel: file}``) starts a program from an already patched
    copy (the Text tab's edits) instead of the project's own."""
    p = find_program(source)
    if p is None:
        return 0, {}
    rel = os.path.relpath(p, source).replace("\\", "/")
    src = (programs or {}).get(rel, p)
    with open(src, "rb") as f:
        raw = f.read()
    new, n_set, n_hs = patch(raw, values or {}, names or {})
    if not (n_set or n_hs):
        return 0, {}
    if log:
        log("  Default settings: %d setting(s) and %d high-score name(s) "
            "written into %s." % (n_set, n_hs, rel), "info")
    return n_set + n_hs, {rel: new}
