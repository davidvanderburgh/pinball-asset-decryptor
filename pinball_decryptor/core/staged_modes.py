"""PAD-2359: the custom modes the next Write carries, for every maker whose modes live in a title's own folder.

A Stern project keeps its modes in the project (``plugins/stern/mode_project.py``). Everyone else's are kept per
title in the app's settings folder (``jjp_modes/Wonka-v03.03`` and friends), and each maker's ``custom_modes`` module
knows where. This reads those folders for the Write tab's list and for the Write pipelines, and never makes one:
``title_dir(label)`` alone would create the folder and fill it with the title's examples.
"""

import importlib
import os
import shutil

#: a Modes capability (core/registry.py) -> (the module, its ``maker()`` key or None)
MODULES = {
    "jjp_modes": ("..plugins.jjp.custom_modes", None),
    "spooky_modes": ("..plugins.spooky.custom_modes", None),
    "pb_modes": ("..plugins.pb.custom_modes", None),
    "bof_modes": ("..plugins.bof.custom_modes", None),
    "ap_modes": ("..plugins.proc_modes", "ap"),
    "dp_modes": ("..plugins.proc_modes", "dp"),
    "cgc_modes": ("..plugins.padrules_modes", "cgm"),
    "spike1_modes": ("..plugins.padrules_modes", "s1m"),
    "pedretti_modes": ("..plugins.padrules_modes", "pgm"),
}
#: the makers whose Write packs the title's folder as it is, untouched examples too
PACKS_EXAMPLES = ("spooky_modes", "cgc_modes", "pedretti_modes")
#: the makers whose update cannot hold a mode: Write puts them in a folder the Multi-boot tab puts on a card
CARD_ONLY = ("bof_modes", "dp_modes")
_MODE_EXTS = (".mode", ".stock")


def capability(mfr):
    """The Modes capability *mfr* has, or ""."""
    caps = getattr(mfr, "capabilities", None)
    return next((c for c in MODULES if getattr(caps, c, False)), "")


def module(cap):
    """The ``custom_modes`` module of a Modes capability, or None."""
    if cap not in MODULES:
        return None
    path, key = MODULES[cap]
    mod = importlib.import_module(path, __package__)
    return mod.maker(key) if key else mod


def label_for(mod, source, project):
    """The title a Write of *project* onto *source* is for: the card or update picked, else the project itself."""
    label = mod.label_for_card(source) if source else ""
    if not label and project and os.path.isdir(project) and hasattr(mod, "label_for_extract"):
        label = mod.label_for_extract(project)
    return label or ""


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read().replace(b"\r\n", b"\n")
    except OSError:
        return None


def _is_example(mod, label, folder, name):
    mine = _read(os.path.join(folder, name))
    return mine is not None and mine == _read(os.path.join(mod.examples_dir(), label, name))


def staged(mod, label, examples=False):
    """``[(file, name)]`` of the modes in *label*'s folder, in the order the game loads them. The folder goes to the
    machine whole, so one mode of the person's own lists them all; a folder of nothing but the examples the Modes tab
    starts it with is nothing staged, unless *examples* (the maker's Write packs those too)."""
    folder = mod.title_dir(label, seed=False) if label else ""
    if not folder or not os.path.isdir(folder):
        return []
    names = sorted(n for n in os.listdir(folder) if n.endswith(_MODE_EXTS))
    if not examples and all(_is_example(mod, label, folder, n) for n in names):
        return []
    read_cfg = getattr(mod, "read_cfg", None)
    if read_cfg is None:                                # Pinball Brothers and Barrels of Fun read theirs with it too
        read_cfg = importlib.import_module("..plugins.spooky.custom_modes", __package__).read_cfg
    out = []
    for n in names:
        try:
            said = read_cfg(os.path.join(folder, n)).get("name")
        except Exception:                               # noqa: BLE001 - a broken file is still going to be packed
            said = ""
        out.append((n, said or os.path.splitext(n)[0]))
    return out


def _title_words(folder):
    """What *folder*'s title.cfg puts in the game with no mode beside it, in words: the Attract tab's items
    (PAD-2136), the colour-blind colours and the spoken scores."""
    said = {}
    for line in (_read(os.path.join(folder, "title.cfg")) or b"").decode("utf-8", "replace").split("\n"):
        k, eq, v = line.split(" #", 1)[0].partition("=")
        if eq and not k.lstrip().startswith(("#", ";")) and v.strip().lower() not in ("", "off", "no", "none", "0"):
            said[k.strip()] = True
    return [w for k, w in (("attract_item", "attract items"), ("colour_blind", "color-blind colors"),
                           ("spoken_scores", "spoken scores")) if k in said]


def extras(folder):
    """What *folder* holds for the machine besides modes, in words: ``["random clips", "light shows"]``."""
    out = []
    for name, said in (("clips.cfg", "random clips"), ("sounds.cfg", "music and sound options"),
                       ("scorefeed.cfg", "the score feed"), ("lights.show", "light shows"),
                       ("pad_defaults.seed", "default settings")):
        p = os.path.join(folder, name)
        if os.path.isfile(p) and os.path.getsize(p):
            out.append(said)
    return out + _title_words(folder)


def anything(mod, label):
    """Whether *label*'s folder holds something the machine does not have: a mode of the person's, a random clip, a
    sound, the score feed, a light show, an attract item or default settings."""
    folder = mod.title_dir(label, seed=False) if label else ""
    if not folder or not os.path.isdir(folder):
        return False
    return bool(staged(mod, label)) or bool(extras(folder))


def pack_folder(mod, label, scratch):
    """The folder a Write packs for *label*. The title's own, or - when it holds no mode of the person's, only a
    random clip or a sound - a copy of it in *scratch* without the untouched example modes, so staging one clip does
    not put the examples on the machine."""
    folder = mod.title_dir(label, seed=False)
    if staged(mod, label):
        return folder
    names = [n for n in os.listdir(folder) if n.endswith(_MODE_EXTS)]
    stems = {os.path.splitext(n)[0] for n in names}
    drop = {n for n in os.listdir(folder)
            if os.path.splitext(n)[0] in stems and _is_example(mod, label, folder, n)}
    out = os.path.join(scratch, label)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(folder, out, ignore=lambda d, _n: drop if os.path.samefile(d, folder) else ())
    return out


def carries(mod, label):
    """What *label*'s folder puts on the machine, in words for the finish message, or ""."""
    folder = mod.title_dir(label, seed=False)
    n = len(staged(mod, label))
    words = ["%d custom mode%s" % (n, "" if n == 1 else "s")] if n else []
    words += extras(folder)
    return ", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else "".join(words)


def pending(mfr, source, project):
    """``[(file, name)]`` of the modes a Write of *project* carries on *mfr*'s game. Reads the picked file on some
    makers (Pinball Brothers), so off the window's thread."""
    cap = capability(mfr)
    if not cap:
        return []
    mod = module(cap)
    return staged(mod, label_for(mod, source, project), examples=cap in PACKS_EXAMPLES)


def goes(mfr, source, project):
    """Where a Write puts those modes: "update" (in what it builds), "folder" (beside it, for the Multi-boot tab) or
    "nowhere" (this game's machine can't take them yet)."""
    cap = capability(mfr)
    if cap not in CARD_ONLY:
        return "update"
    mod = module(cap)
    why = getattr(mod, "build_why", None)
    return "nowhere" if why and why(label_for(mod, source, project)) else "folder"


def fingerprint(mfr):
    """What :func:`pending` can depend on besides the project and the picked file: every title folder's files with
    their sizes and times. Cheap, reads no file, makes no folder."""
    cap = capability(mfr)
    if not cap:
        return ()
    root = module(cap).modes_root()
    out = []
    try:
        titles = sorted(os.listdir(root))
    except OSError:
        return ()
    for t in titles:
        try:
            with os.scandir(os.path.join(root, t)) as it:
                for e in it:
                    if e.name.endswith(_MODE_EXTS):
                        st = e.stat()
                        out.append((t, e.name, st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    return tuple(sorted(out))
