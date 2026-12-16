"""PAD-2140: Barrels of Fun factory default settings and high scores.

A Barrels of Fun game (Godot 4) builds its settings in script: the shared
``res://cooper/autoload_stems/settings_stem.gdc`` fills tables such as
``standard["balls_per_game"] = {"type": "INT", "min_value": 1, ...,
"current": 3, "default": 3, ...}`` and the title's own
``res://autoloads/settings.gdc`` adds or replaces entries (and may set
``audio.x.current = ...``).  On boot, ``load_all_settings`` reads
``user://user_settings.cfg``; when neither it nor its backup loads, the game
saves the literal values - so the literals ARE the factory defaults, and a
reset-to-defaults copies ``default`` over ``current``.  The default high
scores sit in ``res://autoloads/data.gdc`` the same way
(``classic_scores["grand_champ"] = {"inits": "SARAH", "score": ...}``).

The scripts are Godot's compiled token buffers (:mod:`gdc_tokens`).  Baking
re-points the ``current`` / ``default`` (and ``inits``) literals at new
constants, and the Write packs the changed ``.gdc`` files back into the game
binary's PCK (``may_packer.pack_pck(extra=...)``), as it does any other
changed file.

What the tab reads is the game binary (``*.x86_64``) inside the project
folder the Extract tab made; the ``.fun`` itself is an encrypted archive of
several gigabytes, too slow to open on every visit.
"""
from __future__ import annotations

import os
import re
import struct

from ...core import default_settings as DS
from . import gd_text as T
from . import gdc_tokens as G

STEM = "cooper/autoload_stems/settings_stem.gdc"
GAME = "autoloads/settings.gdc"
DATA = "autoloads/data.gdc"
SCRIPTS = (STEM, GAME, DATA)
#: the same scripts shipped as GDScript source (Spooky's Looney Tunes)
SOURCES = {p[:-1]: p for p in SCRIPTS}

# Tables a fresh machine shows in its operator menu (NET rows are the Wi-Fi
# setup, not a default worth baking).
SKIP_TYPES = ("NET",)
MAX_STEPS = 400          # a float row becomes a pick list of its steps
INITIALS_MAX = 10        # the game's own "MAXIMUM INITIALS LENGTH" cap

WHERE = ("A fresh machine starts with these settings and high scores. A "
         "machine that has saved its own settings keeps them until they "
         "are reset to factory defaults.")
FUN_WHERE = ("These come from the game inside its update. Extract the .fun "
             "file, then pick its project folder on the Write tab to see and "
             "change them.")
INITIALS_TIP = ("The name shown for this score on a fresh machine (%s in "
                "the stock game). Up to %d letters.")


class BofSettingsError(ValueError):
    pass


# -- the game binary --------------------------------------------------------
def find_binary(path):
    """The main game binary: *path* itself, or the largest ``*.x86_64`` at
    the top of a project folder (Bon Jovi's image adds a small second one)."""
    if not path:
        return None
    if os.path.isfile(path):
        return path if path.lower().endswith(".x86_64") else None
    if not os.path.isdir(path):
        return None
    best = None
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if name.lower().endswith(".x86_64") and os.path.isfile(full):
            size = os.path.getsize(full)
            if best is None or size > best[0]:
                best = (size, full)
    return best[1] if best else None


def _decrypt_entry(raw, key):
    """A Godot ``FileAccessEncrypted`` body (md5, u64 length, iv, data)."""
    from .pck_directory import _aes_cfb
    length = struct.unpack_from("<Q", raw, 16)[0]
    iv = raw[24:40]
    body = _aes_cfb(key, iv, raw[40:], encrypt=False)
    return body[:length]


def _encrypt_entry(plain, key, like):
    """Encrypt *plain* the way the PCK holds *like* (same iv)."""
    import hashlib
    from .pck_directory import _aes_cfb
    iv = like[24:40]
    pad = (16 - len(plain) % 16) % 16
    body = _aes_cfb(key, iv, plain + b"\0" * pad, encrypt=True)
    return (hashlib.md5(plain).digest() + struct.pack("<Q", len(plain))
            + iv + body)


def read_scripts(binary, start=0, length=None):
    """``{script: (plain bytes, entry, raw bytes)}`` for SCRIPTS found, keyed
    by their ``.gdc`` path (without ``res://``, as Godot 4.4+ packs store
    them) also when the game ships the ``.gd`` source (``entry["praw"]`` has
    the path as packed).  *start* / *length*: the game binary sits there
    inside *binary* (an update's plain tar)."""
    from . import pck_directory
    d = pck_directory.read(binary, start, length)
    if d is None:
        raise BofSettingsError("This isn't a Godot game with a readable "
                               "file directory.")
    out = {}
    with open(pck_directory._long_path(binary), "rb") as f:
        for e in d.entries:
            path = e["praw"].rstrip(b"\0").decode("utf-8", "replace")
            path = path[6:] if path.startswith("res://") else path
            path = SOURCES.get(path, path)
            if path not in SCRIPTS or path in out and path.endswith(".gdc") \
                    and out[path][0][:4] == b"GDSC":
                continue
            f.seek(start + d.pck_off + d.base + e["ofs"])
            raw = f.read(e["size"])
            plain = raw
            if e["flags"] & 1:
                if not d.key:
                    continue
                plain = _decrypt_entry(raw, d.key)
            out[path] = (plain, e, raw)
    return out, d


def _script(data):
    """``(module, parsed)``: :mod:`gdc_tokens` for a compiled script,
    :mod:`gd_text` for source."""
    if bytes(data[:4]) == b"GDSC":
        return G, G.Gdc(data)
    return T, T.GdText(data)


# -- rows -------------------------------------------------------------------
def _sentence(text):
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    text = text[0].upper() + text[1:].lower()
    return text if text.endswith((".", "!", "?")) else text + "."


def _label(display, key):
    s = re.sub(r"^\s*\d+\.\s*", "", str(display or "")).strip()
    return s or key.replace("_", " ").upper()


def _float_steps(lo, hi, inc):
    if not (inc and inc > 0) or hi < lo:
        return None
    n = int(round((hi - lo) / inc)) + 1
    if n < 2 or n > MAX_STEPS:
        return None
    return [round(lo + i * inc, 6) for i in range(n)]


def _fmt(v):
    return ("%g" % v) if isinstance(v, float) else str(v)


def _row(table, key, f):
    """A tab row for one setting, or None when it can't be one."""
    typ = str(f.get("type") or "")
    if typ in SKIP_TYPES or "current" not in f:
        return None
    cur = f["current"]
    name = "%s.%s" % (table, key)
    row = {"name": name, "label": _label(f.get("display_string"), key),
           "group": table.replace("_", " ").title(),
           "help": _sentence(f.get("desc")), "step": 1, "labels": None}
    opts = f.get("options")
    if isinstance(opts, list) and opts and isinstance(cur, int) \
            and not isinstance(cur, bool):
        labels = [str(o) for o in opts]
        if not 0 <= cur < len(labels):
            return None
        row.update(kind="enum", default=cur, min=0, max=len(labels) - 1,
                   labels=labels, _game="index")
        return row
    if isinstance(cur, bool):
        row.update(kind="toggle", default=int(cur), min=0, max=1,
                   labels=["Off", "On"], _game="bool")
        return row
    lo, hi, inc = f.get("min_value"), f.get("max_value"), f.get("increments")
    if isinstance(cur, int) and all(isinstance(x, int) and not isinstance(x, bool)
                                    for x in (lo, hi)):
        step = inc if isinstance(inc, int) and inc > 0 else 1
        row.update(kind="number", default=cur, min=lo, max=hi, step=step,
                   _game="int")
        return row
    if isinstance(cur, (int, float)) and all(isinstance(x, (int, float))
                                             for x in (lo, hi, inc)):
        steps = _float_steps(float(lo), float(hi), float(inc))
        if not steps:
            return None
        near = min(range(len(steps)), key=lambda i: abs(steps[i] - cur))
        if abs(steps[near] - cur) > 1e-6:
            return None
        row.update(kind="enum", default=near, min=0, max=len(steps) - 1,
                   labels=[_fmt(s) for s in steps], _game="float",
                   _steps=steps)
        return row
    return None


def settings_table(scripts):
    """``{(table, key): fields}`` after the title's script has run over the
    shared one, in the order the operator menu lists them."""
    merged = {}
    for path in (STEM, GAME):
        if path not in scripts:
            continue
        M, g = _script(scripts[path][0])
        for table, key, fields, _spots in M.dict_assignments(g):
            merged[(table, key)] = dict(fields)
        for table, key, field, value, _spot in M.attr_assignments(g):
            if (table, key) in merged and field in ("current", "default"):
                merged[(table, key)][field] = value
    return merged


def rows_from(scripts):
    out = []
    for (table, key), f in settings_table(scripts).items():
        r = _row(table, key, f)
        if r is not None:
            out.append(r)
    return out


def slots_from(scripts):
    if DATA not in scripts:
        return []
    M, g = _script(scripts[DATA][0])
    out = []
    for table, key, f, spots in M.dict_assignments(g):
        ini = f.get("inits")
        if not isinstance(ini, str) or "inits" not in spots:
            continue
        shown = ini.strip()
        out.append({"label": "%s.%s" % (table, key),
                    "display": str(f.get("title") or key).strip().title(),
                    "initials": shown, "initials_max": INITIALS_MAX,
                    "name": "", "name_max": 0, "adjustment": None,
                    "initials_tip": INITIALS_TIP % (shown or "blank",
                                                    INITIALS_MAX)})
    return out


def read(path):
    """:class:`~core.default_settings.Defaults` of a Barrels of Fun game:
    its game binary, or the project folder holding it."""
    if path and path.lower().endswith(".fun"):
        return DS.Defaults([], [], where=FUN_WHERE)
    binary = find_binary(path)
    if not binary:
        raise BofSettingsError("No Barrels of Fun game binary (.x86_64) "
                               "found there.")
    scripts, _d = read_scripts(binary)
    if STEM not in scripts and GAME not in scripts:
        raise BofSettingsError("This game's settings scripts couldn't be "
                               "read.")
    rows = [{k: v for k, v in r.items() if not k.startswith("_")}
            for r in rows_from(scripts)]
    return DS.Defaults(rows, slots_from(scripts), where=WHERE,
                       title=os.path.splitext(os.path.basename(binary))[0])


def prefer_project(src, project):
    """The tab reads the project folder's game binary instead of a .fun."""
    return bool(src and src.lower().endswith(".fun") and find_binary(project))


# -- bake -------------------------------------------------------------------
def _game_value(row, value):
    kind = row["_game"]
    if kind == "bool":
        return bool(value)
    if kind == "float":
        return float(row["_steps"][value])
    return int(value)


def bake_scripts(scripts, values, names, log=None):
    """``(n, {pck path: new plain bytes})`` with *values* and *names* set."""
    def _log(msg, sev="info"):
        if log:
            log(msg, sev)

    rows = {r["name"]: r for r in rows_from(scripts)}
    want = {}
    for name, v in (values or {}).items():
        r = rows.get(name)
        if r is None:
            _log("  ! %s isn't a setting of this game; skipped." % name,
                 "warning")
            continue
        v = DS.clamp(r, int(v))
        want[tuple(name.split(".", 1))] = (_game_value(r, v), r)
    out, n = {}, 0
    for path in (STEM, GAME):
        if path not in scripts or not want:
            continue
        M, g = _script(scripts[path][0])
        hit = False
        for table, key, _f, spots in M.dict_assignments(g):
            if (table, key) in want:
                for field in ("current", "default"):
                    if field in spots:
                        M.set_value(g, spots[field], want[(table, key)][0])
                        hit = True
        for table, key, field, _v, spot in M.attr_assignments(g):
            if (table, key) in want and field in ("current", "default"):
                M.set_value(g, spot, want[(table, key)][0])
                hit = True
        if hit and T.GdText is not type(g) or hit and \
                g.to_bytes() != bytes(scripts[path][0]):
            out[path] = g.to_bytes()
    for (table, key), (gv, r) in want.items():
        n += 1
        shown = r["labels"][r["labels"].index(_fmt(gv))] \
            if r["kind"] == "enum" and r["_game"] == "float" else (
                r["labels"][int(gv)] if r["labels"] else gv)
        _log("  %s: %s" % (r["label"], shown), "info")
    if names and DATA in scripts:
        M, g = _script(scripts[DATA][0])
        hit = False
        for table, key, f, spots in M.dict_assignments(g):
            slot = names.get("%s.%s" % (table, key))
            if not slot or "inits" not in spots:
                continue
            ini = str(slot.get("initials") or "").upper().strip()[:INITIALS_MAX]
            if not ini or ini == f.get("inits"):
                continue
            M.set_value(g, spots["inits"], ini)
            hit, n = True, n + 1
            _log("  %s: %s" % (str(f.get("title") or key).title(), ini), "info")
        if hit and T.GdText is not type(g) or hit and \
                g.to_bytes() != bytes(scripts[DATA][0]):
            out[DATA] = g.to_bytes()
    return n, out


def bake(source, values, names, log=None):
    """``(n, {pck path: bytes as packed})`` for the game binary *source*
    (or the project folder holding it): each changed script, encrypted again
    when the PCK holds it encrypted."""
    binary = find_binary(source)
    if not binary:
        raise BofSettingsError("No game binary to read the settings from.")
    scripts, d = read_scripts(binary)
    n, plain = bake_scripts(scripts, values, names, log)
    files = {}
    for path, data in plain.items():
        _p, e, raw = scripts[path]
        files[path] = _encrypt_entry(data, d.key, raw) if e["flags"] & 1 \
            else data
    return n, files
