"""PAD-2140: American Pinball factory default settings and high scores.

Every AP game (Houdini, Hot Wheels, Oktoberfest, Legends of Valhalla, Galactic
Tank Force, Barry-O's BBQ) is a SkeletonGame / PyProcGame tree that ships two
plain YAML templates in its package:

``config/game_default_settings.yaml``
    One block per menu group (``Standard``, ``Pricing``, ...), one entry per
    setting: ``options`` (a ``[low, high]`` pair with ``increments``, read as
    Python's ``range(low, high, increments)``, or a list of choices) and
    ``default``.  The file's own header says it: the game loads it with
    ``local_config/game_user_settings.yaml``, and any setting the user file
    lacks takes the default here - so a fresh machine (or a factory reset,
    which empties the user file) starts with exactly these.

``config/game_default_data.yaml``
    The audits and high scores a fresh machine starts with:
    ``ClassicHighScores`` (a list of ``{inits, score}``, best first) and one
    ``...Champ`` list per mode champion.

Some packages carry both files twice (``config/`` and ``<game>/config/``,
byte-identical); a bake writes every copy.

The app ships no YAML library, and the files carry comments worth keeping, so
this reads the narrow shape these templates use and edits a value in place.
"""

import os
import re
import zipfile

from ...core import default_settings as DS

SETTINGS_FILE = "game_default_settings.yaml"
DATA_FILE = "game_default_data.yaml"
# Some packages (Houdini, Legends of Valhalla) also ship a filled-in user
# settings file.  A fresh machine starts from it, over the template, so its
# values are the real factory defaults and the bake writes them too.
USER_FILE = "game_user_settings.yaml"

WHERE = ("These are the defaults in the game's own settings file. A fresh "
         "machine, or one after a factory reset, starts with them.")
INITIALS_MAX = 8
INITIALS_TIP = ("On the package: \"%s\".\nUp to %d letters. The game shows "
                "them on its high-score pages until someone beats the score.")


# ------------------------------------------------------------------ parsing
def _strip_comment(text):
    """*text* without a trailing ``# comment`` (one outside quotes)."""
    q = None
    for i, ch in enumerate(text):
        if q:
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    return text.rstrip()


def _scalar(tok):
    tok = tok.strip()
    if len(tok) >= 2 and tok[0] == tok[-1] == "'":
        return tok[1:-1].replace("''", "'")
    if len(tok) >= 2 and tok[0] == tok[-1] == '"':
        return tok[1:-1]
    if tok in ("True", "true"):
        return True
    if tok in ("False", "false"):
        return False
    try:
        return int(tok)
    except ValueError:
        pass
    try:
        return float(tok)
    except ValueError:
        return tok


def _split_list(text):
    """``[a, 'b', 3]`` -> its raw tokens (no nesting in these files)."""
    inner = text.strip()[1:-1]
    toks, cur, q = [], "", None
    for ch in inner:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
            cur += ch
        elif ch == ",":
            toks.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        toks.append(cur.strip())
    return toks


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def parse_settings(text):
    """The entries of a ``game_default_settings.yaml``, in file order:
    ``[{group, key, line, attrs: {name: (raw text, line no.)}}]``."""
    out, group, entry = [], None, None
    for no, raw in enumerate(text.splitlines()):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        line = _strip_comment(raw)
        if not line.strip():
            continue
        ind = _indent(line)
        body = line.strip()
        if ind == 0:
            group = body[:-1].strip() if body.endswith(":") else None
            entry = None
            continue
        if group is None:
            continue
        if body.endswith(":") and (entry is None or ind <= entry["indent"]):
            entry = {"group": group, "key": str(_scalar(body[:-1])),
                     "line": no, "indent": ind, "attrs": {}}
            out.append(entry)
            continue
        if entry is not None and ind > entry["indent"] and ":" in body:
            k, v = body.split(":", 1)
            entry["attrs"][k.strip()] = (v.strip(), no)
    return out


def _row(entry):
    """The tab's row for one entry, or None for one it can't edit."""
    attrs = entry["attrs"]
    if "options" not in attrs or "default" not in attrs:
        return None
    opts_raw = attrs["options"][0]
    if not (opts_raw.startswith("[") and opts_raw.endswith("]")):
        return None
    toks = _split_list(opts_raw)
    opts = [_scalar(t) for t in toks]
    default = _scalar(attrs["default"][0])
    name = "%s/%s" % (entry["group"], entry["key"])
    base = {"name": name, "label": entry["key"], "group": entry["group"],
            "help": "", "status": None}
    inc = _scalar(attrs["increments"][0]) if "increments" in attrs else None
    ints = all(isinstance(o, int) and not isinstance(o, bool) for o in opts)
    if (inc is not None and len(opts) == 2 and ints
            and isinstance(inc, int) and inc > 0
            and isinstance(default, int) and not isinstance(default, bool)):
        lo, hi = opts
        if hi <= lo:
            return None
        top = lo + ((hi - 1 - lo) // inc) * inc
        return dict(base, kind="number", default=default, min=lo, max=top,
                    step=inc, labels=None, tokens=None)
    try:
        idx = opts.index(default)
    except ValueError:
        return None
    labels = {i: (o if isinstance(o, str) else
                  ("On" if o is True else "Off" if o is False else "%s" % o))
              for i, o in enumerate(opts)}
    return dict(base, kind="enum", default=idx, min=0, max=len(opts) - 1,
                step=1, labels=labels, tokens=toks)


def settings_rows(text):
    rows = []
    seen = set()
    for e in parse_settings(text):
        r = _row(e)
        if r is not None and r["name"] not in seen:
            seen.add(r["name"])
            rows.append(r)
    return rows


_HS_LINE = re.compile(
    r"^(?P<lead>\s*-\s*\{\s*inits:\s*)(?P<inits>'[^']*'|\"[^\"]*\"|[^,}]*?)"
    r"(?P<rest>\s*,\s*score:\s*(?P<score>[^,}]+?)\s*[,}].*)$")


#: the other record tables a data template holds beside ClassicHighScores:
#: AP's "...Champ", Spooky Rick and Morty's "...HSD", Alice Cooper's
#: "...HighScoreData", "...TimeData" and co-op "...ScoreData1"
_RECORD_BLOCK = re.compile(r"(Champ|HSD|ScoreData\d*|TimeData)$", re.I)
#: what the tab leaves off a record table's name ("AliceHighScoreData" ->
#: "Alice High Score", "1v3CoOPScoreData2" -> "1v3 Co OP Score 2")
_RECORD_SUFFIX = re.compile(r"(?:HSD|Data(\d*))$")


def _human(key):
    """``JailEscapeChamp`` -> ``Jail Escape Champ``, ``ADVBloodDome`` ->
    ``ADV Blood Dome``, ``CoOPScore1`` -> ``Co OP Score 1``."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"
               r"|(?<=[A-Za-z])(?=\d+$)", " ", key)
    return s[:1].upper() + s[1:]


def parse_data(text):
    """The high-score slots of a ``game_default_data.yaml``:
    ``[{label, display, initials, score, line}]``."""
    out, block, n = [], None, 0
    for no, raw in enumerate(text.splitlines()):
        if raw.strip() and _indent(raw) == 0 and not raw.startswith("#"):
            body = _strip_comment(raw).strip()
            block = body[:-1] if body.endswith(":") else None
            n = 0
            continue
        if block is None or not (block == "ClassicHighScores"
                                 or _RECORD_BLOCK.search(block)):
            continue
        m = _HS_LINE.match(raw)
        if not m:
            continue
        n += 1
        inits = str(_scalar(m.group("inits")))
        if block == "ClassicHighScores":
            label = "ClassicHighScores/%d" % n
            display = ("Grand Champion" if n == 1
                       else "High Score %d" % (n - 1))
        else:
            label = "%s/%d" % (block, n)
            display = (_human(_RECORD_SUFFIX.sub(r"\1", block))
                       + ("" if n == 1 else " %d" % n))
        out.append({"label": label, "display": display, "initials": inits,
                    "score": _scalar(m.group("score")), "line": no})
    return out


def _slots(text):
    return [{"label": s["label"], "display": s["display"],
             "initials": s["initials"], "initials_max": INITIALS_MAX,
             "name": "", "name_max": 0, "adjustment": None,
             "score_text": "{:,}".format(s["score"])
             if isinstance(s["score"], int) else str(s["score"]),
             "initials_tip": INITIALS_TIP % (s["initials"], INITIALS_MAX)}
            for s in parse_data(text)]


# ------------------------------------------------------------------ reading
def _members(names):
    """``(settings files, data files)`` among *names*: every copy, the
    shortest path (the one the game runs from) first."""
    def pick(base):
        return sorted((n for n in names
                       if n.replace("\\", "/").split("/")[-1] == base),
                      key=lambda n: (n.count("/"), n))
    return pick(SETTINGS_FILE), pick(DATA_FILE), pick(USER_FILE)


def _read_pkg(path, key=None):
    from .crypto import CbcReader
    with (CbcReader(path, key) if key else CbcReader(path)) as r:
        z = zipfile.ZipFile(r)
        sets, data, users = _members(z.namelist())
        if not sets:
            raise ValueError("This package has no %s." % SETTINGS_FILE)
        return (z.read(sets[0]).decode("utf-8", "replace"),
                z.read(data[0]).decode("utf-8", "replace") if data else "",
                z.read(users[0]).decode("utf-8", "replace") if users else "")


def read(path, key=None):
    """:class:`~core.default_settings.Defaults` of an AP ``.pkg`` (or an
    extracted project folder).  *key*: the package's AES key, for the other
    makers whose games use the same SkeletonGame files (Spooky's Rick and
    Morty and Alice Cooper)."""
    if os.path.isdir(path):
        sets, data, users = _members(_tree_names(path))
        if not sets:
            raise ValueError("This folder has no %s." % SETTINGS_FILE)
        stext = _read_text(os.path.join(path, sets[0]))
        dtext = _read_text(os.path.join(path, data[0])) if data else ""
        utext = _read_text(os.path.join(path, users[0])) if users else ""
    else:
        stext, dtext, utext = _read_pkg(path, key)
    return DS.Defaults(effective_rows(stext, utext), _slots(dtext),
                       where=WHERE)


def _value_index(row, raw):
    """*raw* (a user-file value) as the row's value, or None."""
    v = _scalar(raw)
    if row["kind"] == "number":
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    for i, tok in enumerate(row["tokens"]):
        if _scalar(tok) == v:
            return i
    return None


def effective_rows(stext, utext=""):
    """The template's rows, each default replaced by the shipped user
    settings file's value where it has one (what a fresh machine starts
    with)."""
    rows = settings_rows(stext)
    if not utext:
        return rows
    vals = parse_user(utext)
    for r in rows:
        hit = vals.get((r["group"], r["label"]))
        if hit is None:
            continue
        v = _value_index(r, hit[2])
        if v is not None:
            r["default"] = v
    return rows


def _read_text(p):
    with open(p, "rb") as f:
        return f.read().decode("utf-8", "replace")


def _tree_names(root):
    """The files under *root* named like a settings template (relative,
    forward slashes), without walking a whole multi-gigabyte tree: the
    templates sit at most two folders down."""
    out = []
    for dirpath, dirs, files in os.walk(root):
        depth = os.path.relpath(dirpath, root).replace("\\", "/")
        depth = 0 if depth == "." else depth.count("/") + 1
        if depth >= 2:
            dirs[:] = []
        for f in files:
            if f in (SETTINGS_FILE, DATA_FILE, USER_FILE):
                rel = os.path.relpath(os.path.join(dirpath, f), root)
                out.append(rel.replace("\\", "/"))
    return out


# ------------------------------------------------------------------ writing
def _quote(text):
    return "'%s'" % str(text).replace("'", "''")


def patch_settings(text, values):
    """*text* with each ``{row name: value}`` written as its ``default:``,
    and the number written.  Unknown names are skipped."""
    lines = text.splitlines(True)
    rows = {r["name"]: r for r in settings_rows(text)}
    entries = {"%s/%s" % (e["group"], e["key"]): e
               for e in parse_settings(text)}
    n = 0
    for name, value in values.items():
        row, e = rows.get(name), entries.get(name)
        if row is None or e is None:
            continue
        v = DS.clamp(row, value)
        if v == row["default"]:
            continue
        new = row["tokens"][v] if row["kind"] == "enum" else "%d" % v
        no = e["attrs"]["default"][1]
        old = lines[no]
        m = re.match(r"^(\s*default:\s*)(.*?)(\s*(#.*)?)(\r?\n)?$", old)
        if not m:
            continue
        lines[no] = m.group(1) + new + (m.group(3) or "") + (m.group(5) or "")
        n += 1
    return "".join(lines), n


def patch_data(text, names):
    """*text* with each ``{slot label: {"initials": ...}}`` written, and the
    number of slots changed."""
    lines = text.splitlines(True)
    n = 0
    for s in parse_data(text):
        want = (names.get(s["label"]) or {}).get("initials")
        if want is None:
            continue
        want = str(want).strip().upper()[:INITIALS_MAX]
        if not want or want == s["initials"]:
            continue
        old = lines[s["line"]]
        eol = "\r\n" if old.endswith("\r\n") else "\n" if old.endswith(
            "\n") else ""
        m = _HS_LINE.match(old.rstrip("\r\n"))
        if not m:
            continue
        lines[s["line"]] = m.group("lead") + _quote(want) + m.group(
            "rest") + eol
        n += 1
    return "".join(lines), n


def _scan_value(text, i, stop):
    """End of the value starting at *i*: the first character in *stop*
    outside quotes and brackets."""
    depth, q = 0, None
    n = len(text)
    while i < n:
        c = text[i]
        if q:
            if c == q:
                if q == "'" and i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                q = None
        elif c in "'\"":
            q = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            if depth == 0 and c in stop:
                return i
            depth -= 1
        elif depth == 0 and c in stop:
            return i
        i += 1
    return n


def parse_user(text):
    """``{(group, key): (start, end, raw value)}`` of a
    ``game_user_settings.yaml``, flow style (``Group: {Key: v, ...}``, as
    the game writes it) or block style."""
    out = {}
    for m in re.finditer(r"^([^\s#][^:\n]*):[ \t]*\{", text, re.M):
        group = str(_scalar(m.group(1)))
        i = m.end()
        while i < len(text):
            while i < len(text) and text[i] in " \t\r\n,":
                i += 1
            if i >= len(text) or text[i] == "}":
                break
            colon = _scan_value(text, i, ":")
            key = str(_scalar(text[i:colon].strip()))
            j = colon + 1
            while j < len(text) and text[j] in " \t":
                j += 1
            end = _scan_value(text, j, ",}")
            raw_end = end
            while raw_end > j and text[raw_end - 1] in " \t\r\n":
                raw_end -= 1
            out[(group, key)] = (j, raw_end, text[j:raw_end])
            i = end
            if i < len(text) and text[i] == "}":
                break
            i += 1
    group = None
    pos = 0
    for line in text.splitlines(True):
        body = line.rstrip("\r\n")
        if body and not body[0].isspace() and not body.startswith("#"):
            group = (str(_scalar(body[:-1])) if body.rstrip().endswith(":")
                     else None)
        elif group and body.strip() and ":" in body:
            k, v = body.split(":", 1)
            vs = v.strip()
            if vs and not vs.startswith("#"):
                start = pos + len(k) + 1 + (len(v) - len(v.lstrip()))
                out[(group, str(_scalar(k.strip())))] = (
                    start, start + len(vs), vs)
        pos += len(line)
    return out


def patch_user(text, values, rows):
    """*text* (a shipped user settings file) with each ``{row name: value}``
    it has written in, and the number written."""
    found = parse_user(text)
    edits = []
    for name, value in values.items():
        row = rows.get(name)
        if row is None:
            continue
        hit = found.get((row["group"], row["label"]))
        if hit is None:
            continue
        v = DS.clamp(row, value)
        new = row["tokens"][v] if row["kind"] == "enum" else "%d" % v
        if _value_index(row, hit[2]) == v:
            continue
        edits.append((hit[0], hit[1], new))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text, len(edits)


def bake(source, values, names, log=None):
    """``(n, {relative path: new bytes})`` for an AP project folder
    *source*: every copy of the two templates with *values* and *names*
    written in."""
    sets, data, users = _members(_tree_names(source))
    files, n_set, n_hs = {}, 0, 0
    rows = {}
    for rel in sets:
        text = _read_text(os.path.join(source, rel))
        if not rows:
            rows = {r["name"]: r for r in settings_rows(text)}
        new, k = patch_settings(text, values or {})
        if k:
            files[rel] = new.encode("utf-8")
            n_set = max(n_set, k)
    for rel in users:
        text = _read_text(os.path.join(source, rel))
        new, k = patch_user(text, values or {}, rows)
        if k:
            files[rel] = new.encode("utf-8")
            n_set = max(n_set, k)
    for rel in data:
        text = _read_text(os.path.join(source, rel))
        new, k = patch_data(text, names or {})
        if k:
            files[rel] = new.encode("utf-8")
            n_hs = max(n_hs, k)
    if log and (n_set or n_hs):
        log("  Default settings: %d setting(s) and %d high-score name(s) "
            "written into %d file(s)." % (n_set, n_hs, len(files)), "info")
    return n_set + n_hs, files
