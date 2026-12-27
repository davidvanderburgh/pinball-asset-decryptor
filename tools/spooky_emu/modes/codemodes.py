"""PAD-2495: a mode's own code (``code = <name>``) on the makers whose modes this app runs itself: which language a game's
modes are written in, where the source is, and the checks on the names it uses.

mkspkmodes.py (Spooky, Barrels of Fun, American Pinball, Dutch Pinball) and tools/pb_modes/mkpbmodes.py (Pinball Brothers)
both use it. Jersey Jack's own C++ modes are tools/jjp_emu/mkjjpmodes.py's. The calls are the same ones in every language
(tools/jjp_emu/MODES.md, "A mode's own code on the other makers")."""
import ast
import collections
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PB_SDK = os.path.join(HERE, "..", "..", "pb_modes", "sdk")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")

#: ext: the source beside the .mode; built: what the game loads (None: the source itself); starter: a new mode's code;
#: api: the file that says every call
Lang = collections.namedtuple("Lang", "key label ext built starter api")
LANGS = collections.OrderedDict((
    ("proc", Lang("proc", "Python", ".py", None, os.path.join(HERE, "proc", "template_mode.py"),
                  os.path.join(HERE, "proc", "padcode_proc.py"))),
    ("godot", Lang("godot", "GDScript", ".gd", None, os.path.join(HERE, "godot", "template_mode.gd"),
                   os.path.join(HERE, "godot", "pad_code.gd"))),
    ("freewpc", Lang("freewpc", "C", ".c", ".so", os.path.join(PB_SDK, "template_mode.c"),
                     os.path.join(PB_SDK, "pad_mode.h"))),
    ("unity", Lang("unity", "C#", ".cs", ".dll", os.path.join(HERE, "unity", "template_mode.cs"),
                   os.path.join(HERE, "unity", "PadCode.cs"))),
    ("pinheck", Lang("pinheck", "C", ".c", ".o", os.path.join(PB_SDK, "template_mode.c"),
                     os.path.join(PB_SDK, "pad_mode.h"))),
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
_SW = re.compile(r"\bsw\s*==\s*(?:\"([^\"\n]*)\"|'([^'\n]*)')|\b(?:jm_)?is\s*\(\s*sw\s*,\s*\"([^\"\n]*)\"")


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
    return _C_TEXT.sub(lambda x: "" if x.group(0)[0] == "/" else x.group(0), src or "")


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
        text = f.read()
    if lg.ext == ".c":
        return set(re.findall(r"\(\*([a-z]\w*)\)\(", text.partition("typedef struct pad_mode")[2]))
    if lg.ext == ".cs":
        return set(re.findall(r"(?m)^    public [\w<>\[\]]+ ([a-z]\w*)\(", text.partition("class ModeApi")[2]))
    body = text.partition("class Api")[2]
    return set(re.findall(r"(?m)^(?:    def|\tfunc) ([a-z]\w*)\(", body))


def _unknown_call(text, lg):
    """The first call of m that does not exist, in *text* (no comments or texts in it); or None."""
    have = calls(lg)
    for x in re.finditer(r"(?<![\w.])m\s*(\.|->)\s*(\w+)\s*\(", text):
        if x.group(2) not in have:
            return "line %d: there is no m%s%s()" % (text.count("\n", 0, x.start(1)) + 1, x.group(1), x.group(2))
    return None


_GD_TEXT = re.compile(r'''#[^\n]*|[&^r]?(?:"""(?:\\.|[^\\])*?"""|\'\'\'(?:\\.|[^\\])*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')''', re.S)
_GD_BLOCK = re.compile(r"\s*(?:static\s+)?(if|elif|else|for|while|func|match|class)\b")
#: what may stand right of a / or %: a number that is not 0, or float(...)
_GD_SAFE = re.compile(r"\s*(?:float\s*\(|(?=[\d.]*[1-9])(?:0x[\da-fA-F]+|\d[\d_]*\.?\d*|\.\d+)(?![\w.]))")


_C_TEXT = re.compile(r'''/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*\'''', re.S)


def _c_plain(src):
    """C with its comments and texts blanked, its lines kept."""
    return _C_TEXT.sub(lambda x: re.sub(r"[^\n]", " ", x.group(0)), src)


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
    if lg.ext in (".c", ".cs"):                 # the compiler says the rest, when it is built
        return _unknown_call(_c_plain(source(mode_dir, code, lg).replace("\r\n", "\n")), lg)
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
    out += ["%s: %s: %s" % (fn, f, why) for why in not_here(src, lg, title)]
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


#: PAD-2495: the calls a pinHeck game cannot carry out, and why (padcode.c logs them and goes on)
NOT_HERE = {"pinheck": collections.OrderedDict((
    ("file_sound", "it plays only the sounds on its card: use sound(\"ABC\")"),
    ("music", "it plays only the music on its card"),
    ("music_duck", "its sound chip lowers the music by itself"),
    ("hold_ball", "its own code fires its ejects and its launch, with no way for a mode to stop them"),
    ("flippers", "its own code runs the flippers"),
    ("game_show", "its light shows have no names a mode could ask for"),
    ("setting", "it has no settings page of PAD's: write the value in the code itself"),
    ("played", "it does not say which of its own modes runs"),
    ("place_pass", "it does not say which of its own modes runs")))}


def not_here(src, lg, title):
    """The calls and functions in the code that its game cannot carry out -> [reason]."""
    text = _C_TEXT.sub(" ", src)
    no = NOT_HERE.get(lg.key) or {}
    out = ["%s cannot do %s(): %s" % (title, c, why) for c, why in no.items()
           if re.search(r"\bm\s*->\s*%s\s*\(" % c, text)]
    if no and re.search(r"\bplace(?:_of)?\b\s*(?:\(|\[|=)", text):
        out.append("%s cannot do place(): %s" % (title, no["place_pass"]))
    return out


def files_named(src, lg, have):
    """The files of *have* a text in the code is the name of (a list of tunes, say): they go along with it."""
    texts = {a or b for a, b in re.findall(r"\"([^\"\n]*)\"|'([^'\n]*)'", bare(src, lg))}
    return [n for n in have or () if n in texts]


# ------------------------------------------------------------------------------------------------- build
#: a language's compiler, and the packages that carry it
_TOOLS = {"freewpc": ("gcc", {"apt-get": "gcc", "dnf": "gcc", "pacman": "gcc", "apk": "gcc musl-dev"}),
          "pinheck": ("mipsel-linux-gnu-gcc", {"apt-get": "gcc-mipsel-linux-gnu", "dnf": "gcc-mips64-linux-gnu",
                                               "pacman": "mipsel-linux-gnu-gcc", "apk": "gcc-mipsel-linux-gnu"}),
          "unity": ("mcs", {"apt-get": "mono-mcs", "dnf": "mono-core", "pacman": "mono", "apk": "mono"})}
#: what C# modes are built against: every title's PadModes.dll has the same ModeCode and ModeApi
UNITY_API = os.path.join(HERE, "unity", "prebuilt", "scooby_doo", "PadModes.dll")


def ensure_tool(lg):
    """The compiler, put into this Linux when it is not there yet and we may; or None."""
    tool, packages = _TOOLS[lg.key]
    if shutil.which(tool) or not hasattr(os, "geteuid") or os.geteuid() != 0:
        return shutil.which(tool)
    for pm, how in (("apt-get", ["install", "-y", "-qq", "--no-install-recommends"]), ("dnf", ["install", "-y", "-q"]),
                    ("pacman", ["-Sy", "--noconfirm"]), ("apk", ["add", "-q"])):
        if shutil.which(pm):
            print("Getting the %s compiler (once)..." % lg.label, flush=True)
            env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
            if pm == "apt-get":
                subprocess.run([pm, "update", "-qq"], env=env, stdout=subprocess.DEVNULL)
            subprocess.run([pm] + how + packages[pm].split(), env=env, stdout=subprocess.DEVNULL)
            break
    return shutil.which(tool)


def build_command(tool, src, out, lg):
    """C: no C library is linked; what a mode uses of it (strcmp, snprintf) is the game's own, whatever its version."""
    if lg.ext == ".cs":
        return [tool, "-nologo", "-target:library", "-r:" + UNITY_API, "-out:" + out, src]
    if lg.key == "pinheck":         # pinheck.py links it into the game's program; padcode.c's checks run at each step
        return [tool, "-march=mips32r2", "-EL", "-Os", "-G0", "-mno-abicalls", "-fno-pic", "-mno-gpopt", "-msoft-float",
                "-ffreestanding", "-fno-builtin", "-fno-common", "-fno-tree-loop-distribute-patterns",
                "-fno-stack-protector", "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-fdata-sections",
                "-fsanitize-coverage=trace-pc", "-fsanitize=null,alignment,bounds,integer-divide-by-zero",
                "-fno-sanitize-recover=all", "-Wall", "-Werror=implicit-function-declaration",
                "-Werror=incompatible-pointer-types", "-Werror=int-conversion", "-I", PB_SDK, "-c", "-o", out, src]
    return [tool, "-shared", "-fPIC", "-O1", "-g1", "-nostdlib", "-fno-stack-protector", "-U_FORTIFY_SOURCE", "-Wall",
            "-Werror=implicit-function-declaration", "-Werror=incompatible-pointer-types", "-Werror=int-conversion",
            "-Wl,-Bsymbolic", "-I", PB_SDK, "-o", out, src]


def build(mode_dir, lg, every=False):
    """Build the code of *mode_dir*'s modes that changed since -> 0, 1 (a mistake in one) or 2 (no compiler)."""
    names = []
    for fn in sorted(os.listdir(mode_dir)):
        if fn.endswith(".mode"):
            with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
                got = re.search(r"(?m)^\s*code\s*=\s*(\w+)\s*(?:#.*)?$", f.read())
            if got and got.group(1) not in names and os.path.isfile(source_path(mode_dir, got.group(1), lg)):
                names.append(got.group(1))
    todo = [n for n in names if every or stale(mode_dir, n, lg)]
    if not lg.built or not todo:
        return 0
    tool = ensure_tool(lg)
    if not tool:
        print("There is no %s compiler here (%s), and it could not be installed" % (lg.label, _TOOLS[lg.key][0]))
        return 2
    bad = 0
    for n in todo:
        out, tmp = built_path(mode_dir, n, lg), built_path(mode_dir, n, lg) + ".new"
        r = subprocess.run(build_command(tool, n + lg.ext, os.path.basename(tmp), lg), cwd=mode_dir, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True)
        if r.returncode:
            bad = 1
            for p in (tmp, out):
                if os.path.isfile(p):
                    os.remove(p)
            print("%s: not built\n%s" % (n + lg.ext, r.stdout.strip()))
        else:
            os.replace(tmp, out)
            print("%s: built%s" % (n + lg.ext, "\n" + r.stdout.strip() if r.stdout.strip() else ""))
    return bad


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description="Build the code of a folder's modes")
    ap.add_argument("what", choices=["build"])
    ap.add_argument("dir")
    ap.add_argument("--engine", required=True)
    ap.add_argument("--all", action="store_true", help="the ones that did not change too")
    a = ap.parse_args(argv)
    lg = lang(a.engine)
    return build(a.dir, lg, a.all) if lg else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
