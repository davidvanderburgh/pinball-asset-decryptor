"""``--check-bundle``: does this packaged app load every tab and every maker's Modes tab? (PAD-2259)

A checkout and the Windows install have every file, so nothing there shows a file the Mac or Linux app was packed without:
the first to see it was a user. Both build scripts run this in the app they just built and stop when it finds something.
"""
import ast
import importlib
import importlib.util
import os
import re
import sys

#: makers whose modes are made by a tools folder's own builder, loaded by path
_MAKERS = (("Spooky", "spooky"), ("Pinball Brothers", "pb"), ("Jersey Jack", "jjp"), ("Barrels of Fun", "bof"))


def tab_problems(classes=None):
    """The tabs that did not load, each with its reason."""
    if classes is None:
        from .tabs import load_tab_classes
        classes = load_tab_classes()
    return ["%s: %s" % (c.label or c.ns, c.placeholder) for c in classes if getattr(c, "placeholder", "")]


def makers():
    """[(name, module)] of every maker whose Modes tab loads its builder from the tools folder."""
    from ..plugins import padrules_modes, proc_modes
    out = [(name, importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % key)) for name, key in _MAKERS]
    for src in (proc_modes, padrules_modes):
        out += [(info["name"], src.maker(key)) for key, info in src.MAKERS.items()]
    return out


def maker_problems(name, mod):
    """Why *mod*'s Modes tab cannot make modes: no builder, no game it can build for, or a file it is missing."""
    try:
        mk = mod.mk()
        found = mod.titles()
    except Exception as e:                                  # noqa: BLE001 - its reason is the report
        return ["%s modes: %s: %s" % (name, type(e).__name__, e)]
    out = []
    if not any(t.get("can_run") for t in found):
        out.append("%s modes: no game it can make modes for" % name)
    # a game PAD does not support yet says so here too, and that is no fault of the app: a missing file is
    out += ["%s modes, %s: %s" % (name, t.get("name") or t.get("label"), t["why"]) for t in found
            if re.search("no such file|missing", t.get("why") or "", re.I)]
    return out + ["%s modes: %s" % (name, m) for m in missing_stdlib(mk.__file__)]


def missing_stdlib(path):
    """Python's own modules that *path*, or a script beside it that it imports, uses and this app does not carry.
    PyInstaller packs only what the app's modules import; a script loaded by path is not looked at."""
    todo, seen, out = [os.path.abspath(path)], set(), []
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        with open(p, encoding="utf-8") as f:
            tree = ast.parse(f.read(), p)
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                names.add(n.module)
        for name in sorted(names):
            beside = os.path.join(os.path.dirname(p), name + ".py")
            if os.path.isfile(beside):
                todo.append(beside)
            elif name.split(".")[0] in sys.stdlib_module_names and not _have(name):
                out.append("%s needs Python's %s" % (os.path.basename(p), name))
    return out


def _have(name):
    try:
        return name in sys.modules or importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def voice_problems():
    """What the Voice studio (PAD-2284) needs and this app was packed without."""
    out = []
    for mod in ("onnxruntime",) + (("sounddevice",) if sys.platform == "darwin" else ()):
        try:
            importlib.import_module(mod)
        except Exception as e:                              # noqa: BLE001 - its reason is the report
            out.append("Voice studio: %s: %s: %s" % (mod, type(e).__name__, e))
    return out


def _draws_text():
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("L", (200, 40))
    ImageDraw.Draw(im).text((2, 2), "PLAY TIMES", 255, ImageFont.load_default(24))
    if not im.getbbox():
        raise ValueError("the text came out blank")


def library_problems():
    """Pillow's and PyAV's compiled parts that do not load. Both bring libraries of their own, and a Mac app once had
    one's copy where the other needed its own: every Write that draws text stopped (PAD-2589)."""
    checks = [("Pillow's text", _draws_text)]
    checks += [(mod, lambda mod=mod: importlib.import_module(mod)) for mod in
               ("PIL._imaging", "PIL._webp", "PIL._avif", "PIL._imagingcms", "av") if mod == "av" or _have(mod)]
    out = []
    for name, check in checks:
        try:
            check()
        except Exception as e:                              # noqa: BLE001 - its reason is the report
            out.append("Libraries: %s: %s: %s" % (name, type(e).__name__, e))
    return out


def problems():
    out = tab_problems() + (voice_problems() + library_problems() if getattr(sys, "frozen", False) else [])
    try:
        found = makers()
    except Exception as e:                                  # noqa: BLE001
        return out + ["Modes: %s: %s" % (type(e).__name__, e)]
    for name, mod in found:
        out += maker_problems(name, mod)
    return out


def main():
    """Print what is wrong and exit 1, or say all is well and exit 0."""
    bad = problems()
    for line in bad:
        print("[check] " + line, flush=True)
    print("[check] %s" % ("%d problem(s)" % len(bad) if bad else "every tab and every maker's modes load"), flush=True)
    return 1 if bad else 0
