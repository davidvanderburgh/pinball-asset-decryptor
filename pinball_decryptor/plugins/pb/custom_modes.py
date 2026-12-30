"""Pinball Brothers custom modes in the app (PAD-2032): the Tk-free half of the Modes tab on a PB game.

The same mode files as on Jersey Jack and Spooky (``key = value``, tools/jjp_emu/MODES.md), run inside the retail
game by PAD's runtime ``tools/padvm/padvm_pbio.so`` (its rules half is ``tools/padvm/pbmodes.h``): the preload the
video modes already use (PAD-1677), in both of the machine's programs. In pinprog it watches the switches and calls the
game's own scoring, sounds, coils and lamp flashing; in vidprog it draws the mode's panel over the main screen in one
of the game's fonts. It reads ``padmodes.cfg`` (``tools/pb_modes/mkpbmodes.py``: the checker and the cfg writer) from
the same ``pad/vm`` folder as a video mode, so both go on one machine side by side.

* the titles: every port report in ``tools/pb_modes/ports`` (each read off one build of the game program);
* the selected update's title (its game, and its version by the port's stock update name, else by the game program
  inside it);
* a mode folder per title in the app's settings folder (``pb_modes``), seeded from ``examples/<label>``;
* reading and writing one mode as fields, the checker in-process (Spooky's module does the file work);
* Build: a small update of PAD's (Alien, ABBA, Queen: ``pbpad_modes.upd``; Predator: the next delta after the stock
  update) carrying the runtime and padmodes.cfg; Try it: the stock update in the Emulate PB tab with them.
"""
import hashlib
import importlib.util
import os
import shutil
import sys

from ...core import block_reasons
from ...core import mode_groups as MG   # PAD-2264
from ...core import mode_notes as MN
from .. import mode_code as MCODE   # PAD-2495
from ..jjp import block_modes as BM
from ..spooky import custom_modes as SM

MAX_MODES = 24
#: the keys a PB mode runs (penalty is refused by the checker, a PB mode can only add points, so it is not shown); PAD-2034 added
#: start_after, inside, the mode's own sounds, music, pictures and videos, its fonts, lamp colour and blink, balls and
#: coil holds
FORM_GROUPS = (
    ("Mode", ("name", "title", "start", "start_count", "starts_on", "select_title", "shots", "points", "seconds", "ends_on", "complete",
              "complete_points", "use_handicap") + SM.GF.KEYS),     # PAD-2130, PAD-2487
    ("Starts", ("start_on", "start_after", "in_place_of", "inside", "start_score", "start_combo", "combo_seconds",
                "start_count_reset", "start_once", "start_at", "game_type")),
    ("Sounds", ("sound_start", "sound_shot", "sound_complete", "sound_end", "sound_channel", "music",
                "sound_by_mode", "game_sounds", "music_duck")),            # PAD-2367
    ("Picture and video", ("picture", "picture_at", "video", "video_at", "video_loop",
                           "video_end", "video_end_at", "hud")),   # PAD-2492
    ("Lamps", ("light_shots", "lamps", "lamp_color", "lamp_blink")),
    ("Screen", ("panel", "font_title", "font_value", "font_timer", "title_color", "value_color", "timer_color",
                "panel_color", "panel_at", "title_at", "value_at", "timer_at")),   # PAD-2367: places
    ("Balls", ("multiball", "multiball_on", "multiball_until", "auto_launch", "add_ball", "ball_save", "hold_ball")),
    ("Coils", ("coil_start", "coil_shot", "coil_complete", "coil_hold", "coil_hold_on")),
    ("Online co-op", ("online",)),                                    # PAD-2137
    ("Rules from Spike 2", ("shot_points", "points_ladder", "end_shots", "start_also", "start_max", "cooldown",
                            "start_needs", "sound_at", "sound_shot_every", "lamp_pattern")),   # PAD-2366
    # PAD-2367: a mode for a set of the game's own modes, its board, and rows on PAD's settings page
    ("Wizard mode", ("start_all", "start_all_count", "progress", "progress_picture", "progress_at", "progress_seconds")),
    # PAD-2367: a game that is one mode, picked with the flippers in attract, and its table of best totals
    ("Challenge game", ("game_over",)),
    # PAD-2491: with no game type too, of the mode's best runs in any game
    ("High score table", ("score_table", "score_table_title", "score_table_at", "score_table_picture",
                          "score_table_picture_at", "score_table_panel_color", "score_table_title_color",
                          "score_table_line_color", "score_table_font_title", "score_table_font_line",
                          "score_table_every", "score_table_seconds")),
    ("Operator settings", ("setting",)),
)
TITLE_FORM = ("panel", "font_title", "font_value", "font_timer", "title_color", "value_color", "timer_color",
              "panel_color", "panel_at", "title_at", "value_at", "timer_at", "lamp_color", "lamp_blink", "shot_lamp", "coil_holds", "handicap", "difficulty",
              "coop", "awards", "characters", "competition", "practice", "idle_pause",
              "colour_blind", "lamp_colours", "spoken_scores", "quiet_hours", "captions",   # PAD-2130, PAD-2137, PAD-2131, PAD-2132, PAD-2164, PAD-2138
              "setting") + tuple(k for k in SM.TITLE_FORM if k.startswith("game_type_"))   # PAD-2367
#: what an empty key means on a PB game (pbmodes.h); an empty lamp_color keeps the game's own colour
DEFAULTS = dict(SM.DEFAULTS, title_color="ffd040", value_color="ffffff", timer_color="80e0ff",
                panel_color="000000c0", lamp_color="")
LABELS = SM.LABELS
LIBRARY = r"D:\Pinball\images\Pinball Brothers"
#: the update Build writes on an Alien, ABBA or Queen (the machine installs any pb*.upd on its stick)
IO_OUT_NAME = "pbpad_modes.upd"
TRY_ENV = "PAD_PB_MODES_TRY_DIR"


# ============================================================================ where things are
def tools_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                        "tools", "pb_modes")


def ports_dir():
    return os.path.join(tools_dir(), "ports")


def examples_dir():
    return os.path.join(tools_dir(), "examples")


def modes_root():
    env = os.environ.get("PAD_PB_MODES_DIR")
    if env:
        return env
    from ...core import config
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "pb_modes")


_MK = None


def mk():
    """mkpbmodes.py as a module: the tab and the build never disagree about a mode file."""
    global _MK
    path = os.path.join(tools_dir(), "mkpbmodes.py")
    if _MK is None or getattr(_MK, "__file__", None) != path:
        spec = importlib.util.spec_from_file_location("pad_mkpbmodes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MK = mod
    return _MK


def ms():
    """The shared checker (mkspkmodes): KEYS, TITLE_KEYS, start_text, token."""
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


def is_fast(label):
    return (load_port(label) or {}).get("proto") == "fast"


def game_of(path):
    try:
        from .formats import detect_game
        return detect_game(path) or ""
    except Exception:                                       # noqa: BLE001
        return ""


def program_of(path, game=None):
    """The game program (pinprog) an update carries, its bytes, or None."""
    import tarfile
    try:
        with tarfile.open(path, "r:gz") as tf:
            for m in tf:
                n = m.name.lstrip("./")
                if m.isfile() and (n == "opt/game/pinprog" or (n.startswith("game/") and n.endswith("/pinprog"))):
                    return tf.extractfile(m).read()
    except (tarfile.TarError, OSError, EOFError):
        return None
    return None


_BY_PROG = {}


def label_for_sounds(rels):
    """PAD-2134: the label of the title whose port's sounds the project's sound files match best, or ``""``: a
    Pinball Brothers project says nothing else of the game it came from."""
    from .. import mode_sounds as MS
    return MS.guess_label(rels, {label: load_port(label) or {} for label in labels()})


def label_for_name(name):
    """PAD-2363: the port report whose stock update has this file name, or ""."""
    base = os.path.basename(name or "")
    return next((lb for lb in labels() if base and (load_port(lb) or {}).get("update_name") == base), "")


def label_for_card(path):
    """The port report the selected update is, or "": the port whose stock update has this name, else the one whose
    game program the update carries (read once per file)."""
    path = (path or "").strip()
    if not path or not os.path.isfile(path) or not path.lower().endswith(".upd"):
        return ""
    label = label_for_name(path)
    if label:
        return label
    game = game_of(path)
    cands = [lb for lb in labels() if (load_port(lb) or {}).get("game") == game] if game else labels()
    if not cands:
        return ""
    key = (path, os.path.getsize(path), os.path.getmtime(path))
    if key not in _BY_PROG:
        prog = program_of(path)
        _BY_PROG[key] = ""
        if prog:
            fnv = "%016x" % mk().fnv64(prog)
            for lb in cands:
                p = load_port(lb) or {}
                if int(p.get("prog_size") or 0) == len(prog) and p.get("prog_fnv") == fnv:
                    _BY_PROG[key] = lb
                    break
    return _BY_PROG[key]


def label_for_extract(project, _meta=None):
    """The port of the game program an extracted project holds, or "": what tells a restore image's game apart."""
    from .settings import find_program
    path = find_program(project) if project and os.path.isdir(project) else None
    if not path:
        return ""
    size = os.path.getsize(path)
    cands = [lb for lb in labels() if int((load_port(lb) or {}).get("prog_size") or 0) == size]
    key = (path, size, os.path.getmtime(path))
    if cands and key not in _BY_PROG:
        with open(path, "rb") as f:
            fnv = "%016x" % mk().fnv64(f.read())
        _BY_PROG[key] = next((lb for lb in cands if load_port(lb).get("prog_fnv") == fnv), "")
    return _BY_PROG.get(key, "")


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


# ---------------------------------------------------------------------------- PAD-2035: modes made of blocks
#: how a new mode is made: with blocks (the game's runtime plays the program) or with the form
HOWS = ("blocks", "code", "form")


def blocks_path(label, fn):
    """A mode's blocks program, beside its .mode file (``1_spin.mode`` -> ``1_spin.blocks.json``)."""
    return os.path.join(title_dir(label), SM._safe(fn)[:-5] + BM.SUFFIX)


def mode_kind(label, fn):
    """blocks (PAD-2035), video (PAD-2037: it plays one of the title's video modes) or form"""
    if os.path.isfile(blocks_path(label, fn)):
        return "blocks"
    v = read_mode(label, fn)
    return "video" if v.get("video_mode") else "code" if v.get("code") else "form"


def _bm():
    """PB's own copy of the blocks module: it knows PB's extra blocks (PAD-2038's game-mode hat), which the shared
    one would drop on load and save."""
    return mk().pb().jb()


def read_blocks(label, fn):
    return _bm().load(blocks_path(label, fn))


def blocks_module():
    """The blocks module whose programs this maker's modes are (PAD-2665)."""
    return _bm()


def save_blocks(label, fn, program):
    if mode_kind(label, fn) != "blocks":
        raise ValueError("%s is not made of blocks" % fn)
    _bm().save(blocks_path(label, fn), program)


def blocks_names(port, folder):
    """What the Blocks editor offers on this game: its switches, lamps, sounds and coils, its own modes, the mode
    folder's own files, the lamp rows a light show runs along, and the blocks the game can play (``has``).
    PAD-2036: ``light`` the drawn light shows' pieces (Spike 2's, on a game whose lamps have places), ``game_shows``
    the game's own light shows by name."""
    from ..jjp.custom_modes import lamp_strips
    lamps = names_for(port, "lamps")
    extra = {}
    if port.get("lamp_xy"):
        import importlib
        extra["light"] = importlib.import_module("pinball_decryptor.plugins.stern.block_modes").show_choices()
    if port.get("game_shows"):
        extra["game_shows"] = [{"name": n, "kind": "game"} for n in sorted(port["game_shows"])]
    names = {**extra, "kit": "pb", "shots": names_for(port, "switches"), "lamps": lamps,
            "sounds": names_for(port, "sound"), "coils": names_for(port, "coil_pulse"),
            "drops": mk().pb().jb().DR.choices(port),     # PAD-2691
            "holds": [ms().token(c) for c in port.get("coil_holds") or ()],
            "played": sorted(port.get("game_mode_addr") or ()),
            "own_sounds": SM.names_for(port, "sound_file", folder),
            "own_clips": SM.names_for(port, "video_file", folder) + SM.names_for(port, "picture_file", folder),
            "strips": lamp_strips(lamps), "has": mk().pb().catalogue(port),
            # PAD-2038: the game's modes a mode may run in the place of (When the game starts one of its modes)
            "places": [{"id": i, "name": n} for i, n in enumerate(mk().pb().places(port))]}
    P = mk().pb()                                                         # PAD-2743: what its ball save block can be told
    names["ball_save_opts"] = list(P.SAVE_OPTS) if "ball_save_stop" in names["has"]["ops"] else []
    return block_reasons.explain(names, port, "pb", mk().pb().jb())       # PAD-2369: each left-out block's reason


def read_mode(label, fn):
    return SM.read_cfg(os.path.join(title_dir(label), SM._safe(fn)))


def write_mode(label, fn, values):
    SM.write_cfg(os.path.join(title_dir(label), SM._safe(fn)), values,
                 "%s - made in the app's Modes tab" % (values.get("name") or fn))


def read_title(label):
    return SM.read_cfg(os.path.join(title_dir(label), "title.cfg"))


def write_title(label, values):
    import collections
    values = collections.OrderedDict(values)
    game = (load_port(label) or {}).get("game")
    if game:
        values["game"] = game
    SM.write_cfg(os.path.join(title_dir(label), "title.cfg"), values,
                 "%s - defaults for every mode in this folder" % label)


def _next_file(label, name):
    import re
    used = mode_files(label)
    nums = [int(m.group(1)) for m in (re.match(r"^(\d+)_", f) for f in used) if m]
    n = (max(nums) + 1) if nums else 1
    while "%d_%s.mode" % (n, SM._slug(name)) in used:
        n += 1
    return "%d_%s.mode" % (n, SM._slug(name))


def new_mode(label, name="New Mode", how="form"):
    import collections
    if how not in HOWS or (how == "code" and MCODE.lang(globals(), label) is None):
        raise ValueError("on this Pinball Brothers game a mode can't be made with %r" % how)
    if len(mode_files(label)) >= MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % MAX_MODES)
    v = collections.OrderedDict([("name", name), ("title", name.upper()), ("start", ""), ("shots", ""),
                                 ("points", "1000000"), ("seconds", "20"), ("complete", "5"),
                                 ("complete_points", "5000000")])
    fn = _next_file(label, name)
    if how == "blocks":
        v["complete"], v["complete_points"] = "0", "0"      # its blocks decide when it is done
        BM.save(blocks_path(label, fn), BM.starter({}, name))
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


def refresh_video(label):
    """PAD-2037: every video mode of the title built where it changed -> the problems that stop one, or []."""
    from . import video_modes as PV
    if not PV.video_slugs(label):
        return []
    try:
        PV.refresh(label)
    except PV.VideoModeError as e:
        return [str(e)]
    return []


def check(label):
    from .. import mode_feed
    mode_feed.refresh_boards(globals(), label)       # PAD-2293
    built = refresh_video(label)                     # PAD-2037: as the runtime will read the folder
    try:
        modes, problems = mk().check(title_dir(label), load_port(label))
    except mk().Refused as e:
        return [], built + [str(e)]
    return modes, built + problems


def key_kind(key):
    m = ms()
    return m.KEYS.get(key) or m.TITLE_KEYS.get(key)


def form_groups(port=None):
    """The form's groups without the keys *port*'s game cannot do; in_place_of only where the game's own mode starts
    were found (PAD-2038)."""
    if port is None:
        return FORM_GROUPS
    out = set(ms().keys_not_here(port)) | (set() if mk().pb().places(port) else {"in_place_of"})
    return tuple(g for g in ((g, tuple(k for k in ks if k not in out)) for g, ks in FORM_GROUPS) if g[1])


def title_form(port=None):
    return TITLE_FORM


def names_for(port, kind, folder=None):
    if kind == "switches":
        return list(port.get("switches") or ())
    if kind == "sound":
        return list(port.get("sounds") or ())
    if kind == "lamps":
        return [ms().token(n) for n in port.get("lamps") or ()]
    if kind == "coil_pulse":
        return [ms().token(n) for n in port.get("coils") or ()]
    if kind == "events":
        return list(port.get("start_events") or ())
    if kind == "in_place":                            # PAD-2038: the game's modes a mode may take the place of
        return mk().pb().places(port)
    if kind in ("font", "coil_hold", "after", "held", "played", "sound_or_file", "sound_file", "picture_file", "video_file"):
        return SM.names_for(port, kind, folder)       # PAD-2034: the port's fonts, hold coils, game modes; media files
    return []


def sound_file(index, name, port=None):
    """The extract's clip for sound *name* (the port's names are the clips' file stems; a repeat is numbered _2)."""
    if not name or not index:
        return ""
    return index.get(name.lower(), "") or index.get(name.lower().rsplit("_", 1)[0], "")


# ============================================================================ build and Try it
def find_stock(label, folders):
    name = (load_port(label) or {}).get("update_name") or ""
    for d in folders:
        p = os.path.join(d or "", name)
        if name and d and os.path.isfile(p):
            return p
    return ""


def out_name(label, stock):
    if is_fast(label):
        from . import video_modes as PV
        return PV.fast_update_name(stock)
    return IO_OUT_NAME


def default_out(label, stock, folder):
    if not stock:
        return ""
    try:
        return os.path.join(folder, "PAD modes", out_name(label, stock))
    except ValueError:
        return ""


def install_note(label):
    t = (load_port(label) or {}).get("title") or "the game"
    if is_fast(label):
        return ("Put it on the machine's update stick beside the stock update it follows, the way %s's own updates "
                "go on. The game starts with the modes from then on. Video modes started by these modes are in "
                "this update too." % t)
    return ("Copy it to the top folder of a USB stick and power the machine up with the stick in: its updater "
            "installs it. The modes play only in the game program of the stock update you picked. Video modes "
            "started by these modes are in this update too.")


def stage(label, out_dir, watch=None, folder=None):
    """padmodes.cfg in *out_dir*, from the title's checked modes, with the media and video modes they name -> its
    path. *folder*: a folder to take them from instead of the title's own (core/staged_modes.py pack_folder)."""
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    problems = refresh_video(label)                  # PAD-2037: built as they are now
    if problems:
        raise mk().Refused("\n".join(problems))
    p, _modes = mk().build_cfg(folder or title_dir(label), load_port(label), out_dir, watch)
    return p


def retarget(cfg, stock, prog):
    """Make a staged padmodes.cfg one for *prog*: the *stock* game program with text or settings of the person's
    written into it. The runtime runs only in the program its cfg names, and finds its places by address, so the code
    itself has to be the stock program's."""
    if prog == stock:
        return
    m = mk()
    if len(prog) != len(stock) or m.section(prog, b".text") != m.section(stock, b".text"):
        raise m.Refused("the game program in the project has other code than the maker's, and custom modes only run "
                        "with the maker's own")
    tid = m.text_id(prog)
    out = []
    with open(cfg, encoding="utf-8", newline="") as f:
        for ln in f.read().split("\n"):
            if ln.startswith("prog "):
                ln = "prog %d %016x" % (len(prog), m.fnv64(prog))
            elif ln.startswith("text ") and tid:
                ln = "text %d %016x" % tid
            out.append(ln)
    with open(cfg, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(out))


def stage_try(label, base, watch=None, folder=None):
    """The Try it folder: what the emulator's run_game.sh takes as PADVM_DIR. *folder*: as :func:`stage`."""
    d = os.path.join(base, label, "vm")
    stage(label, d, watch, folder)
    return d


def build(label, stock, out, log=None):
    """The update with the runtime and these modes, for *stock* (the title's update as PB ships it) -> *out*."""
    from . import video_modes as PV
    port = load_port(label) or {}
    prog = program_of(stock)
    if prog is None:
        raise ValueError("%s carries no game program: pick the update that put %s's game program on the machine"
                         % (os.path.basename(stock), display_name(label)))
    if len(prog) != int(port.get("prog_size") or 0) or "%016x" % mk().fnv64(prog) != port.get("prog_fnv"):
        raise ValueError("%s carries another build of the game program than %s's"
                         % (os.path.basename(stock), display_name(label)))
    from pinball_decryptor.core import pad_temp
    work = pad_temp.mkdtemp(prefix="pad_pb_modes_")
    try:
        vm = os.path.join(work, "vm")
        stage(label, vm)
        if log:
            log("Modes checked: padmodes.cfg written")
        if is_fast(label):
            PV.write_fast_update(vm, stock, out)
        else:
            title = port.get("game")
            PV.write_update(vm, title, prog, out)
        if log:
            log("Wrote %s (pinprog md5 %s)" % (os.path.basename(out), hashlib.md5(prog).hexdigest()))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


def stock_folders(card):
    out = [os.path.dirname(card)] if card else []
    return out + ([LIBRARY] if sys.platform == "win32" else [])
