"""PAD-2495: modes made of their own code, on every maker whose modes PAD's shared runtimes run (Spooky, Barrels of
Fun, American Pinball, Dutch Pinball, Pinball Brothers): the Tk-free half the makers' custom_modes.py share.

Such a mode is its ``.mode`` file with ``code = <name>`` and ``<name>.py`` / ``.gd`` / ``.cs`` / ``.c`` beside it, in
the language that game's runtime runs (tools/spooky_emu/modes/codemodes.py ``LANGS``). *mod* is the maker's
custom_modes: the module, or its ``globals()``. Jersey Jack's C++ modes are its own (plugins/jjp/custom_modes.py)."""
import os
import re
import shutil

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools")


def _get(mod, name):
    return mod.get(name) if isinstance(mod, dict) else getattr(mod, name, None)


def cm(mod):
    """codemodes.py as the maker's own build reads it, or None: its modes are rules inside the game program."""
    mk = _get(mod, "mk")()
    for m in (mk, getattr(mk, "ms", lambda: None)()):
        c = getattr(m, "CM", None)
        if c is not None:
            return c
    return None


def lang(mod, label):
    """The language this title's modes are written in (codemodes.Lang), or None: its runtime plays no code."""
    c = cm(mod)
    return c.lang(c.engine(_get(mod, "load_port")(label) or {})) if c is not None and label else None


def _path(mod, label, code, ext):
    """A file of the title's folder; the name comes from a .mode file, so it may name nothing outside."""
    if not cm(mod).NAME.match(code or ""):
        raise ValueError("%r is not a name a mode's code can have: letters, digits and _" % code)
    return os.path.join(_get(mod, "title_dir")(label), code + ext)


def code_of(mod, label, fn):
    """The code name of the mode *fn* ("" : it has none)."""
    return (_get(mod, "read_mode")(label, fn).get("code") or "").strip()


def path_of(mod, label, fn):
    """The mode's source file, or ""."""
    lg, code = lang(mod, label), code_of(mod, label, fn)
    return _path(mod, label, code, lg.ext) if lg and code else ""


def free_name(mod, label, name):
    """A code name for a new mode: from its name, used by no mode and no file of the folder."""
    d = _get(mod, "title_dir")(label)
    used = {code_of(mod, label, f) for f in _get(mod, "mode_files")(label)}
    try:
        used |= {n.split(".", 1)[0] for n in os.listdir(d)}
    except OSError:
        pass
    base = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")[:36]
    base = re.sub(r"^[^a-z]+", "", base) or "mode"
    used = {u.lower() for u in used}
    code, n = base, 2
    while code in used:
        code, n = "%s_%d" % (base, n), n + 1
    return code


def start(mod, label, name):
    """A new mode's starter code, written -> its code name."""
    lg = lang(mod, label)
    if lg is None:
        raise ValueError("this game's modes can't be written in code")
    code = free_name(mod, label, name)
    with open(lg.starter, encoding="utf-8") as f:
        text = f.read()
    write(_path(mod, label, code, lg.ext), text)
    return code


def copy(mod, label, values):
    """A duplicated mode's rows (*values*) get code of their own, so changing one leaves the other alone."""
    lg, code = lang(mod, label), (values.get("code") or "").strip()
    if not lg or not code:
        return
    src = _path(mod, label, code, lg.ext)
    if os.path.isfile(src):
        new = free_name(mod, label, code)
        shutil.copyfile(src, _path(mod, label, new, lg.ext))
        values["code"] = new


def drop(mod, label, code):
    """A deleted mode's code goes with it, unless another mode runs the same."""
    lg = lang(mod, label)
    if not lg or not code or not cm(mod).NAME.match(code):
        return
    if any(code_of(mod, label, f) == code for f in _get(mod, "mode_files")(label)):
        return
    for ext in {lg.ext, lg.built or lg.ext}:
        p = _path(mod, label, code, ext)
        if os.path.isfile(p):
            os.unlink(p)


def write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write((text or "").replace("\r\n", "\n"))
    os.replace(tmp, path)


def read_code(mod, label, fn):
    """``{"text", "error"}``: the open mode's code for the editor."""
    p = path_of(mod, label, fn)
    if not p:
        return {"text": "", "error": "This mode has no code."}
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return {"text": f.read(), "error": ""}
    except OSError:
        return {"text": "", "error": "%s is not in the mode folder. Save writes a new one." % os.path.basename(p)}


def stale(mod, label):
    """The code that has to be built before the game can load it: its names ([] where the game reads the source)."""
    c, lg = cm(mod), lang(mod, label)
    if not lg or not lg.built:
        return []
    d = _get(mod, "title_dir")(label)
    codes = dict.fromkeys(code_of(mod, label, f) for f in _get(mod, "mode_files")(label))
    return [x for x in codes if x and c.NAME.match(x) and c.stale(d, x, lg)]


def build_args(mod, label, to_linux):
    """The argv that builds a title's code in the app's Linux, from the checkout's root (as root: it installs the
    compiler the first time)."""
    return ["tools/spooky_emu/modes/codemodes.py", "build", to_linux(_get(mod, "title_dir")(label)),
            "--engine", cm(mod).engine(_get(mod, "load_port")(label) or {})]


def state(mod, label):
    """What the page shows of it: ``{key, name, ext, api}``, or None: no code on this title."""
    lg = lang(mod, label)
    return {"key": lg.key, "name": lg.label, "ext": lg.ext, "api": os.path.basename(lg.api), "builds": bool(lg.built)} if lg else None


def brief(mod, label, fn, title):
    """What to paste to a coding agent so it can write this mode."""
    lg = lang(mod, label)
    return "\n".join((
        "Write a game mode in %s for %s." % (lg.label, title or "this pinball game"),
        "What it does: (describe the mode here)",
        "Its code is %s, a small working starter now. Its other settings (name, time, screen, sounds, what starts it) are "
        "in %s beside it. Change only those two files." % (path_of(mod, label, fn), os.path.basename(fn)),
        "Read \"A mode's own code on the other makers\" in %s first: every function the game calls, every call the mode "
        "can make, and which this game does not have. The calls themselves are in %s." % (
            os.path.join(TOOLS, "jjp_emu", "MODES.md"), lg.api),
        "The names of this game's switches, lamps, sounds and coils are in %s." % os.path.join(_get(mod, "ports_dir")(), label + ".json"),
        "PAD's Modes tab checks the names after every save, and Try it plays the mode in the emulator."))

