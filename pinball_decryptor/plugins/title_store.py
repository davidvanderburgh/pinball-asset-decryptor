"""Where a maker keeps a title's modes and options when they are not in the project: the title's mode folder.

Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball, Stern Spike 1, Chicago Gaming and
Pedretti all have the same store: a folder per title beside the app's settings with its .mode files and ``title.cfg``,
and a module with the same calls (``label_for_card, title_dir, load_port, read_title, write_title``). This picks the
module by the maker's key, and answers what the Play options and Service menu tabs ask of any of them (PAD-2370,
PAD-2450)."""

import importlib
import json
import os

from . import padrules_modes, proc_modes

#: the makers whose Play options tab writes title.cfg: the plugin's key, or padrules_modes.MAKERS' (s1m = Stern Spike 1,
#: cgm = Chicago Gaming, pgm = Pedretti)
MAKERS = ("jjp", "spooky", "pb", "bof", "ap", "dp") + tuple(padrules_modes.MAKERS)


def store(key):
    """The custom-modes module of maker *key* (one of :data:`MAKERS`)."""
    if key not in MAKERS:
        raise KeyError(key)
    if key in proc_modes.MAKERS:
        return proc_modes.maker(key)
    if key in padrules_modes.MAKERS:
        return padrules_modes.maker(key)
    return importlib.import_module("%s.%s.custom_modes" % (__package__, key))


def cap(key):
    """The capability that says maker *key* has custom modes ("spooky_modes", "spike1_modes")."""
    return padrules_modes.MAKERS[key]["cap"] if key in padrules_modes.MAKERS else key + "_modes"


def checker():
    """tools/jjp_emu/mkjjpmodes.py: the one reader of the options' values and maker of their rows; every runtime's
    build uses it."""
    return store("jjp").mk()


def form(key, label):
    """The title.cfg keys title *label* of maker *key* takes, in its Modes tab's order."""
    SM = store(key)
    got = getattr(SM, "title_form", None)
    return tuple(got(SM.load_port(label)) if got else SM.TITLE_FORM)


def engine(key, label):
    """The mode runtime title *label* runs, as its port report names it ("unity", "godot", "proc", "pinheck",
    "freewpc"; a Jersey Jack title's says how it is hooked). The titles PAD's rules engine runs all say "padrules";
    a Spike 1 game's is "spike1" here, as only its host draws on the display and sees the flipper buttons."""
    if key == "s1m":
        return "spike1"
    return (store(key).load_port(label) or {}).get("engine") or ""


def uses_saved(key, label):
    """Whether one of the title's modes made of blocks keeps a variable over games (its Saved Progress row shows)."""
    from .jjp import block_modes as BM
    d = store(key).title_dir(label)
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        if n.endswith(".blocks.json"):
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    if BM.uses_saved(json.load(f)):
                        return True
            except (OSError, ValueError):
                continue
    return False


def music_names(key, label):
    """The title's music modes (sounds.cfg), as the machine spells them; [] with none."""
    from .jjp import service_menu
    try:
        with open(os.path.join(store(key).title_dir(label), "sounds.cfg"), encoding="utf-8", errors="replace") as f:
            return service_menu.music_names(f.read())
    except OSError:
        return []
