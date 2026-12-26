"""PAD-2495: a mode's own code (``code = <name>``) on the makers whose modes this app runs itself: which language a game's
modes are written in, where the source is, and the checks on the names it uses.

mkspkmodes.py (Spooky, Barrels of Fun, American Pinball, Dutch Pinball) and tools/pb_modes/mkpbmodes.py (Pinball Brothers)
both use it. Jersey Jack's own C++ modes are tools/jjp_emu/mkjjpmodes.py's. The calls are the same ones in every language
(tools/jjp_emu/MODES.md, "A mode's own code on the other makers")."""
import ast
import collections
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")

#: ext: the source beside the .mode; built: what the game loads (None: the source itself); starter: a new mode's code;
#: api: the file that says every call
Lang = collections.namedtuple("Lang", "key label ext built starter api")
LANGS = collections.OrderedDict((
    ("proc", Lang("proc", "Python", ".py", None, os.path.join(HERE, "proc", "template_mode.py"),
                  os.path.join(HERE, "proc", "padcode_proc.py"))),
    ("godot", Lang("godot", "GDScript", ".gd", None, os.path.join(HERE, "godot", "template_mode.gd"),
                   os.path.join(HERE, "godot", "pad_code.gd"))),
))


def engine(port):
    """What the game's mode runtime is made for (a port's ``engine``)."""
    return str((port or {}).get("engine") or "unity")


def lang(engine):
    """The language *engine*'s modes are written in, or None: that runtime plays no code."""
    return LANGS.get(engine)


#: the calls whose first word names a thing, and the kind it is
_CALLS = {"lamp": "lamps", "lamp_off": "lamps", "lamp_fade": "lamps", "coil": "coil_pulse", "sound": "sound",
          "hits": "switches", "start_mode": "modes", "end_mode": "modes", "file_sound": "files", "music": "files"}
_WHAT = {"lamps": "a lamp", "coil_pulse": "a coil a mode may fire", "sound": "a sound", "switches": "a switch"}
_CALL = re.compile(r"(?:\b(?:m|pad)\s*(?:\.|->)\s*|\bjm_)(%s)\s*\(\s*(?:\"([^\"\n]*)\"|'([^'\n]*)')" % "|".join(
    sorted(_CALLS, key=len, reverse=True)))
_SW = re.compile(r"\bsw\s*==\s*(?:\"([^\"\n]*)\"|'([^'\n]*)')|\bjm_is\s*\(\s*sw\s*,\s*\"([^\"\n]*)\"")


def source_path(mode_dir, code, lg):
    return os.path.join(mode_dir, code + lg.ext)


def built_path(mode_dir, code, lg):
    return os.path.join(mode_dir, code + (lg.built or lg.ext))


def source(mode_dir, code, lg):
    """The mode's code, or None: there is no such file."""
    try:
        with open(source_path(mode_dir, code, lg), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def bare(src, lg):
    """The code without its comments (what they mention is not used)."""
    if lg.ext in (".py", ".gd"):
        return re.sub(r"(?m)^\s*#.*$|\s#[^\"'\n]*$", "", src or "")
    return re.sub(r"/\*.*?\*/", "", re.sub(r"(?m)(?:^|\s)//.*$", "", src or ""), flags=re.S)


def used(src, lg):
    """{kind: the names it uses, in order}: the ones written out in its calls."""
    out = {}
    text = bare(src, lg)
    for k, a, b in _CALL.findall(text):
        n = a or b
        if n and n not in out.setdefault(_CALLS[k], []):
            out[_CALLS[k]].append(n)
    for t in _SW.findall(text):
        n = next((x for x in t if x), "")
        if n and n not in out.setdefault("switches", []):
            out["switches"].append(n)
    return out


def starts_itself(src, lg):
    """Whether its code starts the mode, so it needs no start rule."""
    return re.search(r"(?:\b(?:m|pad)\s*(?:\.|->)\s*|\bjm_)start\s*\(", bare(src, lg)) is not None


def uses_saved(src, lg):
    return re.search(r"\bsaved_(?:get|put)\s*\(", bare(src, lg)) is not None


def stale(mode_dir, code, lg):
    """Whether it has to be built before the game can load it."""
    if not lg.built:
        return False
    src, so = source_path(mode_dir, code, lg), built_path(mode_dir, code, lg)
    return os.path.isfile(src) and (not os.path.isfile(so) or os.path.getmtime(src) > os.path.getmtime(so) + 1)


#: what Python 3 can read and the games' Python 2.7 cannot
_TOO_NEW = [(getattr(ast, t), w) for t, w in (
    ("JoinedStr", "f\"...\" texts (write \"%d\" % n)"), ("Nonlocal", "nonlocal (keep it in m.my)"), ("AnnAssign", "type notes"),
    ("AsyncFunctionDef", "async"), ("NamedExpr", ":="), ("YieldFrom", "yield from"), ("Match", "match"),
    ("TryStar", "except*")) if hasattr(ast, t)]


#: a mode's functions, and how many values the game hands each
CALLBACKS = {"start": 1, "shot": 2, "scored": 2, "tick": 1, "end": 2, "idle": 2, "always": 1, "ball": 2, "game_mode": 3, "place": 2}


def calls(lg):
    """The names of every call a mode's code can make (``m.<name>(``), read from the runtime itself."""
    with open(lg.api, encoding="utf-8") as f:
        body = f.read().partition("class Api")[2]
    return set(re.findall(r"(?m)^(?:    def|\tfunc) ([a-z]\w*)\(", body))


def _unknown_call(text, lg):
    """The first call of m that does not exist, in *text* (no comments or texts in it); or None."""
    have = calls(lg)
    for x in re.finditer(r"(?<![\w.])m\s*\.\s*(\w+)\s*\(", text):
        if x.group(1) not in have:
            return "line %d: there is no m.%s()" % (text.count("\n", 0, x.start(1)) + 1, x.group(1))
    return None


_GD_TEXT = re.compile(r'''#[^\n]*|[&^r]?(?:"""(?:\\.|[^\\])*?"""|\'\'\'(?:\\.|[^\\])*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')''', re.S)
_GD_BLOCK = re.compile(r"\s*(?:static\s+)?(if|elif|else|for|while|func|match|class)\b")
#: what may stand right of a / or %: a number that is not 0, or float(...)
_GD_SAFE = re.compile(r"\s*(?:float\s*\(|(?=[\d.]*[1-9])(?:0x[\da-fA-F]+|\d[\d_]*\.?\d*|\.\d+)(?![\w.]))")


def _gd_plain(src):
    """GDScript with its comments blanked and each text made a "" of the same length, its lines kept."""
    def blank(x):
        t = x.group(0)
        if t[0] == "#":
            return " " * len(t)
        return '"' + re.sub(r"[^\n]", "_", t[1:-1]) + '"'
    return _GD_TEXT.sub(blank, src)


def _gd_syntax(src):
    """The mistakes this app can see in GDScript. The game's Godot is a release build: it tells nobody about them."""
    text = _gd_plain(src.replace("\r\n", "\n"))
    pairs, depth, whole, first = {")": "(", "]": "[", "}": "{"}, [], "", 1
    tabs = None
    for no, line in enumerate(text.split("\n"), 1):
        if not depth and not whole and line.strip():
            lead = line[:len(line) - len(line.lstrip())]
            if lead:
                if tabs is None:
                    tabs = lead[0] == "\t"
                if (" " in lead) if tabs else ("\t" in lead):
                    return "line %d: starts with %s, and the lines above it with %s" % (
                        no, *(("spaces", "tabs") if tabs else ("tabs", "spaces")))
        if not whole:
            first = no
        bits = re.sub(r'"_*"', "", line)
        if '"' in bits or "'" in bits:
            return "line %d: a text is not closed" % no
        for ch in line:
            if ch in "([{":
                depth.append((ch, no))
            elif ch in ")]}":
                if not depth or depth[-1][0] != pairs[ch]:
                    return "line %d: a %s too many" % (no, ch)
                depth.pop()
        whole += line.rstrip().rstrip("\\") + " "
        if depth or line.rstrip().endswith("\\"):
            continue
        head = _GD_BLOCK.match(whole)
        if head and not _gd_colon(whole):
            return "line %d: there is no : after the %s" % (first, head.group(1))
        whole = ""
    if depth:
        return "line %d: a %s is never closed" % (depth[-1][1], depth[-1][0])
    for x in re.finditer(r"[/%]=?", text):
        no = text.count("\n", 0, x.start()) + 1
        if _GD_SAFE.match(text, x.end()) or x.group(0)[0] == "%" and re.search(r'"\s*\)?\s*$', text[:x.start()]):
            continue
        by = re.match(r"\s*([\w.]*)", text[x.end():]).group(1) or "b"
        if x.group(0)[0] == "/":
            return "line %d: a 0 in %s would stop the whole game. Write m.div(a, %s), or / float(%s)" % (no, by, by, by)
        return "line %d: a 0 in %s would stop the whole game. Write m.mod(a, %s) (to fill in a text, put it right before the %%)" % (
            no, by, by)
    for x in re.finditer(r"(?m)^func\s+(\w+)\s*\(([^)]*)\)", text):
        need = [a for a in x.group(2).split(",") if a.strip() and "=" not in a]
        if len(need) > CALLBACKS.get(x.group(1), 99):
            return "line %d: %s() is handed %d value%s, not %d" % (
                text.count("\n", 0, x.start()) + 1, x.group(1), CALLBACKS[x.group(1)],
                "s" * (CALLBACKS[x.group(1)] != 1), len(need))
    return None


def _gd_colon(whole):
    """Whether a whole line that opens a block has its : (outside brackets)."""
    depth = 0
    for i, ch in enumerate(whole):
        depth += (ch in "([{") - (ch in ")]}")
        if ch == ":" and depth == 0 and whole[i + 1:i + 2] != "=":
            return True
    return False


def syntax(mode_dir, code, lg):
    """What the language says is wrong with it, where this app can tell without building it; or None."""
    if lg.ext == ".gd":
        src = source(mode_dir, code, lg)
        return _gd_syntax(src) or _unknown_call(_gd_plain(src.replace("\r\n", "\n")), lg)
    if lg.ext != ".py":
        return None
    p = source_path(mode_dir, code, lg)
    with open(p, "rb") as f:
        raw = f.read()
    try:
        tree = ast.parse(raw.decode("utf-8-sig"), p)
    except SyntaxError as e:
        return "line %s: %s" % (e.lineno, e.msg)
    except ValueError as e:                     # not UTF-8, or a NUL in it
        return str(e)
    for n in ast.walk(tree):
        what = next((w for t, w in _TOO_NEW if isinstance(n, t)), None)
        if isinstance(n, ast.arg) and n.annotation is not None or isinstance(n, ast.FunctionDef) and n.returns is not None:
            what = "a type note"
        elif isinstance(n, ast.arguments) and n.kwonlyargs:
            what = "an argument after *"
        elif isinstance(n, ast.Raise) and n.cause is not None:
            what = "raise ... from"
        if what:
            return "line %d: the game's Python is 2.7, and it does not have %s" % (getattr(n, "lineno", 1), what)
    have = calls(lg)
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "m" and n.func.attr not in have):
            return "line %d: there is no m.%s()" % (n.lineno, n.func.attr)
    return None


def problems(mode_dir, fn, code, lg, names, title):
    """Why the mode *fn*'s code cannot play. *names*: mkspkmodes.blocks_names'."""
    f = code + lg.ext
    if not NAME.match(code):
        return ["%s: code = %s: must be a name of letters, digits and _ (its %s file, without the ending)" % (fn, code, lg.ext)]
    src = source(mode_dir, code, lg)
    if src is None:
        if lg.built and os.path.isfile(built_path(mode_dir, code, lg)):
            return []
        return ["%s: code = %s, but there is no %s in the mode folder (%s's modes are written in %s)" % (
            fn, code, f, title, lg.label)]
    out = []
    bad = syntax(mode_dir, code, lg)
    if bad:
        out.append("%s: %s: %s" % (fn, f, bad))
    if stale(mode_dir, code, lg):
        out.append("%s: %s is not built yet, or changed since (Check builds it)" % (fn, f))
    for kind, got in used(src, lg).items():
        have = names.get(kind)
        if have is None or (not have and kind not in ("modes", "files")):
            continue                            # the port has no list of them
        for n in got:
            if n in have or n.replace(" ", "_") in have:
                continue
            if kind == "files":
                out.append("%s: %s plays %s, but there is no %s in the mode folder" % (fn, f, n, n))
            elif kind == "modes":
                out.append("%s: %s starts or ends %s, but there is no %s.mode" % (fn, f, n, n))
            else:
                out.append("%s: %s: %s is not %s on %s" % (fn, f, n, _WHAT[kind], title))
    return out
