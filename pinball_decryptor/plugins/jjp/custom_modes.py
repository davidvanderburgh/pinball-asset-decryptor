"""JJP custom modes in the app (PAD-1350): the Tk-free half of the Modes tab's JJP editor.

The JJP mode SDK (tools/jjp_emu: ``jjpmodes.c`` the runtime, ``mkjjpmodes.py`` the checker
and the install-ISO writer, ``jjpport.py`` a title's port report) runs custom modes inside a
retail Jersey Jack game, found by the game's own exported names.  A mode is a
``key = value`` file; a title's modes are one folder of them (``title.cfg`` + ``*.mode``).
This module is what the tab needs on top of that:

* the titles - every port report in ``tools/jjp_emu/modes/ports`` (``titles()``), the ones
  whose engine can run modes first;
* a mode folder per title, kept in the app's settings folder and seeded from the title's
  starter folder (``tools/jjp_emu/modes/examples/<title>``) the first time;
* reading and writing one mode as fields, new / duplicate / delete;
* the checker - ``mkjjpmodes.check_modes`` against the title's port report, in-process;
* which of a title's ``se_*`` sounds an extract folder holds (``sound_index``): the game's
  ``se_Fanfare_Jackpot`` is the extract's ``sound/fanfare/Fanfare_Jackpot.wav``;
* the stock install ISO in the library, and the argv of the build (``build_args``).

Nothing here starts a process; the tab runs the build (as root in WSL: it loop-mounts the
ISO's root) on a worker.
"""
import collections
import importlib.util
import json
import os
import re
import shutil
import sys

from ...core import block_reasons
from ...core import live_blocks
from ...core import mode_groups as MG   # PAD-2264
from ...core import mode_notes as MN
from .. import game_modes_form as GF   # PAD-2487
from .. import mode_rules_form as RF   # PAD-2493
from . import block_modes as BM

#: the display names of the JJP titles, by GAMENAME (setenv.sh) - a port report carries the
#: GAMENAME; a label like "Wonka-v03.03" is the image's own file name
GAME_NAMES = {
    "GunsNRoses": "Guns N' Roses",
    "EltonJohn": "Elton John",
    "Godfather": "The Godfather",
    "TheGodfather": "The Godfather",
    "Pirates": "Pirates of the Caribbean",
    "Wonka": "Willy Wonka & the Chocolate Factory",
    "DialedIn": "Dialed In!",
    "Hobbit": "The Hobbit",
    "TheHobbit": "The Hobbit",
    "ToyStory": "Toy Story 4",
    "WizardOfOz": "The Wizard of Oz",
    "Avatar": "Avatar",
    "HarryPotter": "Harry Potter",
    "Sonic": "Sonic",
}
#: labels whose GAMENAME is another title's (a mod built on it)
LABEL_NAMES = {
    "CHAKAs_LOTLJ_V1.0_GNR_LE_3.03": "CHAKA's LOTLJ 1.0 (Guns N' Roses LE 3.03 mod)",
}
#: the runtime's limits (jjpmodes.c; mkjjpmodes.MAX_MODES)
MAX_MODES = 24
#: the keys a mode file takes, grouped as the form shows them (every key of
#: mkjjpmodes.KEYS appears exactly once - tests hold it to that)
FORM_GROUPS = (
    ("Mode", ("name", "title", "start", "start_count", "starts_on", "select_title", "shots", "points", "seconds", "ends_on", "complete",
              "complete_points", "game_modes", "hold_multiballs", "allow_game_modes",
              "use_handicap")),   # PAD-2130
    # PAD-1354: what else starts it, from the game's own events
    ("Starts", ("start_on", "start_after", "start_score", "start_combo", "combo_seconds",
                "start_count_reset", "start_once", "start_at")),
    ("Sounds", ("sound_start", "sound_shot", "sound_complete", "sound_end", "sound_channel", "sound_like",
                "music", "music_like", "sound_by_mode", "game_sounds", "music_duck")),   # PAD-1982
    ("Picture and video", ("picture", "picture_at", "video", "video_at", "video_loop",
                           "video_end", "video_end_at")),   # PAD-2492
    ("Lamps", ("light_shots", "lamps", "lamp_color", "lamp_blink")),
    ("Screen", ("font_title", "font_value", "font_timer", "title_color", "value_color", "timer_color",
                "panel_color", "panel", "panel_at", "title_at", "value_at", "timer_at",
                "hud")),   # PAD-1515: places; PAD-1987: the game's score bar
    ("Balls", ("multiball", "multiball_on", "multiball_until", "auto_launch", "add_ball", "ball_save", "hold_ball")),   # PAD-1353, PAD-1971, PAD-2010
    ("Coils", ("coil_start", "coil_shot", "coil_complete", "coil_hold", "coil_hold_on")),     # PAD-1353
    # PAD-1508: Spike 2's rules (tools/jjp_emu/MODES.md "Spike 2's rules")
    ("Rules from Spike 2", ("shot_points", "points_ladder", "end_shots", "start_also", "start_max",
                            "cooldown", "start_needs", "sound_at", "sound_files", "music_files", "sound_shot_every", "lamp_pattern",
                            "in_place_of")),
    # PAD-1512: a wizard mode (every one of the game's modes played) and a game type picked in attract
    ("Wizard mode and game type", ("start_all", "start_all_count", "progress", "progress_picture", "progress_at", "progress_seconds",
                                   "game_type")),
    # PAD-1992: a challenge game; a mode's own score table, in any game (PAD-2536)
    ("Challenge game", ("game_over",)),
    ("High score table", ("score_table", "score_table_title", "score_table_at", "score_table_picture",
                          "score_table_picture_at", "score_table_panel_color", "score_table_title_color",
                          "score_table_line_color", "score_table_font_title", "score_table_font_line",
                          "score_table_every", "score_table_seconds")),
    # PAD-2019: its rows in the game's operator menu (SETTINGS, CUSTOM CODE); its code reads them
    ("Operator settings", ("setting",)),
    ("Online co-op", ("online",)),   # PAD-2137
)
#: mode keys the form does not show: ``code`` is set when a mode is made with blocks or in C++
#: (the New mode window, PAD-1384) and shown as how the mode is made
NOT_ON_FORM = ("code", "penalty", "inside",   # PAD-1508: JJP cannot take points away, and runs ours one at a time
               "video_mode", "video_hold")   # PAD-1674: the app writes them (New video mode); its page says where
#: the runtime's defaults (MODES.md "Mode keys"): what an empty key means
DEFAULTS = {
    **RF.DEFAULTS,
    "start_count": "1", "points": "1000000", "seconds": "20", "complete": "0", "complete_points": "0",
    "lamp_color": "ffffff", "lamp_blink": "4", "title_color": "ffffff", "value_color": "ffdc00",
    "timer_color": "ffffff", "panel_color": "000000b0", "panel": "middle", "game_modes": "hold",
    "hold_multiballs": "yes", "sound_channel": "fanfare", "picture_at": "0 0 100 100",
    "video_at": "0 0 100 100", "video_loop": "yes", "video_end_at": "as the video",
    "coil_hold_on": "shots", "coil_holds": "off",
    "use_handicap": "yes", "handicap": "off", "difficulty": "off",   # PAD-2130
    "coop": "off",   # PAD-2137
    "awards": "off", "characters": "off",   # PAD-2496
    "competition": "off",   # PAD-2131
    "practice": "off",   # PAD-2132
    "idle_pause": "off",   # PAD-2164
    "quiet_hours": "off",   # PAD-2488
    "captions": "off",   # PAD-2489
    "colour_blind": "off", "spoken_scores": "off",   # PAD-2138
    "lamp_colours": "off",   # PAD-2635
    "combo_seconds": "5", "start_count_reset": "game", "start_once": "no",
    "points_ladder": "fixed",
    "game_sounds": "all", "hold_ball": "no",    # PAD-1971
    "hud": "no",                                # PAD-1987
    "multiball_until": "one_ball",              # PAD-2010
    "auto_launch": "yes",                       # PAD-2437
    "music_duck": "game",                       # PAD-1982
    "progress_at": "0 0 100 100", "progress_seconds": "5",
    "game_type_normal": "NORMAL GAME", "game_type_title": "GAME TYPE",
    "game_type_hint": "FLIPPERS TO CHOOSE - START TO PLAY", "game_type_panel_color": "000000e0",
    "game_type_bar_color": "ffdc00", "game_type_title_color": "ffdc00", "game_type_item_color": "9a9a9a",
    "game_type_pick_color": "ffffff", "game_type_pick_bar_color": "ffffff38", "game_type_hint_color": "c8c8c8",
    "game_type_picture_at": "0 0 100 100",
    # PAD-1992: the challenge's score table (empty title, colors, fonts: the mode's own)
    "game_over": "no", "score_table": "0", "score_table_at": "20 8 60 84", "score_table_picture_at": "0 0 100 100",
    "score_table_panel_color": "000000c8", "score_table_every": "45", "score_table_seconds": "8",
}
#: the menu's hint line on a title with an Action button, which starts the picked game as Start does (PAD-2028)
GAME_TYPE_HINT_ACTION = "FLIPPERS TO CHOOSE - START OR ACTION TO PLAY"


def title_defaults(label):
    """:data:`DEFAULTS` as the runtime has them on *label*: the menu's hint names the Action button where the title
    has one (its port report's switches), as jjpmodes.c's default does."""
    d = dict(DEFAULTS)
    sw = ((load_port(label) or {}).get("switches") or []) if label else []
    if any((s if isinstance(s, str) else (s or {}).get("name")) == "dswitch_action_button" for s in sw):
        d["game_type_hint"] = GAME_TYPE_HINT_ACTION
    return d


LABELS = {
    **RF.LABELS,          # PAD-2493
    "name": "Name", "title": "Title on the screen", "start": "Started by", "start_count": "Hits to start",
    "shots": "Scoring shots", "points": "Points a shot", "seconds": "Seconds", "complete": "Shots to complete",
    "complete_points": "Completion bonus", "game_modes": GF.LABELS["game_modes"],
    "hold_multiballs": GF.LABELS["hold_multiballs"], "allow_game_modes": GF.LABELS["allow_game_modes"],
    "sound_start": "Start sound", "sound_shot": "Shot sound", "sound_complete": "Completed sound",
    "sound_end": "End sound", "lamps": "Lamps", "lamp_color": "Lamp color", "lamp_blink": "Flashes a second",
    "font_title": "Title font", "font_value": "Total font", "font_timer": "Timer font",
    "title_color": "Title color", "value_color": "Total color", "timer_color": "Timer color",
    "panel_color": "Panel color", "panel": "Panel place",
    # PAD-1515: the layout editor's places
    "panel_at": "Panel box (x y w h, % of screen; empty = the panel place)",
    "title_at": "Title box (x y w h, % of the panel)", "value_at": "Total box (x y w h, % of the panel)",
    "timer_at": "Timer box (x y w h, % of the panel)",
    "game_type_title_at": "Attract menu: heading box (x y w h, % of the menu)",
    "game_type_lines_at": "Attract menu: lines box (x y w h, % of the menu)",
    "game_type_hint_at": "Attract menu: hint box (x y w h, % of the menu)",
    "screen_move": "The game's own screen: parts moved (one a line: name dx dy [scale])",
    "screen_hide": "The game's own screen: parts hidden (one a line: name)",
    "sound_channel": "Channel for our sound files", "sound_like": "Our sounds set like",
    "music": "Music (a file of ours, or one of the game's sounds)", "music_like": "Our music set like",
    "picture": "Picture (a file of ours)", "picture_at": "Picture box (x y w h, % of screen)",
    "video": "Video (a file of ours)", "video_at": "Video box (x y w h, % of screen)", "video_loop": "Video loops",
    "video_end": "Video when it ends (a file of ours)", "video_end_at": "End video box (x y w h, % of screen)",
    "sound_by_mode": "Sounds in other music modes",            # PAD-2492
    "game": "Game", "ingame_state": "Ball-in-play state", "background_modes": "Always-on game modes",
    "multiball": "Multiball", "multiball_on": "Multiball balls come on",
    "add_ball": "Add a ball on", "ball_save": "Ball save",
    "multiball_until": "Multiball mode ends at",   # PAD-2010
    "auto_launch": "Launch balls by itself",       # PAD-2437
    # PAD-1971
    "game_sounds": "The game's own sounds while it runs", "hold_ball": "Hold the ball when it starts",
    "hud": "Keep the game's score bar on show",
    "hud_bar": "Game's score bar (top %, part that marks it)",
    # PAD-1982
    "music_duck": "Music under callouts (game, light, none, or % kept)",
    "start_at": "Starts when the ball next hits",
    "coil_start": "Coil at the start", "coil_shot": "Coil on each shot",
    "coil_complete": "Coil on completion", "coil_hold": "Hold a coil",
    "coil_hold_on": "Hold it on", "coil_holds": "Coil holds on this title",
    # PAD-2130: rows in the operator menu that make our modes easier or harder
    "handicap": "Handicap for each player", "difficulty": "Custom mode difficulty",
    "use_handicap": "Handicap and difficulty change it",
    # PAD-2137: a row in the operator menu that lets the players of one game play as one team or two
    "coop": "Co-op and teams",
    "awards": "Co-op awards", "characters": "Co-op characters",   # PAD-2496
    # PAD-2131: a row in the operator menu that makes every game a fair competition game until power off
    "competition": "Prolonged Competition",
    "practice": "Practice mode",
    # PAD-2164: a row in the operator menu that stops the timers while nobody plays the ball
    "idle_pause": "Inactivity pauses timers", "quiet_hours": "Quiet hours", "captions": "Captions",
    "colour_blind": "Color-blind insert colors", "spoken_scores": "Spoken scores",   # PAD-2138
    "lamp_colours": "Lamp colors",   # PAD-2635
    "online": "Online co-op counts (one a line: start, shot, won or end, then a count and a number)",
    "start_on": "Starts on a game event", "start_after": "Starts after a game mode ends",
    "start_score": "Starts at a score", "start_combo": "Starts on a combo (in order)",
    "combo_seconds": "Combo seconds between shots", "start_count_reset": "Start count resets every",
    "start_once": "Starts at most once a", "code": "Its own code",
    "setting": "Rows in the operator menu (one a line: key | Label | values | default | help)",   # PAD-2019
    "video_mode": "Its video mode", "video_hold": "Hold its ball in",
    # PAD-1508
    "shot_points": "Points per shot (one a line: switches points)", "points_ladder": "Each shot pays",
    "end_shots": "Shots that end it", "penalty": "Shots that take points (one a line: switches points)",
    "start_also": "Also needed to start (one a line: switches [hits])", "start_max": "Starts at most, a game",
    "cooldown": "Seconds before it can start again", "start_needs": "Only after my mode (name [ball|game])",
    "sound_at": "Sounds at seconds left (one a line: seconds sound)", "sound_files": "Sound files its code plays (files of ours)", "music_files": "Music its code can switch to (files of ours)", "sound_shot_every": "Shot sound every Nth shot",
    "lamp_pattern": "Lamp pattern",
    "in_place_of": "Starts in place of the game's mode", "inside": "Runs inside my mode (name)",
    # PAD-1512
    "start_all": "Starts once the player has played all of these game modes",
    "start_all_count": "...or this many of them",
    "progress_picture": "Progress board picture (a file of ours, under the panes)",
    "progress": "Progress pictures (one a line: game mode picture [unlit picture] [x y w h])",
    "progress_at": "Progress box (x y w h, % of screen)", "progress_seconds": "Progress shows for (seconds)",
    "game_type": "Game type on the attract menu (its line)",
    # PAD-1992
    "game_over": "Game ends when the challenge ends",
    "score_table": "Places on its own high score table (0 = none)",
    "score_table_title": "Score table heading", "score_table_at": "Score table box (x y w h, % of screen)",
    "score_table_picture": "Score table: picture under it (a file of ours)",
    "score_table_picture_at": "Score table picture box (x y w h, % of screen)",
    "score_table_panel_color": "Score table: panel color", "score_table_title_color": "Score table: heading color",
    "score_table_line_color": "Score table: line color", "score_table_font_title": "Score table: heading font",
    "score_table_font_line": "Score table: line font",
    "score_table_every": "Score table shows every (seconds)", "score_table_seconds": "Score table shows for (seconds)",
    "game_type_normal": "Attract menu: the normal game's line", "game_type_title": "Attract menu: its heading",
    "game_type_hint": "Attract menu: the hint line (none hides it)",
    "game_type_at": "Attract menu box (x y w h, % of screen; empty = centred)",
    "game_type_panel_color": "Attract menu: panel color", "game_type_bar_color": "Attract menu: top and bottom bars",
    "game_type_title_color": "Attract menu: heading color", "game_type_item_color": "Attract menu: line color",
    "game_type_pick_color": "Attract menu: picked line color", "game_type_pick_bar_color": "Attract menu: picked line's bar",
    "game_type_hint_color": "Attract menu: hint color",
    "game_type_font_title": "Attract menu: heading font", "game_type_font_item": "Attract menu: line font",
    "game_type_font_hint": "Attract menu: hint font",
    "game_type_picture": "Attract menu: picture under it (a file of ours)",
    "game_type_picture_at": "Attract menu picture box (x y w h, % of screen)",
}
#: title.cfg keys the title settings show (game is fixed by the port report)
TITLE_FORM = ("shot_lamp", "font_title", "font_value", "font_timer", "title_color", "value_color", "timer_color",
              "panel_color", "panel", "panel_at", "title_at", "value_at", "timer_at",
              "game_modes", "hold_multiballs", "ingame_state", "coil_holds", "handicap", "difficulty", "coop", "awards", "characters", "competition", "practice", "idle_pause", "colour_blind", "lamp_colours", "spoken_scores", "quiet_hours", "captions", "hud_bar",
              "game_type_normal", "game_type_title", "game_type_hint", "game_type_at",
              "game_type_panel_color", "game_type_bar_color", "game_type_title_color", "game_type_item_color",
              "game_type_pick_color", "game_type_pick_bar_color", "game_type_hint_color",
              "game_type_font_title", "game_type_font_item", "game_type_font_hint",
              "game_type_picture", "game_type_picture_at",
              "game_type_title_at", "game_type_lines_at", "game_type_hint_at", "screen_move", "screen_hide")


# ============================================================================ where things are
def tools_dir():
    """tools/jjp_emu, resolved from this file (a checkout or the installed app alike).  Not
    PAD_JJP_EMU_DIR: that moves the emulator rig (and the tests point it at no rig at all),
    while the SDK's checker, port reports and starter folders are data the app ships."""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
        "tools", "jjp_emu")


def ports_dir():
    return os.path.join(tools_dir(), "modes", "ports")


def examples_dir():
    return os.path.join(tools_dir(), "modes", "examples")


def modes_root():
    """Where the app keeps the person's mode folders, one per title: the settings folder's
    ``jjp_modes`` (PAD_JJP_MODES_DIR moves it - the tests)."""
    env = os.environ.get("PAD_JJP_MODES_DIR")
    if env:
        return env
    from ...core import config
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "jjp_modes")


_MK = None


def mk():
    """tools/jjp_emu/mkjjpmodes.py as a module (the checker the build runs, so the tab and the
    build can never disagree about a mode file)."""
    global _MK
    path = os.path.join(tools_dir(), "mkjjpmodes.py")
    if _MK is None or getattr(_MK, "__file__", None) != path:
        spec = importlib.util.spec_from_file_location("pad_mkjjpmodes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MK = mod
    return _MK


# ============================================================================ titles
_PORTS = {}


def load_port(label):
    """A title's port report (cached by mtime), or None."""
    p = os.path.join(ports_dir(), label + ".json")
    try:
        st = os.stat(p).st_mtime
    except OSError:
        return None
    hit = _PORTS.get(p)
    if hit and hit[0] == st:
        return hit[1]
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    _PORTS[p] = (st, data)
    return data


def version_of(label):
    m = re.search(r"[-_]v?(\d+\.\d+)$", label)
    return m.group(1) if m else ""


def display_name(label, port=None):
    if label in LABEL_NAMES:
        return LABEL_NAMES[label]
    game = (port or {}).get("game") or re.sub(r"-v?\d+(\.\d+)*$", "", label)
    name = GAME_NAMES.get(game) or game
    ver = version_of(label)
    return "%s %s" % (name, ver) if ver else name


def titles():
    """Every port report: [{label, name, game, can_run, why, counts}], the ones that can run
    modes first, then by name."""
    out = []
    d = ports_dir()
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        # <title>.live.json is jjpstock.py's read of a running game (PAD-1351), not a title
        if not fn.endswith(".json") or fn.endswith(".live.json"):
            continue
        label = fn[:-5]
        try:
            p = load_port(label)
        except (OSError, ValueError):
            continue
        if not p:
            continue
        can = bool(p.get("can_run_modes"))
        why = ""
        if not can:
            why = ("its game does not export the engine (%d names)" % p.get("exported_symbols", 0)
                   if p.get("missing_required") else "its Mode class does not match")
        out.append({"label": label, "name": display_name(label, p), "game": p.get("game", ""),
                    "can_run": can, "why": why,
                    "counts": {k: len(p.get(k) or ()) for k in ("switches", "lamps", "lamp_groups", "sounds", "fonts")}})
    out.sort(key=lambda t: (not t["can_run"], t["name"].lower()))
    return out


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def label_for_sounds(rels):
    """PAD-2134: the label of the title (one that can run modes) whose port's sounds the project's sound files
    match best, or ``""``: a JJP project says nothing else of the game it came from."""
    from .. import mode_sounds as MS
    ports = {}
    for t in titles():
        if t.get("can_run"):
            ports[t["label"]] = load_port(t["label"]) or {}
    return MS.guess_label(rels, ports)


def label_for_name(name):
    """PAD-2363: the port report a card's file name says, or ""."""
    stem = _squash(re.sub(r"\.(iso|img|raw|bin)$", "", os.path.basename(name or ""), flags=re.I))
    return next((t["label"] for t in titles() if stem and _squash(t["label"]) == stem), "")


def label_for_card(path):
    """PAD-1412: the port report a selected card is, or "".  The card's own file name first
    (a mod like CHAKA's LOTLJ carries its base game's volume ID, so its name is what tells it
    apart; spaces, case and punctuation aside), then a JJP ISO's volume ID (a stock card under
    another name)."""
    path = (path or "").strip()
    if not path or not os.path.isfile(path):
        return ""
    label = label_for_name(path)
    if label:
        return label
    labels = [t["label"] for t in titles()]
    try:
        from .machine_info import read_volume_id
        got = read_volume_id(path)
    except (OSError, ValueError):
        got = None
    vol = _squash(got[0]) if got else ""
    for label in labels if vol else ():
        if _squash(label) == vol:
            return label
    return ""


def label_for_project(project):
    """PAD-2438: the title *project* came from, by its sounds, for a write that names no install ISO (Write to SSD).
    Only looked for when some title has something staged; ``""`` when none does."""
    from ...core import staged_modes
    from .. import mode_sounds as MS
    me = sys.modules[__name__]
    if not any(staged_modes.anything(me, t["label"]) for t in titles()):
        return ""
    return label_for_sounds([f for _d, _dirs, files in os.walk(project) for f in files if MS.is_sound(f)])


# ============================================================================ a title's folder
def title_dir(label, seed=True):
    """The person's mode folder for *label*; made (from the title's starter folder when there
    is one, else a title.cfg naming the game) the first time."""
    d = os.path.join(modes_root(), label)
    if seed and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
        ex = os.path.join(examples_dir(), label)
        if os.path.isdir(ex):
            for fn in sorted(os.listdir(ex)):
                if fn == "title.cfg" or fn.endswith(".mode"):
                    shutil.copyfile(os.path.join(ex, fn), os.path.join(d, fn))
        if not os.path.isfile(os.path.join(d, "title.cfg")):
            p = load_port(label) or {}
            write_cfg(os.path.join(d, "title.cfg"), {"game": p.get("game", "")},
                      "%s - title-wide defaults for every mode in this folder" % label)
    return d


def read_cfg(path):
    """A mode file / title.cfg as {key: value} (the runtime's reading: mkjjpmodes.parse_cfg)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return collections.OrderedDict()
    out = collections.OrderedDict()
    rep = set(getattr(mk(), "REPEATABLE", {})) | set(getattr(mk(), "TITLE_REPEATABLE", ()))
    for _n, k, v in mk().parse_cfg(text):
        out[k] = out[k] + "\n" + v if k in rep and out.get(k) else v   # PAD-1508: every line of a repeated key
    return out


def write_cfg(path, values, header=""):
    """Write *values* as ``key = value`` lines in the runtime's key order (unknown keys kept,
    after), empty ones left out; LF line ends (the machine is Linux)."""
    keys = list(mk().TITLE_KEYS) + list(mk().KEYS)
    order = [k for k in keys if k in values] + [k for k in values if k not in keys]
    lines = []
    if header:
        lines.append("# " + header)
    for k in order:
        v = str(values.get(k) if values.get(k) is not None else "").strip()
        for one in v.splitlines():            # a repeated key (PAD-1508): a line each
            if one.strip():
                lines.append("%s = %s" % (k, one.strip()))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def mode_files(label):
    d = title_dir(label)
    return sorted(f for f in os.listdir(d) if f.endswith(".mode"))


def list_modes(label):
    """[{file, name, start, starts, kind, code}] in the runtime's load order (file name); *starts*
    says everything that starts it, its switches and its start rules (PAD-1377); *kind* is how
    it is made: "form", "cpp" (its own C++) or "blocks" (PAD-1384)."""
    out = []
    d = title_dir(label)
    for fn in mode_files(label):
        v = read_cfg(os.path.join(d, fn))
        starts = mk().start_text(v)
        code = v.get("code", "")
        if not starts and code and mk().code_starts_itself(d, code):
            starts = "its own code"
        video = v.get("video_mode", "")
        out.append({"file": fn, "name": v.get("name") or fn[:-5], "start": v.get("start", ""),
                    "starts": starts, "kind": "video" if video else kind_of(d, code), "code": code,
                    "video": video})
    return out


# ============================================================================ C++ and blocks (PAD-1384)
#: how a new mode is made, as the New mode window offers it (the Stern tab's three ways)
HOWS = ("blocks", "cpp", "form")


def sdk_dir():
    return os.path.join(tools_dir(), "modes", "sdk")


def api_header():
    """The C++ API a mode's code is written against (the "C++ API" button opens it)."""
    return os.path.join(sdk_dir(), "jjp_mode.h")


def kind_of(folder, code):
    if not code:
        return "form"
    return "blocks" if os.path.isfile(os.path.join(folder, code + BM.SUFFIX)) else "cpp"


def mode_kind(label, fn):
    v = read_mode(label, fn)
    if v.get("video_mode"):            # PAD-1674: a video mode (its game in the Video modes editor)
        return "video"
    return kind_of(title_dir(label), v.get("code", ""))


def code_of(label, fn):
    code = read_mode(label, fn).get("code", "")
    return code if mk().CODE_NAME.match(code or "") else ""


def code_path(label, fn, ext=".cpp"):
    code = code_of(label, fn)
    if not code:
        raise ValueError("%s has no code of its own" % fn)
    return os.path.join(title_dir(label), code + ext)


def _codes_used(label):
    return {read_mode(label, f).get("code", "") for f in mode_files(label)} - {""}


def _free_code(label, name):
    """A code name for a new mode: its slug, not used by a mode or a file of the folder."""
    d = title_dir(label)
    base = re.sub(r"^[^a-z_]+", "", _slug(name)) or "mode"
    used = _codes_used(label)
    code, n = base, 2
    while code in used or any(os.path.exists(os.path.join(d, code + e)) for e in (".cpp", ".so", BM.SUFFIX)):
        code, n = "%s_%d" % (base, n), n + 1
    return code


def template_text(name, title):
    with open(os.path.join(sdk_dir(), "template_mode.cpp"), encoding="utf-8") as f:
        text = f.read()
    return text.replace("MODE_NAME", name).replace("MODE_TITLE", title.replace('"', "'"))


def read_code(label, fn):
    with open(code_path(label, fn), encoding="utf-8", errors="replace") as f:
        return f.read()


def write_code(label, fn, text):
    if mode_kind(label, fn) == "blocks":
        raise ValueError("this mode is made of blocks: its C++ is written from them")
    p = code_path(label, fn)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("\r\n", "\n"))
    os.replace(tmp, p)


def read_blocks(label, fn):
    return BM.load(code_path(label, fn, BM.SUFFIX))


def save_blocks(label, fn, program):
    """The program saved, and the C++ it makes written again beside it."""
    if mode_kind(label, fn) != "blocks":
        raise ValueError("%s is not made of blocks" % fn)
    code = code_of(label, fn)
    BM.save(code_path(label, fn, BM.SUFFIX), program)
    v = read_mode(label, fn)
    sounds, beds = BM.media_used(program)          # PAD-2040: the runtime makes only the files its .mode names
    more = {}
    for key, files in (("sound_files", sounds), ("music_files", beds)):
        have = (v.get(key) or "").replace(",", " ").split()
        add = [f for f in files if f not in have]
        if add:
            more[key] = " ".join(have + add)
    if more:
        v.update(more)
        write_mode(label, fn, v)
    with open(code_path(label, fn) + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(BM.to_cpp(program, v.get("name") or fn[:-5], code, port=load_port(label)))
    os.replace(code_path(label, fn) + ".tmp", code_path(label, fn))


def watch_dir(label):
    """PAD-2392: where Try it's own builds of the title's Blocks modes are: the ones that say which block runs."""
    return os.path.join(modes_root(), ".watch", os.path.basename(title_dir(label, seed=False)))


def _watched_cpp(label, fn, program, watched):
    """A Blocks mode's C++ that says which block runs -> ``(its name in *watched*, the text)``."""
    key = watched.add(fn, BM.watch_names(program))
    return key, BM.to_cpp(program, read_mode(label, fn).get("name") or fn[:-5], code_of(label, fn), watch=key,
                          port=load_port(label))


def stage_change(label, watched):
    """PAD-2746: what Try it's game is given of this title as it is now, a :class:`core.live_blocks.Staged`: the Blocks
    modes' watched C++, and everything else by what is in it (a clip, a sound or a picture by its size and date)."""
    out, folder = live_blocks.Staged(), title_dir(label)
    for fn in sorted(os.listdir(folder)):
        path, low = os.path.join(folder, fn), fn.lower()
        if fn.endswith(".mode") and mode_kind(label, fn) == "blocks":
            key, text = _watched_cpp(label, fn, read_blocks(label, fn), watched)
            out.blocks[key] = text.encode("utf-8")
        if fn.endswith((".mode", ".cfg")):
            with open(path, "rb") as f:
                out.rest[fn] = f.read()
        elif low.endswith(live_blocks.CLIPS + live_blocks.SOUNDS + live_blocks.PICTURES):
            st = os.stat(path)
            out.rest[fn] = (st.st_size, st.st_mtime_ns)
    for fn in mode_files(label):
        if mode_kind(label, fn) == "code":
            out.rest[code_of(label, fn) + ".cpp"] = read_code(label, fn)
    return out


def change_source(label, fn, text):
    """PAD-2746: one changed mode's watched C++ in a folder of its own, for its build -> ``(that folder, the library
    the build makes there)``."""
    d, code = os.path.join(modes_root(), ".watch", ".change"), code_of(label, fn)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    for name, body in ((code + ".cpp", text), (fn, b"code = %s\n" % code.encode("ascii"))):
        with open(os.path.join(d, name), "wb") as f:
            f.write(body)
    return d, os.path.join(d, code + ".so")


def stage_watch(label, watched, trial=None):
    """PAD-2392: every Blocks mode's watched C++ into :func:`watch_dir`, *watched* (core.block_watch.Watched) told of
    each -> whether any must be built (:func:`watch_args`). The project's own files are not touched.
    *trial*: ``{file: program}`` built instead of the saved ones (PAD-2665). The clock is in the form, so a trial's
    form goes along in ``trial/``, which run_game.sh lays over the title's own."""
    d = watch_dir(label)
    shutil.rmtree(os.path.join(d, "trial"), ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    for fn, program in (trial or {}).items():
        if program.get("seconds") is not None:
            os.makedirs(os.path.join(d, "trial"), exist_ok=True)
            write_cfg(os.path.join(d, "trial", fn), dict(read_mode(label, fn), seconds=str(program["seconds"])))
    keep, stale = set(), False
    for fn in mode_files(label):
        if mode_kind(label, fn) != "blocks":
            continue
        code = code_of(label, fn)
        try:
            program = (trial or {}).get(fn) or read_blocks(label, fn)
        except (OSError, ValueError):
            continue                                    # its own build plays; the check says what is wrong with it
        _key, text = _watched_cpp(label, fn, program, watched)
        src, so = os.path.join(d, code + ".cpp"), os.path.join(d, code + ".so")
        try:
            with open(src, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        if not same:
            if os.path.isfile(so):
                os.remove(so)
            with open(src, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            with open(os.path.join(d, fn), "w", encoding="utf-8", newline="\n") as f:
                f.write("code = %s\n" % code)
        stale = stale or not os.path.isfile(so)
        keep |= {fn, code + ".cpp", code + ".so"}
    for f in os.listdir(d):
        if f not in keep and f.endswith((".mode", ".cpp", ".so")):      # a mode that is gone, or no longer blocks
            os.remove(os.path.join(d, f))
    return stale


def watch_built(label, watched):
    """After the build: the modes with no watched library play as their own, and nothing waits for them. -> their files"""
    out = []
    for key, fn in list(watched.files.items()):
        if not os.path.isfile(os.path.join(watch_dir(label), code_of(label, fn) + ".so")):
            out.append(fn)
            del watched.files[key], watched.modes[key]
    return out


def watch_args(label, to_linux, folder=None):
    """The mkjjpmodes.py code argv of the watched builds, as :func:`code_args`. *folder*: :func:`change_source`'s."""
    return ["tools/jjp_emu/mkjjpmodes.py", "code", "--modes", to_linux(folder or watch_dir(label))]


def blocks_to_cpp(label, fn):
    """A blocks mode becomes a C++ mode for good: its program is kept as <code>.blocks.json.bak."""
    p = code_path(label, fn, BM.SUFFIX)
    if os.path.isfile(p):
        os.replace(p, p + ".bak")


def blocks_names(port, folder):
    """What the Blocks editor offers for this title: its switches, lamps, sounds and coils, and
    the game's own modes and multiballs (PAD-1512)."""
    lamps = names_for(port, "lamps")
    # PAD-2369: the drawn light shows' pieces (Spike 2's) and the game's own light shows by name
    extra = {}
    if lamps:
        extra["light"] = BM.sb().show_choices()
    if (port or {}).get("game_shows"):
        extra["game_shows"] = [{"name": n, "kind": "game"} for n in port["game_shows"]]
    names = {**extra, "kit": "jjp", "shots": names_for(port, "switches"), "lamps": lamps,
            "sounds": names_for(port, "sound"), "coils": names_for(port, "coil_pulse"),
            "drops": BM.DR.choices(port),               # PAD-2691
            "played": names_for(port, "played"),
            # PAD-2042: the game's modes a When the game starts one of its modes script can take the place of
            "places": ([] if (port or {}).get("engine") == "proc"     # P-ROC: no Mode class start to hold off
                       else [{"id": i, "name": n} for i, n in enumerate(names_for(port, "played"))]),
            # PAD-2040: its own files (Play a sound / clip / music blocks) and the lamp rows a light show runs on
            "own_sounds": media_files(folder, "sound_file"),
            "own_clips": media_files(folder, "video_file") + media_files(folder, "picture_file"),
            "strips": lamp_strips(lamps), "has": BM.catalogue(port),
            "ball_save_opts": list(BM.BS.OPTIONS)}                # PAD-2743: the engine's ball saver keeps them all
    return block_reasons.explain(names, port, "jjp", BM)      # PAD-2369: each left-out block's reason


def lamp_strips(lamps):
    """PAD-2040: the rows of numbered lamps a light show can run along ("lp_l_rail_01".."lp_l_rail_62" is one):
    [{"lamps": "lp_l_rail_%02d", "first": 1, "last": 62, "label": "lp_l_rail_ (1-62)"}], three lamps or more."""
    rows = {}
    for n in lamps or ():
        m = re.match(r"^(.*?[^0-9])([0-9]+)$", str(n))
        if m:
            rows.setdefault((m.group(1), len(m.group(2))), []).append(int(m.group(2)))
    out = []
    for (pre, width), nums in sorted(rows.items()):
        if len(nums) >= 3:
            out.append({"lamps": "%s%%0%dd" % (pre.replace("%", ""), width), "first": min(nums), "last": max(nums),
                        "label": "%s (%d-%d)" % (pre, min(nums), max(nums))})
    return out


def code_stale(label):
    """The modes whose C++ is not built, or changed since: [(file, code)]."""
    d = title_dir(label)
    out = []
    for f in mode_files(label):
        code = code_of(label, f)
        src, so = os.path.join(d, code + ".cpp"), os.path.join(d, code + ".so")
        if code and os.path.isfile(src) and (not os.path.isfile(so) or os.path.getmtime(src) > os.path.getmtime(so) + 1):
            out.append((f, code))
    return out


def code_args(label, to_linux):
    """The mkjjpmodes.py code argv (as root, from the checkout root: it installs g++ the first time)."""
    return ["tools/jjp_emu/mkjjpmodes.py", "code", "--modes", to_linux(title_dir(label))]


def read_mode(label, fn):
    return read_cfg(os.path.join(title_dir(label), _safe(fn)))


def write_mode(label, fn, values):
    write_cfg(os.path.join(title_dir(label), _safe(fn)), values,
              "%s - made in the app's Modes tab. Every key: tools/jjp_emu/MODES.md" % (values.get("name") or fn))


def read_title(label):
    return read_cfg(os.path.join(title_dir(label), "title.cfg"))


def write_title(label, values):
    p = load_port(label) or {}
    values = collections.OrderedDict(values)
    if p.get("game"):
        values["game"] = p["game"]             # the modes load only into this game
    write_cfg(os.path.join(title_dir(label), "title.cfg"), values,
              "%s - title-wide defaults for every mode in this folder" % label)


def _safe(fn):
    fn = os.path.basename(fn or "")
    if not fn.endswith(".mode") or fn.startswith("."):
        raise ValueError("not a mode file: %r" % fn)
    return fn


def _slug(name):
    s = re.sub(r"[^a-z0-9]+", "_", (name or "mode").lower()).strip("_")
    return s[:40] or "mode"


def _next_file(label, name):
    used = mode_files(label)
    nums = [int(m.group(1)) for m in (re.match(r"^(\d+)_", f) for f in used) if m]
    n = (max(nums) + 1) if nums else 1
    fn = "%d_%s.mode" % (n, _slug(name))
    while fn in used:
        n += 1
        fn = "%d_%s.mode" % (n, _slug(name))
    return fn


def new_mode(label, name="New Mode", how="form"):
    """A new mode from the title's starter defaults (its port report's picks) -> its file.
    *how* (PAD-1384): "form", "cpp" (with the SDK's template C++) or "blocks" (a starter program
    and the C++ it makes)."""
    if how not in HOWS:
        raise ValueError("a mode is made with blocks, in C++ or with the form, not %r" % how)
    if len(mode_files(label)) >= MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % MAX_MODES)
    d = (load_port(label) or {}).get("defaults") or {}
    v = collections.OrderedDict([("name", name), ("title", name.upper()), ("start", d.get("start", "")),
                                 ("shots", d.get("shots", "")), ("points", "1000000"), ("seconds", "20"),
                                 ("complete", "5"), ("complete_points", "5000000")])
    for k in ("sound_start", "sound_shot", "sound_end"):
        if d.get(k):
            v[k] = d[k]
    if d.get("lamps"):
        v["lamps"], v["lamp_color"], v["lamp_blink"] = d["lamps"], "ff2000", "4"
    fn = _next_file(label, name)
    if how != "form":
        code = _free_code(label, name)
        v["code"] = code
        v["complete"] = "0"         # its code decides when it is done (the form's completion off)
        folder = title_dir(label)
        if how == "blocks":
            prog = BM.starter(d, name)
            BM.save(os.path.join(folder, code + BM.SUFFIX), prog)
            text = BM.to_cpp(prog, name, code, port=load_port(label))
        else:
            text = template_text(name, v["title"])
        with open(os.path.join(folder, code + ".cpp"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    write_mode(label, fn, v)
    return fn


def duplicate_mode(label, fn):
    if len(mode_files(label)) >= MAX_MODES:
        raise ValueError("a title takes %d modes; delete one first" % MAX_MODES)
    v = read_mode(label, fn)
    v["name"] = (v.get("name") or fn[:-5]) + " copy"
    new = _next_file(label, v["name"])
    old = v.get("code", "")
    if old:                                 # its code goes with it, under a name of its own
        d = title_dir(label)
        code = _free_code(label, v["name"])
        for ext in (".cpp", BM.SUFFIX):
            if os.path.isfile(os.path.join(d, old + ext)):
                shutil.copyfile(os.path.join(d, old + ext), os.path.join(d, code + ext))
        v["code"] = code
        if os.path.isfile(os.path.join(d, code + BM.SUFFIX)):
            with open(os.path.join(d, code + ".cpp"), "w", encoding="utf-8", newline="\n") as f:
                f.write(BM.to_cpp(BM.load(os.path.join(d, code + BM.SUFFIX)), v["name"], code,
                                  port=load_port(label)))
    MN.copy_notes(MN.notes_path(title_dir(label), fn), MN.notes_path(title_dir(label), new))   # PAD-2221
    write_mode(label, new, v)
    MG.add_beside(title_dir(label), fn, new)
    return new


def delete_mode(label, fn):
    code = code_of(label, fn)
    video = read_mode(label, fn).get("video_mode", "")
    os.unlink(os.path.join(title_dir(label), _safe(fn)))
    MN.remove_notes(MN.notes_path(title_dir(label), fn))         # PAD-2221: its notes go with it
    MG.drop(title_dir(label), fn)
    if video and not any(read_mode(label, f).get("video_mode") == video for f in mode_files(label)):
        from . import video_modes as JV            # PAD-1674: its document and machine files go with it
        JV.delete(label, video)
    if code and code not in _codes_used(label):     # its code, unless another mode shares it
        for ext in (".cpp", ".so", BM.SUFFIX):
            p = os.path.join(title_dir(label), code + ext)
            if os.path.isfile(p):
                os.unlink(p)


def check(label):
    """(modes, problems) - the build's own check of the title's folder against its port
    report.  Its video modes are built for the machine first where they changed (PAD-1674), so
    every path that checks (the tab, Try it, Build, the stick) carries them as they are now."""
    from .. import mode_feed
    mode_feed.refresh_boards(globals(), label)       # PAD-2293
    from . import video_modes as JV
    first = []
    try:
        JV.refresh(label)
    except JV.VideoModeError as e:
        first.append(str(e))
    port = load_port(label)
    modes, problems = mk().check_modes(title_dir(label), port)
    try:
        mk().write_shot_lamps(title_dir(label), modes, port)        # PAD-2493: light_shots' inserts, beside the modes
    except OSError as e:
        first.append("the lit shots could not be written: %s" % e)
    return modes, first + list(problems)


def key_kind(key):
    m = mk()
    return m.KEYS.get(key) or m.TITLE_KEYS.get(key)


def media_files(folder, kind):
    """The files of *kind* ('sound_file', 'picture_file', 'video_file') in a mode folder
    (PAD-1352: a mode's own media sits beside its .mode files)."""
    if not folder or not os.path.isdir(folder):
        return []
    return sorted(f for f in os.listdir(folder)
                  if os.path.isfile(os.path.join(folder, f)) and mk().media_kind(f) == kind)


def names_for(port, kind, folder=None):
    """The names a picker offers for a key of *kind* (mkjjpmodes.KEYS' kinds); file kinds list
    the mode folder's own files, and a sound key offers those as well as the game's sounds."""
    if kind in ("sound_file", "picture_file", "video_file"):
        return media_files(folder, kind)
    if kind == "sound_or_file":
        return media_files(folder, "sound_file") + list(port.get("sounds") or ())
    if kind == "switches":
        return list(port.get("switches") or ())
    if kind == "lamps":
        return list(port.get("lamps") or ()) + list(port.get("lamp_groups") or ())
    if kind == "sound":
        return list(port.get("sounds") or ())
    if kind == "font":
        return list(port.get("fonts") or ())
    if kind == "events":            # start_on: the events this title's hook lists offer
        sr = port.get("start_rules") or {}
        return list(sr.get("start_on") or ()) if sr else list(mk().START_EVENTS)
    if kind in ("coil_pulse", "coil_hold"):     # PAD-1376: the port's coils a mode may pulse / hold
        want = "pulse" if kind == "coil_pulse" else "hold"
        return [c["symbol"] for c in port.get("coils") or () if c.get(want)]
    if kind == "after":             # start_after: the game's mode globals and classes, or any
        st = port.get("stock") or {}
        return ["any"] + sorted(st.get("objects") or ()) + sorted(
            set(st.get("classes") or ()) | set(port.get("mode_classes") or ())
            | set(port.get("proc_modes") or ()))   # PAD-1365: the proc engine's game modes
    if kind == "played":            # PAD-1512 start_all: the game's mode / multiball classes and globals
        pl = port.get("played") or {}
        st = port.get("stock") or {}
        return sorted(st.get("objects") or ()) + sorted(set(pl.get("names") or ()) | set(port.get("proc_modes") or ()))
    return []


# ============================================================================ sounds to hear
_SND = {}


def sound_index(folder):
    """{stem lower: path} of every .wav / .ogg under an extract folder (cached per folder by
    its top-level mtime): a game's ``se_X`` is the file ``X.wav``."""
    if not folder or not os.path.isdir(folder):
        return {}
    try:
        key = (folder, os.stat(folder).st_mtime)
    except OSError:
        return {}
    hit = _SND.get(folder)
    if hit and hit[0] == key:
        return hit[1]
    idx = {}
    for d, _dirs, files in os.walk(folder):
        for f in files:
            stem, ext = os.path.splitext(f)
            if ext.lower() in (".wav", ".ogg"):
                idx.setdefault(stem.lower(), os.path.join(d, f))
    _SND[folder] = (key, idx)
    return idx


def sound_file(index, name):
    if not name or not name.startswith("se_"):
        return ""
    return index.get(name[3:].lower(), "")


# ============================================================================ the build
def find_stock_iso(label, folders):
    """The stock install ISO for *label* (``<label>.iso``) in the first of *folders* that has
    one, or ""."""
    want = (label + ".iso").lower()
    for d in folders:
        if not d or not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if fn.lower() == want:
                return os.path.join(d, fn)
    return ""


def default_out(iso, folder=""):
    stem = re.sub(r"\.iso$", "", os.path.basename(iso or "game.iso"), flags=re.I)
    return os.path.join(folder or os.path.dirname(iso or "") or ".", stem + ".modes.iso")


#: the build's scratch (a copy of the root, its re-imaged pieces): a Linux path, never beside
#: the output on a Windows drive, where a 16 GB sparse root crawls through WSL's file bridge
#: (multiboot_core.JJP_WORKDIR's rule)
WORKDIR = "/var/tmp/pad_jjpmodes_work"
#: what the build's command line carries, for finding (and stopping) it inside Linux; the
#: bracket keeps a pkill of it from matching the shell that runs the pkill
BUILD_PATTERN = "tools/jjp_emu/mkjjp[m]odes.py build"


def build_args(iso, label, out, to_linux):
    """The mkjjpmodes.py build argv (run from the checkout root, as root) with every path as
    the tool sees it (*to_linux*)."""
    tool = "tools/jjp_emu/mkjjpmodes.py"
    return [tool, "build", "--iso", to_linux(iso), "--modes", to_linux(title_dir(label)),
            "--out", to_linux(out), "--port", to_linux(os.path.join(ports_dir(), label + ".json")),
            "--workdir", WORKDIR, "--overwrite"]


# ============================================================================ the USB stick
# PAD-1375: the everyday way in - a folder the game's own Update USB hot fix runs
# (mkjjpmodes.py stick, PAD-1349): no reinstall, scores and settings kept.  The stick is plain
# files written in-process; only its runtime (jjpmodes.so, built against the game's own glibc)
# needs Linux as root, once per stock ISO, and is kept beside the mode folders after that.

#: what a stick can do, as the tab offers it (mkjjpmodes.STICK_ACTIONS)
STICK_ACTIONS = (
    ("install", "Install these modes"),
    ("off", "Turn the modes off"),
    ("on", "Turn the modes back on"),
    ("remove", "Take the modes out"),
)
#: the runtime build's command line, for stopping it inside Linux (see BUILD_PATTERN)
RUNTIME_PATTERN = "tools/jjp_emu/mkjjp[m]odes.py runtime"
#: what to do at the machine (MODES.md "A USB stick, no reinstall"; the stick's own README)
STICK_STEPS = (
    "Take the stick out and put it in the machine's USB port. Machine on, coin door open.",
    "Open the service menu and go to its USB update screen (Software Update > USB Update). "
    "It says \"No update data was found\": that is expected.",
    "Hold the LEFT FLIPPER button and, still holding it, press Plus, Minus, Plus, Minus. "
    "It asks \"Press ENTER to apply HOTFIX\".",
    "Press ENTER, then ENTER again. The game applies it and reboots. Take the stick out.",
    "Scores, audits and settings are kept. What happened is written to padmodes_install.log on the stick.",
)
#: the line every stick runme.sh starts its log with (mkjjpmodes.RUNME_SH)
_STICK_MARK = "PAD custom modes stick"
#: keyshare.MARK: a key sharing stick (PAD-1416) is PAD's too, so either stick replaces the other
_KEYSHARE_MARK = "PAD key sharing stick"
_KEYSERVER_MARK = "PAD key server stick"          # keyclient.py (PAD-1936)
_KEYSETUP_MARK = "PAD machine setup stick"        # keysetup.py (PAD-1936)
_MACHINESTICK_MARK = "PAD one-stick machine kit"   # machinestick.py (PAD-1997)


def runtime_sources():
    """Every file the runtime is built from, in one order: jjpmodes.c and the video mode engine (PAD-1674) with all they
    ``#include`` from the app, the mode code's API (PAD-1384) and the build script."""
    tools = tools_dir()
    eng = os.path.join(os.path.dirname(os.path.dirname(tools)), "pinball_decryptor", "core", "video_mode", "engine")
    todo, seen = [os.path.join(tools, "jjpmodes.c"), os.path.join(eng, "vm_engine.c")], []
    while todo:
        src = os.path.normpath(todo.pop(0))
        if src in seen:
            continue
        seen.append(src)
        with open(src, "rb") as f:
            names = re.findall(r'^[ \t]*#[ \t]*include[ \t]+"([^"]+)"', f.read().decode("utf-8", "replace"), flags=re.M)
        for name in names:
            todo += [p for p in (os.path.join(d, *name.split("/")) for d in (os.path.dirname(src), eng))
                     if os.path.isfile(p)][:1]
    return seen + [os.path.join(tools, "modes", "sdk", "jjp_mode.h"), os.path.join(tools, "buildmods.sh")]


def runtime_path(iso):
    """Where the runtime built from *iso* is kept: one per stock ISO and per :func:`runtime_sources`, so a
    changed runtime source or a different ISO builds again and nothing stale is installed."""
    import hashlib
    st = os.stat(iso)
    h = hashlib.sha256()
    h.update(("%s|%d|%d|" % (os.path.normcase(os.path.abspath(iso)), st.st_size, int(st.st_mtime))).encode())
    for src in runtime_sources():
        with open(src, "rb") as f:
            h.update(f.read())
    stem = re.sub(r"\.iso$", "", os.path.basename(iso), flags=re.I)
    return os.path.join(modes_root(), ".runtime", "%s-%s.so" % (stem, h.hexdigest()[:12]))


def screens_args(iso, runtime, label, to_linux, open_mode=""):
    """PAD-1515: the jjpscreens.sh argv ("Show it in the game": the game's own screens, each part named,
    into the mode folder's .layout/ for the layout editor), as root from the checkout root, run by bash.
    The attract game type menu is opened too when a mode has a game type, and ``open_mode`` (a .mode
    file) is started when it has start switches: each grabbed with ours drawn, the true look."""
    from ...core import screen_layout as SL
    folder = title_dir(label)
    argv = ["tools/jjp_emu/jjpscreens.sh", "--iso", to_linux(iso), "--so", to_linux(runtime),
            "--modes", to_linux(folder), "--out", to_linux(os.path.join(folder, SL.FRAMES_DIR))]
    if any((read_mode(label, m["file"]).get("game_type") or "").strip() for m in list_modes(label)):
        argv.append("--menu")
    if open_mode:
        m = read_mode(label, open_mode)
        sw = (m.get("start") or "").split()
        count = (m.get("start_count") or "1").strip()
        if sw and re.match(r"^[A-Za-z0-9_]+$", sw[0]) and count.isdigit():
            argv += ["--start", "%s %d" % (sw[0], min(int(count), 20))]
    return argv


#: the screens run's command line, for stopping it inside Linux (see BUILD_PATTERN)
SCREENS_PATTERN = "tools/jjp_emu/jjp[s]creens.sh"


def runtime_args(iso, out, to_linux):
    """The mkjjpmodes.py runtime argv (as root, from the checkout root)."""
    return ["tools/jjp_emu/mkjjpmodes.py", "runtime", "--iso", to_linux(iso), "--out", to_linux(out),
            "--workdir", "/var/tmp/pad_jjpmodes_runtime"]


def removable_drives():
    """The removable drives Windows has now (USB sticks), e.g. ``["E:\\\\"]``; [] elsewhere."""
    if os.name != "nt":
        return []
    import ctypes
    k = ctypes.windll.kernel32
    out, mask = [], k.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            root = "%s:\\" % chr(65 + i)
            if k.GetDriveTypeW(ctypes.c_wchar_p(root)) == 2:          # DRIVE_REMOVABLE
                out.append(root)
    return out


def stick_filesystem(path):
    """The file system of the drive *path* is on (``FAT32``, ``exFAT``, ``NTFS``), or ""."""
    if os.name != "nt" or not path:
        return ""
    import ctypes
    root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    buf = ctypes.create_unicode_buffer(32)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), None, 0, None, None, None, buf, 32)
    return buf.value if ok else ""


def hotfix_on(stick):
    """What hot fix *stick* carries already: "" none, "pad" one of ours (replaced freely),
    "other" someone else's (never overwritten)."""
    hot = os.path.join(stick, "hotfix")
    if not os.path.exists(hot):
        return ""
    try:
        with open(os.path.join(hot, "runme.sh"), encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
        return "pad" if (_STICK_MARK in head or _KEYSHARE_MARK in head
                         or _KEYSERVER_MARK in head
                         or _KEYSETUP_MARK in head
                         or _MACHINESTICK_MARK in head) else "other"
    except OSError:
        return "other"


def write_stick(label, stick, action, so=""):
    """mkjjpmodes.py stick for *label*'s mode folder, in-process (plain files, no root).
    -> (ok, lines).  An existing hot fix of ours is replaced; anyone else's refuses."""
    import contextlib
    import io
    owner = hotfix_on(stick)
    if owner == "other":
        return False, ["refused: %s already has a hot fix that is not a modes stick - use another "
                       "stick, or delete its hotfix folder first" % stick]
    argv = ["stick", "--out", stick, "--action", action]
    if action == "install":
        argv += ["--modes", title_dir(label), "--so", so,
                 "--port", os.path.join(ports_dir(), label + ".json")]
        try:                                                # PAD-1997: the machine shows PAD's version too
            from ... import __version__
            argv += ["--pad-version", __version__]
        except ImportError:
            pass
    else:
        port = load_port(label) or {}
        game = read_title(label).get("game") or port.get("game") or ""
        argv += ["--game", game] if game else ["--any-game"]
    if owner == "pad":
        argv.append("--force")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = mk().main(argv)
        except Exception as e:                              # noqa: BLE001
            print("refused: %s" % e)
            rc = 2
    return rc == 0, [ln for ln in buf.getvalue().splitlines() if ln.strip()]
