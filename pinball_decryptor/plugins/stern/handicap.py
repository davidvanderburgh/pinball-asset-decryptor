"""A handicap for each player on a Spike 2 card (PAD-1033; sdk/MODE_SDK.md "Handicaps";
docs/plans/pad1033_handicaps.md).

DoomWalrus666 (Godzilla): "select a handicap level on single player or multiplayer. 0 = standard settings, 1 =
qualify battle is easy, ballsave slightly longer, 2 = same as 1 plus easier to qualify heat ray ... -1 = harder
settings ... -3 = hardest settings. This should be able to be selected by player", without disconnecting from Insider
Connected ("You can change this difficulty settings in the service menu"), and "PAD can estimate what settings make
the most sense for each difficulty handicap setting".

So a level is a set of the game's own adjustments read easier or harder while that player is up (pad_mode_runtime.c
"a handicap for each player": the adjustment getter answers them; NVRAM never changes). Each player picks theirs with
the flippers at their first ball. Like the operator's own settings, a handicap leaves the card on Insider Connected.

The levels are worked out of the card's own program (:func:`levels`): the ball save time, and every adjustment the game
names ``..._DIFFICULTY`` (the lowest value the easiest, as every Spike 2 game's menu has them: "EASY allows ...",
"Easy = carryover ..."), a step a level; Godzilla's follow the reporter's list (:data:`GODZILLA`). Every timer of the
game's modes goes with them (PAD-2655): 10 % more time a level, as on the other makers' machines. The Modes tab's tick
(the sidecar's ``handicap: {"on": true}``) puts ``handicap.cfg`` beside the runtime, and the service menu gets a
HANDICAP row (Off/On, :mod:`.menu_settings`) when a spare setting is left for it. The row is about the flipper pick: a
player picked from the app's Players list has the level saved with their name either way (core/players.py)."""
import struct

from . import sound_modes as _SMo

#: the project sidecar's key: ``{"on": true}``
STAGED_KEY = "handicap"
#: the runtime's file beside it on the card
CFG_NAME = "handicap.cfg"
#: the port lines the runtime needs: the adjustment getter and the player bytes (portcoop.py's)
PORT_SITES = ("adjustment",)
PORT_DATA = ("coop_player", "cur_player")
#: the levels, hardest to easiest; 0 is the operator's own settings
LEVELS = (-3, -2, -1, 1, 2, 3)
#: the same, as the customization keys them
LEVEL_KEYS = tuple("%+d" % lv for lv in LEVELS)
#: the runtime's most changes a level (HAND_CHANGES; 96 since PAD-2655: with every mode timer Jurassic Park's levels change 67)
MAX_CHANGES = 96
#: the most values a setting may offer to be customized per level (a timer's seconds, a difficulty's steps), counted
#: in the game's own steps (King of the Monsters Time Attack: 180 to 480 s by 15; Hedorah: 50 to 150 switches)
MAX_CHOICES = 121
#: the most steps a difficulty adjustment may have to be one of the game's levels, not a count
MAX_STEPS = 10

BALL_SAVE = "AD_BALL_SAVE_TIME"
#: seconds of ball save a level's step
BALL_SAVE_STEP = 2

LABEL = "Handicap per player"
NO_TITLE = "The app cannot tell which game this project is for, so it cannot give it handicaps."
NO_PORT = "The app does not know where %s keeps its players and settings yet, so it cannot give it handicaps."
NO_BUTTON = "The game program names no flipper buttons, so a player could not pick a handicap."
#: PAD-1326: a Spike 3 title whose port has no switch edge source (PAD-1322) cannot see the flippers walk the pick
NO_EDGE = "The app cannot read %s's buttons as they are pressed yet, so a player could not pick a handicap."
NOTHING = "%s has no ball save or difficulty setting a handicap could change."
#: the service menu's row (menu_settings.HANDICAP): Off/On, Off to start with (DoomWalrus666)
MENU_VALUES = 2
MENU_HELP = "On: each player picks -3 to +3 at their first ball (flippers)"
#: how a player picks, for the tab and the log
HOW = ("at each player's first ball the top of the screen shows P1 HANDICAP 0: the left flipper button makes it "
       "harder, the right easier (-3 to +3), and the ball's first score takes it")

#: the Modes tab's line under the tick
NOTE = ("On the card: each player picks -3 to +3 at their first ball with the flippers, while HANDICAP in the "
        "service menu is On (it starts Off). A name from the Players list on the phone page brings its own handicap, "
        "On or Off.")

#: Godzilla (Pro, Premium/LE): the reporter's levels - battles first, then the heat ray and Building Multiball, then
#: tanks, the bridge, the powerline and the jets; harder the same way round. ``(adjustment, (level -> change))`` where a
#: change is ``("+"/"-", n)`` steps from the operator's own value or ``("x", pct)``. AD_LIGHT_BATTLE_DIFFICULTY and
#: AD_BUILDING_DIFFICULTY are copied into each player's record at the game's start: the port's coop_cache lines.
GODZILLA = (
    (BALL_SAVE, {-3: ("-", 15), -2: ("-", 2), -1: ("-", 1), 1: ("+", 2), 2: ("+", 4), 3: ("+", 6)}),
    ("AD_LIGHT_BATTLE_DIFFICULTY", {-3: ("+", 2), -2: ("+", 1), -1: ("+", 1), 1: ("-", 1), 2: ("-", 2), 3: ("-", 2)}),
    ("AD_HEAT_RAY_SPINS_PER_LEVEL", {-3: ("x", 150), -2: ("x", 125), 2: ("x", 60), 3: ("x", 40)}),
    ("AD_BUILDING_DIFFICULTY", {-3: ("+", 2), -2: ("+", 1), 2: ("-", 1), 3: ("-", 2)}),
    ("AD_TANK_ATTACK_QUALIFY_DIFFICULTY", {-3: ("+", 2), 3: ("-", 2)}),
    ("AD_BRIDGE_ATTACK_DIFFICULTY", {-3: ("+", 2), 3: ("-", 2)}),
    ("AD_BRIDGE_ATTACK_MULTIBALL_DIFFICULTY", {-3: ("+", 2), 3: ("-", 2)}),
    ("AD_POWERLINE_ATTACK_QUALIFY_DIFFICULTY", {-3: ("+", 1), 3: ("-", 1)}),
    ("AD_JET_FIGHTER_ATTACK_DIFFICULTY", {-3: ("+", 1), 3: ("-", 1)}),
    ("AD_MECHAGODZILLA_SPINS_DIFFICULTY", {-3: ("+", 1), 3: ("-", 1)}),
    ("AD_MECHAGODZILLA_SHIELD_DIFFICULTY", {-3: ("+", 1), 3: ("-", 1)}),
)
#: PAD-2655: what a level makes of the time a mode gives (:func:`is_timer`), as docs/plans/pad2130_handicap.md has it for
#: the other makers' machines
TIMER_PCT = {lv: 100 + 10 * lv for lv in LEVELS}

#: a title's own levels in place of the worked-out ones, by its title key's stem
PRESETS = {"godzilla_": GODZILLA}

#: a preset row's percentages (:data:`DIFF_COUNT_PCT`, :data:`DIFF_TIMER_PCT`): more is harder, more is easier
_UP, _DOWN = "more is harder", "more is easier"
#: PAD-2061 round 2: Godzilla's other play rows for the game difficulty (preset index 0 Very Easy .. 4 Extra Hard ->
#: change; ``_UP``/``_DOWN`` the percentages): extra balls and jackpots need more shots when harder, Rampage starts
#: with fewer letters, Wallop saves fewer balls. Its timers and mode ball saves come by name (:func:`_preset_rows`).
GODZILLA_PRESETS = (
    ("AD_GODZILLA_WALLOP_BALL_SAVES", {0: ("+", 1), 3: ("-", 1), 4: ("-", 2)}),
    ("AD_RAMPAGE_NUM_STARTING_LETTERS", {0: ("+", 2), 1: ("+", 1), 3: ("-", 1), 4: ("-", 2)}),
    ("AD_MONSTER_RAMPAGE_BALL_SAVE_DECREMENT", _UP),
    ("AD_MONSTER_RAMPAGE_EXTRA_BALL_SHOTS", _UP),
    ("AD_MONSTER_RAMPAGE_DJP_SHOTS", _UP),
    ("AD_HEDORAH_SWITCH_COUNT", _UP),
    ("AD_POP_HITS_FOR_SAUCER_ATTACK", _UP),
    ("AD_CITY_COMBOS_EXTRA_BALL", {0: ("-", 1), 3: ("+", 1), 4: ("+", 2)}),
)
#: a title's own preset rows, by its title key's stem
PRESET_ROWS = {"godzilla_": GODZILLA_PRESETS}

# ---- PAD-2061: the game difficulty, one preset for every player -----------------------------------------------------
# DoomWalrus666: "a service menu row Game Difficulty Preset ... Very Easy, Easy, Medium, Hard, Extra Hard ... the preset
# chosen should automatically adjust the Game Settings ... ball save should also be affected. Please automatically
# determine the settings for each preset level. User should also be able to manually determine their own settings
# values in PAD ... Any handicap chosen should apply on top of the game difficulty preset. The game difficulty should be
# global, while a handicap should be player specific." So a preset is a handicap level's changes for every player (the
# runtime answers the getter with the preset first, then the player's own level on that), switched by the service
# menu's GAME DIFFICULTY row; Medium is the operator's own settings.

#: the project sidecar's key: ``{"on": true, "custom": {preset key: {adjustment name: value or "own"}}}``
DIFF_KEY = "difficulty"
#: the presets, as the row stores them (from 0)
DIFF_NAMES = ("Very Easy", "Easy", "Medium", "Hard", "Extra Hard")
DIFF_KEYS = ("very_easy", "easy", "medium", "hard", "extra_hard")
DIFF_VALUES = len(DIFF_NAMES)
DIFF_MEDIUM = 2
#: the row's starting value, counted from 1 as menu_settings.plan takes it
DIFF_DEFAULT = DIFF_MEDIUM + 1
#: the app's own choice for each preset: a handicap level's changes (None: the game's own settings)
DIFF_AS_LEVEL = (3, 2, None, -2, -3)
#: the most seconds a preset takes off the ball save (handicap -3's "off" is one player's own choice)
DIFF_BALL_SAVE_CUT = 4
DIFF_LABEL = "Game difficulty"
#: the service menu's row help (63 characters at most)
DIFF_HELP = "0 Very Easy, 1 Easy, 2 Medium, 3 Hard, 4 Extra Hard"
DIFF_HOW = ("GAME DIFFICULTY in the service menu (Medium by default) makes the game easier or harder for every "
            "player, and each player's handicap goes on top of it")
#: PAD-2061 round 2 (DoomWalrus666: "Please add settings for global difficulty presets for the other Game play settings
#: rows in the Adjustments Service Menu. Examples: Battle vs Gigan timer, Other battle timers"): the presets also move
#: the game's timers, time bonuses and mode ball saves, a percentage of the operator's own value (Very Easy first)
DIFF_TIMER_PCT = (125, 110, None, 90, 75)
#: ... and a title's rows where more is harder (shots, switch counts), the other way round
DIFF_COUNT_PCT = (75, 90, None, 110, 125)
#: a timer row by its name's end, and the system timers that are no part of play
TIMER_ENDS = ("_TIMER", "_TIME", "_TIME_BONUS", "_ADD_TIME")
NOT_PLAY = ("NET_", "TARGET_GAME", "TIMED_PLUNGER", "INACTIVE", "SOFTWARE_UPDATE", "FIXTURE", "ATTRACT", "SPEECH",
            "CALLOUT", "MUSIC", "SOUND", "DISPLAY", "REDEMPTION", "LOGIN", "HSTD", "HIGH_SCORE", "LAMP", "LIGHT_SHOW",
            "IDLE", "KNOCKER", "COIN", "CREDIT", "TOURNAMENT", "PLAY_AGAIN", "SHOW_", "MATCH", "VIDEO", "TILT")
#: a coil's, a magnet's or a motor's own time, not a player's: how long it is powered is the operator's to set, never a level's
HARDWARE = ("MAGNET", "COIL", "DRAW_", "RESET_", "TRIP_", "DIVERTER", "KICK_", "EJECT_", "PULSE_", "FLING", "MOTOR", "SERVO",
            "SOLENOID", "SHAKER")
DIFF_NOTE = ("On the card: GAME DIFFICULTY in the service menu sets how hard the game is for every player. Medium by "
             "default, which is the game's own settings. A player's handicap goes on top of it.")


class HandicapError(ValueError):
    """The card's game program cannot take handicaps; the message says why."""


def load(project):
    """Whether the project's sidecar asks for handicaps."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: no
        return False
    return bool(isinstance(raw, dict) and raw.get("on"))


def save(project, on):
    """Ask (or stop asking) for handicaps; returns what it was before. The levels' customization stays, for when it
    is ticked again."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    was = bool(raw.get("on"))
    keep = {k: v for k, v in raw.items() if k == "custom" and v}
    if on or keep:
        data[STAGED_KEY] = dict(keep, on=bool(on))
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)
    return was


#: a customized cell's value that keeps the game's own setting for that level
OWN = "own"


def load_custom(project):
    """The owner's customization of the levels (DoomWalrus666: "customize the settings per handicap level within the
    scope of what the game difficulty settings already offers"): ``{"+1": {adjustment name: value or "own"}}``, only
    the cells they changed; every other cell is the app's own (:func:`levels`)."""
    if not project:
        return {}
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return {}
    got = raw.get("custom") if isinstance(raw, dict) else None
    out = {}
    for lv, cells in (got or {}).items() if isinstance(got, dict) else ():
        if lv in LEVEL_KEYS and isinstance(cells, dict):
            out[lv] = {str(k): v for k, v in cells.items()
                       if v == OWN or (isinstance(v, int) and not isinstance(v, bool))}
    return {k: v for k, v in out.items() if v}


def save_custom(project, level, name, value):
    """Set one cell: level ``"+1"``, adjustment *name*, *value* an int (the setting reads it for that level), ``"own"``
    (the game's own) or None (back to the app's). *level* None with *name* None: every cell back to the app's."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = dict(data.get(STAGED_KEY)) if isinstance(data.get(STAGED_KEY), dict) else {"on": False}
    custom = load_custom(project) if level is not None else {}
    if level is not None:
        if level not in LEVEL_KEYS:
            raise HandicapError("no such level: %s" % level)
        cells = dict(custom.get(level) or {})
        if value is None:
            cells.pop(name, None)
        else:
            cells[name] = value if value == OWN else int(value)
        custom[level] = cells
    custom = {k: v for k, v in custom.items() if v}
    if custom:
        raw["custom"] = custom
    else:
        raw.pop("custom", None)
    data[STAGED_KEY] = raw
    staged_changes.save(project, data)


def load_difficulty(project):
    """PAD-2061: whether the project's sidecar asks for the game difficulty presets."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(DIFF_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: no
        return False
    return bool(isinstance(raw, dict) and raw.get("on"))


def save_difficulty(project, on):
    """Ask (or stop asking) for the game difficulty presets; returns what it was before. The presets' customization
    stays, for when it is ticked again."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(DIFF_KEY) if isinstance(data.get(DIFF_KEY), dict) else {}
    was = bool(raw.get("on"))
    keep = {k: v for k, v in raw.items() if k == "custom" and v}
    if on or keep:
        data[DIFF_KEY] = dict(keep, on=bool(on))
    else:
        data.pop(DIFF_KEY, None)
    staged_changes.save(project, data)
    return was


def load_diff_custom(project):
    """The owner's customization of the presets: ``{"easy": {adjustment name: value or "own"}}``, only the cells they
    changed; every other cell is the app's own (:func:`presets_from`)."""
    if not project:
        return {}
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(DIFF_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return {}
    got = raw.get("custom") if isinstance(raw, dict) else None
    out = {}
    for key, cells in (got or {}).items() if isinstance(got, dict) else ():
        if key in DIFF_KEYS and isinstance(cells, dict):
            out[key] = {str(k): v for k, v in cells.items()
                        if v == OWN or (isinstance(v, int) and not isinstance(v, bool))}
    return {k: v for k, v in out.items() if v}


def save_diff_custom(project, preset, name, value):
    """Set one cell of the presets: *preset* a :data:`DIFF_KEYS` key, *name* an adjustment, *value* an int, ``"own"``
    or None (back to the app's). *preset* None: every cell back to the app's."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = dict(data.get(DIFF_KEY)) if isinstance(data.get(DIFF_KEY), dict) else {"on": False}
    custom = load_diff_custom(project) if preset is not None else {}
    if preset is not None:
        if preset not in DIFF_KEYS:
            raise HandicapError("no such preset: %s" % preset)
        cells = dict(custom.get(preset) or {})
        if value is None:
            cells.pop(name, None)
        else:
            cells[name] = value if value == OWN else int(value)
        custom[preset] = cells
    custom = {k: v for k, v in custom.items() if v}
    if custom:
        raw["custom"] = custom
    else:
        raw.pop("custom", None)
    data[DIFF_KEY] = raw
    staged_changes.save(project, data)


def preset_defaults(fx):
    """``{preset key: {name: [op, n]}}``: the app's own choice for each preset, a handicap level's (:data:`DIFF_AS_LEVEL`)
    of :func:`facts`."""
    out = {key: dict(fx["defaults"].get("%+d" % lv, {})) if lv is not None else {}
           for key, lv in zip(DIFF_KEYS, DIFF_AS_LEVEL)}
    for key in DIFF_KEYS:                               # round 2: the timers and the title's other play rows
        out[key].update(fx.get("presets", {}).get(key, {}))
    for cells in out.values():                          # a preset for everyone never takes the ball save away
        bs = cells.get(BALL_SAVE)
        if bs and bs[0] == "-" and int(bs[1]) > DIFF_BALL_SAVE_CUT:
            cells[BALL_SAVE] = ["-", DIFF_BALL_SAVE_CUT]
    return out


def _changes(fx, defaults, mine):
    """``[(name, id, op, n, lo, hi)]`` of one level or preset: its customized cells (*mine*) read their value (op
    ``=``) or are left out (``own``), the others *defaults*; at most :data:`MAX_CHANGES`."""
    out = []
    for name, i, lo, hi in fx["cands"]:
        if name in mine:
            v = mine[name]
            if v == OWN or not lo <= int(v) <= hi:
                continue
            change = ("=", int(v))
        elif name in defaults:
            change = tuple(defaults[name])
        else:
            continue
        if len(out) < MAX_CHANGES:
            out.append((name, i, change[0], int(change[1]), lo, hi))
    return out


def presets_from(fx, custom=None):
    """``{preset index: [(adjustment name, id, op, n, lo, hi), ...]}`` for the five presets (0 Very Easy .. 4 Extra
    Hard), from :func:`facts` and the owner's customization (:func:`load_diff_custom`)."""
    d = preset_defaults(fx)
    return {k: _changes(fx, d[key], (custom or {}).get(key) or {}) for k, key in enumerate(DIFF_KEYS)}


def preset_line(k, changes):
    """The ``preset`` line of handicap.cfg for preset *k* (the GAME DIFFICULTY row's stored value)."""
    return "preset %d %s" % (k, level_line(1, changes).split(" ", 2)[2])


def describe_presets(pr):
    """``[(preset name, [words, ...]), ...]``: what each preset does, for Write's log and the Presets dialog."""
    return [(DIFF_NAMES[k], [change_words(name, op, n) for name, _i, op, n, _lo, _hi in pr[k]]) for k in sorted(pr)]


def diff_grid(fx, custom=None):
    """The Presets dialog's table, as :func:`grid`'s: a row a setting, a cell a preset (Very Easy first)."""
    custom = custom or {}
    d = preset_defaults(fx)
    rows = []
    for name, _i, lo, hi in fx["cands"]:
        cells = []
        for key in DIFF_KEYS:
            got = d[key].get(name)
            mine = (custom.get(key) or {}).get(name)
            cells.append({"level": key, "value": "" if mine is None else str(mine), "custom": mine is not None,
                          "default": short_words(name, got[0], got[1]) if got else "none"})
        rows.append({"name": name, "label": "Ball Save Time" if name == BALL_SAVE else _words(name), "lo": lo,
                     "hi": hi, "step": fx.get("steps", {}).get(name, 1), "cells": cells})
    return rows


def project_presets(project):
    """``(why, [(preset name, [words, ...]), ...])``: what each preset does on the project's card, customization in."""
    why, fx = project_facts(project)
    if fx is None:
        return why, []
    return "", describe_presets(presets_from(fx, load_diff_custom(project)))


def title_refusal(prof):
    """Why ``prof``'s title cannot have handicaps, or ``""``."""
    if prof is None:
        return NO_TITLE
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return NO_PORT % prof.label
    if not all(s in port.get("site", {}) for s in PORT_SITES) or not all(d in port.get("data", {}) for d in PORT_DATA):
        return NO_PORT % prof.label
    # parity: Spike 3 needs the port's 64-bit edge hook to read the flippers
    if getattr(prof, "arch", "arm") == "a64" and "switch_edge" not in port.get("site", {}):
        return NO_EDGE % prof.label                     # PAD-1326: the flippers are the 64-bit edge hook's
    return ""


def project_title(project, probe=False):
    """The profile of the card ``project`` was made from, or None."""
    from .clip_variants import project_title as _pt
    return _pt(project, probe=probe)


def _ranges(game_elf):
    """``{name: (id, lo, hi, step)}`` of the game's adjustments."""
    from .adjustments import AdjustmentTable
    t = AdjustmentTable(bytes(game_elf), wide_ok=True)  # PAD-1326: a Spike 3 program's 64-byte descriptors too
    out = {}
    for name, i in t.by_name.items():
        desc = t._off(t.table_va + i * t.elem)
        if desc is None:
            continue
        lo, hi, step = (struct.unpack_from("<i", t.data, desc + t.fields[f])[0] for f in ("min", "max", "step"))
        out[name] = (i, lo, hi, step if step > 0 else 1)
    return out


def _worked_out(ranges):
    """The levels of a game with no preset, the reporter's way: ball save 2 s a level (down to none at -3), and the
    game's ``..._DIFFICULTY`` adjustments in by thirds - level 1 the first third of them a step toward its lowest
    (easiest) value, level 2 two thirds two steps, level 3 every one three steps (each held to its own range); the
    harder levels the same way toward the highest."""
    rows = []
    if BALL_SAVE in ranges:
        rows.append((BALL_SAVE, {-3: ("-", 15), -2: ("-", 2), -1: ("-", 1), 1: ("+", 2), 2: ("+", 4), 3: ("+", 6)}))
    hard = [name for name in sorted(ranges, key=lambda n: ranges[n][0])
            if name.endswith("_DIFFICULTY") and 0 <= ranges[name][1] < ranges[name][2]
            and ranges[name][2] - ranges[name][1] <= MAX_STEPS]
    for k, name in enumerate(hard):
        first = 1 + 3 * k // len(hard)                  # the first level that has it: 1, 2 or 3
        rows.append((name, {lv: ("-" if lv > 0 else "+", abs(lv)) for lv in LEVELS if abs(lv) >= first}))
    return tuple(rows)


def is_timer(name, lo, hi):
    """PAD-2061 round 2: a play row of seconds (a mode's or battle's timer, a time bonus, a mode's ball save), longer
    the easier; the ball save itself is a level's own."""
    w = name[3:] if name.startswith("AD_") else name
    return (name != BALL_SAVE and w.endswith(TIMER_ENDS) and hi - lo >= 2
            and not any("_" + bad in "_" + w for bad in NOT_PLAY + (() if "BALL_SAVE_TIM" in w else HARDWARE)))    # by whole words: PLANET_X is no NET_


def _preset_rows(ranges, title_key):
    """``[(name, {preset index: (op, n)})]``: the game difficulty's own rows beyond the levels' - every timer
    (:func:`is_timer`) by :data:`DIFF_TIMER_PCT`, then the title's own (:data:`PRESET_ROWS`)."""
    rows = [(n, _DOWN) for n in sorted(ranges, key=lambda n: ranges[n][0]) if is_timer(n, *ranges[n][1:3])]
    rows += list(next((p for stem, p in PRESET_ROWS.items() if title_key.startswith(stem)), ()))
    out = []
    for name, per in rows:
        if per in (_UP, _DOWN):
            per = {k: ("x", pct) for k, pct in enumerate(DIFF_COUNT_PCT if per == _UP else DIFF_TIMER_PCT)
                   if pct is not None}
        out.append((name, per))
    return out


def facts(game_elf, title_key=""):
    """What the levels are made of, read off the program (JSON-able, cached by the Modes tab): ``{"cands": [[name, id,
    lo, hi], ...], "defaults": {"+1": {name: [op, n]}}}``. The candidates are the settings a level may change - the
    preset's or worked-out ones, the ball save and every ``..._DIFFICULTY`` and ball save timer the game has with at
    most :data:`MAX_CHOICES` values - in the game's own order."""
    ranges = {n: (tuple(v) + (1,))[:4] for n, v in _ranges(game_elf).items()}    # (id, lo, hi[, step])
    rows = next((p for stem, p in PRESETS.items() if title_key.startswith(stem)), None) or _worked_out(ranges)
    prows = _preset_rows(ranges, title_key)
    own = {name for name, _per in rows}
    rows = tuple(rows) + tuple((n, {lv: ("x", pct) for lv, pct in TIMER_PCT.items()})
                               for n in sorted(ranges, key=lambda n: ranges[n][0])
                               if n not in own and is_timer(n, *ranges[n][1:3]))
    ok = {n for n, (_i, lo, hi, step) in ranges.items() if 0 <= lo < hi and (hi - lo) // step < MAX_CHOICES}
    want = {name for name, _per in rows} | {name for name, _per in prows} | {
        n for n in ok if n == BALL_SAVE or n.endswith(("_DIFFICULTY", "_BALL_SAVE_TIME", "_BALL_SAVE_TIMER"))}
    cands = [[n, ranges[n][0], ranges[n][1], ranges[n][2]] for n in sorted(want & ok, key=lambda n: ranges[n][0])]
    defaults = {k: {} for k in LEVEL_KEYS}
    for name, per in rows:
        if name in ok:
            for lv, (op, n) in per.items():
                defaults["%+d" % lv][name] = [op, int(n)]
    presets = {k: {} for k in DIFF_KEYS}
    for name, per in prows:
        if name in ok:
            for k, (op, n) in per.items():
                presets[DIFF_KEYS[k]][name] = [op, int(n)]
    steps = {n: ranges[n][3] for n, *_r in cands if ranges[n][3] > 1}
    return {"cands": cands, "defaults": defaults, "presets": presets, "steps": steps}


def levels_from(fx, custom=None):
    """``{level: [(adjustment name, id, op, n, lo, hi), ...]}`` from :func:`facts` and the owner's customization
    (:func:`load_custom`): a customized cell reads its value (op ``=``) or is left out (``own``), any other the app's
    default; at most :data:`MAX_CHANGES` a level."""
    return {lv: _changes(fx, fx["defaults"].get("%+d" % lv, {}), (custom or {}).get("%+d" % lv) or {})
            for lv in LEVELS}


def levels(game_elf, title_key="", custom=None):
    """``{level: [(adjustment name, id, op, n, lo, hi), ...]}`` for the levels -3..3 but 0: what each level reads, from
    the title's preset (:data:`PRESETS`) or worked out of the program, then the owner's customization; only
    adjustments this program has, each held to its own range. Raises :class:`HandicapError` when there is nothing to
    change."""
    out = levels_from(facts(game_elf, title_key), custom)
    if not any(out.values()) and not custom:
        raise HandicapError(NOTHING % (title_key or "This game"))
    return out


def level_line(lv, changes):
    """The ``level`` line of handicap.cfg for one level (the runtime's adj: changes)."""
    return "level %+d %s" % (lv, ",".join("adj:%d=%d" % (i, n) if op == "=" else "adj:%d%s%d:%d:%d" % (i, op, n, lo, hi)
                                          for _name, i, op, n, lo, hi in changes))


#: the runtime's most records (HAND_CACHES)
MAX_RECORDS = 16


def cfg_text(game_elf, title_key="", setting=0, only=False, port=None, custom=None, pick=True, difficulty=0,
             diff_custom=None):
    """``handicap.cfg`` for the card whose game program is *game_elf* (bytes): the flipper buttons, *setting* (the
    service menu's HANDICAP row's live value, 0 none: always on), *only* when the card carries no modes, a ``record``
    line for each of the levels' adjustments the game keeps in a player's own record (:func:`records`, with *port*'s
    getter and player byte) and a line for each level (*custom*: the owner's customization, :func:`load_custom`).

    PAD-2061: *pick* False leaves the handicaps out (``pick off``: no flipper pick, no levels); *difficulty* the GAME
    DIFFICULTY row's live value (0: no presets) puts a ``difficulty`` line and a ``preset`` line for each preset that
    changes anything (*diff_custom*: :func:`load_diff_custom`)."""
    if not pick and not difficulty:
        raise HandicapError("neither handicaps nor a game difficulty to put on the card")
    fx = facts(game_elf, title_key)
    head = "# PAD-1033: a handicap for each player\nhandicap on\n"
    tail = ""
    if difficulty:
        pr = presets_from(fx, diff_custom)
        tail = "difficulty 0x%08x\n" % difficulty + "".join(preset_line(k, pr[k]) + "\n" for k in sorted(pr) if pr[k])
        if not pick:
            if not any(pr.values()):
                raise HandicapError(NOTHING % (title_key or "This game"))
            return head + "pick off\n" + ("only\n" if only else "") + tail
    buttons = _SMo.flipper_buttons(game_elf)
    if len(buttons) != 2:
        raise HandicapError(NO_BUTTON)
    lv = levels(game_elf, title_key, custom)
    recs = {}
    site, data = (port or {}).get("site", {}).get("adjustment"), (port or {}).get("data", {}).get("coop_player")
    from .adjustments import is_wide
    if site and data and not is_wide(bytes(game_elf[:0x40])):   # PAD-1326: the records are read in 32-bit code
        from . import portgen as G
        ids = sorted({c[1] for k in LEVELS for c in lv[k]})
        try:
            recs = records(game_elf, site[0], data, ids)
        except (G.PortgenError, ValueError, IndexError):
            recs = {}                                   # the getter's answer is what plays
    start = start_button(game_elf)
    first = ""
    if ((port or {}).get("value") or {}).get("hand_pick_first"):   # PAD-2378: the game has a choice on these buttons
        from .coop_play import action_button, shooter_lane
        first = "".join("%s %d\n" % (k, v) for k, v in (("action", action_button(game_elf)),
                                                        ("lane", shooter_lane(game_elf))) if v is not None)
    return (head + "left %d\nright %d\n" % tuple(buttons)
            + ("start %d\n" % start if start else "") + first
            + ("setting 0x%08x\n" % setting if setting else "") + ("only\n" if only else "")
            + "".join("record %d 0x%08x 0x%08x 0x%08x 0x%x\n" % ((i,) + recs[i])
                      for i in sorted(recs)[:MAX_RECORDS])
            + "".join(level_line(k, lv[k]) + "\n" for k in LEVELS if lv[k]) + tail)


def start_button(game_elf):
    """The switch id of the Start button in the game program *game_elf* (bytes), or None. Round 3: Start held with
    the left flipper ends the game (DoomWalrus666), and that left flipper must not walk an open pick."""
    return named_switch(game_elf, "START BUTTON")


def named_switch(game_elf, name):
    """The id of the switch called *name* (upper case, spaces as one) in the game program *game_elf*, or None."""
    from . import portgen as G
    from . import portswitch as PS
    from .adjustments import is_wide
    if is_wide(bytes(game_elf[:0x40])):
        sws = PS.switches_a64(game_elf)                 # PAD-1326: a Spike 3 program's device table
    else:
        try:
            sws = PS.switches(G.Elf(bytes(game_elf)))
        except (G.PortgenError, ValueError, struct.error, IndexError):
            return None
    return next((int(sw["id"]) for sw in sws if " ".join(str(sw["name"]).upper().split()) == name), None)


def _words(name):
    w = name[3:] if name.startswith("AD_") else name
    return " ".join(w.split("_")).title()


def describe(game_elf, title_key="", custom=None):
    """``[(level, [words, ...]), ...]``: what each level does, for Write's log (hardest first)."""
    return describe_levels(levels(game_elf, title_key, custom))


def change_words(name, op, n):
    """One change in words: "ball save +2 s", "Light Battle Difficulty easier", "Light Battle Difficulty 0"."""
    if op == "=":
        return ("ball save %d s" % n) if name == BALL_SAVE else "%s %d" % (_words(name), n)
    if name == BALL_SAVE:
        return "ball save %s" % ("off" if op == "-" and n >= 15 else "%s%d s" % (op, n))
    if op == "x":
        return "%s x%s" % (_words(name), ("%.2f" % (n / 100.0)).rstrip("0").rstrip("."))
    if not name.endswith("_DIFFICULTY"):                # round 2: a count or a timer, its own number moved
        return "%s %s%d" % (_words(name), op, n)
    return "%s %s" % (_words(name), "easier" if op == "-" else "harder") + (" by %d" % n if n > 1 else "")


def short_words(name, op, n):
    """A change in a few words, the setting's name left out (a Levels dialog cell): "+2 s", "easier 2", "x0.6"."""
    if name == BALL_SAVE and op != "=":
        return "off" if op == "-" and n >= 15 else "%s%d s" % (op, n)
    if op == "x":
        return "x%s" % ("%.2f" % (n / 100.0)).rstrip("0").rstrip(".")
    if op == "=":
        return str(n)
    if not name.endswith("_DIFFICULTY"):
        return "%s%d" % (op, n)
    return ("easier" if op == "-" else "harder") + (" %d" % n if n > 1 else "")


def describe_levels(lv):
    """:func:`describe` of levels already worked out."""
    out = []
    for level, changes in sorted(lv.items()):
        times = [c for c in changes if c[2:4] == ("x", TIMER_PCT.get(level)) and is_timer(c[0], *c[4:6])]
        said = [change_words(name, op, n) for name, _i, op, n, _lo, _hi in changes
                if len(times) < 2 or name not in {c[0] for c in times}]
        if len(times) > 1:                              # dozens on some games: one word for them all
            said.append("mode times %+d%%" % (TIMER_PCT[level] - 100))
        out.append((level, said))
    return out


#: why the Modes tab cannot list a project's levels
NO_CARD = ("The app works the levels out of the game program on the card, and this project's card image is not on "
           "this computer. Write works them out of the card it writes.")


def project_facts(project):
    """``(why, facts)`` for the Modes tab: :func:`facts` of the project's card's game program, cached per card; ``why``
    says why there are none ("" when there are)."""
    import hashlib
    import json
    import os
    from . import mode_project as MP
    from . import title_reader as TR
    got = MP.project_card(project) if project else None
    card = getattr(got, "image", "") if got is not None else ""
    if not card or not os.path.isfile(card):
        return NO_CARD, None
    title = _SMo.title_key(project_title(project))
    key = "%s|%d|%d|%s" % (card, os.path.getsize(card), int(os.path.getmtime(card)), title)
    cache = os.path.join(TR.cache_dir("handicap_levels"), hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")
    try:
        with open(cache, encoding="utf-8") as f:
            raw = json.load(f)
        if raw.get("key") == key and raw.get("v") == 4:
            return "", raw["facts"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        fx = facts(TR.game_program(card)[2], title)
    except HandicapError as e:
        return str(e), None
    except Exception as e:                              # noqa: BLE001 - an unreadable card: say so
        return "The game program could not be read from the card: %s" % e, None
    try:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"v": 4, "key": key, "facts": fx}, f)
    except OSError:
        pass
    return "", fx


def grid(fx, custom=None):
    """The Levels dialog's table: a row a setting a level may change, a cell a level (easiest first):
    ``[{"name", "label", "lo", "hi", "cells": [{"level", "value", "custom", "default"}]}]``. ``value`` is ``""`` for
    the app's default, ``"own"`` for the game's own, else the number; ``default`` says what the app's does."""
    custom = custom or {}
    rows = []
    for name, _i, lo, hi in fx["cands"]:
        cells = []
        for key in reversed(LEVEL_KEYS):
            d = fx["defaults"].get(key, {}).get(name)
            mine = (custom.get(key) or {}).get(name)
            cells.append({"level": key, "value": "" if mine is None else str(mine), "custom": mine is not None,
                          "default": short_words(name, d[0], d[1]) if d else "none"})
        rows.append({"name": name, "label": "Ball Save Time" if name == BALL_SAVE else _words(name), "lo": lo,
                     "hi": hi, "step": fx.get("steps", {}).get(name, 1), "cells": cells})
    return rows


def project_levels(project):
    """``(why, [(level, [words, ...]), ...])``: what each level does on the project's card, customization in."""
    why, fx = project_facts(project)
    if fx is None:
        return why, []
    return "", describe_levels(levels_from(fx, load_custom(project)))


# ---- the records a game copies an adjustment into, one a player ------------------------------------------------------
# Godzilla reads LIGHT BATTLE DIFFICULTY once, at a player's first ball, in a method of the battle rule that keeps it in
# the player's own record (LE 1.16 0x12406c):
#     push {r3-r7, lr} ; mov r4, r0 ; mov r0, #0xad ; ... ; bl adjustment ; ... ; mov r7, r0 ; bl player ;
#     add r0, r4, r0, lsl #2 ; str r7, [r0, #0x10]
# (player: movw r3 / movt r3 = the player byte ; ldrb r0, [r3] ; bx lr). Its tanks, bridge, powerline, jets and
# Mechagodzilla difficulties are kept the same way, so the getter's answer never reaches them after that read. The
# runtime hooks each such method to learn the rule's object and writes the player's record at their pick
# (`record <id> <method> <w0> <w1> <at>`: the record is this + player x 4 + at, the player 1-based).

def _bl_target(va, w):
    off = (w & 0x00FFFFFF) << 2
    if off & 0x02000000:
        off -= 0x04000000
    return (va + 8 + off) & 0xFFFFFFFF


def _mov_r0_imm(w):
    """The value of ``mov r0, #imm`` / ``movw r0, #imm``, or None."""
    if (w & 0xFFFFF000) == 0xE3A00000:
        rot, v = ((w >> 8) & 0xF) * 2, w & 0xFF
        return ((v >> rot) | (v << (32 - rot))) & 0xFFFFFFFF if rot else v
    if (w & 0xFFF0F000) == 0xE3000000:
        return ((w >> 4) & 0xF000) | (w & 0xFFF)
    return None


def _player_getters(elf, player_va):
    """The functions that only answer the player byte: ``movw r3 / movt r3 = player ; ldrb r0, [r3] ; bx lr``."""
    lo, hi = player_va & 0xFFFF, player_va >> 16
    movw = 0xE3003000 | ((lo & 0xF000) << 4) | (lo & 0xFFF)
    movt = 0xE3403000 | ((hi & 0xF000) << 4) | (hi & 0xFFF)
    words = elf.words
    out = set()
    for i in range(len(words) - 3):
        if words[i] == movw and words[i + 1] == movt and words[i + 2] == 0xE5D30000 and words[i + 3] == 0xE12FFF1E:
            out.add(elf.tva + 4 * i)
    return out


def records(game_elf, getter_va, player_va, ids):
    """``{id: (method va, word 0, word 1, at)}``: for each adjustment of *ids* (the levels'), the one method that reads
    it (``mov r0, #id`` and a call to the getter at *getter_va*) and keeps it in the player's own record (a call to a
    function answering the byte at *player_va*, ``add r0, <this>, r0, lsl #2``, ``str <it>, [r0, #off]``; a ``sub r0,
    r0, #1`` between makes the index 0-based: at = off - 4), its ``this`` the method's r0. An id read so in more than
    one method, or in none, is left out (the getter's answer is what plays)."""
    from . import portgen as G
    elf = G.Elf(bytes(game_elf))
    words, tva = elf.words, elf.tva
    players = _player_getters(elf, player_va)
    want = set(ids)
    found = {}
    for i, w in enumerate(words):
        if (w & 0xFF000000) != 0xEB000000 or _bl_target(tva + 4 * i, w) != getter_va:
            continue
        ident = next((_mov_r0_imm(words[k]) for k in (i - 1, i - 2, i - 3) if k >= 0
                      and _mov_r0_imm(words[k]) is not None), None)
        if ident not in want:
            continue
        hit = _record_after(words, tva, i, players)
        if hit is None:
            continue
        at, this = hit
        start = _method_start(words, i)
        if start is None or not _moves_r0_to(words, start, i, this):
            continue
        found.setdefault(ident, set()).add((tva + 4 * start, words[start], words[start + 1], at))
    return {k: next(iter(v)) for k, v in found.items() if len(v) == 1}


def _record_after(words, tva, i, players):
    """``(at, this register)`` of the record store after the getter call at word *i*, or None: the answer kept in a
    register (``mov rV, r0``), a call to the player function, ``add rD, rT, r0, lsl #2`` (a ``sub r0, r0, #1`` before
    it: 0-based) and ``str rV, [rD, #off]`` at most two words on (Godzilla LE 1.16: 0x12406c, 0x15c7a8, 0x1685a4)."""
    held = 0                                    # the getter's answer is in r0 until a `mov rV, r0`
    for k in range(i + 1, min(len(words), i + 8)):
        w = words[k]
        if (w & 0xFFFF0FFF) == 0xE1A00000 and held == 0:        # mov rV, r0
            held = (w >> 12) & 0xF
            continue
        if not held and (w & 0x0C00F000) == 0 and (w & 0x0E000000) in (0x00000000, 0x02000000):
            return None                                         # r0 written before it was kept
        if (w & 0xFF000000) == 0xEB000000 and _bl_target(tva + 4 * k, w) in players and held:
            j, base = k + 1, 0
            if words[j] == 0xE2400001:                          # sub r0, r0, #1: 0-based
                j, base = j + 1, -4
            a = words[j]
            if (a & 0xFFF00FFF) != 0xE0800100:                  # add rD, rT, r0, lsl #2
                return None
            dest, this = (a >> 12) & 0xF, (a >> 16) & 0xF
            for q in (j + 1, j + 2):
                st = words[q]
                if (st & 0xFFFFF000) == 0xE5800000 | (dest << 16) | (held << 12):   # str rV, [rD, #off]
                    return (st & 0xFFF) + base, this
                if ((st >> 12) & 0xF) in (dest, held):          # either written first: not this shape
                    return None
            return None
    return None


def _method_start(words, i):
    """The word of the ``push {.., lr}`` that opens the method holding word *i* (within 64 words), or None."""
    for k in range(i - 1, max(-1, i - 64), -1):
        w = words[k]
        if (w & 0xFFFF4000) == 0xE92D4000:
            return k
        if w == 0xE12FFF1E or (w & 0xFFFF8000) == 0xE8BD8000:  # bx lr / pop {.., pc}: another function's end
            return None
    return None


def _moves_r0_to(words, start, i, reg):
    """The method keeps its r0 (``this``) in *reg* before word *i*, and nothing between writes *reg* again."""
    for k in range(start + 1, i):
        w = words[k]
        if w == 0xE1A00000 | (reg << 12):                       # mov reg, r0
            return all(((words[j] >> 12) & 0xF) != reg or (words[j] & 0x0C000000) == 0x04000000
                       and not (words[j] & 0x00100000) for j in range(k + 1, i))
    return False
