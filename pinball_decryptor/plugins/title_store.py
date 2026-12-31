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
    got, port = getattr(SM, "title_form", None), SM.load_port(label)
    keys = tuple(got(port) if got else SM.TITLE_FORM)
    from ..core import title_options
    # PAD-2496: with an option go the lines it keeps besides its own, but the ones the title's runtime cannot do
    out = _checker_not_here(port) if key != "jjp" else ()   # parity: dispatch, the JJP runtime does them all
    return keys + tuple(p for p, k in title_options.PARTS.items() if k in keys and p not in out and p not in keys)


def _checker_not_here(port):
    from .spooky import custom_modes as SM
    return SM.mk().keys_not_here(port)


def quiet_volume(key, label):
    """(highest, stock, night) of the title's own volume setting, None for a title quiet hours are not on (PAD-2488)."""
    return checker().quiet_volume(store(key).load_port(label))


def quiet_zoned(key, label):
    """Whether the title's hours are in this computer's time zone, as its card has none (PAD-2545)."""
    return checker().quiet_zoned(store(key).load_port(label))


def quiet_form(state, port):
    """A Modes tab's *state* with the Quiet hours field's times and volume in it, or without the field on a title that
    has no quiet hours (PAD-2488)."""
    from ..core import title_options
    volume = checker().quiet_volume(port)
    if volume is None or "quiet_hours" not in state["title_keys"]:
        state["title_keys"] = [k for k in state["title_keys"] if k != "quiet_hours"]
    else:
        state["fields"]["quiet_hours"]["quiet"] = title_options.quiet(checker(), "", volume)
    return state


def caption_parts(key, label):
    """The parts of the captions' look the title's game draws, None for a title with no captions (PAD-2489)."""
    return checker().caption_parts(store(key).load_port(label))


def caption_form(state, port, cfg=None):
    """A Modes tab's *state* with the look's choices in the Captions field, or without the field on a title that has no
    captions (PAD-2489)."""
    from ..core import title_options
    parts = checker().caption_parts(port)
    if parts is None or "captions" not in state["title_keys"]:
        state["title_keys"] = [k for k in state["title_keys"] if k != "captions"]
    else:
        state["fields"]["captions"]["look"] = title_options.caption_look(checker(), "", parts)
    return state


def engine(key, label):
    """The mode runtime title *label* runs, as its port report names it ("unity", "godot", "proc", "pinheck",
    "freewpc"; a Jersey Jack title's says how it is hooked). The titles PAD's rules engine runs all say "padrules"
    there; here each maker's says which host it is, as the settings page's values are not kept alike on them all."""
    host = {"s1m": "spike1", "cgm": "cgc", "pgm": "pedretti"}.get(key)
    port = store(key).load_port(label) or {}
    # parity: the libraries of Pulp Fiction, Funhouse 2.0 and Transformers draw no settings page, so "padrules" (a host without one)
    if host and not port.get("no_page"):
        return host
    return port.get("engine") or ""


def practice_picks(key, label):
    """PAD-2745: the modes the settings page's practice row lists on the machine: the game's own from its port, then
    the custom modes. [] where the page has no such row (every other maker picks on a menu of its own)."""
    from ..core import staged_modes
    M = store(key)
    own = (M.load_port(label) or {}).get("practice")
    if own is None:
        return []
    return [m["name"] for m in own] + [said for _file, said in staged_modes.staged(M, label)]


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


#: the game types a menu holds on every runtime but JJP's (GT_MAX)
TYPES_MAX = 9


def practice_menu(key, label, cfg):
    """What title *label*'s start menu can hold (PAD-2372): ``(why_not, candidates, group)``. *candidates* are
    core/practice_layout.py's, in the runtime's own order; *group*: the game's own modes are on the menu too, but only
    the machine knows their names; *why_not*: the sentence for a title with no such menu."""
    SM, port = store(key), store(key).load_port(label) or {}
    if key in padrules_modes.MAKERS or port.get("engine") == "padrules":
        # parity: the rules engine those games run has no practice menu
        return "Custom modes on this game have no practice menu, so there is no start menu to change.", [], False
    if "practice" not in form(key, label):
        # parity: pinHeck's own board draws the screen, so our runtime has no menu on it
        return "This game's own board draws its screen, so custom modes can't put a menu on it.", [], False
    if port.get("can_run_modes") is False:
        return "Custom modes don't run on this game yet, so it has no start menu to change.", [], False
    ours, types, folder = [], [], SM.title_dir(label)
    read = getattr(SM, "read_cfg", None) or store("spooky").read_cfg
    for fn in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        if not fn.endswith(".mode"):
            continue
        try:
            m = read(os.path.join(folder, fn))
        except Exception:                                   # noqa: BLE001 - a broken file never reaches the machine
            continue
        name = (m.get("title") or m.get("name") or fn[:-5]).strip().upper()
        kind = (m.get("game_type") or "").strip()
        if kind and (key == "jjp" or len(types) < TYPES_MAX):   # parity: JJP's runtime takes any number of game types
            types.append(("type", kind, kind))
        if key == "jjp":                                    # parity: its menu was the game types' own, so no start_hold rule
            ours.append(("mode", fn[:-5], name))
        elif key == "pb" or (m.get("start_hold") or "no").strip().lower() != "yes":    # parity: PB's has no such mode
            ours.append(("mode", fn[:-5], name))
    # parity: JJP's menu says PRACTICE: always, the rest once a game type is on it
    pre = "PRACTICE: " if types or key == "jjp" else ""
    names = {c[2][:31] for c in ours}
    ours = types + [(k, i, pre + n[:31 - len(pre)]) for k, i, n in ours]
    if key == "jjp":                                        # parity: dispatch, the names of a JJP game's modes are live
        # parity: The Wizard of Oz has no mode of its own our runtime can start (PAD-2745)
        return "", ours, port.get("engine") != "proc"
    # parity: dispatch, PB's port report names the game's modes; the others' are in practice_games.py (PAD-2747)
    game = [n.replace("_", " ").upper()[:31] for n in sorted(port.get("game_mode_addr") or {})] or [
        n for _id, n in checker().own_modes(port)]
    return "", ours + [("game", n, pre + n[:31 - len(pre)]) for n in game if n not in names], False
