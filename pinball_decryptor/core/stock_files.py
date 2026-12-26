"""PAD-2494: the game's own modes, changed: the ``.stock`` files of a title's mode folder, as the Modes page edits them.

A ``.stock`` file (tools/jjp_emu/MODES.md) sits beside the ``.mode`` files and changes one of the modes the game
came with: what it scores (``points``, ``points_x``), its clock (``seconds``), the shots it counts (``shots_off``,
``shots_add``). Every maker whose modes live in a title's own folder reads the same file, so this knows no maker: what
a mode takes comes from the ``stock`` block of the title's port report, in one of two shapes.

* ``classes`` (Jersey Jack): the game's Mode classes, with ``objects`` (the live mode globals and their class) and
  ``shots`` where a running game was read, or ``shot_names`` read off the game program.
* ``modes`` (everyone else): ``{name: {"points": true, "shots_off": [switches] or "*"}}``.

A file is edited in place: its name, its comments and the lines this does not know stay as they are.
"""

import collections
import os
import re

EXT = ".stock"
#: files a runtime reads (MAX_STOCK of jjpmodes.c and of tools/spooky_emu/modes/mkspkmodes.py)
MAX_STOCK = 32
#: names a list key takes (MAX_LIST of jjpmodes.c)
MAX_LIST = 24
#: the keys that change something, in the order a new file has them
KEYS = ("points", "points_x", "seconds", "shots_off", "shots_add")
#: a number no score reaches; a port may say less (points_max, points_x_max)
POINTS_MAX, POINTS_X_MAX, SECONDS_MAX = 10 ** 12, 1000, 3600

#: the machine's own switches, never offered as a shot (mkspkmodes.STOCK_NEVER, held equal by a test): a mode that
#: lost one could strand a ball or shut the operator out
NEVER = re.compile(r"trough|coin|door|interlock|tilt|slam|eos|shooter|flipper|start|button|menu|dummy|"
                   r"switch_\d|^(up|down|enter|exit|escape|volume.*)$", re.I)
#: the game's tools and watchers among its modes: they run the machine, there is nothing to change for a player
_TOOL = re.compile(r"^((attract|util|audits?|service|settings|enter initials|high ?score|coin drop|menu) ?.*|led .*tool|"
                   r"(.* )?(monitor|test|ui mode)|display .*mode|diagnostics|firmware|dev mode|my tilt|topper)$", re.I)

#: the makers whose mode runtime reads ``.stock`` files: their Modes page's call name -> their plugin
PAGES = {"jjp": "jjp", "spk": "spooky", "pb": "pb", "bof": "bof", "apm": "ap", "dpm": "dp"}
MAKERS = frozenset(PAGES) | frozenset(PAGES.values())

NOT_FOUND = "PAD hasn't found this game's own modes yet"


# ---------------------------------------------------------------------------- what a title offers
def _words(name):
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name.replace("_", " "))
    return re.sub(r"\s+", " ", s).strip()


def _upper(s):
    return s[:1].upper() + s[1:]


def pretty(name):
    """``CandyLaneMode`` -> ``Candy Lane``, ``mode_mamma_mia`` -> ``Mamma mia``, ``SongMode_Coma`` -> ``Coma``: the
    program's word for what it is goes, where something is left."""
    s = _words(name)
    s = re.sub(r"(?<=\S)\s+[Mm]ode$", "", s)
    s = re.sub(r"^(.*?\b[Mm]ode|[A-Z]M)\s+(?=\S)", "", s)
    return _upper(re.sub(r"\b[Mm][Bb]$", "multiball", s))


def _label(rows):
    """Each row's label: the short one, or the whole name in words where two modes would share it."""
    n = collections.Counter(r["label"].lower() for r in rows)
    for r in rows:
        if n[r["label"].lower()] > 1:
            r["label"] = _upper(_words(r["name"]))
    return rows


def offered(maker):
    """Does this maker's Modes page change the game's own modes? *maker*: the page's name or the plugin's."""
    return maker in MAKERS


def _shots(port):
    """[{name, label}] of a Jersey Jack game: the live game's shot table, or the names in its program."""
    st = port.get("stock") or {}
    if st.get("shots"):
        # a shot sharing another's handler is that one with its id behind it: the plain name is both
        names = {s["name"] for s in st["shots"]}
        rows = [(s["name"], s.get("display") or "") for s in st["shots"]
                if s["name"][:-len("_%s" % s["id"])] not in names or not s["name"].endswith("_%s" % s["id"])]
    else:
        rows = [(n, "") for n in st.get("shot_names") or ()]
    return [{"name": n, "label": d} for n, d in rows]


def _class_takes(c):
    out = [k for k, on in (("points", c.get("points")), ("points_x", c.get("points")), ("seconds", c.get("timer")),
                           ("shots_off", c.get("shots")), ("shots_add", c.get("shots"))) if on]
    return out


def own_modes(port, named=()):
    """[{name, label, also, takes, shots}] of the game's modes a ``.stock`` file changes, sorted by label. *also* is
    another name a file may use for it; *shots* the names ``shots_off`` takes there. *named*: the modes the folder's
    files change already, listed even where they would be left out."""
    st = (port or {}).get("stock") or {}
    if why_not(port):
        return []
    rows, named = [], set(named)
    if st.get("classes"):
        shots = [s["name"] for s in _shots(port)]
        objects = st.get("objects") or {}
        count = collections.Counter(objects.values())
        for obj, cls in objects.items():
            rows.append({"name": obj, "label": pretty(cls), "also": cls if count[cls] == 1 else "",
                         "takes": _class_takes(st["classes"].get(cls) or {}), "shots": shots})
        base = set(st.get("bases") or ()) | {"Mode"}
        for cls, c in st["classes"].items():
            # read off a running game: a class with no mode of its own there is one the others are built on
            if cls not in named and (objects or cls in base) or cls in objects.values() and count[cls] == 1:
                continue
            rows.append({"name": cls, "label": pretty(cls), "also": "", "takes": _class_takes(c), "shots": shots})
    else:
        sws = [w for w in port.get("switches") or () if not NEVER.search(w)]
        for name, m in (st.get("modes") or {}).items():
            if _TOOL.match(_words(name)) and name not in named:
                continue
            off = m.get("shots_off") or []
            if off == "*" and not m.get("points") and name not in named:
                continue                                # scores nothing, and the scan could not say what it listens to
            takes = (["points", "points_x"] if m.get("points") else []) + (["shots_off"] if off else [])
            rows.append({"name": name, "label": pretty(name), "also": "", "takes": takes,
                         "shots": sws if off == "*" else list(off)})
        # a P-ROC game's other modes work too: PAD's reading of the game saw nothing to change in them
        rows += [{"name": n, "label": pretty(n), "also": "", "takes": ["points", "points_x"], "shots": []}
                 for n in sorted(named & set(port.get("game_modes") or ()) - set(st.get("modes") or ()))]
    for r in rows:
        if not r["shots"]:
            r["takes"] = [k for k in r["takes"] if k not in ("shots_off", "shots_add")]
    rows = [r for r in rows if r["takes"] or r["name"] in named]
    return sorted(_label(rows), key=lambda r: (r["label"].lower(), r["name"]))


def why_not(port):
    """Why this title's own modes can't be changed, for the page; "" where they can."""
    st = (port or {}).get("stock") or {}
    if st.get("why"):
        return st["why"]
    if st.get("modes"):
        return ""
    if st.get("classes") and st.get("can_change"):
        # a game that keeps all its modes in one class (Pirates) has none a file could name
        base = set(st.get("bases") or ()) | {"Mode"}
        if st.get("objects") or set(st["classes"]) - base:
            return ""
        return "this game runs its modes in a way PAD can't change"
    if st or (port or {}).get("engine") == "proc" and "exported_symbols" in port:
        return "this game runs its modes in a way PAD can't change"
    return NOT_FOUND


def limits(port):
    st = (port or {}).get("stock") or {}
    return {"points": int(st.get("points_max") or POINTS_MAX), "points_x": st.get("points_x_max") or POINTS_X_MAX,
            "seconds": SECONDS_MAX, "list": MAX_LIST, "files": MAX_STOCK}


# ---------------------------------------------------------------------------- the files
_LINE = re.compile(r"^(\s*)([^=#;\s][^=]*?)(\s*=\s*)(.*?)(\s+#.*)?$")


def _read(path):
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read().replace("\r\n", "\n").split("\n")


def _values(lines):
    """{key: value} as the runtimes read a file: comment lines and a trailing `` #`` comment left out."""
    out = {}
    for ln in lines:
        m = _LINE.match(ln)
        if m:
            out[m.group(2).strip()] = m.group(4).strip()
    return out


def files(folder):
    """[(file name, {key: value})] of the folder's ``.stock`` files, in the runtimes' order."""
    if not folder or not os.path.isdir(folder):
        return []
    return [(fn, _values(_read(os.path.join(folder, fn)))) for fn in sorted(os.listdir(folder)) if fn.endswith(EXT)]


def _write(path, lines):
    while lines and not lines[-1].strip():
        lines.pop()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def _put(lines, key, value):
    """*lines* with ``key = value`` in the place the key had (one line of it), at the end when it had none, or with no
    line of it when *value* is empty."""
    out, done = [], False
    for ln in lines:
        m = _LINE.match(ln)
        if not m or m.group(2).strip() != key:
            out.append(ln)
        elif value and not done:
            out.append("%s%s%s%s%s" % (m.group(1), m.group(2), m.group(3), value, m.group(5) or ""))
            done = True
    if value and not done:
        while out and not out[-1].strip():
            out.pop()
        out.append("%s = %s" % (key, value))
    return out


def _of(row):
    return {row["name"], row["also"]} - {""}


def _new_name(folder, name):
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "mode"
    fn, n = stem + EXT, 2
    while os.path.exists(os.path.join(folder, fn)):
        fn, n = "%s_%d%s" % (stem, n, EXT), n + 1
    return fn


def state(folder, port):
    """What the page draws: ``{modes: [{name, label, takes, shots, file, values}], why_not, changed, limits, shots}``.
    A mode a file names that the game does not have is there too, with ``gone``, so the page can put it back."""
    why = why_not(port)
    found = files(folder)
    named = [v.get("mode", "") for _fn, v in found]
    rows = own_modes(port, named)
    seen = set()
    for r in rows:
        fn, v = next(((fn, v) for fn, v in found if v.get("mode") in _of(r)), ("", {}))
        seen |= _of(r)
        r["file"], r["values"] = fn, {k: v[k] for k in KEYS if v.get(k)}
    if not why:
        rows += [{"name": v["mode"], "label": v["mode"], "also": "", "takes": [], "shots": [], "file": fn, "gone": True,
                  "values": {k: v[k] for k in KEYS if v.get(k)}} for fn, v in found if v.get("mode") and v["mode"] not in seen]
    return {"modes": rows, "why_not": why, "changed": len([r for r in rows if r["file"]]), "limits": limits(port),
            "shots": _shots(port or {})}


def _number(value, most, what, whole=True):
    v = re.sub(r"[,_\s]", "", value)
    if not re.match(r"^\d+$" if whole else r"^(\d+(\.\d*)?|\.\d+)$", v) or not float(v) > 0:
        raise ValueError("%s must be a %snumber above 0" % (what, "whole " if whole else ""))
    if float(v) > most:
        raise ValueError("%s can be %s at most" % (what, "{:,}".format(most)))
    return str(int(v)) if whole else "%g" % float(v)


def clean(port, row, key, value):
    """*value* as the file holds it; ValueError, in the page's words, for one this mode does not take."""
    value = " ".join(value) if isinstance(value, (list, tuple)) else str(value if value is not None else "")
    value = value.strip()
    if key not in KEYS:
        raise ValueError("not something a mode's file changes: %s" % key)
    if not value:
        return ""
    if key not in row["takes"]:
        raise ValueError("%s doesn't take that change" % row["label"])
    lim = limits(port)
    if key == "points":
        return _number(value, lim["points"], "The points")
    if key == "seconds":
        return _number(value, lim["seconds"], "The seconds")
    if key == "points_x":
        v = _number(value, lim["points_x"], "The multiplier", whole=False)
        if float(v) < 0.001:
            raise ValueError("The multiplier can be 0.001 at least")
        return v
    names = list(collections.OrderedDict.fromkeys(value.replace(",", " ").split()))
    if len(names) > MAX_LIST and (port.get("stock") or {}).get("classes"):
        raise ValueError("A mode takes %d shots here at most" % MAX_LIST)
    shots, sws = set(row["shots"]), set(port.get("switches") or ())
    for n in names:
        if key == "shots_add":
            sw, _c, n = n.partition(":")
            if sw not in sws:
                raise ValueError("%s isn't one of this game's switches" % (sw or "Nothing"))
        if n not in shots and not (n.isdigit() and (port.get("stock") or {}).get("classes")):
            raise ValueError("%s isn't one of this mode's shots" % (n or "Nothing"))
    return " ".join(names)


def set_key(folder, port, name, key, value):
    """Change one thing about the game's mode *name*; "" puts that one back. The file is made on the first change and
    removed with the last one."""
    st = state(folder, port)
    row = next((r for r in st["modes"] if r["name"] == name), None)
    if row is None:
        raise ValueError("this game has no mode called %s" % name)
    value = clean(port, row, key, value)
    fn = row["file"]
    if not fn:
        if not value:
            return
        if len(files(folder)) >= MAX_STOCK:
            raise ValueError("The game reads %d changed modes at most. Put one back first." % MAX_STOCK)
        fn = _new_name(folder, name)
        lines = ["# The game's own %s, changed" % row["label"], "mode = " + name]
    else:
        lines = _read(os.path.join(folder, fn))
    lines = _put(lines, key, value)
    if value and key in ("points", "points_x"):             # one or the other: a set amount has nothing to multiply
        lines = _put(lines, "points_x" if key == "points" else "points", "")
    path = os.path.join(folder, fn)
    if [k for k in _values(lines) if k != "mode"]:
        _write(path, lines)
    elif os.path.exists(path):
        os.remove(path)                                     # a file that changes nothing is one the check stops at


def reset(folder, port, name):
    """The game's mode *name* as it came: every file that names it goes."""
    row = next((r for r in state(folder, port)["modes"] if r["name"] == name), None)
    if row is None:
        raise ValueError("this game has no mode called %s" % name)
    for fn, v in files(folder):
        if v.get("mode") in _of(row):
            os.remove(os.path.join(folder, fn))
