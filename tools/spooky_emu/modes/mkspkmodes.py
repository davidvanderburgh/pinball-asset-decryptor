#!/usr/bin/env python3
"""mkspkmodes.py - custom modes on Spooky's Unity, Godot and P-ROC titles (PAD-1417, PAD-1418,
PAD-1419, PAD-1420; docs/plans/spooky_modes.md).

A mode is the same ``key = value`` file as on JJP (tools/jjp_emu/MODES.md); a title's modes are
one folder of them (``title.cfg`` + ``*.mode``).  The runtime is the port report's ``engine``:

  unity  ``padunity.so`` (preloaded by the update's launch line) + ``PadModes.dll`` (built against
         the title's own Managed/, runs the modes through the game's own Mode, scoring and
         callouts): tools/spooky_emu/modes/unity.
  godot  ``pad_modes.gd`` (Looney Tunes): one more autoload, named by an ``override.cfg`` beside
         main.x86_64, running the modes through the game's own Game.score and Audio:
         tools/spooky_emu/modes/godot.
  proc   ``padmodes_proc.py`` (Rick and Morty: SkeletonGame, Python 2.7): a package ``pad/`` in the
         game's folder, which one line added to the folder's config.yaml loads as the game's
         ``pinproc_class`` (``pad.padmodes_proc.PinPROC``); it adds one AdvancedMode of ours
         running the modes through the game's own score, sounds and HD fonts:
         tools/spooky_emu/modes/proc.
  pinheck  ``padheck_<PRG>.bin`` (Jetsons, Domino's, Rob Zombie; PAD-1422, PAD-1423): compiled MIPS linked into the free flash of
         the game's own ``<GAME>_Vnnn.PRG``, the modes packed after it as data, one call in the
         game re-pointed at it: tools/spooky_emu/modes/pinheck.  The update is the stock zip with
         its PRG replaced (build_prg_zip); Try it is that PRG in the pinHeck emulator on the stock card.

How the runtime gets into the game is the port report's ``load``:

  preload  (Scooby-Doo) the update's launch lines (sway_config, i3_config) start main.x86_64 with
           LD_PRELOAD=pad/padunity.so; the game copies them into the system at its next start
  dllmap   (Beetlejuice, Texas Chainsaw, Evil Dead, Halloween, Ultraman: their updates carry no
           launch line) the update's own Mono config (main_Data/MonoBleedingEdge/etc/mono/config)
           maps MonoPosixHelper, the library the game's serial port loads, to pad/padunity.so (the
           dllmap build of the loader, which needs the real one beside it); Mono loads it when the
           game opens its board, and its loader starts the runtime as the preload does
  pinproc_class  (the P-ROC titles) the game folder's config.yaml gets
           ``pinproc_class: pad.padmodes_proc.PinPROC``; procgame imports it to make the board

and its ``update_container`` what the update file is around its tar.gz: ``tar.gz`` (Scooby-Doo,
Texas Chainsaw, Evil Dead), ``gpg_signed`` (Beetlejuice: signed again with PAD's own key, as Write
does, so the machine asks before it takes it) or ``gpg_symmetric`` (Halloween, Ultraman: encrypted
again with the game's own passphrase, ``gpg_format``) or ``aes_zip`` (Rick and Morty: the .pkg is
an AES-256-CBC ZIP, ``aes_key`` names the key; decrypted, its members copied as they are, and
encrypted again with the game's own key, as Write does).

  check <mode dir> --port <port.json>            the folder as the runtime will read it
  stage <mode dir> <pad dir> --port <port.json>  the update's pad/ folder (the rig's Try it)
  build <stock update> <mode dir> <new update> --port <port.json>
                                                 the stock update again, with pad/ in it and
                                                 its launch lines preloading the runtime (or
                                                 its override.cfg loading it)
  port <raw port.json> --label <label> --title <name> --ext <.ext> [--defaults <mode>] --out <json>
                                                 the runtime's own report (PADMODES_PORT) made
                                                 into the shipped port report

Only the keys in KEYS run here; any other JJP key is refused by name with its reason
(JJP_ONLY), never silently ignored.  The game multiplies every award by its points
scale and rounds it (Scooby-Doo: x10, to 100): the port report says so, the build writes the
scale into title.cfg for the runtime, and points the game would round are refused here.
"""
import difflib
import argparse
import collections
import gzip
import importlib.util
import io
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
UNITY = os.path.join(HERE, "unity")
GODOT = os.path.join(HERE, "godot")
PROC = os.path.join(HERE, "proc")
PADVM = os.path.join(os.path.dirname(os.path.dirname(HERE)), "padvm")     # tools/padvm
PINHECK = os.path.join(HERE, "pinheck")
PREBUILT = os.path.join(UNITY, "prebuilt")
PORTS = os.path.join(HERE, "ports")
#: where the runtime sits in the update (and so in /game/code/uptest on the machine)
PAD_DIR = "pad"
RUNTIME_SO = "/game/code/uptest/pad/padunity.so"
#: Godot: the autoload override.cfg (beside main.x86_64, read by the engine at start) adds
RUNTIME_GD = "/game/code/uptest/pad/pad_modes.gd"
OVERRIDE_CFG = "override.cfg"
OVERRIDE_TEXT = '[autoload]\n\nPadModes="*%s"\n' % RUNTIME_GD
#: the files whose ``exec ... main.x86_64`` line starts the game (sway on 6.1 kernels, i3 on 5.10)
LAUNCH_FILES = ("sway_config", "i3_config")
#: the update's Mono config (under its uptest/ on the titles laid out that way); dllmap titles
MONO_CONFIG = "main_Data/MonoBleedingEdge/etc/mono/config"
_DLLMAP = re.compile(r'(<dllmap\s+dll="MonoPosixHelper"\s+target=")([^"]*)(")')
#: P-ROC: the game folder's config.yaml, and the line that makes procgame load the runtime
CONFIG_YAML = "config.yaml"
PINPROC_CLASS = "pad.padmodes_proc.PinPROC"
PINPROC_LINE = "pinproc_class: %s" % PINPROC_CLASS
_PINPROC = re.compile(r"^\s*pinproc_class\s*:")
_LAUNCH = re.compile(r"^(\s*exec\s+(?:--no-startup-id\s+)?)((?:env\s+(?:\S+=\S*\s+)*)?)(\S*main\.x86_64)(.*)$")
MAX_MODES = 24


class Refused(Exception):
    pass


def _jjp():
    """tools/jjp_emu/mkjjpmodes.py: the mode file's grammar and value checks are shared."""
    path = os.path.join(os.path.dirname(os.path.dirname(HERE)), "jjp_emu", "mkjjpmodes.py")
    spec = importlib.util.spec_from_file_location("pad_mkjjpmodes_for_spooky", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MJ = _jjp()


def _beside(name):
    """The file *name* beside this one: game_holds.py (PAD-2487), practice_games.py (PAD-2747)."""
    spec = importlib.util.spec_from_file_location("pad_" + name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GH = _beside("game_holds")
PG = _beside("practice_games")


def _codemodes():
    """codemodes.py beside this file (PAD-2495)."""
    spec = importlib.util.spec_from_file_location("pad_codemodes", os.path.join(HERE, "codemodes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CM = _codemodes()

#: the keys PadModes.cs takes, and their kinds (MJ.check_value's)
KEYS = collections.OrderedDict([
    ("name", "text"), ("title", "text"), ("start", "switches"), ("start_count", "int"),
    ("shots", "switches"), ("points", "int"), ("seconds", "int"), ("complete", "int"),
    ("complete_points", "int"),
    ("sound_start", "sound_or_file"), ("sound_shot", "sound_or_file"), ("sound_complete", "sound_or_file"),
    ("sound_end", "sound_or_file"),
    ("font_title", "font"), ("font_value", "font"), ("font_timer", "font"),
    ("title_color", "rgba"), ("value_color", "rgba"), ("timer_color", "rgba"), ("panel_color", "rgba"),
    ("panel", ("middle", "bottom", "top", "none")),
    # PAD-1424: JJP's start rules (MODES.md "Start rules from the game's hook lists")
    ("start_on", "events"), ("start_after", "after"), ("start_score", "int"),
    ("start_combo", "switches"), ("combo_seconds", "int"),
    ("start_count_reset", ("game", "ball")), ("start_once", ("no", "ball", "game")),
    # PAD-1623: a challenge of its own on the game's START BUTTON HOLD setting (glue_pc.cs)
    ("start_hold", ("no", "yes")),
    ("use_handicap", ("yes", "no")),                 # PAD-2130
    ("online", "online"),                            # PAD-2137: online co-op counts (MODES.md "Online co-op")
    # PAD-1424: the game's lamps on a layer of ours, its coils, its balls (MODES.md "Balls and coils")
    ("lamps", "lamps"), ("lamp_color", "rgb"), ("lamp_blink", "int"),
    ("multiball", "multiball"), ("multiball_on", "switches"), ("add_ball", "add_ball"), ("ball_save", "ball_save"),
    ("coil_start", "coil_pulse"), ("coil_shot", "coil_pulse"), ("coil_complete", "coil_pulse"),
    ("coil_hold", "coil_hold"), ("coil_hold_on", "hold_on"),
    # PAD-1424: a mode's own files (MODES.md "A mode's own sounds, music, picture and video")
    ("sound_channel", ("fanfare", "fx", "speech", "music")),
    ("music", "sound_file"), ("picture", "picture_file"), ("picture_at", "box"),
    ("video", "video_file"), ("video_at", "box"), ("video_loop", ("yes", "no")),
    ("video_end", "video_file"), ("video_end_at", "box"), ("sound_by_mode", "sound_by_mode"),   # PAD-2492
    # PAD-1508: Spike 2's rules (JJP's keys, MODES.md "Spike 2's rules"); penalty runs where the
    # game's own score call takes points away
    ("shot_points", "shot_points"), ("points_ladder", ("fixed", "rising")), ("end_shots", "switches"),
    ("penalty", "shot_points"), ("start_max", "int"), ("cooldown", "int"), ("start_also", "start_also"),
    ("start_needs", "needs"), ("sound_at", "sound_at"), ("sound_shot_every", "int"),
    ("lamp_pattern", ("solid", "blink", "pulse", "chase")),
    # PAD-1508 run 2: a mode inside another of ours (every engine: ours run side by side); a mode
    # in a game mode's place (where the runtime sees the game start its modes)
    ("inside", "inside"), ("in_place_of", "in_place"),
    # PAD-1675: a video mode (its game made on the Video modes tab, built beside the .mode by the app)
    ("video_mode", "video_mode"),
    # PAD-2367: where the panel and its text stand, how a multiball ends, where an earned start waits for a ball
    ("panel_at", "box"), ("title_at", "box"), ("value_at", "box"), ("timer_at", "box"),
    ("multiball_until", ("one_ball", "last_ball")), ("start_at", "switches"),
    # PAD-2367: a wizard mode after a set of the game's modes, its progress board, and rows on PAD's settings page
    ("start_all", "played"), ("start_all_count", "int"), ("progress", "progress"),
    ("progress_picture", "picture_file"), ("progress_at", "box"), ("progress_seconds", "int"),
    ("setting", "setting"),
    # PAD-2367: its balls and the game's own sounds while it runs
    ("auto_launch", ("yes", "no")), ("hold_ball", ("yes", "no")), ("game_sounds", "game_sounds"),
    ("music_duck", "music_duck"), ("hud", ("no", "yes")),
    # PAD-2367: a game started on the attract menu to play it, and that game's own high scores
    ("game_type", "game_type"), ("game_over", ("yes", "no")), ("score_table", "int"), ("score_table_title", "text"),
    ("score_table_picture", "picture_file"), ("score_table_picture_at", "box"), ("score_table_at", "box"),
    ("score_table_panel_color", "rgba"), ("score_table_title_color", "rgba"), ("score_table_line_color", "rgba"),
    ("score_table_font_title", "font"), ("score_table_font_line", "font"),
    ("score_table_every", "int"), ("score_table_seconds", "int"),
    # PAD-2493: picked from a list of modes, what ends it, and its scoring shots lit (tools/mode_ties/ties.py)
    ("starts_on", ("shot", "select")), ("select_title", "select_title"), ("ends_on", "ends_on"),
    ("light_shots", "light_shots"),
    # PAD-2487: the game's own modes and multiballs, held off while it runs (game_holds.py)
    ("game_modes", "hold_policy"), ("hold_multiballs", ("yes", "no")), ("allow_game_modes", "held_names"),
    ("code", "code"),                                # PAD-2495: its own code (codemodes.py: each engine's language)
])
#: where the library is built (core/video_mode/engine/build.py host)
LIBPADVM = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                        "pinball_decryptor", "core", "video_mode", "engine", "prebuilt", "libpadvm.so")
#: PAD-2037: a Pinball Brothers game's play is in its own runtime (the engine linked in)
LIBPADVM_PB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "padvm",
                           "padvm_pbio.so")
#: PAD-1508: Spike 2's rules, and the engines whose runtime runs them so far
SPIKE2_KEYS = ("shot_points", "points_ladder", "end_shots", "penalty", "start_max", "cooldown", "start_also",
               "start_needs", "sound_at", "sound_shot_every", "lamp_pattern")
SPIKE2_ENGINES = ("proc", "unity", "godot", "pinheck", "padrules", "freewpc")   # PAD-2366: freewpc
#: penalty takes points away through the game's own score call: SkeletonGame's game.score does; the
#: other engines' award calls are not known to (Unity's titles each have their own)
PENALTY_ENGINES = ("proc",)
#: engines whose runtime scales the modes by the player's handicap and the difficulty (PAD-2130)
LEVEL_ENGINES = ("proc", "freewpc", "unity", "godot", "pinheck", "padrules")
LEVEL_KEYS = ("handicap", "difficulty", "use_handicap", "handicap_levels")
#: PAD-2496: the co-op awards, the characters and the handicap's change to the game's own ball save: every runtime with
#: co-op but the padrules hosts whose game keeps the screen, the buttons and its ball save to itself (coop_extras_ok)
CHARACTER_KEYS = ("characters",) + tuple("character%d" % n for n in range(1, 9))
COOP_EXTRA_KEYS = ("awards",) + CHARACTER_KEYS + ("handicap_ball_save",)
#: PAD-2137: engines whose runtime plays co-op and team games (title.cfg's coop), and those that post online co-op
#: counts with the score feed (pinHeck's game runs on a board with no network connection)
COOP_ENGINES = ("proc", "freewpc", "unity", "godot", "pinheck", "padrules")
ONLINE_ENGINES = ("proc", "freewpc", "unity", "godot")
#: PAD-2131: engines whose runtime has the Prolonged Competition row (title.cfg's competition) on PAD's page
COMP_ENGINES = ("proc", "freewpc", "unity", "godot")
#: PAD-2164: engines whose runtime has the Inactivity Pauses Timers row (title.cfg's idle_pause) on PAD's page.
#: PAD-2513: padrules' core waits too (Spike 1's page has the row; Chicago Gaming and Pedretti take title.cfg's value)
IDLE_ENGINES = ("proc", "freewpc", "unity", "godot", "padrules")
#: PAD-2488: engines whose runtime has the Quiet Hours row (title.cfg's quiet_hours). pinHeck has no settings page
#: of PAD's, so nobody could switch the row on or off at the machine
QUIET_ENGINES = ("proc", "freewpc", "unity", "godot", "padrules")
#: PAD-2132: engines whose runtime plays practice games (title.cfg's practice). pinHeck's game has no menu of PAD's to
#: pick a mode on and no settings page for the rows (its levels and co-op come fixed from title.cfg)
PRACTICE_ENGINES = ("proc", "freewpc", "unity", "godot")
#: PAD-2138: engines whose runtime recolours inserts and says scores (title.cfg's colour_blind, spoken_scores). pinHeck's
#: lamps are one colour each, and its game plays only its own sounds (it has no settings page for the rows either)
ACCESS_ENGINES = ("proc", "freewpc", "unity", "godot")
ACCESS_KEYS = ("colour_blind", "spoken_scores", "lamp_colours")            # PAD-2635: lamp_colours
#: in_place_of needs the game's own mode starts to pass through the runtime first: SkeletonGame's
#: mode queue does (game.modes.add), and (PAD-2042) Looney Tunes' mode controller and the Unity
#: titles' start calls (spkblocks.place_ok); pinHeck's runtime only sees a game mode once it runs
IN_PLACE_ENGINES = ("proc", "godot", "unity")
#: ... but not the Unity titles whose modes start themselves (Halloween, Ultraman) or are all made at
#: the game's start (Evil Dead): spkblocks.PLACE_NOT_FRAMEWORKS
IN_PLACE_NOT_FRAMEWORKS = ("pinballController", "evil_dead")
#: the game's modes nothing may take the place of, by framework (spkblocks.PLACE_NEVER)
IN_PLACE_NEVER = {"beetlejuice": {"skillshot_mode": "it launches the ball and starts the game's base modes"}}


def _place_ok(port):
    return engine(port) in IN_PLACE_ENGINES and (port or {}).get("framework") not in IN_PLACE_NOT_FRAMEWORKS


#: start_hold = yes (PAD-1623) needs a game whose held Start button plays a one-ball game of the
#: mode its START BUTTON HOLD setting names (Halloween's and Ultraman's machineMode); Texas
#: Chainsaw's and Evil Dead's hold restarts a running game, and the other titles have none
START_HOLD_FRAMEWORKS = ("pinballController",)
#: keys a mode file may give on several lines, and how many the runtimes take
REPEATABLE = dict(MJ.REPEATABLE, penalty=8)
#: what each engine's runtime plays from a file of the mode's own: Unity's AudioClip loader and
#: VideoPlayer on Linux (VP8 webm only), Godot 4.1 (PCM wav: it has no Ogg loader for a file;
#: Theora ogv),
#: SkeletonGame's pygame mixer and its ffmpeg movie layer (H.264 mp4); Pinball Brothers' (PAD-2034): the game's own
#: SDL2_mixer (Ogg, wav), SDL2_image and its GStreamer (H.264 mp4)
MEDIA = {
    "unity": {"sound_file": ("ogg", "wav"), "picture_file": ("png", "jpg", "jpeg"), "video_file": ("webm",)},
    "godot": {"sound_file": ("wav",), "picture_file": ("png", "jpg", "jpeg"), "video_file": ("ogv",)},
    "proc": {"sound_file": ("ogg", "wav"), "picture_file": ("png", "jpg", "jpeg"), "video_file": ("mp4",)},
    "freewpc": {"sound_file": ("ogg", "wav"), "picture_file": ("png", "jpg", "jpeg"), "video_file": ("mp4",)},
}
MEDIA_KEYS = ("sound_start", "sound_shot", "sound_complete", "sound_end", "music", "picture", "video", "video_end")
#: title.cfg: every mode's defaults (the panel), and the title it is for; coil_holds = on lets the
#: title's modes hold coils (after a look at it on the machine, as on JJP)
TITLE_KEYS = collections.OrderedDict([("game", "text"), ("shot_lamp", "shot_lamp"),        # PAD-2493
                                      ("coil_holds", ("on", "off")),
                                      ("handicap", "handicap"), ("difficulty", "difficulty"),
                                      ("handicap_levels", "handicap_levels"),               # PAD-2496
                                      ("handicap_ball_save", "handicap_ball_save"),
                                      ("coop", "coop"),                                     # PAD-2137
                                      ("awards", "awards"), ("characters", "characters"),   # PAD-2496
                                      ] + [("character%d" % n, "character") for n in range(1, 9)] + [
                                      ("competition", "competition"),                       # PAD-2131
                                      ("idle_pause", "idle_pause"),                         # PAD-2164
                                      ("quiet_hours", "quiet_hours"),                       # PAD-2488
                                      ("captions", "captions"),                             # PAD-2489
                                      ("practice", "practice"),                             # PAD-2132
                                      # PAD-2372: that menu's lines, countdown and words
                                      ("practice_row", "practice_row"), ("practice_count", "practice_count"),
                                      ("practice_title", "practice_text"), ("practice_normal", "practice_text"),
                                      ("colour_blind", "colour_blind"),                     # PAD-2138
                                      ("spoken_scores", "spoken_scores"),                   # PAD-2138
                                      ("lamp_colours", "lamp_colours"),                     # PAD-2635
                                      # PAD-2136: the owner's pictures, clips and text cards in attract
                                      ("attract_item", "attract_item"), ("attract_every", "attract_every"),
                                      ("attract_champions", ("on", "off")),
                                      # PAD-2134: the music mode a pinHeck game plays (it has no menu of PAD's)
                                      ("musicmode", "musicmode")]
                                     # PAD-2367: the attract menu's own words, places, colours and picture
                                     + [(k, v) for k, v in MJ.TITLE_KEYS.items() if k.startswith("game_type")])
#: title.cfg keys given on several lines, a line each (PAD-2136)
TITLE_REPEATABLE = ("attract_item", "setting", "practice_row")
PRACTICE_MENU_KEYS = ("practice_row", "practice_count", "practice_title", "practice_normal")   # PAD-2372
#: PAD-2367: the engines whose runtime runs each of these keys. Spike 1 and Chicago Gaming (padrules) run none: _PR_WHY
PLACE_KEYS = ("panel_at", "title_at", "value_at", "timer_at")
BIG_KEYS = ("starts_on", "select_title", "ends_on", "light_shots", "shot_lamp")          # PAD-2493
LAYOUT_ENGINES = (
    (PLACE_KEYS, ("proc", "freewpc", "unity", "godot", "pinheck")),
    (("multiball_until", "start_at"), ("proc", "freewpc", "unity", "godot", "pinheck")),
    (("auto_launch", "hold_ball", "game_sounds", "music_duck", "hud"), ("proc", "freewpc", "unity", "godot", "pinheck")),
    (BIG_KEYS, ("proc", "freewpc", "unity", "godot", "pinheck")),        # PAD-2493
)
#: PAD-2367: where each game keeps its score on the screen (x y w h, %), read off its own screen in the emulator: hud = yes
#: leaves that part to the game. A port file is made anew from the running game, so the places are kept here
HUD_AT = {
    "abba": "0 77 100 23", "alien": "0 78 100 22", "predator": "0 75 100 25", "queen": "0 79 100 21",
    "dune": "0 81 100 19", "labyrinth": "0 82 100 18", "winchester": "0 88 100 12", "legends_of_tera": "0 85 100 15",
    "rick_and_morty": "0 0 100 17", "houdini": "0 16 100 43", "big_lebowski": "0 28 100 72",
    "halloween_78": "0 75 100 25", "scooby_doo": "0 88 100 12", "texas_chainsaw": "0 76 100 24",
    "evil_dead": "0 82 100 18", "beetlejuice": "0 80 100 20",
    "ultraman": "0 0 20.5 100 79.5 0 20.5 100",      # two places: its scores stand in the columns beside the monitor
}


def hud_at(port):
    """The place of *port*'s own score on its screen ("x y w h", %; Ultraman has two), or "" when it has none a mode covers."""
    return HUD_AT.get((port or {}).get("game") or "", "")


#: PAD-2367: the games whose effects and fanfares are two kinds of sound to the runtime (padmix_proc.py)
SPLIT_SOUNDS = ("houdini",)
WIZARD_KEYS = ("start_all", "start_all_count")
#: PAD-2367: game types and their score tables; MENU_ROW_KEYS colour a list's rows: only PB's menu is one
TYPE_KEYS = ("game_type", "game_over")
MENU_KEYS = tuple(k for k in MJ.TITLE_KEYS if k.startswith("game_type"))
MENU_ROW_KEYS = ("game_type_bar_color", "game_type_item_color", "game_type_pick_bar_color")
TABLE_KEYS = tuple(k for k in KEYS if k.startswith("score_table"))
BOARD_KEYS = ("progress", "progress_picture", "progress_at", "progress_seconds")
#: PAD-2367: what a title cannot do for a reason of its own: (keys, whether it is so for the port, the reason).
#: The check's message and the app's form both come from here (keys_not_here, why_not)
CANNOT = (                                       # parity: each row says what that game lacks
    (WIZARD_KEYS + BOARD_KEYS, lambda p: engine(p) == "pinheck",
     "the game program has no modes of its own that a mode could count"),
    (WIZARD_KEYS + BOARD_KEYS, lambda p: p.get("framework") in spk().NO_GAME_MODE_STATE,
     "the game keeps all of its modes in one list for the whole game, so nothing says when one starts"),
    (BOARD_KEYS, lambda p: p.get("screen") in NO_MEDIA_SCREENS,
     "a mode there can only put text on the screen, so there is no picture board"),
    (("setting",), lambda p: engine(p) == "pinheck",
     "the game has no settings page of PAD's to put the row on; write the value in the mode itself"),
    (("hold_ball",), lambda p: engine(p) == "pinheck",
     "the game's own code fires its ejects and its launch, with no way for a mode to stop them"),
    (("music_duck",), lambda p: engine(p) == "pinheck",
     "the game's sound chip lowers the music by itself and does not tell a mode when a callout ends"),
    (("music_duck",), lambda p: p.get("screen") == "apiav",
     "the game's video player plays the sounds and does not tell a mode when a callout ends"),
    (("video_end", "video_end_at"), lambda p: engine(p) == "pinheck",
     "its display is run by a chip of its own that plays only the clips on the card"),       # PAD-2492
    (("video_end", "video_end_at"), lambda p: p.get("screen") in NO_MEDIA_SCREENS,
     "its Unity player shows the game's own clips by name only"),
    (("hud",), lambda p: engine(p) == "pinheck",
     "a mode there only writes its own lines of text and never covers the score"),
    (("hud",), lambda p: p.get("screen") in NO_MEDIA_SCREENS,
     "a mode there has no picture or video that could cover the score"),
    (("hud",), lambda p: not hud_at(p),
     "the game keeps no score on the screen that a mode's picture covers"),
    (TYPE_KEYS + MENU_KEYS, lambda p: engine(p) == "pinheck",
     "the game has no menu of PAD's while it waits for a player, so there is nowhere to pick a game type"),
    (("game_over",), lambda p: engine(p) == "freewpc" and not (p.get("addr") or {}).get("flip_off"),
     "PAD cannot switch the flippers off on that version, so the ball would play on after the mode"),
    (TABLE_KEYS, lambda p: engine(p) == "pinheck",
     "nothing a mode writes there is kept when the power goes off"),
    (MENU_ROW_KEYS, lambda p: engine(p) != "freewpc",    # parity: PB's menu is a list, the others' one line
     "its menu shows one game type at a time, so it has no other rows and no bar to colour"),
    (TABLE_KEYS, lambda p: p.get("screen") == "unity_player",
     "a mode cannot draw on that game's screen while it waits for a player, so the table would never show"),
    (("game_type_picture", "game_type_picture_at", "score_table_picture", "score_table_picture_at"), lambda p: p.get("screen") in NO_MEDIA_SCREENS,
     "a mode there can only put text on the screen"),
)
#: engines whose runtime shows attract items (PAD-2136): pinHeck's dot-matrix display is run by a chip of
#: its own and its game has no files
ATTRACT_ENGINES = ("proc", "freewpc", "unity", "godot")
ATTRACT_KEYS = ("attract_item", "attract_every")
#: PAD-2376: the port makers whose recorded games say whose they are (core/machine_replay.py); no maker is Spooky's
TRACE_MAKERS = ("ap", "bof", "dp", "pb")
#: what the build writes into the staged title.cfg (never the person's)
BUILD_TITLE_KEYS = ("character_buttons", "points_scale", "trace_game", "trace_version", "trace_maker", "saved", "hud_at", "held_game", "held_modes",
                    "held_multiballs", "practice_game")    # held_*: PAD-2487, saved: PAD-2133, hud_at: PAD-2367
#: PAD-2367: the JJP keys no other runtime has, each with why: they name parts of JJP's own engine
JJP_ONLY = {
    "sound_files": "it lists sounds for JJP's C++ code; a mode's code here plays a file by its name",
    "music_files": "it lists music for JJP's C++ code; a mode's code here plays a file by its name",
    "sound_like": "it copies the settings of a sound in JJP's sound list, and this game's sounds have none to copy",
    "music_like": "it copies the settings of a sound in JJP's sound list, and this game's sounds have none to copy",
    "video_hold": "a video mode here holds every ball by itself, so there is no ball device to name",
}


# ============================================================================ ports
def ports():
    """{label: port} for every port report shipped."""
    out = {}
    for fn in sorted(os.listdir(PORTS)) if os.path.isdir(PORTS) else ():
        if fn.endswith(".json"):
            with open(os.path.join(PORTS, fn), encoding="utf-8") as f:
                out[fn[:-5]] = json.load(f)
    return out


def load_port(path_or_label):
    p = path_or_label if os.path.isfile(path_or_label) else os.path.join(PORTS, path_or_label + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def engine(port):
    return (port or {}).get("engine") or "unity"


_PH = []


def ph():
    """tools/spooky_emu/modes/pinheck/pinheck.py (the pinHeck PRG build), loaded once."""
    if not _PH:
        spec = importlib.util.spec_from_file_location("pad_pinheck_build", os.path.join(PINHECK, "pinheck.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PH.append(mod)
    return _PH[0]


def load_of(port):
    """How the runtime gets into the game: "preload" or "dllmap" (Unity), "override" (Godot),
    "pinproc_class" (P-ROC) (module doc)."""
    if engine(port) == "proc":
        return "pinproc_class"
    if engine(port) == "godot":
        return "override"
    return (port or {}).get("load") or "preload"


def runtime_files(port):
    """The runtime's files the title runs - (padunity.so, PadModes.dll) on Unity (a dllmap title's
    padunity.so is the dllmap build of the loader, unity/build.sh), (pad_modes.gd,) on Godot - or
    Refused."""
    if engine(port) == "pinheck":
        b = ph().runtime_path(port.get("prg") or "?")
        if not os.path.isfile(b):
            raise Refused("no mode runtime built for %s (%s)" % (port.get("title", "this title"), b))
        return (b,)
    if engine(port) == "godot":
        gd = os.path.join(GODOT, "pad_modes.gd")
        if not os.path.isfile(gd):
            raise Refused("no mode runtime for %s (%s)" % (port.get("title", "this title"), gd))
        return (gd,)
    if engine(port) == "proc":
        py = os.path.join(PROC, "padmodes_proc.py")
        if not os.path.isfile(py):
            raise Refused("no mode runtime for %s (%s)" % (port.get("title", "this title"), py))
        return (py,)
    if engine(port) == "padrules":                      # PAD-2162: compiled into the game's own runtime
        h = os.path.join(os.path.dirname(os.path.dirname(HERE)), "padvm", "padrules.h")
        if not os.path.isfile(h):
            raise Refused("no mode runtime for %s (%s)" % (port.get("title", "this title"), h))
        return (h,)
    if engine(port) != "unity":
        raise Refused("no mode runtime for %s's engine (%s) yet" % (port.get("title", "this title"), engine(port)))
    so = os.path.join(PREBUILT, "padunity_dllmap.so" if load_of(port) == "dllmap" else "padunity.so")
    dll = os.path.join(PREBUILT, port.get("runtime_dll") or "")
    for p in (so, dll):
        if not port.get("runtime_dll") or not os.path.isfile(p):
            raise Refused("no mode runtime built for %s (%s)" % (port.get("title", "this title"), p))
    return so, dll


# ============================================================================ check
def _int(v):
    return int(v.replace(",", "").replace("_", "")) if MJ._INT.match(v or "") else None


def video_ok(port):
    """PAD-1675: True when *port*'s runtime plays video modes (spkblocks.py's VIDEO_RUNTIMES)."""
    return spk().video_ok(port)


def keys_not_here(port):
    """Every key *port*'s runtime cannot do: its port's ``keys_not_here`` (a pinHeck DMD: no fonts,
    no colours, no files of a mode's own, no game modes to start after; PAD-1469 runs the rest)."""
    out = set((port or {}).get("keys_not_here") or ())
    if port is not None and not video_ok(port):
        out.add("video_mode")                    # PAD-1675
    if port is not None and engine(port) not in SPIKE2_ENGINES:
        out.update(SPIKE2_KEYS)                  # PAD-1508: not in this engine's runtime yet
    if port is not None and engine(port) not in PENALTY_ENGINES:
        out.add("penalty")
    if port is not None and CM.lang(engine(port)) is None:   # parity: Spike 1, Chicago Gaming and Pedretti: _PR_WHY says why
        out.add("code")                          # PAD-2495
    if port is not None and engine(port) not in LEVEL_ENGINES:
        out.update(LEVEL_KEYS)                   # PAD-2130
    if port is not None and engine(port) not in COOP_ENGINES:
        out.add("coop")                          # PAD-2137
    if port is not None and engine(port) == "padrules" and port.get("host") != "aaiw":    # parity: _PR_WHY says why for each
        out.update(COOP_EXTRA_KEYS)              # PAD-2496; Alice in Wonderland has them all (PAD-2621)
    if port is not None and engine(port) not in COMP_ENGINES:   # parity: pinHeck has no operator page of PAD's for the row
        out.add("competition")                   # PAD-2131
    if port is not None and engine(port) not in IDLE_ENGINES:   # parity: pinHeck has no operator page of PAD's for the row
        out.add("idle_pause")                    # PAD-2164
    if port is not None and engine(port) not in QUIET_ENGINES:  # parity: pinHeck has no settings page to switch it on
        out.add("quiet_hours")                   # PAD-2488
    if port is not None and engine(port) == "padrules" and MJ.quiet_volume(port) is None:   # parity: _PR_WHY says why
        out.add("quiet_hours")                   # PAD-2545
    if port is not None and MJ.caption_parts(port) is None:     # parity: MJ.caption_parts says why for each game
        out.add("captions")                      # PAD-2489
    if port is not None and engine(port) not in PRACTICE_ENGINES:
        if "practice" not in port:               # parity: a Spike 1 port with a page lists its modes there (PAD-2745)
            out.add("practice")                  # PAD-2132
        out.update(PRACTICE_MENU_KEYS)           # PAD-2372
    if port is not None and engine(port) not in ACCESS_ENGINES:  # parity: pinHeck's lamps are mono and it plays only its own sounds
        out.update(ACCESS_KEYS)                  # PAD-2138
        if engine(port) == "padrules" and port.get("rgb_lamps"):   # parity: only a game with color inserts has any to recolor
            out.difference_update(("colour_blind", "lamp_colours"))     # PAD-2513, PAD-2635
    if port is not None and engine(port) not in ONLINE_ENGINES:
        out.add("online")
    if port is not None and (engine(port) not in ATTRACT_ENGINES or port.get("screen") == "unity_player"):
        out.update(ATTRACT_KEYS)                 # PAD-2136
    if port is not None and (engine(port) not in ATTRACT_ENGINES or port.get("screen") == "unity_player"):
        out.add("attract_champions")             # parity: no score tables there, TABLE_KEYS' rows in CANNOT say why
    for keys, engines in LAYOUT_ENGINES:         # parity: Spike 1 and Chicago Gaming modes: _PR_WHY has each reason
        if port is not None and engine(port) not in engines:
            out.update(keys)                     # PAD-2367
    for keys, so, _why in CANNOT:
        if port is not None and so(port):
            out.update(keys)
    if port is not None and not (engine(port) in IN_PLACE_ENGINES and _place_ok(port)) \
            and not (engine(port) == "freewpc" and port.get("place_calls")):    # PAD-2038: PB's found mode starts
        out.add("in_place_of")
    if port is not None and port.get("framework") not in START_HOLD_FRAMEWORKS:
        out.add("start_hold")
    if port is not None:
        out.update(GH.not_here(port))            # PAD-2487: game_holds.why_not says why
    return out


def why_not(k, port):
    """PAD-2367: the reason in :data:`CANNOT` why *port*'s game cannot do *k*, or None."""
    if k in GH.KEYS and port is not None and engine(port) != "padrules":    # parity: _PR_WHY has Spike 1's and Chicago Gaming's reasons
        return GH.why_not(port, k)                # PAD-2487
    return next((why for keys, so, why in CANNOT if k in keys and port is not None and so(port)), None)


def _pb_not_here(k, t):
    """Why a Pinball Brothers game's modes (tools/padvm/pbmodes.h) cannot do *k*."""
    if k == "start_hold":
        return "%s is not on %s: a mode runs alongside the game's own modes" % (k, t)
    if k == "in_place_of":
        return ("in_place_of is not on %s: its program's starts of its own modes were not found, so a mode cannot "
                "start in the place of one" % t)
    if k == "penalty":
        return "penalty is not on %s: a mode can only add points" % t
    return "%s is not on %s yet" % (k, t)


#: PAD-2162: why a Spike 1 or Chicago Gaming game's modes (tools/padvm/padrules.h) cannot do a key, by group
_PR_WHY = (
    (("awards",), "its game keeps the screen once a game is over, so nothing can show them"),      # PAD-2496
    (CHARACTER_KEYS, "a mode there has no list on the screen for a player to pick from"),
    (("handicap_ball_save",), "a mode there cannot read the game's own ball save, so it cannot make it longer or shorter"),
    (("quiet_hours",), "the game has no way to set the clock, so it never knows the time, and its volume is a knob on the machine"),
    (("start_after", "in_place_of", "start_all", "start_all_count", "game_modes", "hold_multiballs",
      "allow_game_modes"), "a mode there cannot see the game's own modes, so it cannot start after one, in its "
                           "place or at the same time"),
    (("game_type", "game_over", "start_hold"), "a mode starts during a game, from a switch or a score"),
    (("start_at",), "a mode starts at once when it is earned, as its runtime keeps no start waiting for a ball"),
    (("inside",), "one mode runs at a time, so a mode cannot run inside another"),
    (("multiball", "multiball_until", "multiball_on", "auto_launch", "add_ball", "hold_ball"),
     "the game's own program runs its balls, so a mode cannot add, hold or serve one"),
    (("penalty",), "a mode can only add points"),
    (("music", "music_files", "sound_files", "sound_by_mode", "sound_channel", "sound_like", "music_like", "game_sounds",
      "music_duck", "spoken_scores"),
     "a mode plays the game's own sounds by number, with no sound files or music of its own"),
    (("setting", "competition", "musicmode"), "the game's own operator menu cannot take rows of the app's"),
    (("practice",) + PRACTICE_MENU_KEYS,
     "a mode there starts only during a game a player started, so there is no game of one mode to pick"),
    (("saved_progress",), "a mode there keeps its progress for one game only, with no place to save it on the machine"),
    (("colour_blind", "lamp_colours"), "its inserts are one color each"),
    (("captions",), "PAD cannot write words on that game's display"),          # PAD-2489
    (("online", "attract_item", "attract_every", "attract_champions"),
     "its game has no network connection or attract of PAD's"),
    (("code",), "a mode there follows its form, with nothing for code to call"),
    (("ball_save",), "its program has no ball save that a mode can start"),
    (BIG_KEYS, "a mode there starts from its own switches and ends with its ball, and lights the lamps it names"),
    (("start_on",), "a mode starts from its start switches, as the game's own ball starts are not seen"),
    (("panel",), "the game draws its display itself, so a mode cannot put a panel on it"),
    (("sound_start", "sound_shot", "sound_shot_every", "sound_complete", "sound_end", "sound_at"),
     "its program plays sounds only from the game's own code, so a mode cannot play one"),
)


def _pr_not_here(k, t):
    """Why a Spike 1 or Chicago Gaming game's modes (PAD-2162) cannot do *k*."""
    for keys, why in _PR_WHY:
        if k in keys:
            return "%s is not on %s: %s" % (k, t, why)
    return ("%s is not on %s: the mode's panel is drawn in dots on the game's DMD, with no pictures, video, fonts or "
            "colours" % (k, t))


def _not_here(k, port, v=""):
    """Why the title's runtime cannot do *k* (= *v*), or None."""
    if k not in keys_not_here(port):
        return None
    if k == "start_hold" and (v or "").strip().lower() != "yes":
        return None                               # "no" is every title's
    if k in LEVEL_KEYS and (v or "").strip().lower() in ("off", "yes", ""):
        return None                               # PAD-2130: asks for nothing
    if k == "game_modes" and (v or "").strip().lower() in ("ignore", ""):
        return None                               # PAD-2487: asks for nothing
    if k == "coop" and (v or "").strip().lower() in ("off", ""):
        return None                               # PAD-2137: asks for nothing
    if k in ("awards", "characters", "handicap_ball_save") and (v or "").strip().lower() in ("off", "no", ""):
        return None                               # PAD-2496: asks for nothing
    if k == "competition" and (v or "").strip().lower() in ("off", "no", ""):
        return None                               # PAD-2131: asks for nothing
    if k == "idle_pause" and (v or "").strip().lower() in ("off", "no", ""):
        return None                               # PAD-2164: asks for nothing
    if k == "quiet_hours" and (v or "").strip().lower() in ("off", "no", ""):
        return None                               # PAD-2488: asks for nothing
    if k == "captions" and (v or "").strip().lower() in ("off", "no", ""):
        return None                               # PAD-2489: asks for nothing
    if k == "practice" or k in PRACTICE_MENU_KEYS:    # PAD-2132, PAD-2372
        if (v or "").strip().lower() in ("off", "no", ""):
            return None
        title = port.get("title", "this game")
        if k in PRACTICE_MENU_KEYS and "practice" in port:   # PAD-2745
            return ("%s is not on %s: the practice list there is part of the app's settings page, which has one "
                    "fixed layout" % (k, title))
        if engine(port) == "padrules" and port.get("maker") == "s1m":   # parity: Transformers The Pin has segments only
            return "%s is not on %s: it has no display to pick a mode on" % (k, title)
        if engine(port) == "padrules":            # PAD-2513
            return _pr_not_here(k, port.get("title", "this game"))
        return ("practice is not on %s: its game has no menu of the app's to pick a mode on and no settings page "
                "for the practice rows" % port.get("title", "this game"))
    if k in ACCESS_KEYS:                          # PAD-2138
        if (v or "").split(",")[0].strip().lower() in ("off", "no", ""):
            return None
        if engine(port) == "padrules":            # PAD-2513
            return _pr_not_here(k, port.get("title", "this game"))
        return ("%s is not on %s: its inserts are one color each, it plays only its own sounds, and it has no settings "
                "page for the rows" % (k, port.get("title", "this game")))
    if k == "musicmode" and engine(port) not in ("pinheck", "padrules"):  # parity: the others pick it on the MUSIC MODE menu row
        return ("musicmode is for the pinHeck games only: %s picks its music mode on the MUSIC MODE row of the "
                "operator menu" % port.get("title", "this game"))
    if k == "online" and engine(port) == "pinheck":
        return ("online is not on %s: its game runs on a board with no network connection, so it has no score feed "
                "to send the counts with" % port.get("title", "this game"))
    t = port.get("title", "this game")
    if k == "attract_champions":                  # PAD-2136
        if (v or "").strip().lower() in ("on", ""):
            return None
        return "attract_champions is not on %s: a mode has no score table there to leave out of attract" % t
    if k in ATTRACT_KEYS:
        if engine(port) == "pinheck":
            return ("%s is not on %s: its screen is a dot-matrix display run by a chip of its own, and the game "
                    "has no files of yours to show, so your pictures and cards cannot go in its attract" % (k, t))
        return ("%s is not on %s: its screen is a separate player the game sends commands to, so your pictures "
                "and cards cannot go in its attract" % (k, t))
    if why_not(k, port):                          # PAD-2367
        return "%s is not on %s: %s" % (k, t, why_not(k, port))
    if engine(port) == "freewpc":                 # PAD-2032: Pinball Brothers (tools/padvm/pbmodes.h)
        return _pb_not_here(k, t)
    if engine(port) == "padrules":                # PAD-2162: Spike 1 and Chicago Gaming (tools/padvm/padrules.h)
        return _pr_not_here(k, t)
    if k == "video_mode":
        if engine(port) == "pinheck":
            return ("video_mode is not on %s: its screen is a dot-matrix display run by a chip of its own, which "
                    "plays the card's videos and lines of text, so a video mode cannot be drawn on it" % t)
        if port.get("screen") == "unity_player":
            return ("video_mode is not on %s: its screen is a separate player the game sends commands to, so a "
                    "video mode cannot be drawn on it" % t)
        if (port or {}).get("game") == "bonjovi":      # PAD-2516
            return "video_mode is not on %s: its boards fire coils by themselves, so the ball can't be held still" % t
        return "video_mode is not on %s: its runtime does not play video modes" % t
    if k == "start_hold":
        return ("start_hold is not on %s: holding its Start button does not play a game of a mode "
                "it can be given; start, start_on, start_after, start_score or start_combo can start "
                "it in the normal game" % t)
    if k == "in_place_of":
        if engine(port) in IN_PLACE_ENGINES:
            return ("in_place_of is not on %s: each of its modes starts itself in its own code, so ours cannot "
                    "start in its place; start_after starts a mode when one ends" % t)
        return ("in_place_of is not on %s: its runtime sees a game mode only once it runs, so ours cannot "
                "start in its place; start_after starts a mode when one ends" % t)
    if k == "penalty" and engine(port) in SPIKE2_ENGINES:
        return ("penalty is not on %s: its game's own score call only adds points, so a mode cannot take "
                "them away" % t)
    if k in SPIKE2_KEYS and engine(port) not in SPIKE2_ENGINES:
        return "%s is not on %s yet: its runtime does not run Spike 2's rules" % (k, t)
    if k == "start_after":
        return ("start_after is not on %s: the game has no modes of its own a mode could watch; "
                "start_on, start_score or start_combo can start it" % t)
    if k in PLACE_KEYS:                           # PAD-2367: pinHeck's Domino's and Rob Zombie
        return ("%s is not on %s: its display writes the panel as two centred lines of its own, so a mode can only "
                "pick panel = top, middle or bottom" % (k, t))
    if k in ("sound_channel", "music", "picture", "picture_at", "video", "video_at", "video_loop"):
        return ("%s is not on %s: a mode there plays the game's own sounds from its card and draws "
                "the game's own DMD text, with no files of its own" % (k, t))
    return ("%s is not on %s: its panel is the game's own text on the DMD, in the game's font "
            "and colour" % (k, t))


def token(name):
    """A lamp or coil name as a mode file writes it: one word (Evil Dead's "REAR MAGNET" is
    REAR_MAGNET, Beetlejuice's "RIGHT ORBIT ARROW" RIGHT_ORBIT_ARROW); the runtimes take either."""
    return "_".join((name or "").split())


def _known(port, key):
    return {token(n).lower(): token(n) for n in (port or {}).get(key) or ()}


def _coil(name, port, hold):
    known = _known(port, "coil_holds" if hold else "coils")
    if not port or not (port.get("coils") or ()):
        return None if port is None else "%s has no coils a mode may use" % port.get("title", "this game")
    if name.lower() in known:
        return None
    if hold and name.lower() in _known(port, "coils"):
        return ("%s is not one of %s's coils built to stay on (magnets, posts, diverters, the shaker, "
                "lights): %s" % (name, port.get("title", "this game"), ", ".join(sorted(known.values())) or "none"))
    return "%s is not one of %s's coils a mode may fire" % (name, port.get("title", "this game"))


#: screens that show the game's own pictures and videos and none of a mode's own -> why
NO_MEDIA_SCREENS = {
    "unity_player": "its Unity player shows the game's own by name only",
}
#: screens that take other files than their engine's.  The Big Lebowski (padmodes_dp.py, PAD-2358, PAD-2492): a
#: picture through pygame, a clip in the game's own format, which the app makes
SCREEN_MEDIA = {"dp_display_controller": {"picture_file": ("png",), "video_file": ("cdmd",)}}


def media_exts(port, kind):
    """The file endings this title's runtime plays for *kind* (sound_file, picture_file,
    video_file); () when it cannot show that at all (NO_MEDIA_SCREENS)."""
    if (port or {}).get("screen") in NO_MEDIA_SCREENS and kind in ("picture_file", "video_file"):
        return ()
    if engine(port or {}) == "pinheck":
        return ()
    own = SCREEN_MEDIA.get((port or {}).get("screen")) or {}
    if kind in own:
        return own[kind]
    return MEDIA.get(engine(port or {}), MEDIA["unity"]).get(kind, ())


def attract_exts(port):
    """{picture_file, video_file: endings} this title's runtime shows as an attract item (PAD-2136)."""
    return {k: media_exts(port, k) for k in ("picture_file", "video_file")} if port is not None else None


def names_by_comma(port):
    """The title's game modes may have spaces in their names, so a list of them has commas (PAD-2042)."""
    return engine(port or {}) in ("unity", "godot")


def mode_key(name):
    """A game mode's name as the runtimes compare it: case and spaces aside."""
    return "_".join((name or "").lower().split())


def game_mode_keys(port):
    return {mode_key(n) for k in ("game_modes", "mode_classes") for n in ((port or {}).get(k) or ())}


def all_names(v, port):
    """PAD-2367: start_all's names."""
    if names_by_comma(port):
        return [" ".join(p.split()) for p in (v or "").split(",") if p.strip()]
    return MJ._names(v)


def ball_problems(fn, m, port=None):
    """PAD-2367: a ball held or launched for nothing, or a launch the game does itself."""
    out = []
    if (m.get("auto_launch") or "").strip().lower() == "no" and engine(port or {}) == "pinheck":  # parity: the game's own ball queue fires the launch coil there
        out.append("%s: auto_launch = no: %s launches a mode's balls itself, so they cannot wait for the plunge" % (
            fn, (port or {}).get("title", "this game")))
    if m.get("auto_launch") and not m.get("multiball"):
        out.append("%s: auto_launch without a multiball line (it is ignored)" % fn)
    if (m.get("hold_ball") or "").strip().lower() == "yes" and not m.get("_blocks") \
            and not m.get("code"):
        out.append("%s: hold_ball = yes, but it has no blocks to let the ball go: it waits %d s" % (fn, MJ.HOLD_MAX_S))
    return out


def wizard_problems(fn, m, mode_dir, port):
    """PAD-2367: what start_all, its progress board and the setting rows need of the rest of a mode."""
    out = []
    names = [mode_key(n) for n in all_names(m.get("start_all", ""), port)]
    n = _int(m.get("start_all_count") or "")
    if m.get("start_all_count") and not names:
        out.append("%s: start_all_count without a start_all line (it is ignored)" % fn)
    elif n is not None and n > len(names):
        out.append("%s: start_all_count %d is more than the %d start_all names" % (fn, n, len(names)))
    lines = [l for l in (m.get("progress") or "").split("\n") if l.strip()]
    if lines and not names:
        out.append("%s: progress lines need a start_all line (a picture lights for each start_all mode played)" % fn)
    for ln in lines if names else ():
        w = MJ.progress_box(ln.split())[0]
        if mode_key(w[0]) not in names:
            out.append("%s: progress %s: not one of its start_all modes%s" % (
                fn, w[0], " (write a space in its name as _)" if names_by_comma(port) else ""))
    if not lines and any(m.get(k) for k in ("progress_at", "progress_seconds", "progress_picture")):
        out.append("%s: progress_at, progress_picture and progress_seconds need a progress line" % fn)
    for pic in board_pictures(m):
        if not os.path.isfile(os.path.join(mode_dir, pic)):
            out.append("%s: there is no picture %s in the mode folder" % (fn, pic))
    keys = [r["key"] for r in setting_rows(m)]
    for k in sorted({k for k in keys if keys.count(k) > 1}):
        out.append("%s: two setting lines have the key %s" % (fn, k))
    return out


def setting_rows(m):
    """PAD-2367: a checked mode's setting lines (title.cfg's too), as MJ.parse_setting reads them."""
    got = [MJ.parse_setting(l)[1] for l in (m.get("setting") or "").split("\n") if l.strip()]
    return [r for r in got if r]


def board_pictures(m):
    """PAD-2367: the files a mode's progress board shows."""
    out = [m[k] for k in ("progress_picture", "score_table_picture") if m.get(k)]
    if m.get("game_type") and m.get("game_type_picture"):      # title.cfg's
        out.append(m["game_type_picture"])
    for ln in (m.get("progress") or "").split("\n"):
        out += [w for w in MJ.progress_box(ln.split())[0][1:3] if w not in out]
    return out


def blocks_settings_problems(m):
    """PAD-2367: a block reads a setting its mode has no row for."""
    J, have, out = spk().jb(), {r["key"] for r in setting_rows(m)}, []

    def stmt(b, _path):
        for v in J._values({k: v for k, v in b.items() if k not in ("then", "else")}):
            k = str(v.get("key") or "").strip()
            if v.get("k") == "setting" and k and k not in have and k not in out:
                out.append(k)
    for s in J.flat(m["_blocks"])["scripts"]:
        J._walk(s["do"], stmt, [])
    return ["%s: its blocks read the setting %s, and the mode has no setting line with that key" % (m["file"], k)
            for k in out]


def check_value(kind, v, port):
    words = MJ._names(v)
    if kind in MJ.TIES.KINDS:                     # PAD-2493
        return MJ.TIES.check_value(kind, v, port)
    if kind == "game_sounds":                     # PAD-2367: the kinds the game's own channels tell apart
        p = MJ.check_value(kind, v)
        if p or port is None:
            return p
        got = [w.lower() for w in words]
        if engine(port) == "pinheck" and got not in (["all"], ["none"]):
            return "must be all or none: %s plays its speech and effects on one chip" % port.get("title", "this game")
        if ("fx" in got) != ("fanfare" in got) and (port.get("game") or "") not in SPLIT_SOUNDS:
            return "must name fx and fanfare together: %s plays both as one kind of sound" % port.get("title", "this game")
        return None
    if kind in ("hold_policy", "held_names"):     # PAD-2487
        return GH.problem(kind, v, port)
    if kind == "attract_item":                    # PAD-2136
        return MJ.parse_attract_item(v, attract_exts(port))[0]
    if kind == "attract_every":
        return MJ.check_value(kind, v)
    if kind == "musicmode":                       # PAD-2134
        return None if (v or "").strip() in [str(n) for n in range(1, 9)] else "must be a music mode, 1 to 8"
    if kind == "sound_or_file":
        if "." in v and v.rsplit(".", 1)[1].lower() in MJ.MEDIA_EXTS["sound_file"] + ("mp3",):
            return check_value("sound_file", v, port)
        return check_value("sound", v, port)
    if kind == "sound_by_mode":                   # PAD-2492
        return MJ.by_mode_value_problem(v, lambda k, s: check_value(k, s, port))
    if kind in ("sound_file", "picture_file", "video_file"):
        exts = media_exts(port, kind)
        what = {"sound_file": "sound", "picture_file": "picture", "video_file": "video"}[kind]
        if not exts and engine(port or {}) == "pinheck":
            return ("%s plays only the sounds on its own card, by their three-letter names (SFX/_F?/xxx.wav); "
                    "no %s file of a mode's own" % ((port or {}).get("title", "this game"), what))
        if not exts:
            return "%s's screen cannot show a %s of a mode's own (%s)" % (
                (port or {}).get("title", "this game"), what, NO_MEDIA_SCREENS[port["screen"]])
        if "/" in v or "\\" in v or "." not in v or v.rsplit(".", 1)[1].lower() not in exts:
            return "must be a %s file in the mode folder ending .%s" % (what, ", .".join(exts))
        return None
    if kind == "lamps":
        known = _known(port, "lamps")
        bad = [w for w in words if known and w.lower() not in known]
        return None if not bad else "not one of %s's lamps: %s" % (port.get("title", "this game"), " ".join(bad))
    if kind == "coil_pulse":      # <coil> [ms]
        if not 1 <= len(words) <= 2:
            return "must be <coil> [ms]"
        return (len(words) > 1 and MJ._int_in(words[1], 1, 255, "ms")) or _coil(words[0], port, False)
    if kind == "coil_hold":       # <coil> <ms> [power of 32]
        if not 2 <= len(words) <= 3:
            return "must be <coil> <ms> [power of 32]"
        return (MJ._int_in(words[1], 100, 5000, "ms") or (len(words) > 2 and MJ._int_in(words[2], 1, 16, "power"))
                or _coil(words[0], port, True))
    if kind == "events":
        p = MJ.check_value(kind, v, None)
        if p:
            return p
        can = (port or {}).get("start_events")
        bad = [t for t in MJ._names(v) if can is not None and t not in can]
        if bad:
            return "%s: %s's runtime cannot see that event (it can: %s)" % (
                " ".join(bad), port.get("title", "this game"), ", ".join(can) or "none")
        return None
    if kind == "sound_at":        # <seconds left> <sound> (PAD-1508), the sound as this title takes one
        parts = v.split(None, 1)
        if len(parts) < 2 or not MJ._INT.match(parts[0]):
            return "must be <seconds left> <sound>"
        return MJ._int_in(parts[0], 1, 600, "seconds left") or check_value("sound_or_file", parts[1].strip(), port)
    if kind == "in_place" and port is not None and engine(port) != "proc":
        # PAD-2042: the Unity and Godot titles' game modes may have spaces in their names (CUTLER MULTIBALL): the
        # names go between commas, and the runtimes compare them case and spacing aside
        key = lambda s: "_".join(s.lower().split())
        known = set(key(n) for k in ("game_modes", "mode_classes") for n in (port.get(k) or ()))
        parts = [p.strip() for p in v.split(",") if p.strip()]
        if not parts or any(p.lower() == "any" for p in parts):
            return "must name the game's modes (any is start_after's)"
        bad = [p for p in parts if known and key(p) not in known and any(key(w) not in known for w in p.split())]
        if bad:
            return "not a game mode of %s: %s" % (port.get("title", "this game"), ", ".join(bad))
        never = [(p, (port.get("place_never") or {}).get(key(p))            # PAD-2156: a port's own list (BoF)
                  or IN_PLACE_NEVER.get(port.get("framework"), {}).get(key(p))) for p in parts]
        never = [(p, why) for p, why in never if why]
        return None if not never else "nothing can take the place of %s's %s: %s" % (
            port.get("title", "this game"), never[0][0], never[0][1])
    if kind == "played":                          # PAD-2367: start_all
        names = all_names(v, port)
        if not names:
            return "must name the game's modes"
        if len(names) > MJ.MAX_ALL:
            return "names %d; the runtime takes %d" % (len(names), MJ.MAX_ALL)
        bad = [n for n in names if port is not None and mode_key(n) not in game_mode_keys(port)]
        return None if not bad else "not a game mode of %s: %s%s" % (
            port.get("title", "this game"), ", ".join(bad),
            " (put a comma between two names)" if names_by_comma(port) and any(" " in n for n in bad) else "")
    if kind == "progress":                        # PAD-2367: <game mode> <picture> [<unlit picture>] [x y w h]
        words, at = MJ.progress_box(words)
        p = MJ.check_value("box", at) if at is not None else None
        if p:
            return "its box " + p
        if not 2 <= len(words) <= 3:
            return "must be <game mode> <picture> [<unlit picture>] [x y w h]"
        return next((p for p in (check_value("picture_file", w, port) for w in words[1:]) if p), None)
    if kind == "sound":
        known = set(port.get("sounds") or ()) if port else set()
        if known and v not in known:
            return "not one of %s's sounds (its callouts): %s" % (port.get("title", "this game"), v)
        return None
    return MJ.check_value(kind, v, port)


#: keys a Unity-player screen (Alice Cooper's: the game's own text over TCP, one font, no boxes)
#: cannot show
UNITY_SCREEN_NOT = ("font_title", "font_value", "font_timer", "panel_color")


def not_on_screen(k, port, v=""):
    """Why *k* (= *v*) cannot show on this title's screen, or None."""
    if (port or {}).get("screen") != "unity_player":
        return None
    h = (v or "").strip().lstrip("#")
    if k.endswith("_color") and k not in UNITY_SCREEN_NOT and len(h) == 8 and h[6:].lower() != "ff":
        return ("%s: %s's Unity player draws its text solid, so it cannot be see-through; give the "
                "colour without its last two digits (%s)" % (k, port.get("title", "this game"), h[:6]))
    if k in UNITY_SCREEN_NOT:
        what = "font" if k.startswith("font_") else "box colour"
        return ("%s: %s's screen is its Unity player, which draws the game's own text in its one font, "
                "with no box behind it, so a %s cannot be set there; take the line out" % (
                    k, port.get("title", "this game"), what))
    return None


# ============================================================================ .stock (PAD-2155, PAD-2368)
#: the .stock keys of every engine here (padmodes_proc.load_stock, PadStock.cs ...); JJP's other two need its
#: engine's own hooks.  A P-ROC game takes all of them on all its modes; any other game's port says in "stock"
#: which mode takes which: {"modes": {name: {"points": true, "shots_off": [switches] or "*"}}}, or {"why": reason}
STOCK_KEYS = ("mode", "points", "points_x", "shots_off")
STOCK_JJP_ONLY = ("seconds", "shots_add")
MAX_STOCK = 32
#: the machine's own switches, never offered in shots_off (the stockscan.py scripts leave them out of the ports
#: too): a mode that lost one could strand a ball or shut the operator out
STOCK_NEVER = re.compile(r"trough|coin|door|interlock|tilt|slam|eos|shooter|flipper|start|button|menu|dummy|"
                         r"switch_\d|^(up|down|enter|exit|escape|volume.*)$", re.I)


def stock_files(mode_dir, port):
    """The folder's .stock files, on every engine: check_stock says which ones this game can't use."""
    if not os.path.isdir(mode_dir):
        return []
    return sorted(f for f in os.listdir(mode_dir) if f.endswith(".stock"))


def stock_wraps(mode_dir, port):
    """{mode: [declarations]}: the functions pad_stock.gd wraps in each mode a .stock file scores anew."""
    out, can = {}, (port.get("stock") or {}).get("modes") or {}
    for fn in stock_files(mode_dir, port):
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            mode = dict((k, v.strip()) for _n, k, v in MJ.parse_cfg(f.read())).get("mode")
        if mode in can:
            out[mode] = can[mode].get("points") or []
    return out


def stock_points(mode_dir, port):
    """[(mode, points or None, points_x or None)] of the folder's .stock files; [] with an ``off`` file in it."""
    out, can = [], (port.get("stock") or {}).get("modes") or {}
    if not mode_dir or os.path.exists(os.path.join(mode_dir, "off")):
        return out
    for fn in stock_files(mode_dir, port):
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            row = {k: v.strip() for _n, k, v in MJ.parse_cfg(f.read())}
        if row.get("mode") not in can:
            continue
        if "points" in row:
            out.append((row["mode"], int(re.sub(r"[,_]", "", row["points"])), None))
        elif "points_x" in row:
            out.append((row["mode"], None, float(row["points_x"])))
    return out


def _some(names, near):
    """A few of *names* for a message: the ones closest to *near* first."""
    close = difflib.get_close_matches(near.lower(), [n.lower() for n in names], 4, 0.5)
    order = sorted(names, key=lambda n: (close.index(n.lower()) if n.lower() in close else len(close), n.lower()))
    return ", ".join(order[:12]) + (", ..." if len(order) > 12 else "")


def _stock_cannot(fn, seen, takes, sws, title):
    """[problem] for what *takes* (a port's entry of the mode) leaves out; None: the mode takes everything."""
    if takes is None:
        return []
    out, mode = [], seen["mode"][1]
    for k in ("points", "points_x"):
        if k in seen and not takes.get("points"):
            out.append("%s:%d: %s: %s makes no awards of its own on %s; take the line out" % (
                fn, seen[k][0], k, mode, title))
    if "shots_off" in seen:
        n, v = seen["shots_off"]
        mine = takes.get("shots_off") or []
        for w in v.replace(",", " ").split():
            if mine == "*":
                if w in sws and STOCK_NEVER.search(w):
                    out.append("%s:%d: shots_off: %s is one of the machine's own switches, not a shot" % (fn, n, w))
            elif (not sws or w in sws) and w not in mine:
                out.append("%s:%d: shots_off: %s does not use %s (%s)" % (
                    fn, n, mode, w, "it uses " + _some(mine, w) if mine else "PAD can't take a switch away from it"))
    return out


def check_stock(mode_dir, port):
    """[problem] in the folder's .stock files, as the game's runtime reads them."""
    port = port or {}
    files = stock_files(mode_dir, port)
    out = []
    can = None                                           # None: every mode takes every key (P-ROC, or no port)
    if port and engine(port) != "proc":
        can = (port.get("stock") or {}).get("modes")
        if not can:
            why = (port.get("stock") or {}).get("why") or "PAD can't change this game's own modes yet"
            return ["%s: not used on %s: %s. Take the file out" % (fn, port.get("title", "this game"), why)
                    for fn in files]
    if len(files) > MAX_STOCK:
        out.append("%d .stock files: the runtime takes %d" % (len(files), MAX_STOCK))
    classes = set(can or port.get("game_modes") or ())
    sws = set(port.get("switches") or ())
    title = port.get("title", "this game")
    first = {}
    for fn in files:
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            rows = MJ.parse_cfg(f.read())
        seen = {}
        for n, k, v in rows:
            if k in STOCK_JJP_ONLY:
                out.append("%s:%d: %s works on Jersey Jack games only; take the line out" % (fn, n, k))
            elif k not in STOCK_KEYS:
                out.append("%s:%d: %s is not a .stock key (%s)" % (fn, n, k, ", ".join(STOCK_KEYS)))
            else:
                seen[k] = (n, v.strip())
        if "mode" not in seen:
            out.append("%s: no mode = line: name one of the game's modes" % fn)
        elif classes and seen["mode"][1] not in classes:
            out.append("%s:%d: %s is not one of %s's modes (%s)" % (fn, seen["mode"][0], seen["mode"][1], title,
                                                                 _some(classes, seen["mode"][1])))
        elif seen["mode"][1] in first:
            out.append("%s:%d: %s already changes %s; put both in one file" % (
                fn, seen["mode"][0], first[seen["mode"][1]], seen["mode"][1]))
        else:
            first[seen["mode"][1]] = fn
            out.extend(_stock_cannot(fn, seen, (can or {}).get(seen["mode"][1]), sws, title))
        if "points" in seen:
            n, v = seen["points"]
            if not v.replace(",", "").replace("_", "").isdigit() or int(v.replace(",", "").replace("_", "")) <= 0:
                out.append("%s:%d: points must be a whole number above 0" % (fn, n))
            else:
                most = (port.get("stock") or {}).get("points_max")
                if most and int(v.replace(",", "").replace("_", "")) > most:
                    out.append("%s:%d: points: the most is %d on %s" % (fn, n, most, title))
        if "points_x" in seen:
            n, v = seen["points_x"]
            try:
                if float(v) <= 0:
                    raise ValueError
            except ValueError:
                out.append("%s:%d: points_x must be a number above 0 (2, 1.5, 0.5)" % (fn, n))
            else:
                most = (port.get("stock") or {}).get("points_x_max")
                if most and float(v) > most:
                    out.append("%s:%d: points_x: the most is %d on %s" % (fn, n, most, title))
        if "shots_off" in seen:
            n, v = seen["shots_off"]
            for w in v.replace(",", " ").split():
                if sws and w not in sws:
                    out.append("%s:%d: shots_off: %s is not one of %s's switches" % (fn, n, w, title))
        if "mode" in seen and not any(k in seen for k in ("points", "points_x", "shots_off")):
            out.append("%s: changes nothing: give points, points_x or shots_off" % fn)
    return out


def check_modes(mode_dir, port=None, blocks=True):
    """-> (modes, problems), as the runtime will read the folder.  ``blocks=False``: leave the modes made of blocks
    to the caller (PB checks them with its own compiler, PAD-2035)."""
    problems, modes = [], []
    if not os.path.isdir(mode_dir):
        raise Refused("%s is not a folder" % mode_dir)
    title_name = (port or {}).get("title", "this game")
    title, attract, menu_rows = {}, [], 0
    tpath = os.path.join(mode_dir, "title.cfg")
    if os.path.isfile(tpath):
        with open(tpath, encoding="utf-8", errors="replace") as f:
            for n, k, v in MJ.parse_cfg(f.read()):
                kind = TITLE_KEYS.get(k) or KEYS.get(k)
                if _not_here(k, port, v):
                    problems.append("title.cfg:%d: %s" % (n, _not_here(k, port, v)))
                    continue
                if k == "saved":                         # PAD-2133
                    problems.append("title.cfg:%d: the build turns on the Saved Progress row itself when a mode "
                                    "keeps a saved variable; take the line out" % n)
                    continue
                if k in BUILD_TITLE_KEYS:
                    problems.append("title.cfg:%d: %s is the game's own (its port report says it); take "
                                    "the line out" % (n, k))
                    continue
                if kind is None:
                    problems.append("title.cfg:%d: %s" % (n, _unknown(k, port)))
                    continue
                if not_on_screen(k, port, v):
                    problems.append("title.cfg:%d: %s" % (n, not_on_screen(k, port, v)))
                    continue
                p = check_value(kind, v, port)
                if p:
                    problems.append("title.cfg:%d: %s %s" % (n, k, p))
                if k == "attract_item":               # PAD-2136: a line an item, in order
                    attract.append((n, v))
                    if len(attract) == MJ.ATTRACT_MAX_ITEMS + 1:
                        problems.append("title.cfg:%d: more than %d attract_item lines; the runtime takes %d"
                                        % (n, MJ.ATTRACT_MAX_ITEMS, MJ.ATTRACT_MAX_ITEMS))
                    continue
                if k == "practice_row":               # PAD-2372: a line a line of the menu
                    menu_rows += 1
                    if menu_rows == MJ.PRACTICE_ROWS_MAX + 1:
                        problems.append("title.cfg:%d: more than %d practice_row lines; the runtime takes %d"
                                        % (n, MJ.PRACTICE_ROWS_MAX, MJ.PRACTICE_ROWS_MAX))
                    continue
                title[k] = title[k] + "\n" + v if k in ("setting", "shot_lamp") and title.get(k) else v     # PAD-2367
    problems.extend(MJ.attract_file_problems(mode_dir, attract, attract_exts(port)))
    files = sorted(f for f in os.listdir(mode_dir) if f.endswith(".mode"))
    stocks = stock_files(mode_dir, port)                 # PAD-2155: the game's own modes, changed
    problems.extend(check_stock(mode_dir, port))
    if not files and not stocks and not attract and not MJ.access_on(mode_dir) \
            and not MJ.folder_play_alone(mode_dir, port) and not any(os.path.isfile(os.path.join(mode_dir, n))   # PAD-2101 / PAD-2135 / PAD-2139:
                                            for n in (FEED_CFG, BUTTONS_CFG, CLIPS_CFG, LIGHTS_FILE, SOUNDS_CFG, MJ.THEMES_CFG)):   # each goes without a mode
        problems.append("no .mode files in %s" % mode_dir)
    if len(files) > MAX_MODES:
        problems.append("%d modes: the runtime takes %d" % (len(files), MAX_MODES))
    rnd = int((port or {}).get("points_round") or 0)
    for fn in files:
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            rows = MJ.parse_cfg(f.read())
        m = dict(title)
        for n, k, v in rows:
            if k in TITLE_KEYS:
                problems.append("%s:%d: %s belongs in title.cfg" % (fn, n, k))
                continue
            kind = KEYS.get(k)
            if kind is None:
                problems.append("%s:%d: %s" % (fn, n, _unknown(k, port)))
                continue
            why = _not_here(k, port, v) or not_on_screen(k, port, v)
            if why:
                problems.append("%s:%d: %s" % (fn, n, why))
                continue
            if kind == "video_mode":                  # PAD-1675: the built files are checked below
                if not re.match(r"^[a-z][a-z0-9_]{0,59}$", v):
                    problems.append("%s:%d: video_mode %s: a video mode's name is lower case letters, digits and _" % (fn, n, v))
                m[k] = v
                continue
            p = check_value(kind, v, port)
            if p:
                problems.append("%s:%d: %s %s" % (fn, n, k, p))
            if k in REPEATABLE and m.get(k):          # every line, newline-joined (PAD-1508)
                if m[k].count("\n") + 1 >= REPEATABLE[k]:
                    problems.append("%s:%d: more than %d %s lines; the runtime takes %d" % (
                        fn, n, REPEATABLE[k], k, REPEATABLE[k]))
                else:
                    m[k] = m[k] + "\n" + v
                continue
            m[k] = v
        m["file"] = fn
        problems.extend(MJ.spike2_rule_problems(fn, m, mode_dir))
        problems.extend(MJ.TIES.problems(fn, m, port))                               # PAD-2493
        m.setdefault("name", fn[:-5])
        if blocks:                                     # PB's checker runs its own blocks checks (PAD-2035)
            blocks_check(mode_dir, port, m, problems)  # PAD-2039
        problems.extend(wizard_problems(fn, m, mode_dir, port))                      # PAD-2367
        code_check(mode_dir, port, m, problems)                                      # PAD-2495
        if blocks:
            problems.extend(ball_problems(fn, m, port))
        if not any(m.get(k) for k in MJ.START_RULES) and (m.get("start_hold") or "").lower() != "yes" \
                and not (m.get("_blocks") and spk().starts_itself(m["_blocks"])) \
                and not (m.get("_code") is not None and CM.starts_itself(m["_code"], CM.lang(engine(port)))):
            problems.append("%s: no start rule (start, start_on, start_after, start_score or start_combo%s): "
                            "the mode would never start" % (fn, "" if "start_all" in keys_not_here(port)
                                                            else ", or start_all"))
        if m.get("start_combo") and len(MJ._names(m["start_combo"])) < 2:
            problems.append("%s: start_combo needs two switches or more" % fn)
        v = _int(m.get("start_score") or "")
        if v is not None and v <= 0:
            problems.append("%s: start_score must be above 0" % fn)
        for k, lo, hi in (("score_table_every", 5, 3600), ("score_table_seconds", 2, 60)):       # PAD-2367
            v = _int(m.get(k) or "")
            if v is not None and not lo <= v <= hi:
                problems.append("%s: %s must be %d-%d seconds" % (fn, k, lo, hi))
        v = _int(m.get("combo_seconds") or "")
        lo = 0 if engine(port) in SPIKE2_ENGINES else 1        # PAD-1508: 0 = no time limit
        if v is not None and not lo <= v <= 60:
            problems.append("%s: combo_seconds must be %d-60%s" % (fn, lo, " (0: no time limit)" if lo == 0 else ""))
        for k in MEDIA_KEYS:
            v = m.get(k, "")
            if v and "." in v and "/" not in v and (k in ("music", "picture", "video", "video_end") or
                                                   v.rsplit(".", 1)[1].lower() in ("ogg", "wav", "mp3")) \
                    and not os.path.isfile(os.path.join(mode_dir, v)):
                problems.append("%s: %s = %s, but there is no %s in the mode folder" % (fn, k, v, v))
        v = _int(m.get("lamp_blink") or "")
        if v is not None and not 0 <= v <= 10:
            problems.append("%s: lamp_blink must be 0-10 flashes a second" % fn)
        if m.get("multiball_on") and not m.get("multiball"):
            problems.append("%s: multiball_on without a multiball line (it is ignored)" % fn)
        balls = (port or {}).get("balls")
        mbw = MJ._names(m.get("multiball") or "")
        if balls and mbw and mbw[0].isdigit() and int(mbw[0]) > balls:
            problems.append("%s: multiball %s: %s has %d balls" % (fn, mbw[0], title_name, balls))
        if m.get("coil_hold") and title.get("coil_holds") != "on":
            problems.append("%s: coil_hold is off on this title until title.cfg says coil_holds = on "
                            "(after a look at it on the machine)" % fn)
        if engine(port) == "pinheck":
            tp = ph().title_problem(m.get("title") or m.get("name"), port.get("prg"))
            if tp:
                problems.append("%s: title %s" % (fn, tp))
        if m.get("video_mode"):                         # PAD-1675: what the runtime reads is there
            problems.extend("%s: %s" % (fn, p) for p in video_problems(mode_dir, m["video_mode"], port))
            never = set((port or {}).get("video_mode_never") or ())     # PAD-2358: Dune's sand trap
            for s in MJ._names(m.get("start") or "") + MJ._names(m.get("start_combo") or ""):
                if s in never:
                    problems.append("%s: %s cannot start a video mode: the game's coils wait while one plays, and "
                                    "that part of the playfield needs its own to let the ball go" % (fn, s))
        complete = _int(m.get("complete") or "0") or 0
        if complete > 0 and not m.get("shots"):
            problems.append("%s: complete = %s but no shots = (nothing can score it)" % (fn, m["complete"]))
        for k in ("points", "complete_points"):
            v = _int(m.get(k) or "")
            if rnd and v and v % rnd:
                got = (-(-v // rnd) if (port or {}).get("points_round_up") else int(round(v / float(rnd)))) * rnd
                problems.append("%s: %s = %s: %s rounds every award %sto %d, so it would score %s" % (
                    fn, k, m[k], title_name, "up " if (port or {}).get("points_round_up") else "", rnd,
                    format(got, ",")))
        for k in ("seconds", "start_count", "complete"):
            v = _int(m.get(k) or "")
            if v is not None and v < 0:
                problems.append("%s: %s must not be below 0" % (fn, k))
        modes.append(m)
    asked_by_others(modes, problems, port)
    problems.extend(MJ.start_needs_problems(modes))
    problems.extend(MJ.inside_problems(modes))
    problems.extend(MJ.game_type_problems(modes))  # PAD-2367
    if engine(port) in ("pinheck", "padrules"):         # PAD-2130/2162: the build works the levels out
        for m in modes:
            m["_title"] = title
    return modes, problems


# ============================================================================ PAD-2039: modes made of blocks
_SPK = []


def spk():
    """spkblocks.py (the blocks compiler and checks) as a module."""
    if not _SPK:
        spec = importlib.util.spec_from_file_location("pad_spkblocks", os.path.join(HERE, "spkblocks.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SPK.append(mod)
    return _SPK[0]


def blocks_path(mode_dir, fn):
    """The blocks program beside a .mode file (``1_spin.mode`` -> ``1_spin.blocks.json``)."""
    return os.path.join(mode_dir, os.path.splitext(fn)[0] + ".blocks.json")


def blocks_names(port, mode_dir=None):
    """The names a program may use on this game, as the Jersey Jack checks take them."""
    files = None
    if mode_dir and os.path.isdir(mode_dir):
        files = sorted(f for f in os.listdir(mode_dir) if os.path.isfile(os.path.join(mode_dir, f)))
    port = port or {}
    if engine(port) == "freewpc":                    # PAD-2495: a Pinball Brothers port lists them by number
        return {"switches": list(port.get("switch_ids") or ()), "lamps": list(port.get("lamp_ids") or ()),
                "sound": list(port.get("sound_ids") or ()), "coil_pulse": list(port.get("coil_ids") or ()), "files": files,
                "modes": sorted(f[:-5] for f in files if f.endswith(".mode")) if files is not None else None}
    return {"switches": list(port.get("switches") or ()), "lamps": [token(n) for n in port.get("lamps") or ()],
            "sound": list(port.get("sounds") or ()),
            "coil_pulse": [token(n) for n in list(port.get("coils") or ()) + list(port.get("coil_holds") or ())],
            "files": files,
            "modes": sorted(f[:-5] for f in files if f.endswith(".mode")) if files is not None else None}


def blocks_check(mode_dir, port, m, problems):
    """A mode made of blocks gets its program (``m["_blocks"]``) and its checks."""
    p = blocks_path(mode_dir, m.get("file") or "")
    if not m.get("file") or not os.path.isfile(p):
        return
    if (port or {}).get("engine") == "freewpc":     # PAD-2041: a Pinball Brothers game: mkpbmodes checks its blocks
        return
    B = spk()
    try:
        prog = B.jb().load(p)
    except (OSError, ValueError) as e:
        problems.append("%s: its blocks cannot be read (%s)" % (os.path.basename(p), e))
        return
    m["_blocks"] = prog
    problems.extend("%s: %s" % (m["file"], x) for x in B.problems(prog, blocks_names(port, mode_dir), port))
    problems.extend(blocks_settings_problems(m))                 # PAD-2367


def code_check(mode_dir, port, m, problems):
    """PAD-2495: a mode with code of its own gets its source (``m["_code"]``) and its checks."""
    lg = CM.lang(engine(port))
    if not m.get("code") or lg is None:
        return
    if m.get("_blocks") or os.path.isfile(blocks_path(mode_dir, m["file"])):
        problems.append("%s: it has blocks and code = %s; a mode is made of one of them" % (m["file"], m["code"]))
        return
    m["_code"] = CM.source(mode_dir, m["code"], lg)
    problems.extend(CM.problems(mode_dir, m["file"], m["code"], lg, blocks_names(port, mode_dir),
                                (port or {}).get("title", "this game")))


def asked_by_others(modes, problems, port=None):
    """PAD-2240: a mode another of the modes' blocks (PAD-2495: or code) starts needs no start rule of its own."""
    asked = {s for m in modes if m.get("_blocks") for s in spk().modes_started(m["_blocks"])}
    asked |= {s for m in modes if m.get("_code") for s in CM.used(m["_code"], CM.lang(engine(port))).get("modes", ())}
    problems[:] = [x for x in problems if not any(x.startswith("%s.mode: no start rule" % s) for s in asked)]


def _unknown(k, port=None):
    if k in JJP_ONLY:
        return "%s is not on %s: %s" % (k, (port or {}).get("title", "this game"), JJP_ONLY[k])
    return "unknown key %s" % k


def start_text(m):
    return MJ.start_text(m)


# ============================================================================ stage and build
def title_cfg_text(mode_dir, port, modes=()):
    """The staged title.cfg: the person's, plus what the runtime needs from the port report (and, PAD-2133, from
    *modes*: ``saved = 1`` puts the Saved Progress row on the settings page)."""
    text = ""
    p = os.path.join(mode_dir, "title.cfg")
    if os.path.isfile(p):
        with open(p, encoding="utf-8", errors="replace") as f:
            text = "".join(l for l in f.read().splitlines(True)
                           if not re.match(r"\s*(%s)\s*=" % "|".join(BUILD_TITLE_KEYS), l))
        if text and not text.endswith("\n"):
            text += "\n"
    text += "# written by mkspkmodes.py from the port report\npoints_scale = %d\n" % int(port.get("points_scale") or 1)
    if port.get("game"):        # the input trace's title and version (PAD-1806)
        text += "trace_game = %s\ntrace_version = %s\n" % (port["game"], port.get("version", ""))
        if port.get("maker") in TRACE_MAKERS:       # PAD-2376: whose rig replays it
            text += "trace_maker = %s\n" % port["maker"]
    text += "".join("%s\n" % l for l in saved_lines(modes, port))       # PAD-2133
    btn = spk().menu_buttons(port) if re.search(r"(?m)^\s*characters\s*=\s*(on|yes)", text) else None
    if btn:
        text += "character_buttons = %s\n" % " ".join(btn)             # PAD-2496: left, right, the one that picks
    if hud_at(port):
        text += "hud_at = %s\n" % hud_at(port)                          # PAD-2367
    text += "".join("%s\n" % l for l in GH.cfg_lines(port))             # PAD-2487
    if re.search(r"(?m)^\s*practice\s*=\s*(on|yes)", text):
        text += "".join("%s\n" % l for l in PG.cfg_lines(port))         # PAD-2747: the game's own modes on its menu
    return text


def saved_lines(modes, port):
    """PAD-2133: ``saved = 1`` (the settings page's Saved Progress row, Keep / Clear) when a mode keeps a variable
    on the machine; none on pinHeck, which has no settings page and no storage."""
    if engine(port) not in spk().SAVED_ENGINES:          # parity: pinHeck's board has no file system or page
        return []
    return ["saved = 1"] if any(m.get("_blocks") and spk().uses_saved(m["_blocks"]) or
                                  m.get("_code") and CM.uses_saved(m["_code"], CM.lang(engine(port)))
                                  for m in modes or ()) else []


def video_files(mode_dir, slug):
    """PAD-1675: the built files a video mode plays from (its .vmcfg, .vmpack and what the .vmcfg names), by name."""
    out = [slug + ".vmcfg", slug + ".vmpack"]
    try:
        with open(os.path.join(mode_dir, slug + ".vmcfg"), encoding="utf-8") as f:
            for line in f:
                w = line.split()
                if len(w) >= 3 and w[0] in ("pic", "clip"):
                    out.append(w[2])
                elif len(w) >= 4 and w[0] == "sound":
                    out.append(w[3])
    except OSError:
        pass
    return out


def native_video_files(mode_dir, slug):
    """PAD-2492: what a title whose screen is apiav's draws the video mode from, in ``pad/vm`` (padvm_pbio.so, loaded
    into apiav, reads that folder): the .vmcfg marked as one a mode starts, the pack and the pictures."""
    with open(os.path.join(mode_dir, slug + ".vmcfg"), encoding="utf-8") as f:
        cfg = f.read().rstrip("\n") + "\nby mode\ndraw native\n"
    out = [("vm/%s.vmcfg" % slug, cfg.encode("utf-8"), 0o644)]
    for n in video_files(mode_dir, slug)[1:]:
        if n.endswith((".vmpack", ".rgba")):
            out.append(("vm/" + n, os.path.join(mode_dir, n), 0o644))
    return out


def video_problems(mode_dir, slug, port=None):
    """PAD-1675: why video mode *slug* cannot play from *mode_dir* (its files not built), or []."""
    if not os.path.isfile(os.path.join(mode_dir, slug + ".vmcfg")) or not os.path.isfile(os.path.join(mode_dir, slug + ".vmpack")):
        return ["video_mode %s is not built (the app builds it when it checks the modes; the Video modes tab makes "
                "it)" % slug]
    gone = [n for n in video_files(mode_dir, slug) if not os.path.isfile(os.path.join(mode_dir, n))]
    if gone:
        return ["video_mode %s: %s missing from the mode folder (build it again)" % (slug, ", ".join(gone[:4]))]
    lib = LIBPADVM_PB if engine(port or {}) == "freewpc" or (port or {}).get("screen") == "apiav" else LIBPADVM
    if not os.path.isfile(lib):
        return ["video_mode %s: the engine library is not built (%s)" % (slug, lib)]
    return []


#: the Network tab's Score feed (PAD-2101, pinball_decryptor/plugins/mode_feed.py): the runtime posts each game's
#: scores to the owner's server
FEED_CFG = "scorefeed.cfg"
BUTTONS_CFG = "buttons.cfg"        # PAD-2373: the remote buttons' switches (core/remote_buttons.py writes it)
LIGHTS_FILE = "lights.show"                    # PAD-2139: the light shows (pinball_decryptor/plugins/maker_lights.py)
#: PAD-2135: random clips (pinball_decryptor/plugins/mode_clips.py): clips.cfg and the extra clips in clips/
CLIPS_CFG = "clips.cfg"
CLIPS_DIR = "clips"
#: PAD-2134: music modes and sounds (pinball_decryptor/plugins/mode_sounds.py): sounds.cfg and the files in sounds/
SOUNDS_CFG = "sounds.cfg"
SOUNDS_DIR = "sounds"


def sound_files(mode_dir):
    """[(path in the mode folder, file)]: the music modes' and sounds' files the runtime reads beside the modes."""
    if not os.path.isfile(os.path.join(mode_dir, SOUNDS_CFG)):
        return []
    out = [(SOUNDS_CFG, os.path.join(mode_dir, SOUNDS_CFG))]
    d = os.path.join(mode_dir, SOUNDS_DIR)
    if os.path.isdir(d):
        out += [(SOUNDS_DIR + "/" + fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, fn))]
    return out


def theme_files(mode_dir):
    """[(path in the mode folder, file)]: the themes the runtime reads beside the modes (PAD-2497)."""
    return MJ.theme_files(mode_dir)


#: PAD-2497: starts an apiav title's screen program on the saved theme's pictures and clips
AVTHEME = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "proc_modes",
                       "avtheme.sh")


def clip_files(mode_dir):
    """[(path in the mode folder, file)]: the random clips the runtime reads beside the modes."""
    if not os.path.isfile(os.path.join(mode_dir, CLIPS_CFG)):
        return []
    out = [(CLIPS_CFG, os.path.join(mode_dir, CLIPS_CFG))]
    d = os.path.join(mode_dir, CLIPS_DIR)
    if os.path.isdir(d):
        out += [(CLIPS_DIR + "/" + fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, fn))]
    return out


def _watched(watch, m, port):
    """PAD-2392: the name mode *m* is watched by, noted in *watch* (Try it's, else None -> None)."""
    if watch is None:
        return None
    if not spk().watch_fits(m["_blocks"], port):
        watch.left_out.append(m.get("name") or m["file"])
        return None
    return watch.add(m["file"], spk().watch_names(m["_blocks"]))


def mode_file(mode_dir, m, port):
    """A mode file as it goes on the game: the person's own file, or (PAD-2493) its text with light_shots and
    the list it is picked from written out."""
    path = os.path.join(mode_dir, m["file"])
    if not MJ.TIES.parse_light_shots(m.get("light_shots"))[1] and not MJ.TIES.is_select(m):
        return path
    with open(path, encoding="utf-8", errors="replace") as f:
        return MJ.TIES.staged_text(f.read(), m, port, spk().menu_buttons(port)).encode("utf-8")


def pad_files(mode_dir, port, watch=None):
    """[(path in pad/, bytes or a file path, mode)] - the update's pad/ folder. *watch*: Try it's
    core.block_watch.Watched, for blocks that say when they run (PAD-2392)."""
    modes, problems = check_modes(mode_dir, port)
    if problems:
        raise Refused("the modes have problems:\n  " + "\n  ".join(problems))
    rt = runtime_files(port)
    if engine(port) == "godot":
        # the engine as a GDExtension: a video mode's (PAD-1675), and always the health counts' (PAD-1796)
        out = [("pad_modes.gd", rt[0], 0o644),
               ("padvm_gd.so", os.path.join(GODOT, "prebuilt", "padvm_gd.so"), 0o755),
               ("padvm.gdextension", os.path.join(GODOT, "prebuilt", "padvm.gdextension"), 0o644)]
        if any(m.get("video_mode") for m in modes):    # PAD-1675: the play
            out.append(("pad_video.gd", os.path.join(GODOT, "pad_video.gd"), 0o644))
        # PAD-2039: the blocks interpreter, loaded beside a .blk; PAD-2493: its menu is also the list modes are picked from
        # and co-op's characters (PAD-2496)
        if any(m.get("_blocks") or m.get("code") or MJ.TIES.is_select(m) for m in modes) \
                or "\ncharacter_buttons = " in title_cfg_text(mode_dir, port, modes):
            out.append(("pad_blocks.gd", os.path.join(GODOT, "pad_blocks.gd"), 0o644))
        if any(m.get("code") for m in modes):          # PAD-2495: a mode's own code, over the blocks' player
            out.append(("pad_code.gd", os.path.join(GODOT, "pad_code.gd"), 0o644))
        if os.path.isfile(os.path.join(mode_dir, LIGHTS_FILE)):      # PAD-2358: light shows
            out.append(("lightshow.gd", os.path.join(GODOT, "lightshow.gd"), 0o644))
        if GH.offered(port):                           # PAD-2487: the game's own modes held off
            out.append(("pad_hold.gd", os.path.join(GODOT, "pad_hold.gd"), 0o644))
        if "\npractice_game = " in title_cfg_text(mode_dir, port, modes):      # PAD-2747: its own modes to practise
            out.append(("pad_own.gd", os.path.join(GODOT, "pad_own.gd"), 0o644))
        if os.path.isfile(os.path.join(mode_dir, FEED_CFG)):      # PAD-2529: room lights, whose lines are in that file
            out += [("pad_lights.gd", os.path.join(GODOT, "pad_lights.gd"), 0o644),
                    ("pad_chat.gd", os.path.join(GODOT, "pad_chat.gd"), 0o644)]      # PAD-2580: chat's vote, asked at the feed's server
        if stock_files(mode_dir, port):                # PAD-2368: the game's own modes, changed
            out += [("pad_stock.gd", os.path.join(GODOT, "pad_stock.gd"), 0o644),
                    ("stock.json", json.dumps(stock_wraps(mode_dir, port), indent=1).encode("utf-8"), 0o644)]
    elif engine(port) == "proc":
        # a package: procgame's get_class imports pad.padmodes_proc from the game's folder
        out = [("__init__.py", b"", 0o644), ("padmodes_proc.py", rt[0], 0o644),
               ("padvideo_proc.py", os.path.join(PROC, "padvideo_proc.py"), 0o644),     # PAD-1675
               ("padblocks_proc.py", os.path.join(PROC, "padblocks_proc.py"), 0o644),   # PAD-2039: blocks
               ("padmix_proc.py", os.path.join(PROC, "padmix_proc.py"), 0o644),         # PAD-2367: sounds and balls
               ("padhold_proc.py", os.path.join(PROC, "padhold_proc.py"), 0o644),       # PAD-2487: the game's modes held off
               ("padown_proc.py", os.path.join(PROC, "padown_proc.py"), 0o644),         # PAD-2747: practice of the game's own
               ("padcode_proc.py", os.path.join(PROC, "padcode_proc.py"), 0o644),       # PAD-2495: a mode's own code
               ("padlights_proc.py", os.path.join(PROC, "padlights_proc.py"), 0o644),   # PAD-2529: room lights
               ("padchat_proc.py", os.path.join(PROC, "padchat_proc.py"), 0o644),       # PAD-2580: the chat's vote
               ("padapiav.py", os.path.join(PROC, "padapiav.py"), 0o644),               # PAD-2375: apiav's screen
               ("padcaptions.py", os.path.join(PROC, "padcaptions.py"), 0o644),         # PAD-2489: a callout's words
               # PAD-1796: the health counts and crash record, the other makers' Python games' own
               ("padvm_proc.py", os.path.join(PADVM, "padvm_proc.py"), 0o644),
               ("padvm_py.so", os.path.join(PADVM, "padvm_py.so"), 0o755),
               ("lightshow.py", os.path.join(PROC, "lightshow.py"), 0o644)]                # PAD-2139: light shows
    else:
        out = [("padunity.so", rt[0], 0o755), ("PadModes.dll", rt[1], 0o644)]
    out.append(("modes/title.cfg", title_cfg_text(mode_dir, port, modes).encode("utf-8"), 0o644))
    if os.path.isfile(os.path.join(mode_dir, FEED_CFG)):      # PAD-2101: the score feed, read beside the modes
        out.append(("modes/" + FEED_CFG, os.path.join(mode_dir, FEED_CFG), 0o644))
    if os.path.isfile(os.path.join(mode_dir, BUTTONS_CFG)):
        out.append(("modes/" + BUTTONS_CFG, os.path.join(mode_dir, BUTTONS_CFG), 0o644))
    if os.path.isfile(os.path.join(mode_dir, LIGHTS_FILE)):   # PAD-2139: the title's light shows
        out.append(("modes/" + LIGHTS_FILE, os.path.join(mode_dir, LIGHTS_FILE), 0o644))
        out += [("modes/" + n, f, 0o644) for n, f in MJ.light_files(mode_dir)]       # PAD-2688: and their patterns
    if engine(port) != "pinheck":                        # PAD-2135: random clips, read beside the modes
        out += [("modes/" + n, f, 0o644) for n, f in clip_files(mode_dir) + theme_files(mode_dir)]
        out += [("modes/" + n, f, 0o644) for n, f in sound_files(mode_dir)]   # PAD-2134
        out += [("modes/" + n, f, 0o644) for n, f in MJ.speak_files(mode_dir)]  # PAD-2138: the spoken scores' words
    caps = os.path.join(mode_dir, MJ.CAPTIONS_CFG)
    if os.path.isfile(caps):                             # PAD-2489: the callouts' words
        out.append(("modes/" + MJ.CAPTIONS_CFG, caps, 0o644))
    for n in stock_files(mode_dir, port):                # PAD-2155: the game's own modes, changed
        out.append(("modes/" + n, os.path.join(mode_dir, n), 0o644))
    sent = set()
    native = port.get("screen") == "apiav"               # PAD-2492: the play is in the game's screen program
    if native and (theme_files(mode_dir) or sound_files(mode_dir)):   # PAD-2497: and so are the themes and sounds
        out.append(("avtheme.sh", AVTHEME, 0o755))
    if any(m.get("video_mode") for m in modes) and engine(port) != "godot":   # PAD-1675: the engine it loads
        out.append(("padvm_pbio.so", LIBPADVM_PB, 0o755) if native else ("libpadvm.so", LIBPADVM, 0o755))
    for m in modes:
        out.append(("modes/" + m["file"], mode_file(mode_dir, m, port), 0o644))
        if m.get("_blocks"):                           # PAD-2039: its program as the runtime reads it
            out.append(("modes/" + m["file"][:-5] + spk().BLK,
                        spk().blk_text(m["_blocks"], port, spk().mode_slug(m["file"]),
                                       _watched(watch, m, port)).encode("utf-8"), 0o644))
            for n in spk().files_used(m["_blocks"]):
                if n not in sent and os.path.isfile(os.path.join(mode_dir, n)):
                    sent.add(n)
                    out.append(("modes/" + n, os.path.join(mode_dir, n), 0o644))
        if m.get("code"):                              # PAD-2495: its code and the files that names
            lg = CM.lang(engine(port))
            for n in [os.path.basename(CM.built_path(mode_dir, m["code"], lg))] + CM.used(m.get("_code"), lg).get("files", []):
                if n not in sent and os.path.isfile(os.path.join(mode_dir, n)):
                    sent.add(n)
                    out.append(("modes/" + n, os.path.join(mode_dir, n), 0o644))
        if m.get("video_mode"):
            if native and m["video_mode"] + ".vmcfg" not in sent:
                out += native_video_files(mode_dir, m["video_mode"])
            for n in video_files(mode_dir, m["video_mode"]):
                if n not in sent and not (native and n.endswith(".rgba")):
                    sent.add(n)
                    out.append(("modes/" + n, os.path.join(mode_dir, n), 0o644))
        for v in ([m.get(k, "") for k in MEDIA_KEYS] + board_pictures(m) +
                  [s for _n, _k, s in MJ.by_mode_lines(m)]):      # PAD-2367: the progress board's
            if v and v not in sent and os.path.isfile(os.path.join(mode_dir, v)):
                sent.add(v)
                out.append(("modes/" + v, os.path.join(mode_dir, v), 0o644))
    for v in MJ.attract_items(mode_dir):                # PAD-2136: the attract items' pictures and clips
        _p, it = MJ.parse_attract_item(v, attract_exts(port))
        n = (it or {}).get("file")
        if n and n not in sent and os.path.isfile(os.path.join(mode_dir, n)):
            sent.add(n)
            out.append(("modes/" + n, os.path.join(mode_dir, n), 0o644))
    stamp = "PAD custom modes (mkspkmodes.py, runtime %s) for %s: %s\n" % (
        port.get("runtime", "?"), port.get("title", "?"), ", ".join(m["name"] for m in modes))
    out.append(("README.txt", stamp.encode("utf-8"), 0o644))
    return out


def top_files(port):
    """[(path at the update's top, bytes, mode)] the runtime needs beside main.x86_64: Godot's
    override.cfg (the autoload that loads pad_modes.gd); nothing on Unity (its launch line)."""
    if engine(port) == "godot":
        return [(OVERRIDE_CFG, OVERRIDE_TEXT.encode("utf-8"), 0o644)]
    return []


def patch_config_yaml(text):
    """The game folder's config.yaml with procgame's board class the runtime -> (text, changed).
    Its own pinproc_class lines (a modes build built again; never in a stock one) go: one line,
    ours, at the end."""
    lines = [l for l in text.splitlines(True) if not _PINPROC.match(l)]
    body = "".join(lines)
    if body and not body.endswith("\n"):
        body += "\n"
    body += "\n# PAD custom modes (pad/padmodes_proc.py, mkspkmodes.py)\n%s\n" % PINPROC_LINE
    return body, 1


#: Alice Cooper's Unity player shows only the pictures its list names, and reads one's file each time it shows it: the
#: entries PAD's champion photos go through, two names of one file (padmodes_proc.PhUnity writes it and says why two; up
#: to / from assets/dmd, wherever that is)
ASSET_LIST = "config/asset_list.json"
PHOTO_KEYS = "pad_photo_a", "pad_photo_b"
PHOTO_ENTRIES = ['{"key": "%s", "file": "%sdev/shm/pad_photo.jpg"}' % (k, "../" * 12) for k in PHOTO_KEYS]


def patch_asset_list(text):
    """The Unity player's picture list with PAD's entries at its end -> (text, changed); already there: left alone."""
    end = text.rstrip()
    if not end.endswith("]") or '"%s"' % PHOTO_KEYS[0] in text:
        return text, 0
    body = end[:-1].rstrip()
    return body + ("" if body.endswith("[") else ",") + "\n  " + ",\n  ".join(PHOTO_ENTRIES) + "\n]\n", 1


def launch_files(port):
    """The launch files whose game line a modes build rewrites: a preload Unity title's; none on
    a dllmap one (patched_names: its Mono config) or on Godot."""
    return LAUNCH_FILES if engine(port) == "unity" and load_of(port) == "preload" else ()


def _base_name(name):
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def stock_prg(stock, port):
    """A pinHeck title's stock PRG bytes from its update zip (or a PRG file); a PRG PAD built
    comes back as the stock one it was made from."""
    want = (port.get("prg") or "").upper() + ".PRG"
    if stock.lower().endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(stock) as z:
            names = [n for n in z.namelist() if _base_name(n).upper() == want]
            if not names:
                raise Refused("%s has no %s: not the update this runtime knows" % (os.path.basename(stock), want))
            data = z.read(names[0])
    else:
        with open(stock, "rb") as f:
            data = f.read()
    return ph().stock_of(data)


def build_prg(stock, mode_dir, port, watch=None):
    """The modes PRG (bytes): the stock one with the runtime and these modes in its free flash."""
    modes, problems = check_modes(mode_dir, port)
    if problems:
        raise Refused("the modes have problems:\n  " + "\n  ".join(problems))
    return build_prg_of(stock_prg(stock, port), modes, port, mode_dir, watch)


def _title_of(mode_dir):
    path = os.path.join(mode_dir, "title.cfg")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8", errors="replace") as f:
        return {k: v for _n, k, v in MJ.parse_cfg(f.read())}


def _sounds_cfg(mode_dir):
    path = os.path.join(mode_dir or "", SOUNDS_CFG)
    if not mode_dir or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def build_prg_of(prg, modes, port, mode_dir=None, watch=None, no_rules=False):
    """The modes PRG of *prg* (a stock or modes PRG); *mode_dir*: the folder's sounds.cfg and title.cfg's
    musicmode go in too (PAD-2134). *no_rules*: with every mode's blocks left empty, to compare the rest by (PAD-2746)."""
    for m in modes:                                     # PAD-2039: its program as padblocks.c reads it
        if m.get("_blocks"):
            key = _watched(watch, m, port)
            m["_blk"] = spk().blk_text(m["_blocks"], port, spk().mode_slug(m.get("file")), key)
            if key:
                watch.slots[modes.index(m)] = key
            if no_rules:
                m["_blk"] = "\n"
        elif m.get("code"):                             # PAD-2495: its code goes into the program with it
            try:
                with open(CM.built_path(mode_dir or "", m["code"], CM.lang("pinheck")), "rb") as f:
                    m["_obj"] = f.read()
            except OSError:
                raise Refused("%s: %s.c is not built yet" % (m["file"], m["code"]))
            m["_blk"] = ph().code_blk(port)
            m["_hears"] = "game_sounds" in (m.get("_code") or "game_sounds")
    sounds = _sounds_cfg(mode_dir)
    title = next((m["_title"] for m in modes if m.get("_title") is not None), None) or (_title_of(mode_dir) if mode_dir else {})
    words = None
    if mode_dir and MJ.captions_on(title) and os.path.isfile(os.path.join(mode_dir, MJ.CAPTIONS_CFG)):   # PAD-2489
        with open(os.path.join(mode_dir, MJ.CAPTIONS_CFG), encoding="utf-8", errors="replace") as f:
            words = f.read()
    try:
        return ph().build_prg(ph().stock_of(prg), modes, port, title=title if sounds is not None or words else None,
                              sounds=sounds, own=stock_points(mode_dir, port), captions=words)
    except ph().Refused as e:
        raise Refused(str(e))


def pinheck_card_files(mode_dir, port):
    """[(path on the card, file)]: the sounds a pinHeck modes build plays that the card does not have, as
    SFX/_F<f>/<name>.wav beside the PRG (PAD-2134); [] with no sounds.cfg.  Refused for a file the sound board
    cannot play (it plays .wav only)."""
    text = _sounds_cfg(mode_dir)
    if text is None:
        return []
    out = ph().card_files(text, os.path.join(mode_dir, SOUNDS_DIR), port)
    for arc, src in out:
        if not src.lower().endswith(".wav") or not os.path.isfile(src):
            raise Refused("%s: the sound board plays only .wav files, and %s is not one in %s"
                          % (port.get("title", "this game"), os.path.basename(src), SOUNDS_DIR))
    return out


def prg_change(stock, mode_dir, port, watch):
    """PAD-2746: the modes as they are now, for a pinHeck game that runs -> ``(the PRG, {watched mode: its blocks},
    {part: digest} of everything else)``."""
    def checked():
        modes, problems = check_modes(mode_dir, port)
        if problems:
            raise Refused("the modes have problems:\n  " + "\n  ".join(problems))
        return modes
    first, modes = stock_prg(stock, port), checked()
    prg = build_prg_of(first, modes, port, mode_dir, watch)
    rest = {"PRG": hashlib.sha256(build_prg_of(first, checked(), port, mode_dir, no_rules=True)).hexdigest()}
    blocks = {}
    for i, m in enumerate(modes):
        rest["%s" % m["file"]] = ""
        if i in watch.slots:
            blocks[watch.slots[i]] = m["_blk"].encode("utf-8")
        elif m.get("_blk"):
            rest["%s.blk" % m["file"]] = hashlib.sha256(m["_blk"].encode("utf-8")).hexdigest()
    return prg, blocks, rest


def _ph_watch(out, port, watch):
    """PAD-2392: what the game's window needs to watch the blocks of the program *out* run (tools/pinheck_emu/
    blockwatch.py), beside it; nothing there when they are not watched."""
    for end in (".watch.json", ".watch.port"):
        if os.path.exists(out + end):
            os.remove(out + end)
    if watch is None or not watch.slots:
        return
    conf = dict(ph().watch_places(port["prg"]), run=watch.run,
                modes={str(i): {"key": key, "blocks": len(watch.modes[key]["paths"])}
                       for i, key in watch.slots.items()})
    with open(out + ".watch.json", "w", encoding="utf-8") as f:
        json.dump(conf, f)


def stage(mode_dir, pad_dir, port, stock=None, watch=None):
    """The pad/ folder on disk (the rig's Try it overlay); on a pinHeck title the modes PRG,
    written to ``pad_dir/<PRG>`` from *stock* (the update zip) -> its path."""
    if engine(port) == "pinheck":
        if not stock:
            raise Refused("Try it on %s needs its stock update (its PRG)" % port.get("title", "this game"))
        data = build_prg(stock, mode_dir, port, watch)
        os.makedirs(pad_dir, exist_ok=True)
        out = os.path.join(pad_dir, port["prg"] + ".PRG")
        with open(out, "wb") as f:
            f.write(data)
        _ph_watch(out, port, watch)
        return out
    if os.path.isdir(pad_dir):
        shutil.rmtree(pad_dir)
    for rel, src, mode in pad_files(mode_dir, port, watch):
        dst = os.path.join(pad_dir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if isinstance(src, bytes):
            with open(dst, "wb") as f:
                f.write(src)
        else:
            shutil.copyfile(src, dst)
        os.chmod(dst, mode)
    return pad_dir


def patch_launch(text):
    """A launch file with its game line preloading the runtime -> (text, changed lines).
    A line that already preloads it is left alone (a modes update built again)."""
    out, n = [], 0
    for line in text.splitlines(True):
        body = line.rstrip("\r\n")
        m = _LAUNCH.match(body)
        if m:
            n += 1
            if RUNTIME_SO not in m.group(2):
                env = m.group(2) or "env "
                pre = re.search(r"(?:^|\s)LD_PRELOAD=(\S*)", env)
                if pre:                             # the line preloads something else too
                    env = env.replace("LD_PRELOAD=" + pre.group(1),
                                      "LD_PRELOAD=%s%s" % (RUNTIME_SO, ":" + pre.group(1) if pre.group(1) else ""), 1)
                else:
                    env = env + "LD_PRELOAD=%s " % RUNTIME_SO
                body = m.group(1) + env + m.group(3) + m.group(4)
                line = body + line[len(line.rstrip("\r\n")):]
        out.append(line)
    return "".join(out), n


def patch_mono_config(text):
    """The update's Mono config with MonoPosixHelper mapped to the runtime -> (text, changed
    entries).  Already mapped (a modes update built again): left alone, and counted."""
    n = [0]

    def sub(m):
        n[0] += 1
        return m.group(1) + RUNTIME_SO + m.group(3)
    return _DLLMAP.sub(sub, text), n[0]


def _base(rel):
    name = _norm(rel.replace("\\", "/"))
    return name.split("/", 1)[1] if name.startswith("uptest/") else name


def patch_file(rel, data, port):
    """A file of the update as a modes build carries it -> (data, patched).  *rel* is its path in
    the update; only the title's own way in (load_of) is touched."""
    base = _base(rel)
    load = load_of(port)
    if load == "pinproc_class":
        if _norm(rel.replace("\\", "/")) == CONFIG_YAML:          # the game folder's own, not config/*
            text, n = patch_config_yaml(data.decode("utf-8", "surrogateescape"))
            return text.encode("utf-8", "surrogateescape"), n
        if port.get("screen") == "unity_player" and _norm(rel.replace("\\", "/")) == ASSET_LIST:
            text, n = patch_asset_list(data.decode("utf-8", "surrogateescape"))
            return text.encode("utf-8", "surrogateescape"), n
        return data, 0
    if load == "preload" and base in LAUNCH_FILES:
        text, n = patch_launch(data.decode("utf-8", "surrogateescape"))
        return text.encode("utf-8", "surrogateescape"), n
    if load == "dllmap" and base == MONO_CONFIG:
        text, n = patch_mono_config(data.decode("utf-8", "surrogateescape"))
        return text.encode("utf-8", "surrogateescape"), n
    return data, 0


def patched_names(port):
    """The base names of the files patch_file may change (for a scan by name)."""
    if engine(port) == "proc":
        return (CONFIG_YAML,) + ((os.path.basename(ASSET_LIST),) if port.get("screen") == "unity_player" else ())
    if engine(port) != "unity":
        return ()                                   # Godot: override.cfg, nothing patched
    return LAUNCH_FILES if load_of(port) == "preload" else (os.path.basename(MONO_CONFIG),)


def pad_dir_for(names):
    """Where pad/ goes in an update laid out as *names*: beside main.x86_64 ("pad" or
    "uptest/pad")."""
    for n in names:
        n = _norm(n.replace("\\", "/"))
        base = _base(n)
        if base == "main.x86_64":
            return n[:-len(base)] + PAD_DIR
    return PAD_DIR


def _norm(name):
    return name[2:] if name.startswith("./") else name


# ============================================================================ containers
def _spooky_gpg():
    """The Spooky plugin's GPG helpers (the app's own, so Build and Write agree)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
    if root not in sys.path:
        sys.path.insert(0, root)
    from pinball_decryptor.plugins.spooky import gpg, games
    return gpg, games


def container_of(port):
    return (port or {}).get("update_container") or "tar.gz"


def unwrap(stock, tmp, port, log=print):
    """The stock update's tar.gz -> its path (the stock file itself when it is one)."""
    kind = container_of(port)
    if kind == "tar.gz":
        return stock
    gpg, games = _spooky_gpg()
    if kind == "gpg_signed":
        log("taking the signature off %s..." % os.path.basename(stock))
        gpg.strip_gpg_signature(stock, tmp)
    elif kind == "gpg_symmetric":
        log("decrypting %s..." % os.path.basename(stock))
        gpg.decrypt_gpg_symmetric(stock, tmp, games.GPG_PASSPHRASES[port["gpg_format"]])
    else:
        raise Refused("%s: update container %s is not one this build knows" % (os.path.basename(stock), kind))
    return tmp


def wrap(tar_gz, out, port, log=print):
    """The new tar.gz -> the update file the machine takes (*out*)."""
    kind = container_of(port)
    if kind == "tar.gz":
        os.replace(tar_gz, out)
        return
    gpg, games = _spooky_gpg()
    if kind == "gpg_signed":
        log("signing it (PAD's own key: the machine asks before it takes it, as for any update Write makes)...")
        gpg.sign_beetlejuice(tar_gz, out)
    else:
        log("encrypting it with the game's own passphrase...")
        gpg.encrypt_gpg_symmetric(tar_gz, out, games.GPG_PASSPHRASES[port["gpg_format"]])


def _gzipped(path):
    with open(path, "rb") as f:
        return f.read(2) == b"\x1f\x8b"


def build_prg_zip(stock, mode_dir, out, port, log=print, progress=None, cancelled=lambda: False):
    """A pinHeck title's update: the stock zip again, every file as it was, its PRG the modes
    PRG (the machine flashes the card's PRG into the game CPU from Service -> UPDATE CODE)."""
    import zipfile
    if os.path.abspath(stock) == os.path.abspath(out):
        raise Refused("the new update must not replace the stock one")
    data = build_prg(stock, mode_dir, port)
    n_modes = len(check_modes(mode_dir, port)[0])
    want = port["prg"].upper() + ".PRG"
    tmp, t0, done, replaced = out + ".partial", time.time(), 0, False
    cards = pinheck_card_files(mode_dir, port)          # PAD-2134: the person's sounds, beside the PRG
    try:
        with zipfile.ZipFile(stock) as src, zipfile.ZipFile(tmp, "w") as dst:
            infos = src.infolist()
            prg_dir = next((i.filename.rsplit("/", 1)[0] + "/" for i in infos
                            if _base_name(i.filename).upper() == want and "/" in i.filename), "")
            ours = {(prg_dir + arc).upper(): (prg_dir + arc, f) for arc, f in cards}
            infos = [i for i in infos if i.filename.upper() not in ours]
            for arc, f in ours.values():
                dst.write(f, arc)
            if ours:
                log("%d sound file(s) of yours added to the card" % len(ours))
            total = sum(i.file_size for i in infos) or 1
            for info in infos:
                if cancelled():
                    raise Refused("cancelled")
                zi = zipfile.ZipInfo(info.filename, info.date_time)
                zi.compress_type, zi.external_attr = info.compress_type, info.external_attr
                if _base_name(info.filename).upper() == want and not replaced:
                    dst.writestr(zi, data)
                    replaced = True
                    log("%s: the stock program with the mode runtime and %d mode(s) in its free flash "
                        "(%d bytes, was %d)" % (info.filename, n_modes, len(data), info.file_size))
                elif info.is_dir():
                    dst.writestr(zi, b"")
                else:
                    with src.open(info) as fi, dst.open(zi, "w") as fo:
                        shutil.copyfileobj(fi, fo, 1 << 20)
                done += info.file_size
                if progress:
                    progress(done, total)
        os.replace(tmp, out)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    log("built %s (%.2f GB) in %.0f s" % (out, os.path.getsize(out) / 1e9, time.time() - t0))
    return out


def build(stock, mode_dir, out, port, log=print, progress=None, cancelled=lambda: False):
    """The stock update again, written the same way (a tar.gz, or Looney Tunes' plain tar), with
    pad/ beside its main.x86_64 and the runtime loaded: on Unity the title's way in (load_of)
    patched, on Godot an override.cfg beside main.x86_64 naming it; unwrapped from and wrapped
    again in the title's container (container_of).  A pinHeck title's: build_prg_zip."""
    if engine(port) == "pinheck":
        return build_prg_zip(stock, mode_dir, out, port, log, progress, cancelled)
    if container_of(port) == "aes_zip":
        return build_zip(stock, mode_dir, out, port, log, progress, cancelled)
    files = pad_files(mode_dir, port)
    tops = top_files(port)
    if os.path.abspath(stock) == os.path.abspath(out):
        raise Refused("the new update must not replace the stock one")
    load = load_of(port)
    tmp_in, tmp_tar, tmp_out = out + ".stock.partial", out + ".tar.partial", out + ".partial"
    patched, prefix, total = 0, None, 0
    names = patched_names(port)
    t0 = time.time()
    try:
        src_path = unwrap(stock, tmp_in, port, log)
        total = os.path.getsize(src_path)
        gz = _gzipped(src_path)
        # gzip.open, not tarfile's "r|gz", which stops at the first gzip piece: a multi-boot has several
        with (gzip.open if gz else open)(src_path, "rb") as raw, tarfile.open(fileobj=raw, mode="r|") as src, \
                (tarfile.open(tmp_tar, mode="w:gz", compresslevel=1, format=tarfile.GNU_FORMAT) if gz
                 else tarfile.open(tmp_tar, mode="w", format=tarfile.GNU_FORMAT)) as dst:
            last = 0
            for ti in src:
                if cancelled():
                    raise Refused("cancelled")
                name = _norm(ti.name)
                base = _base(name)
                if prefix is None and base == "main.x86_64":
                    prefix = name[:-len(base)]
                if base == PAD_DIR or base.startswith(PAD_DIR + "/"):
                    continue                        # an old modes build's pad/: replaced below
                if base in (t[0] for t in tops):
                    continue                        # an old modes build's override.cfg: the same
                if ti.isfile() and os.path.basename(base) in names:
                    data = src.extractfile(ti).read()
                    new, n = patch_file(name, data, port)
                    if n:
                        patched += n
                        log("%s: %s" % (name, "the game's launch line now preloads " + RUNTIME_SO
                                        if load == "preload" else "Mono's MonoPosixHelper is now " + RUNTIME_SO))
                    ti.size = len(new)
                    dst.addfile(ti, io.BytesIO(new))
                    continue
                dst.addfile(ti, src.extractfile(ti) if ti.isfile() else None)
                if progress and raw.tell() - last > (16 << 20):
                    last = raw.tell()
                    progress(last, total)
            if names and not patched:
                what = (", ".join(LAUNCH_FILES) + ": no launch line starting main.x86_64") if load == "preload" \
                    else (MONO_CONFIG + ": no MonoPosixHelper dllmap")
                raise Refused("%s has no way in for the runtime (%s): not an update this runtime knows"
                              % (os.path.basename(stock), what))
            if not names and prefix is None:
                raise Refused("%s has no main.x86_64: not an update this runtime knows"
                              % os.path.basename(stock))
            now = int(time.time())
            pre = prefix or ""
            d = tarfile.TarInfo(pre + PAD_DIR)
            d.type, d.mode, d.mtime = tarfile.DIRTYPE, 0o755, now
            dst.addfile(d)
            m = tarfile.TarInfo(pre + PAD_DIR + "/modes")
            m.type, m.mode, m.mtime = tarfile.DIRTYPE, 0o755, now
            dst.addfile(m)
            for rel, srcf, mode in files:
                data = srcf if isinstance(srcf, bytes) else open(srcf, "rb").read()
                ti = tarfile.TarInfo(pre + PAD_DIR + "/" + rel)
                ti.size, ti.mode, ti.mtime = len(data), mode, now
                dst.addfile(ti, io.BytesIO(data))
            for rel, data, mode in tops:
                ti = tarfile.TarInfo(pre + rel)
                ti.size, ti.mode, ti.mtime = len(data), mode, now
                dst.addfile(ti, io.BytesIO(data))
                log("added %s%s: it loads the runtime (%s) when the game starts" % (pre, rel, RUNTIME_GD))
            log("added %s%s/: the runtime and %d mode file(s)" % (
                pre, PAD_DIR, sum(1 for f in files if f[0].endswith(".mode"))))
        if cancelled():
            raise Refused("cancelled")
        wrap(tmp_tar, tmp_out, port, log)
        os.replace(tmp_out, out)
    finally:
        for p in (tmp_in, tmp_tar, tmp_out):
            try:
                os.remove(p)
            except OSError:
                pass
    if progress:
        progress(total, total)
    log("built %s (%.2f GB) in %.0f s" % (out, os.path.getsize(out) / 1e9, time.time() - t0))
    return out


# ============================================================================ ZIP updates (P-ROC)
def _spooky_crypto():
    _spooky_gpg()                                   # the repo on sys.path
    from pinball_decryptor.plugins.spooky import crypto
    return crypto


def _aes_key(port):
    crypto = _spooky_crypto()
    key = crypto.AES_KEYS.get((port or {}).get("aes_key") or "")
    if not key:
        raise Refused("%s: no .pkg key for %s" % (port.get("title", "this title"), port.get("aes_key")))
    return crypto, key


def _raw_copy(src_fp, dst, info, chunk=8 << 20):
    """One member of a ZIP into another as it is (its compressed bytes, no recompression)."""
    import copy
    import struct
    import zipfile
    src_fp.seek(info.header_offset)
    head = src_fp.read(30)
    if head[:4] != b"PK\x03\x04":
        raise Refused("%s: damaged ZIP entry" % info.filename)
    nlen, elen = struct.unpack("<HH", head[26:30])
    src_fp.seek(info.header_offset + 30 + nlen + elen)
    zi = copy.copy(info)
    zi.extra = b""                                  # the source's zip64 / time extras: not ours
    zi.flag_bits &= ~0x08                           # sizes in the header, no data descriptor
    zi.header_offset = dst.fp.tell()
    dst.fp.write(zi.FileHeader(zip64=zi.file_size > zipfile.ZIP64_LIMIT or zi.compress_size > zipfile.ZIP64_LIMIT))
    left = info.compress_size
    while left:
        b = src_fp.read(min(chunk, left))
        if not b:
            raise Refused("%s: the ZIP ends inside it" % info.filename)
        dst.fp.write(b)
        left -= len(b)
    dst.filelist.append(zi)
    dst.NameToInfo[zi.filename] = zi
    dst.start_dir = dst.fp.tell()
    dst._didModify = True


def build_zip(stock, mode_dir, out, port, log=print, progress=None, cancelled=lambda: False):
    """A P-ROC game-code .pkg again (the stock one decrypted; every member copied as it is but its
    config.yaml, which gets the runtime's line; pad/ added) encrypted with the game's own key."""
    import zipfile
    files = pad_files(mode_dir, port)
    if os.path.abspath(stock) == os.path.abspath(out):
        raise Refused("the new update must not replace the stock one")
    crypto, key = _aes_key(port)
    tmp_in, tmp_zip, tmp_out = out + ".stock.partial", out + ".zip.partial", out + ".partial"
    t0 = time.time()
    total = os.path.getsize(stock)
    try:
        log("decrypting %s..." % os.path.basename(stock))
        crypto.decrypt_aes_pkg(stock, tmp_in, key,
                               progress_cb=(lambda d, t: progress(d // 3, total)) if progress else None)
        if cancelled():
            raise Refused("cancelled")
        patched = 0
        with zipfile.ZipFile(tmp_in) as src, zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED,
                                                              allowZip64=True) as dst:
            names = src.namelist()
            marker = port.get("marker") or ""
            if marker and marker not in names:
                raise Refused("%s has no %s: not %s's game code" % (os.path.basename(stock), marker,
                                                                    port.get("title", "this title")))
            n, last = len(src.infolist()), 0
            names_patched = patched_names(port)
            for i, info in enumerate(src.infolist()):
                if cancelled():
                    raise Refused("cancelled")
                name = info.filename
                if name == PAD_DIR or name.startswith(PAD_DIR + "/"):
                    continue                        # an old modes build's pad/: replaced below
                if name == CONFIG_YAML or os.path.basename(name) in names_patched:
                    data, k = patch_file(name, src.read(info), port)
                    patched += k
                    zi = zipfile.ZipInfo(name, info.date_time)
                    zi.external_attr, zi.compress_type = info.external_attr, zipfile.ZIP_DEFLATED
                    dst.writestr(zi, data)
                    if name == CONFIG_YAML:
                        log("%s: %s (procgame loads the runtime as the board's class)" % (name, PINPROC_LINE))
                    continue
                _raw_copy(src.fp, dst, info)
                if progress and i - last > 200:
                    last = i
                    progress(total // 3 + (total // 3) * i // max(1, n), total)
            if not patched:
                raise Refused("%s has no %s: not a P-ROC game this runtime knows" % (os.path.basename(stock), CONFIG_YAML))
            now = time.localtime()[:6]
            for d in (PAD_DIR + "/", PAD_DIR + "/modes/"):
                zi = zipfile.ZipInfo(d, now)
                zi.external_attr = (0o40755 << 16) | 0x10
                dst.writestr(zi, b"")
            for rel, srcf, mode in files:
                data = srcf if isinstance(srcf, bytes) else open(srcf, "rb").read()
                zi = zipfile.ZipInfo(PAD_DIR + "/" + rel, now)
                zi.external_attr, zi.compress_type = (0o100000 | mode) << 16, zipfile.ZIP_DEFLATED
                dst.writestr(zi, data)
            log("added %s/: the runtime and %d mode file(s)" % (
                PAD_DIR, sum(1 for f in files if f[0].endswith(".mode"))))
        os.remove(tmp_in)
        if cancelled():
            raise Refused("cancelled")
        log("encrypting it with the game's own key...")
        crypto.encrypt_aes_pkg(tmp_zip, tmp_out, key,
                               progress_cb=(lambda d, t: progress(2 * total // 3 + d // 3, total)) if progress else None)
        os.replace(tmp_out, out)
    finally:
        for p in (tmp_in, tmp_zip, tmp_out):
            try:
                os.remove(p)
            except OSError:
                pass
    if progress:
        progress(total, total)
    log("built %s (%.2f GB) in %.0f s" % (out, os.path.getsize(out) / 1e9, time.time() - t0))
    return out


# ============================================================================ the port report
#: what each engine's scoring does to an award, for the port report (read from the game's code)
POINTS = {
    "godot": (10, "Game.score multiplies by the playfield multiplier (Game.multiplier) and a shot's "
                  "special multiplier, and rounds to 10 (snapped(int(points * multiplier), 10)); the "
                  "runtime calls it as the game's own awards do"),
    "proc": (100, "RMGame.score multiplies by the playfield multiplier (game.multiplier) and rounds "
                  "UP to the next 100 (x if x % 100 == 0 else x + 100 - x % 100); the runtime calls it "
                  "as the game's own awards do"),
}
#: a title whose scoring is not its engine's (read from its code): Alice Cooper's ACGame.score is
#: mainFunctions._score (PAD-1421)
POINTS_TITLE = {
    "alice_cooper": (10, "ACGame.score (mainFunctions._score) rounds UP to the next 10 (game.roundup) and "
                         "applies no playfield multiplier; while the game's Billion Dollar Babies mode runs, "
                         "or the game has turned scoring off, it scores nothing (the game's own awards too); "
                         "the runtime calls it as the game's own awards do"),
}
#: what each engine's port report says about its runtime and its update (make_port)
ENGINE_PORT = {
    "godot": {"runtime_script": "pad_modes.gd"},
    "proc": {"runtime_script": "padmodes_proc.py", "load": "pinproc_class", "points_round_up": True},
}
#: the P-ROC titles' updates: their .pkg key and the file only that game's ZIP has
PROC_TITLES = {"rick_and_morty": {"update_container": "aes_zip", "aes_key": "rm_pkg", "marker": "RMGame.pyc"},
               "alice_cooper": {"update_container": "aes_zip", "aes_key": "ac_pkg", "marker": "ACGame.py"}}


def make_port(raw, label, title, ext, defaults=None, stock=None):
    """The runtime's own report (PADMODES_PORT) -> the port report the app ships.  *stock*: the
    stock update, for a title whose update name carries no version (Alice Cooper's
    ac-gamecode.pkg): its name and size pick the port, as Halloween's code_H78.pkg does."""
    game, _, ver = label.partition("-")
    eng = raw.get("engine") or "unity"
    if raw.get("game_version") and ver and raw["game_version"].replace("_", ".") != ver:
        raise Refused("the report is from %s %s, not %s" % (raw.get("game_title"), raw["game_version"], ver))
    m = raw.get("points_scale_measured") or {}
    if not m.get("scored"):
        raise Refused("the report has no points measurement: run a game with PADMODES_PORT to its first ball")
    if int(m.get("multiplier") or 1) != 1:
        raise Refused("the points were measured under a x%s playfield multiplier" % m["multiplier"])
    scale = int(round(float(m["scored"]) / float(m["asked"])))
    rnd, note = POINTS_TITLE.get(game) or POINTS.get(eng, (0, ""))
    out = collections.OrderedDict([
        ("title", title), ("game", game), ("version", ver), ("update_ext", ext), ("engine", eng),
        ("made_by", "the runtime itself in the running game on the Spooky rig (PADMODES_PORT, "
                    "%s/rigrun.sh --port)" % ("proc" if eng == "proc" else "unity")),
    ])
    out.update(ENGINE_PORT.get(eng, {}))
    if eng == "proc":
        out.update(PROC_TITLES.get(game, {}))
    out["points_round"] = rnd
    out["points_note"] = note
    if defaults:
        out["defaults"] = defaults
    if stock:
        out["update_name"] = os.path.basename(stock)
        out["update_size"] = os.path.getsize(stock)
        out["version_match"] = [os.path.basename(stock)]
    for k, v in raw.items():
        if k not in out and k != "points_scale_measured":
            out[k] = v
    out["points_scale"] = scale
    return out


def _defaults_from(mode_file):
    with open(mode_file, encoding="utf-8", errors="replace") as f:
        rows = MJ.parse_cfg(f.read())
    keep = ("start", "shots", "sound_start", "sound_shot", "sound_complete")
    return collections.OrderedDict((k, v) for _n, k, v in rows if k in keep)


# ============================================================================ cli
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("dir")
    c.add_argument("--port", required=True)
    s = sub.add_parser("stage")
    s.add_argument("dir")
    s.add_argument("out")
    s.add_argument("--port", required=True)
    s.add_argument("--stock", help="a pinHeck title's stock update (its PRG is the one patched)")
    b = sub.add_parser("build")
    b.add_argument("stock")
    b.add_argument("dir")
    b.add_argument("out")
    b.add_argument("--port", required=True)
    r = sub.add_parser("port")
    r.add_argument("raw")
    r.add_argument("--label", required=True)
    r.add_argument("--title", required=True)
    r.add_argument("--ext", required=True)
    r.add_argument("--defaults", help="a starter .mode file: the new mode form's picks")
    r.add_argument("--stock", help="the stock update, when its name carries no version (its name and size "
                                   "go in the port)")
    r.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "port":
            with open(a.raw, encoding="utf-8") as f:
                raw = json.load(f)
            p = make_port(raw, a.label, a.title, a.ext, _defaults_from(a.defaults) if a.defaults else None,
                          a.stock)
            if "game_shows" not in p and os.path.isfile(a.out):     # PAD-2369: proven by hand, so a remade report keeps them
                with open(a.out, encoding="utf-8") as f:
                    old = json.load(f)
                if old.get("game_shows"):
                    p["game_shows"] = old["game_shows"]
            with open(a.out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(p, f, indent=1)
                f.write("\n")
            print("%s: %d switches, %d lamps, %d sounds, %d game modes, %d fonts, points x%d round %d" % (
                a.out, len(p.get("switches") or ()), len(p.get("lamps") or ()), len(p.get("sounds") or ()),
                len(p.get("game_modes") or ()), len(p.get("fonts") or ()), p["points_scale"], p["points_round"]))
            return 0
        port = load_port(a.port)
        if a.cmd == "check":
            modes, problems = check_modes(a.dir, port)
            for p in problems:
                print("problem: " + p)
            print("%d mode(s), %d problem(s)" % (len(modes), len(problems)))
            return 1 if problems else 0
        if a.cmd == "stage":
            print(stage(a.dir, a.out, port, a.stock))
            return 0
        build(a.stock, a.dir, a.out, port,
              progress=lambda d, t: print("progress %d" % (d * 100 // max(1, t)), flush=True))
        return 0
    except Refused as e:
        print("mkspkmodes: %s" % e, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
