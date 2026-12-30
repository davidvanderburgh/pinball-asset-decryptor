"""Barrels of Fun custom modes in the app (PAD-2156): the Tk-free half of the Modes tab on a BoF game.

Every BoF title is a Godot 4 game of the family Spooky's Looney Tunes is (the "cooper" framework), so its modes are
Looney Tunes' own: the same ``key = value`` mode files (tools/jjp_emu/MODES.md), the same checker and blocks
(``tools/spooky_emu/modes/mkspkmodes.py``), and the same runtime (``tools/spooky_emu/modes/godot/pad_modes.gd``),
which finds the game's autoloads by name when it starts. ``tools/bof_emu/modes/mkbofmodes.py`` says where BoF keeps
its port reports and how one is made.

* the titles: every port report in ``tools/bof_emu/modes/ports`` (each read off one build by the runtime itself);
* the selected .fun's title (plugins/bof/pipeline.detect_game, the newest port of that game);
* a mode folder per title in the app's settings folder (``bof_modes``), seeded from ``examples/<label>``;
* how they reach the machine (:data:`ROUTES`): on Dune and Winchester Write puts them inside the update's game
  program (:func:`pack_adds`, PAD-2498); on Labyrinth Build writes the pad folder (the runtime and the checked modes),
  which the Multi-boot tab puts on a card (``mkbofmulti.py --modes``); Bon Jovi's machine takes signed updates only
  (:data:`NO_ROUTE`), so its modes play in the emulator;
* Try it: the .fun in the Emulate BoF tab with that folder loaded (``run_game.sh`` BOF_PAD_OVERLAY).
"""
import collections
import importlib.util
import os
import re
import shutil
import sys

from ...core import mode_groups as MG   # PAD-2264
from ...core import mode_notes as MN
from .. import mode_code as MCODE   # PAD-2495
from ..spooky import custom_modes as SM

MAX_MODES = 24
#: the Spooky form without its Halloween / Ultraman "hold Start" challenge (a Spooky machine's own)
NOT_HERE = ("start_hold",)
DEFAULTS = SM.DEFAULTS
LABELS = SM.LABELS
LIBRARY = r"D:\Pinball\images\BoF"
TRY_ENV = "PAD_BOF_MODES_TRY_DIR"
#: how a title's machine takes PAD's modes: "update", inside the game program Write builds, or "folder", the pad
#: folder a multi-boot card carries (mkbofmulti.TITLES)
# parity: dispatch, Labyrinth's older engine and pack keep the multi-boot route its machine is proven with
ROUTES = {"labyrinth": "folder", "dune": "update", "winchester": "update"}
#: PAD-2516: a title whose machine can't take them -> why, in the person's words (Try it still plays them)
NO_ROUTE = {"bonjovi": "Bon Jovi's updates are signed by Barrels of Fun, so PAD can't build one with your modes in it. "
                       "Try it plays them here in the emulator."}
HOWS = ("blocks", "code", "form")


# ============================================================================ where things are
def tools_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                        "tools", "bof_emu", "modes")


def ports_dir():
    return os.path.join(tools_dir(), "ports")


def examples_dir():
    return os.path.join(tools_dir(), "examples")


def modes_root():
    env = os.environ.get("PAD_BOF_MODES_DIR")
    if env:
        return env
    from ...core import config
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "bof_modes")


_MK = None


def mk():
    """mkbofmodes.py as a module: the tab and the build never disagree about a mode file."""
    global _MK
    path = os.path.join(tools_dir(), "mkbofmodes.py")
    if _MK is None or getattr(_MK, "__file__", None) != path:
        spec = importlib.util.spec_from_file_location("pad_mkbofmodes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MK = mod
    return _MK


def ms():
    """The shared checker (mkspkmodes): KEYS, TITLE_KEYS, start_text, token, the blocks."""
    return mk().ms()


# ============================================================================ titles
_PORTS = {}


def load_port(label):
    p = os.path.join(ports_dir(), (label or "") + ".json")
    try:
        st = os.stat(p).st_mtime
    except OSError:
        return None
    hit = _PORTS.get(p)
    if hit and hit[0] == st:
        return hit[1]
    import json
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    _PORTS[p] = (st, data)
    return data


def labels():
    d = ports_dir()
    return sorted(fn[:-5] for fn in (os.listdir(d) if os.path.isdir(d) else ()) if fn.endswith(".json"))


def display_name(label, port=None):
    port = port or load_port(label) or {}
    name = port.get("title") or label.split("-")[0].title()
    ver = port.get("version") or ""
    return "%s %s" % (name, ver) if ver else name


def titles():
    out = []
    for label in labels():
        try:
            p = load_port(label)
        except (OSError, ValueError):
            continue
        if not p:
            continue
        out.append({"label": label, "name": display_name(label, p), "game": p.get("game", ""), "can_run": True,
                    "why": "", "counts": {k: len(p.get(k) or ()) for k in ("switches", "lamps", "sounds", "fonts")}})
    out.sort(key=lambda t: t["name"].lower())
    return out


def game_of(path):
    try:
        from .pipeline import detect_game
        return detect_game(path) or ""
    except Exception:                                       # noqa: BLE001
        return ""


def label_for_name(name):
    """PAD-2363: the newest port of the game a .fun's file name says, or ""."""
    if not (name or "").lower().endswith(".fun"):
        return ""
    game = game_of(name)
    cands = [lb for lb in labels() if (load_port(lb) or {}).get("game") == game] if game else []
    return cands[-1] if cands else ""


def label_for_card(path):
    """The port report the selected .fun is, or "": the newest port of its game (the file's name says the game)."""
    path = (path or "").strip()
    if not path or not path.lower().endswith(".fun") or not os.path.isfile(path):
        return ""
    return label_for_name(path)


def label_for_extract(folder, meta=None):
    """The title an extracted project is (its sounds' names say), or ""."""
    from .. import mode_extras
    return mode_extras.label_for_project("bof", folder)


def route(label):
    """How *label*'s machine takes the modes: "update", "folder" (:data:`ROUTES`) or "" (it can't)."""
    return ROUTES.get((load_port(label) or {}).get("game"), "")


def on_machine(label):
    return bool(route(label))


# ============================================================================ a title's folder
def title_dir(label, seed=True):
    d = os.path.join(modes_root(), label)
    if seed and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
        ex = os.path.join(examples_dir(), label)
        if os.path.isdir(ex):
            for fn in sorted(os.listdir(ex)):
                if fn == "title.cfg" or fn.endswith(".mode"):
                    shutil.copyfile(os.path.join(ex, fn), os.path.join(d, fn))
        if not os.path.isfile(os.path.join(d, "title.cfg")):
            SM.write_cfg(os.path.join(d, "title.cfg"), {"game": (load_port(label) or {}).get("game", "")},
                         "%s - defaults for every mode in this folder" % label)
    return d


def mode_files(label):
    return sorted(f for f in os.listdir(title_dir(label)) if f.endswith(".mode"))


def list_modes(label):
    d = title_dir(label)
    out = []
    for fn in mode_files(label):
        v = SM.read_cfg(os.path.join(d, fn))
        kind = mode_kind(label, fn)
        out.append({"file": fn, "name": v.get("name") or fn[:-5], "start": v.get("start", ""),
                    "starts": ms().start_text(v), "kind": kind,
                    "code": fn[:-5] if kind == "blocks" else v.get("code", "") if kind == "code" else ""})
    return out


def blocks_path(label, fn):
    return ms().blocks_path(title_dir(label), SM._safe(fn))


def mode_kind(label, fn):
    """blocks, video (PAD-2358: it plays one of the title's video modes) or form"""
    if os.path.isfile(blocks_path(label, fn)):
        return "blocks"
    v = read_mode(label, fn)
    return "video" if v.get("video_mode") else "code" if v.get("code") else "form"


def _jb():
    return ms().spk().jb()


def read_blocks(label, fn):
    return _jb().load(blocks_path(label, fn))


def blocks_module():
    """The blocks module whose programs this maker's modes are (PAD-2665)."""
    return _jb()


def save_blocks(label, fn, program):
    if mode_kind(label, fn) != "blocks":
        raise ValueError("%s is not made of blocks" % fn)
    for b in SM._clip_blocks(program):                  # PAD-2369: in the format the game plays
        if os.path.isfile(os.path.join(title_dir(label), b["clip"])):
            b["clip"] = SM.played_video(load_port(label), title_dir(label), b["clip"])
    _jb().save(blocks_path(label, fn), program)


def blocks_names(port, folder):
    return SM.blocks_names(port, folder)


def read_mode(label, fn):
    return SM.read_cfg(os.path.join(title_dir(label), SM._safe(fn)))


def write_mode(label, fn, values):
    SM.write_cfg(os.path.join(title_dir(label), SM._safe(fn)), values,
                 "%s - made in the app's Modes tab" % (values.get("name") or fn))


def read_title(label):
    return SM.read_cfg(os.path.join(title_dir(label), "title.cfg"))


def write_title(label, values):
    values = collections.OrderedDict(values)
    game = (load_port(label) or {}).get("game")
    if game:
        values["game"] = game
    SM.write_cfg(os.path.join(title_dir(label), "title.cfg"), values,
                 "%s - defaults for every mode in this folder" % label)


def _next_file(label, name):
    used = mode_files(label)
    nums = [int(m.group(1)) for m in (re.match(r"^(\d+)_", f) for f in used) if m]
    n = (max(nums) + 1) if nums else 1
    while "%d_%s.mode" % (n, SM._slug(name)) in used:
        n += 1
    return "%d_%s.mode" % (n, SM._slug(name))


def new_mode(label, name="New Mode", how="form"):
    """A new mode with the title's starter picks (its port report's ``defaults``) -> its file."""
    if how not in HOWS or (how == "code" and MCODE.lang(globals(), label) is None):
        raise ValueError("on this Barrels of Fun game a mode can't be made with %r" % how)
    if len(mode_files(label)) >= MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % MAX_MODES)
    d = (load_port(label) or {}).get("defaults") or {}
    v = collections.OrderedDict([("name", name), ("title", name.upper()), ("start", d.get("start", "")),
                                 ("shots", d.get("shots", "")), ("points", "1000000"), ("seconds", "20"),
                                 ("complete", "5"), ("complete_points", "5000000")])
    for k in ("sound_start", "sound_shot", "sound_complete", "sound_end"):
        if d.get(k):
            v[k] = d[k]
    fn = _next_file(label, name)
    if how == "blocks":
        v["complete"], v["complete_points"] = "0", "0"      # its blocks decide when it is done
        _jb().save(blocks_path(label, fn), _jb().starter({}, name))
    if how == "code":                                      # PAD-2495
        v["complete"], v["complete_points"] = "0", "0"      # its code decides when it is done
        v["code"] = MCODE.start(globals(), label, name)
    write_mode(label, fn, v)
    return fn


def duplicate_mode(label, fn):
    if len(mode_files(label)) >= MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % MAX_MODES)
    v = read_mode(label, fn)
    v["name"] = (v.get("name") or fn[:-5]) + " copy"
    new = _next_file(label, v["name"])
    if mode_kind(label, fn) == "blocks":
        shutil.copyfile(blocks_path(label, fn), blocks_path(label, new))
    MCODE.copy(globals(), label, v)                            # PAD-2495
    MN.copy_notes(MN.notes_path(title_dir(label), fn), MN.notes_path(title_dir(label), new))   # PAD-2221
    write_mode(label, new, v)
    MG.add_beside(title_dir(label), fn, new)
    return new


def delete_mode(label, fn):
    code = MCODE.code_of(globals(), label, fn)                 # PAD-2495: its code goes with it
    os.unlink(os.path.join(title_dir(label), SM._safe(fn)))
    MN.remove_notes(MN.notes_path(title_dir(label), fn))         # PAD-2221: its notes go with it
    MG.drop(title_dir(label), fn)
    MCODE.drop(globals(), label, code)
    if os.path.isfile(blocks_path(label, fn)):
        os.unlink(blocks_path(label, fn))


def check(label):
    from .. import mode_feed
    mode_feed.refresh_boards(globals(), label)       # PAD-2293
    built = SM.refresh_video(label)                  # PAD-2358: as the runtime will read the folder
    try:
        modes, problems = mk().check(title_dir(label), load_port(label))
        return modes, built + problems
    except ms().Refused as e:
        return [], [str(e)]


def key_kind(key):
    m = ms()
    return m.KEYS.get(key) or m.TITLE_KEYS.get(key)


def form_groups(port=None):
    groups = ((g, tuple(k for k in ks if k not in NOT_HERE)) for g, ks in SM.form_groups(port))
    return tuple(g for g in groups if g[1])


def title_form(port=None):
    return SM.title_form(port)


def names_for(port, kind, folder=None):
    if kind == "in_place":                            # the game's own modes a mode may start in the place of
        never = port.get("place_never") or {}           # the game's own running (trough, service menu, attract)
        return [n for n in (port.get("game_modes") or ()) if n not in never]
    return SM.names_for(port, kind, folder)


def sound_file(index, name, port=None):
    return SM.sound_file(index, name, port)


# ============================================================================ build and Try it
def stage(label, out_dir, watch=None, folder=None):
    """The pad folder (the runtime and the checked modes, with the files they name) in *out_dir* -> its path.
    *folder*: the mode folder to take them from, the title's own by default."""
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    return mk().stage(folder or title_dir(label), out_dir, load_port(label), watch)


def stage_try(label, base, watch=None, folder=None):
    """The Try it folder: what the emulator's run_game.sh takes as BOF_PAD_OVERLAY. *folder*: as :func:`stage`."""
    return stage(label, os.path.join(base, label, "pad"), watch, folder)


def default_out(label, folder):
    return os.path.join(folder, "PAD modes", label) if folder else ""


def build_why(label):
    """Why Build can't make the machine's files for this title, or ""."""
    if on_machine(label):
        return ""
    p = load_port(label) or {}
    if p.get("game") in NO_ROUTE:
        return NO_ROUTE[p["game"]]
    t = p.get("title") or "This game"
    return "%s's machine can't take PAD's modes yet. Try them here in the emulator." % t


def install_note(label):
    why = build_why(label)
    if why:
        return why
    if route(label) == "update":
        return ("Write puts the mode runtime and these modes into the game's update. Install it from a USB stick, like "
                "any update. To take the modes out again, install the stock update.")
    return ("Build writes a folder with the mode runtime and these modes. To put them on the machine, pick that "
            "folder as Custom modes on the Multi-boot tab and write the card. The game plays them from its next "
            "start.")


def build(label, out, log=None, folder=None):
    """The pad folder for the machine (the Multi-boot tab's Custom modes) -> *out*."""
    why = build_why(label)
    if why:
        raise ValueError(why)
    if route(label) == "update":
        raise ValueError("Write puts this game's modes into its update.")
    p = stage(label, out, folder=folder)
    if log:
        log("Modes checked: %s written" % p)
    return p


def pack_adds(label, scratch, folder=None):
    """PAD-2498: ``{path in the game program's pack: bytes}`` for the checked modes of *label*, staged in *scratch*."""
    return mk().pack_adds(stage(label, os.path.join(scratch, "pad"), folder=folder))


def stock_folders(card):
    out = [os.path.dirname(card)] if card else []
    return out + ([LIBRARY] if sys.platform == "win32" else [])
