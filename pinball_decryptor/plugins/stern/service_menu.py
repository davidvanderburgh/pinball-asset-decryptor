"""The game's operator menu as the machine will show it, with the app's own rows in it (PAD-1382).

David: "how does the user edit the service menu? I feel like we should have a visual render of the service menu in
our app". Each setting of ours (MUSIC MODE, EDITION, CO-OP PLAY, HANDICAP, the picture settings) is switched on its own
tab, and the Write decides which of the game's spare rows each takes and on which page; until now the only word of
where they went was a line of the build log, and since PAD-1382 several can share MORE SETTINGS and the row under it.

:func:`pages` plans the project's rows exactly as a Write does (:func:`.menu_settings.plan_many`, the engine's menu
jobs' own ``wanted()`` in the engine's order) and lays out each page that carries one, in the order the machine draws
it - read in the emulator on Godzilla LE 1.16's Attract Mode page (artifacts/PAD-1382/emulator): the page's SYSTEM
rows in the category table's order, the rows a Write appends to that table (ours), then the game's FEATURE rows
(ids 160 up) whose descriptor names the page. Captions are the menu's own row captions (the descriptor's, title
cased, where a row has none of its own); a value is shown where the descriptor's display kind says how (a number,
Yes/No, Off/On) - the game words the rest itself (12-Hour, Random...), which are left blank rather than guessed. The
game can also hide a row of its own at run time (Godzilla LE does not show 70TH BOOT SCREEN); those are all listed.
"""
from __future__ import annotations

import os
import struct

from . import menu_settings as MS
from .adjustments import OFF_MENU_HELP, AdjustmentTable, menu_label

#: display kinds the menu shows as words (the low 16 bits of the descriptor's kind word)
KIND_WORDS = {1: ("Off", "On"), 9: ("No", "Yes")}
KIND_NUMBER = 2
#: a feature row: its descriptor's u16 at +0x26 names its page (menu_settings, PAD-494)
FEATURE_FIRST = 160
OFF_CATEGORY = 0x26


class _Log:
    def __call__(self, *a, **k):
        pass


def wanted(project, honour_off=True):
    """``[(key, values, names, options)]`` the project's settings ask a Write for, in the engine's order (music,
    edition, pictures, co-op, handicap, image set), each from the engine's own menu job. PAD-1393 round 2: the ones
    not ticked on the Service menu tab (:func:`off_keys`; round 3: they start unticked) are left out, unless
    *honour_off* is false."""
    from . import engine as E
    from . import coop_play as CP, editions as Ed, handicap as HC, picture_settings as PS, sound_modes as SMo
    log = _Log()
    jobs = []
    try:
        modes = SMo.load(project)
        if modes.count:
            jobs.append(E._MusicModeMenu(modes.count, modes.menu_names(), log))
            jobs += E._music_gain_jobs(project, modes, log, every=not honour_off)   # PAD-1909: MODE n LOUDNESS
    except Exception:                                   # noqa: BLE001 - no music modes then
        pass
    from . import audio_profiles as APr                 # PAD-1908: AUDIO PROFILE, when the project has profiles
    prof = APr.load(project)
    if prof:
        jobs.append(E._AudioProfileMenu(APr.menu_names(prof), log))
    try:
        names = Ed.load(project)
        if Ed.count(names) and not Ed.title_refusal(Ed.project_title(project, probe=True)):
            jobs.append(E._EditionMenu(len(names), names, log))
    except Exception:                                   # noqa: BLE001
        pass
    if PS.load(project):
        jobs += [E._PictureMenu(k, log) for k in PS.KEYS]
    # Simon (2026-12-02): Spike 2's co-op rows are the three the Service menu tab ticks, each on its own (no
    # ALTERNATIVE MODES or CO-OP PLAY row; Spike 3's CO-OP PLAY is spike3_menu's)
    jobs += E._alt_row_jobs(project, log)
    if HC.load_difficulty(project):                     # PAD-2061: GAME DIFFICULTY, the presets for every player
        jobs.append(E._DifficultyMenu(log))
    if HC.load(project):
        jobs.append(E._HandicapMenu(log))
    from . import accessibility as AC                   # PAD-1589: COLOR BLIND and SPOKEN SCORES (Play options)
    if AC.load_cvd(project):
        jobs.append(E._ColourBlindMenu(AC.load_cvd(project), log))
    if AC.load_spoken(project):
        jobs.append(E._SpokenScoresMenu(log))
    if AC.load_captions(project):                       # PAD-2337: CAPTIONS (Play options)
        jobs.append(E._CaptionsMenu(log))
        jobs += E._caption_look_jobs(project, log)      # PAD-2410: how they look
    from . import scene_variants as SV
    sets = SV.load(project)                             # PAD-1390: IMAGE SET, when the project has image sets
    if sets:
        # Simon (2026-12-16): THEMES picks the whole theme; IMAGE SET the pictures only, so only themes with pictures
        jobs.append(E._ThemesMenu(sets["names"], log))
        if SV.scene_files(sets):
            jobs.append(E._ImageSetMenu(sets["names"], log))
    from . import saved_progress as SP
    if SP.project_wants(project):                       # PAD-1402: SAVED PROGRESS, when a mode keeps progress
        jobs.append(E._SavedProgressMenu(log))
    from . import video_modes_setting as VMS
    if VMS.project_wants(project):                      # PAD-1668: VIDEO MODES, when the project has a video mode
        jobs.append(E._VideoModesMenu(log))
    from . import battle_build as BB
    if BB.row_wanted(project):                          # PAD-2078 round 6: BATTLE AUTO QUIT, with the battle
        jobs.append(E._BattleIdleMenu(log, BB.idle_row_secs(project)))
        jobs += E._battle_row_jobs(project, log)        # PAD-2169: its start menu entry, rounds, combos, abilities
    if FLIP_KEY in on_keys(project):                    # Simon: BOOT MENU FLIPPER, when ticked on the Service menu tab
        jobs.append(E._BootFlipMenu(log))
    if SHOW_KEY in on_keys(project):                    # Simon (2026-11-27): BOOT MENU and BOOT MENU TIMER
        jobs.append(E._BootShowMenu(log))
    if TIMER_KEY in on_keys(project):
        jobs.append(E._BootTimerMenu(log))
    from . import online_coop as OC                     # Simon (2026-11-27): ONLINE CO-OP, ticked and set up
    if ONLINE_KEY in on_keys(project) and OC.wanted(project):
        jobs.append(E._OnlineCoopMenu(log))
    if HISTORY_KEY in on_keys(project):                 # PAD-1790: GAME HISTORY
        jobs.append(E._GameHistoryMenu(log))
    if QUIET_KEY in on_keys(project):                   # PAD-2339: QUIET HOURS
        jobs.append(E._QuietHoursMenu(log))
    if PLAY_KEY in on_keys(project):                    # PAD-2470: PLAY TIMES
        jobs.append(E._PlayTimesMenu(log))
    if RACE_KEY in on_keys(project):                    # PAD-2461: RACE YOUR BEST
        jobs.append(E._RaceBestMenu(log))
    if DUEL_KEY in on_keys(project):                    # PAD-2600: DUEL
        jobs.append(E._DuelMenu(log))
    if TIMED_KEY in on_keys(project):                   # PAD-2778: TIMED GAME
        jobs.append(E._TimedGameMenu(log, project))
    if MSEL_KEY in on_keys(project):                    # PAD-2004: MODE SELECT
        jobs.append(E._ModeSelectMenu(log))
        if PSAVE_KEY in on_keys(project):               # round 7: PRACTICE BALL SAVE, with Practice Mode only
            jobs.append(E._PracticeSaveMenu(log, most_of(project, PSAVE_KEY)))
        if PIDLE_KEY in on_keys(project):               # PAD-2069: PRACTICE AUTO QUIT, with Practice Mode only
            jobs.append(E._PracticeIdleMenu(log, most_of(project, PIDLE_KEY)))
    # Simon (2026-12-03): CO-OP AWARDS, CHARACTER PICK TIME, PROLONGED COMPETITION - ticked, set up
    jobs += E._extra_row_jobs(project, log)
    jobs += E._start_menu_jobs(project, log)            # Simon (2026-12-14): MENU COUNTDOWN
    if honour_off:
        off = off_keys(project)
        jobs = [j for j in jobs if j.KEY not in off]
        jobs += placeholder_jobs(project, {j.KEY for j in jobs}, log)
    # Simon (2026-12-02): the tab numbered MORE SETTINGS 1 = Modes Available where the card said 1 = Music Mode - a
    # placeholder went last here but in its own place in the engine; both now list the rows in the engine's order
    rank = {k: n for n, k in enumerate(ENGINE_ORDER)}
    jobs = [j for _n, j in sorted(enumerate(jobs), key=lambda x: (rank.get(x[1].KEY, len(rank)), x[0]))]
    return [j.wanted() for j in arrange(project, jobs, log)]


#: the engine's order of the rows (engine.py's ``_menu_list``), before the owner's own order
ENGINE_ORDER = ("music_mode",) + MS.MUSIC_GAINS + (
                "audio_profile", "edition", "brightness", "contrast", "saturation", "coop_play", "alt_avail", "alt_style", "alt_pick", "difficulty", "handicap", "themes", "image_set", "saved_progress", "video_modes", "battle_idle", "battle_menu", "battle_rounds", "battle_trounds", "battle_combo", "battle_power", "battle_allies", "battle_tourney", "battle_simple", "battle_helper", "colour_blind", "spoken_scores", "captions", *MS.CAPTION_LOOKS,
                "boot_flip", "boot_show", "boot_timer", "online_coop", "game_history", "quiet_hours", "play_times", "race_best", "duel", "timed_game", "mode_select", "practice_save", "practice_idle", "coop_awards", "coop_pick_time",
                "prolonged_comp", "menu_countdown", "custom_menus")


#: Simon: "in all cases I should be able to add service menu items for these things even if they don't work because
#: they don't yet exist" - a ticked row of :data:`OFF_KEYS` whose setting the project has nothing for yet (no music
#: modes, no editions, no image sets) still goes on the card, with these values (a setting of ours has at least two),
#: so the owner can lay the menu out first and fill it in later. Nothing on the card reads the value until the project
#: has the thing it picks.
PLACEHOLDER_NAMES = ("NULL1", "NULL2")
#: Simon (2026-12-03): "put either 'not setup' in to the machine or '0'" - a stand-in row is the one value 0, its help
#: line saying so (NULL1 / NULL2 garbled a stepped row's help: "1 N 2 N 3 3 4 4 ...")
PLACEHOLDER_HELP = "Not set up yet. This does nothing"
PLACEHOLDER_VALUES = ("0",)


def _placeholder(E, key, log):
    """The engine's job for a stand-in row of setting *key*: one value (0), :data:`PLACEHOLDER_HELP`."""
    job = E._MusicModeMenu(1, [], log)
    job.KEY = key
    job.placeholder = True
    job.wanted = lambda: (key, 1, (), {"from_zero": True, "help_text": PLACEHOLDER_HELP, "placeholder": True})
    return job


def placeholder_jobs(project, have, log):
    """The engine's menu jobs for the rows the owner ticked (:func:`on_keys`) whose setting is not in *have* (the
    keys of the jobs the project's own settings made): each a :data:`PLACEHOLDER_NAMES` row, marked ``placeholder``.
    An EDITION row is left out where the title cannot take editions at all."""
    from . import engine as E
    out = []
    ticked = on_keys(project)
    names = list(PLACEHOLDER_NAMES)
    for key in OFF_KEYS:
        if key not in ticked or key in have:
            continue
        if key == "music_mode":
            job = _placeholder(E, key, log)
        elif key == "edition":
            from . import editions as Ed
            try:
                if Ed.title_refusal(Ed.project_title(project, probe=True)):
                    continue
            except Exception:                           # noqa: BLE001 - no title, no edition row
                continue
            job = _placeholder(E, key, log)
        else:
            job = _placeholder(E, key, log)
        job.placeholder = True
        out.append(job)
    # Simon's emulator round (2026-12-02): ONLINE CO-OP placed in the menu before online co-op is set up went nowhere
    # (its folder vanished) - it goes on as the others do, a placeholder nothing reads (no score feed then)
    # Simon (2026-12-03): the co-op settings and PROLONGED COMPETITION, ticked before their setting is set up, the same
    for key in (ONLINE_KEY,) + EXTRA_KEYS:
        if key not in ticked or key in have:
            continue
        job = _placeholder(E, key, log)
        job.KEY = key
        job.placeholder = True
        out.append(job)
    # Simon (2026-12-03, the map's Example layout: "Stand-ins only"): a setting the owner put on the map whose feature
    # is switched off (Handicap, Color Blind, a music mode left off the card, the co-op rows without co-op play...)
    # goes on as a stand-in row nothing reads - the menu as laid out, the game as it was
    done = have | {j.KEY for j in out}
    for key in sorted(placed_keys(load(project)) - done, key=lambda k: STANDIN_ORDER.get(k, 99)):
        if key not in STANDIN_OK:
            continue
        job = _placeholder(E, key, log)
        job.KEY = key
        job.placeholder = True
        out.append(job)
    return out


#: the settings that can go on as a stand-in when placed on the map with their feature off (the picture settings are
#: switched off for every card, and Spike 3's CO-OP PLAY has no map)
STANDIN_OK = frozenset(k for k in MS.SETTINGS if k not in ("brightness", "contrast", "saturation", "coop_play",
                                                            "alt_modes", MS.MORE_SELECT, MS.MORE_VALUE))
STANDIN_ORDER = {}


def placed_keys(data):
    """The settings the owner's layout *data* (:func:`load`) puts somewhere: Special Settings, Machine Settings or a
    folder."""
    return set(data["home"]) | set(data["machine"]) | {k for p in data["pages"] for k in p["keys"]}


# ---- the owner's order of the app's rows (PAD-1382 round 3) ---------------------------------------------------------
# Round 5 (David): "we should just be checking off items that exist (making a new one here doesn't make sense...)":
# the rows are the app's own settings, switched on their tabs or on the Service menu tab; the owner orders them.
# PR #40 (Simon) relaxes it for OFF_KEYS: a ticked row with nothing behind it yet goes on as a placeholder
# (placeholder_jobs), so the menu can be laid out before the content exists. Still no rows of the owner's own making.
#: the sidecar key: {"order": [setting keys], "on": [setting keys], "coop": true}
STAGED_KEY = "service_menu"
#: PAD-1393 round 2 (DragonRR: "Image set ... I cannot uncheck it"): the settings whose row the Service menu tab can
#: leave off the card although the project has them; the Write then leaves the setting off the card, as when the game
#: has no spare row for it (music modes: every sound plays its own; editions: none to pick; image sets: the scenes as
#: the project has them). Co-op Play and Handicap have switches of their own.
#: Round 3 (DragonRR: "Everything should be unchecked by default - this is important"): these rows start unticked: a
#: setting of them goes on the card only once the owner ticks its row (the sidecar's "on" list). The round-2 "off"
#: list is read no more: everything is off until ticked.
OFF_KEYS = ("music_mode", "edition", "image_set", "audio_profile",    # PAD-1908: AUDIO PROFILE too
            "themes")                                               # Simon (2026-12-16): THEMES
#: Simon (2026-11-25): BOOT MENU FLIPPER (:mod:`.boot_flip`) is ticked here too, and only here: it needs nothing in the
#: project, so a ticked row is the real setting (never a placeholder) and an unticked one is not on the card
FLIP_KEY = "boot_flip"
#: Simon (2026-11-27): BOOT MENU and BOOT MENU TIMER (:mod:`.boot_flip`), the same kind: ticked here only, never
#: placeholders
SHOW_KEY = "boot_show"
TIMER_KEY = "boot_timer"
#: Simon (2026-11-27): ONLINE CO-OP, ticked here only; on the card when the project's score feed carries online co-op
ONLINE_KEY = "online_coop"
#: PAD-1790: GAME HISTORY (:mod:`.game_history`), ticked here only: it needs nothing in the project
HISTORY_KEY = "game_history"
#: PAD-2339: QUIET HOURS (:mod:`.quiet_hours`), ticked here only, with its times and volume
QUIET_KEY = "quiet_hours"
#: PAD-2470: PLAY TIMES (:mod:`.play_times`), ticked here only, with its times, PIN and minutes a day
PLAY_KEY = "play_times"
#: PAD-2461: RACE YOUR BEST (:mod:`.race_best`), ticked here only
RACE_KEY = "race_best"
#: PAD-2600: DUEL (:mod:`.duel`), ticked here or on the Network tab
DUEL_KEY = "duel"
#: PAD-2778: TIMED GAME (:mod:`.timed_game`), ticked here or on the Play options page
TIMED_KEY = "timed_game"
#: PAD-2004: MODE SELECT (:mod:`.mode_select`), ticked here only: it needs nothing in the project (Spike 2)
MSEL_KEY = "mode_select"
#: PAD-2004 round 7: PRACTICE BALL SAVE, ticked here; on the card only beside PRACTICE MODE
PSAVE_KEY = "practice_save"
#: PAD-2069: PRACTICE AUTO QUIT, ticked here; on the card only beside PRACTICE MODE
PIDLE_KEY = "practice_idle"
#: every row the "on" list can hold
#: Simon (2026-12-02, with Nathan Hestley: "Alternative modes row is unnecessary"): MODES AVAILABLE, DEFAULT STYLE and
#: STYLE SELECTION, each ticked on its own (coop_play.ALT_KEYS), no ALTERNATIVE MODES row
ALT_SUB_KEYS = ("alt_avail", "alt_style", "alt_pick")
#: Simon (2026-12-03: "All five co-op settings please"): CO-OP AWARDS, CHARACTER PICK TIME (coop_play.EXTRA_KEYS) and PROLONGED COMPETITION (prolonged_comp.ROW_KEY), each ticked here on its own
EXTRA_KEYS = ("coop_awards", "coop_pick_time", "prolonged_comp")
#: PAD-1909: MODE 1 LOUDNESS .. MODE 8 LOUDNESS, each ticked here on its own (:mod:`.music_gain`)
GAIN_KEYS = MS.MUSIC_GAINS
#: Simon (2026-12-14): MENU COUNTDOWN (:mod:`.start_menu`), ticked here only: it needs nothing in the project (it
#: starts at the Play options page's value)
SMENU_KEYS = ("menu_countdown", "custom_menus")   # Simon (2026-12-17): CUSTOM START MENUS too
TICK_KEYS = (OFF_KEYS + (FLIP_KEY, SHOW_KEY, TIMER_KEY, ONLINE_KEY, HISTORY_KEY, QUIET_KEY, PLAY_KEY, RACE_KEY, DUEL_KEY, TIMED_KEY, MSEL_KEY, PSAVE_KEY, PIDLE_KEY) + ALT_SUB_KEYS + EXTRA_KEYS
             + GAIN_KEYS + SMENU_KEYS)
#: the rows that need nothing in the project (the boot menu's)
BOOT_KEYS = (FLIP_KEY, SHOW_KEY, TIMER_KEY)


def on_keys(project):
    """The settings of :data:`OFF_KEYS` the owner ticked on the Service menu tab, a set."""
    return set(load(project)["on"])


def off_keys(project):
    """The settings of :data:`OFF_KEYS` the card leaves off: every one the owner has not ticked (round 3), a set."""
    return set(OFF_KEYS) - on_keys(project)


#: Simon (2026-12-02): "we need to be able to choose where things go on the service menu and be able to rename them
#: within the character limits you define" - the owner's pages under Custom Code (``pages``: ``[{"name", "keys"}]``,
#: none: PAD's own grouping) and names (``names``: ``{key: name}``, none: PAD's), kept in the sidecar
PAGE_NAME_MAX = 24
#: the page a setting the owner put on Custom Code itself names (``home``)
OWN_HOME = "Special Settings"
#: Simon (2026-12-02: "Can we put new items ABOVE custom code in the tree?" - proven in the emulator: pages under
#: Adjustments and under Machine Settings, settings straight on Machine Settings; a setting straight on the Adjustments
#: list is not shown by the game): where an owner's page hangs (``under``), and the settings on Machine Settings itself
#: (``machine``)
UNDER = ("custom", "machine", "adjust")
MACHINE_HOME = "Machine Settings"
#: Simon (2026-12-02: "I want ONE more folder level allowable"): a page (folder) may sit in another (``in``: the other's
#: ``id``), one level deep - a folder in a folder holds no folders
FOLDER_DEPTH = 3
#: Simon (2026-12-03: "do you think we need special settings at all. It could just be a folder like all the others?" -
#: "Yes, do both", with three folder levels): Special Settings is an ordinary folder under Machine Settings. A layout
#: saved before (settings on Special Settings itself, "home", and folders "under" it) is read as that folder - this
#: id - holding them; the page the game does not use (category 15) is then left empty, which the game does not list
SPECIAL_ID = "special"


#: Simon (2026-12-02: "Come up with good groupings, good folder names then I will manually adjust and we will make a
#: 'default' (automatic)"): PAD's own layout of the service menu, everything under Custom Code - EDITION on Custom Code
#: itself (the version that starts), then a folder for each kind: ``(name, [keys], [(sub-folder name, [keys])])``. A
#: folder takes the game's rows a page (two on Godzilla 1.16); more go on a sub-folder "<name> 2"
DEFAULT_HOME = ("edition",)
DEFAULT_FOLDERS = (
    ("Look & Sound", ("themes", "image_set", "music_mode", "audio_profile"), (("Picture", ("brightness", "contrast", "saturation")),)),
    ("Players", ("difficulty", "handicap", "saved_progress", "prolonged_comp"), ()),
    ("Co-op & Teams", ("alt_avail", "alt_pick", "coop_play"), (("Co-op Options", ("alt_style", "online_coop")),
                                                                ("Characters & Awards", ("coop_pick_time",
                                                                                         "coop_awards")))),
    ("Accessibility", ("colour_blind", "spoken_scores", "captions", *MS.CAPTION_LOOKS), ()),
    ("Boot Menu", ("boot_show", "boot_timer"), (("Flipper", ("boot_flip",)),)),
    ("Extras", ("video_modes", "game_history", "quiet_hours", "play_times", "race_best", "duel", "mode_select", "practice_save", "practice_idle"),
     (("Split Flipper Battle", ("battle_menu", "battle_rounds", "battle_trounds", "battle_combo", "battle_power", "battle_allies", "battle_tourney", "battle_simple", "battle_helper", "battle_idle")),)),
    ("Start Menu", ("custom_menus", "menu_countdown", "timed_game"), ()),                                    # Simon (2026-12-14)
)


#: Simon (2026-12-03: "this for the time being is the 'Example' setting", then "the way the menu is now is the default
#: for all settings in as they are now. Please build auto from this retaining all names as they stand"): the layout
#: Simon made on Godzilla 1.16, as he left it - folders in this order (a folder's place among the folders beside it is
#: its order here) and his names for three settings. Example layout shows it whole; Automatic lays the switched-on
#: settings out the same way (:func:`auto_layout`)
#: Simon (2026-12-05: "example should use the saved file 'Service menu layout.json' which has some example folders
#: setup in silly places to make sure users know they can do that"): his saved layout - a folder under Adjustments,
#: an empty one beside Custom Code under Machine Settings, and Saved Progress and Edition on Machine Settings itself
EXAMPLE_LAYOUT = {
    "machine": ["saved_progress", "edition"],
    "pages": [
        {"id": "x_look", "name": "Look & Sound", "keys": ["themes", "image_set", "music_mode", "audio_profile"],
         "under": "machine", "in": "x_cc"},
        {"id": "x_players", "name": "Players", "keys": ["difficulty", "handicap", "prolonged_comp"], "under": "machine", "in": "x_cc"},
        {"id": "x_alt", "name": "Alternative Modes", "keys": ["online_coop"], "under": "machine", "in": "x_cc"},
        {"id": "x_altx", "name": "Alt. Mode Extras", "keys": ["coop_pick_time", "coop_awards"], "under": "machine",
         "in": "x_alt"},
        {"id": "x_access", "name": "Accessibility", "keys": ["colour_blind", "spoken_scores", "captions", *MS.CAPTION_LOOKS], "under": "machine",
         "in": "x_cc"},
        {"id": "x_boot", "name": "Boot Menu", "keys": ["boot_show", "boot_timer", "boot_flip"], "under": "machine",
         "in": "x_cc"},
        {"id": "x_extras", "name": "Extras", "keys": ["game_history", "quiet_hours", "play_times", "race_best", "duel"], "under": "machine", "in": "x_cc"},
        {"id": "x_start", "name": "Start Menu", "keys": ["custom_menus", "menu_countdown", "timed_game"], "under": "machine",
         "in": "x_cc"},                                                         # Simon (2026-12-14)
        {"id": "x_alto", "name": "Alt. Mode Options", "keys": ["alt_avail", "alt_pick", "alt_style"], "under": "machine",
         "in": "x_alt"},
        {"id": "x_adjust", "name": "Just a folder here", "keys": ["video_modes"], "under": "adjust"},
        {"id": "x_cc", "name": "Custom Code", "keys": [], "under": "machine"},
        {"id": "x_another", "name": "Another folder here", "keys": [], "under": "machine"},
    ],
    "names": {"coop_awards": "CO-OP/Teams Awards", "alt_avail": "Alt. Modes Available",
              "coop_pick_time": "Character Pick Timer"},
}
#: where Automatic puts a switched-on setting the example has no room or place for
AUTO_SPILL = "Other Settings"


def example_layout(keys, most):
    """``{"home", "machine", "pages", "names"}``: :data:`EXAMPLE_LAYOUT` for the settings *keys* (a setting the game
    does not have is left out), *most* settings a folder (any past that are left unplaced, in the Settings panel)."""
    keys = set(keys)
    most = max(1, int(most))
    pages = [dict(p, keys=[k for k in p["keys"] if k in keys][:most]) for p in EXAMPLE_LAYOUT["pages"]]
    machine = [k for k in EXAMPLE_LAYOUT["machine"] if k in keys][:most]
    names = {k: v for k, v in EXAMPLE_LAYOUT["names"].items() if k in keys}
    return {"home": [], "machine": machine, "pages": _page_ids(pages), "names": names}


def auto_layout(keys, most):
    """Simon (2026-12-03): Automatic built from the example - :func:`example_layout` of the switched-on settings *keys*,
    a folder with nothing in it (or below it) left out, and any setting with no room or no place in the example on
    "Other Settings" folders inside the top folder."""
    keys = list(keys)
    most = max(1, int(most))
    ex = example_layout(keys, most)
    pages = ex["pages"]
    while True:                                     # folders holding nothing, at any depth
        full = {p["id"] for p in pages if p["keys"]} | {p.get("in") for p in pages if p.get("in")}
        keep = [p for p in pages if p["id"] in full]
        if len(keep) == len(pages):
            break
        pages = keep
    placed = {k for p in pages for k in p["keys"]} | set(ex["machine"])
    rest = [k for k in keys if k not in placed]
    if rest:
        tops = [p for p in pages if not p.get("in") and p.get("under") == "machine"]
        top = tops[0]["id"] if tops else None
        for n in range(0, len(rest), most):
            pages.append(dict({"id": "x_more%d" % (n // most), "keys": rest[n:n + most], "under": "machine",
                               "name": AUTO_SPILL if n == 0 else "%s %d" % (AUTO_SPILL, n // most + 1)},
                              **({"in": top} if top else {})))
    return dict(ex, pages=_page_ids(pages))


def default_layout(keys, most):
    """``{"home": [...], "machine": [], "pages": [...]}``: PAD's own layout (:data:`DEFAULT_FOLDERS`) of the settings
    *keys*, *most* settings a folder (EDITION a row of its own); a folder with none of *keys* is left out, a setting it
    does not name goes on "Other Settings"."""
    keys = list(keys)
    most = max(1, int(most))
    home = [k for k in DEFAULT_HOME if k in keys]
    pages, used = [], set(home)

    def chunks(have):
        return [have[n:n + most] for n in range(0, len(have), most)] or [[]]

    for name, mine, subs in DEFAULT_FOLDERS:
        have = [k for k in mine if k in keys]
        subs_have = [(sname, [k for k in skeys if k in keys]) for sname, skeys in subs]
        if not have and not any(h for _n, h in subs_have):
            continue
        used.update(have)
        parts = chunks(have)
        pid = "d%d" % len(pages)
        pages.append({"id": pid, "name": name, "keys": parts[0]})
        inner = [("%s %d" % (name, n + 2), part) for n, part in enumerate(parts[1:])]
        for sname, shave in subs_have:
            used.update(shave)
            inner += [(sname if n == 0 else "%s %d" % (sname, n + 1), part) for n, part in enumerate(chunks(shave)) if part]
        for sname, part in inner:
            pages.append({"id": "d%d" % len(pages), "name": sname[:PAGE_NAME_MAX], "keys": part, "in": pid})
    rest = [k for k in keys if k not in used]
    for n, part in enumerate(chunks(rest) if rest else []):
        pages.append({"id": "d%d" % len(pages), "name": "Other Settings" if n == 0 else "Other Settings %d" % (n + 1),
                      "keys": part})
    # Simon (2026-12-03): Special Settings is a folder like the others - PAD's folders go inside it
    for p in pages:
        p["in"] = p.get("in") or SPECIAL_ID
        p["under"] = "machine"
    folder = {"id": SPECIAL_ID, "name": OWN_HOME, "keys": home, "under": "machine"}
    return {"home": [], "machine": [], "pages": [folder] + pages}


def _page_ids(pages):
    """Each page of *pages* given an ``id`` (kept, else "p<n>") and its ``in`` checked: a folder it names that is not a
    folder in a folder itself, else none."""
    out, seen = [], set()
    for n, p in enumerate(pages):
        pid = str(p.get("id") or "") or "p%d" % n
        while pid in seen:
            pid += "_"
        seen.add(pid)
        out.append(dict(p, id=pid))
    tops = {p["id"]: p for p in out}
    for p in out:
        if p.get("in") not in tops or p.get("in") == p["id"]:
            p.pop("in", None)

    def depth(p, seen=()):
        dad = tops.get(p.get("in"))
        if dad is None:
            return 1
        if dad["id"] in seen:                        # PR #63 review: folders inside each other in a loop - too deep,
            return FOLDER_DEPTH + 1                 # so one comes out (as the one-level rule once did)
        return 1 + depth(dad, seen + (p["id"],))

    # Simon (2026-12-03): three levels - a folder deeper than that comes out of its folder (the deepest go first, so the
    # folders above them keep their place)
    for p in sorted(out, key=lambda q: -depth(q)):
        if p.get("in") and depth(p) > FOLDER_DEPTH:
            p.pop("in", None)
    for p in out:                                   # a folder in a folder hangs where its top folder does
        top = p
        for _n in range(FOLDER_DEPTH + 1):
            if not top.get("in"):
                break
            top = tops[top["in"]]
        if p is not top:
            p["under"] = top.get("under", "custom")
    return out


#: Simon (2026-12-10: "Currently we cannot alter the service menu helper text. We need to be able to do this"): the
#: owner's help line for a setting or a folder, kept up to this many characters (the machine screen's box limits it to
#: the room the game has, :func:`help_room`)
HELP_MAX = 80


def _clean_help(text):
    return _clean_name(text, HELP_MAX)


def _clean_name(text, most):
    """*text* as a menu can show it: printable ASCII, single spaces, at most *most* characters."""
    text = "".join(c if 32 <= ord(c) < 127 else " " for c in str(text or ""))
    return " ".join(text.split())[:most].strip()


def layout_shape(data):
    """Simon (2026-12-05): a layout's folders and settings as a comparable value - each folder's name, where it hangs
    (its parent folder's name, else Machine Settings / Adjustments) and its settings, in order; ids left out."""
    pages = data.get("pages") or []
    by_id = {p.get("id"): p for p in pages}
    folders = tuple((p.get("name"), p.get("under", "custom"), (by_id.get(p.get("in")) or {}).get("name"),
                     tuple(p.get("keys") or ())) for p in pages)
    return folders, tuple(data.get("machine") or ()), tuple(data.get("home") or ())


def untouched(project):
    """Simon (2026-12-05): True when the project's Service menu was never laid out, ticked or cleared (the Service menu
    tab then starts it on the Example layout)."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: leave it alone
        return False
    if not isinstance(raw, dict):
        return raw is None
    return not (any(k in raw for k in ("pages", "home", "machine", "cleared")) or raw.get("on") or raw.get("coop"))


def load(project):
    """``{"order": [...], "on": [...], "coop": bool, "pages": [...], "names": {...}}`` from the project's sidecar
    (empty when none). *coop*: co-op play was switched on by ticking its row here (so unticking it there switches it
    off again). Simon (2026-12-02): *pages* and *names*, the owner's own (empty: PAD's)."""
    out = {"order": [], "on": [], "coop": False, "pages": [], "names": {}, "home": [], "machine": [], "values": {},
           "roots": {}, "cleared": False, "helps": {}, "most": {}}
    if not project:
        return out
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return out
    if isinstance(raw, dict) and isinstance(raw.get("order"), list):
        out["order"] = [k for k in raw["order"] if isinstance(k, str)]
    if isinstance(raw, dict) and isinstance(raw.get("on"), list):
        out["on"] = [k for k in raw["on"] if k in TICK_KEYS]
    if isinstance(raw, dict):
        out["coop"] = raw.get("coop") is True
        # Simon (2026-12-03: "we had better have a 'Clear' button"): the owner emptied the map - nothing in the menu,
        # rather than PAD's own grouping
        out["cleared"] = raw.get("cleared") is True
    if isinstance(raw, dict) and isinstance(raw.get("pages"), list):
        for p in raw["pages"]:
            if isinstance(p, dict) and isinstance(p.get("keys"), list):
                out["pages"].append(dict({"name": _clean_name(p.get("name"), PAGE_NAME_MAX) or "Settings",
                                          "keys": [k for k in p["keys"] if isinstance(k, str)],
                                          "under": p.get("under") if p.get("under") in UNDER else "custom"},
                                         **{k: str(p[k]) for k in ("id", "in") if p.get(k)},
                                         **({"help": _clean_help(p["help"])} if _clean_help(p.get("help")) else {})))
        out["pages"] = _page_ids(out["pages"])
    if isinstance(raw, dict) and isinstance(raw.get("home"), list):     # Simon: settings on Custom Code itself
        out["home"] = [k for k in raw["home"] if isinstance(k, str)]
    if isinstance(raw, dict) and isinstance(raw.get("machine"), list):  # Simon: settings on Machine Settings itself
        out["machine"] = [k for k in raw["machine"] if isinstance(k, str)]
    if isinstance(raw, dict) and isinstance(raw.get("names"), dict):
        out["names"] = {k: _clean_name(v, 40) for k, v in raw["names"].items()
                        if isinstance(k, str) and _clean_name(v, 40)}
    if isinstance(raw, dict) and isinstance(raw.get("helps"), dict):   # Simon (2026-12-10): the owner's help lines
        out["helps"] = {k: _clean_help(v) for k, v in raw["helps"].items() if isinstance(k, str) and _clean_help(v)}
    if isinstance(raw, dict) and isinstance(raw.get("values"), dict):  # Simon: the value each setting starts at
        out["values"] = {k: int(v) for k, v in raw["values"].items()
                         if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 1}
    if isinstance(raw, dict) and isinstance(raw.get("most"), dict):    # PAD-2068: a row's top value, seconds
        out["most"] = _mosts_of(raw["most"])
    if isinstance(raw, dict) and isinstance(raw.get("roots"), dict):   # Simon (2026-12-03): the top pages' names
        out["roots"] = _roots_of(raw["roots"])
    return _special_as_folder(out)


def _special_as_folder(data):
    """Simon (2026-12-03): Special Settings an ordinary folder - a layout with settings on Special Settings itself
    (``home``) or folders under it (``under`` "custom") gets the folder :data:`SPECIAL_ID` under Machine Settings
    holding them, named as the owner named Special Settings. The folders keep their own folders."""
    pages = data["pages"]
    if not (data["home"] or any(p.get("under", "custom") == "custom" and not p.get("in") for p in pages)):
        return data
    sid = SPECIAL_ID
    while any(p["id"] == sid for p in pages):
        sid += "_"
    roots = dict(data.get("roots") or {})
    folder = {"id": sid, "name": roots.pop("custom", None) or OWN_HOME, "keys": list(data["home"]), "under": "machine"}
    moved = []
    for p in pages:
        p = dict(p)
        if p.get("under", "custom") == "custom":
            if not p.get("in"):
                p["in"] = sid
            p["under"] = "machine"
        moved.append(p)
    return dict(data, home=[], pages=_page_ids([folder] + moved), roots=roots)


#: Simon (2026-12-03: "Make Special Settings and the other main panels name editable if this is possible"): the top
#: pages the owner can name - Special Settings (written over a page the game does not use) and Machine Settings (the
#: game's own page, its name rewritten in place). Adjustments is not one: its name is not in the game's table of page
#: names, so there is nothing to rewrite.
ROOT_NAMES = ("custom", "machine")


#: PAD-2068: the rows whose top value the owner picks (PRACTICE BALL SAVE: mode_select.SAVE_MOSTS; PAD-2069 round 2,
#: PRACTICE AUTO QUIT: mode_select.IDLE_MOSTS)
MOST_KEYS = (PSAVE_KEY, PIDLE_KEY)


def _most_choices(key):
    from . import mode_select as MSel
    return {PSAVE_KEY: MSel.SAVE_MOSTS, PIDLE_KEY: MSel.IDLE_MOSTS}.get(key, ())


def most_default(key):
    """The top row *key* offers when the owner picked none (seconds), or None for a row without one."""
    from . import mode_select as MSel
    return {PSAVE_KEY: MSel.SAVE_MOST_DEFAULT, PIDLE_KEY: MSel.IDLE_MOST_DEFAULT}.get(key)


def _mosts_of(raw):
    """PAD-2068: ``{key: top}`` kept from *raw*: a known row and one of its tops, the default left out."""
    out = {}
    for k, v in (raw or {}).items():
        if k in MOST_KEYS and isinstance(v, int) and not isinstance(v, bool) and v in _most_choices(k):
            if v != most_default(k):
                out[k] = v
    return out


def most_of(project, key):
    """PAD-2068: the top value the owner picked for row *key* (PRACTICE BALL SAVE: seconds), or None for the default."""
    try:
        return load(project)["most"].get(key)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: the default
        return None


def _roots_of(raw):
    return {k: _clean_name(v, PAGE_NAME_MAX) for k, v in raw.items()
            if k in ROOT_NAMES and isinstance(v, str) and _clean_name(v, PAGE_NAME_MAX)}


def save(project, data):
    from ...core import staged_changes
    side = staged_changes.load(project)
    order = list(data.get("order") or [])
    on = [k for k in TICK_KEYS if k in (data.get("on") or ())]
    coop = data.get("coop") is True
    pages = [dict({"name": _clean_name(p.get("name"), PAGE_NAME_MAX) or "Settings", "keys": list(p.get("keys") or [])},
                  **({"under": p["under"]} if p.get("under") in UNDER[1:] else {}),
                  **{k: str(p[k]) for k in ("id", "in") if p.get(k)},
                  **({"help": _clean_help(p["help"])} if _clean_help(p.get("help")) else {}))
             for p in _page_ids([p for p in (data.get("pages") or []) if isinstance(p, dict)])]
    for p in pages:                                 # "custom" is the default: not written
        if p.get("under") == "custom":
            p.pop("under")
    names = {k: _clean_name(v, 40) for k, v in (data.get("names") or {}).items() if _clean_name(v, 40)}
    home = [k for k in (data.get("home") or []) if isinstance(k, str)]
    machine = [k for k in (data.get("machine") or []) if isinstance(k, str)]
    values = {k: int(v) for k, v in (data.get("values") or {}).items() if isinstance(v, int) and v >= 1}
    roots = _roots_of(data.get("roots") or {})
    helps = {k: _clean_help(v) for k, v in (data.get("helps") or {}).items() if isinstance(k, str) and _clean_help(v)}
    most = _mosts_of(data.get("most") or {})
    cleared = data.get("cleared") is True and not (pages or home or machine)
    if order or on or coop or pages or names or home or machine or values or roots or cleared or helps or most:
        side[STAGED_KEY] = {k: v for k, v in (("order", order), ("on", on), ("coop", coop), ("pages", pages),
                                              ("names", names), ("home", home), ("machine", machine),
                                              ("values", values), ("roots", roots), ("cleared", cleared),
                                              ("helps", helps), ("most", most)) if v}
    else:
        side.pop(STAGED_KEY, None)
    staged_changes.save(project, side)


def arrange(project, jobs, log=None):
    """The build's menu jobs (None left out) in the owner's order: keys they ordered first, as ordered, then the rest as
    the engine has them (Spike 2)."""
    jobs = [j for j in jobs if j is not None]
    mine = load(project)
    order = mine["order"]
    rank = {k: n for n, k in enumerate(order)}
    out = [j for _n, j in sorted(enumerate(jobs), key=lambda x: (rank.get(x[1].KEY, len(order)), x[0]))]
    # Simon (2026-12-02): the owner's pages (each setting told its page, in the pages' order) and names
    place = {k: (n, p["name"]) for n, p in enumerate(mine["pages"]) for k in p["keys"]}
    place.update({k: (-1, OWN_HOME) for k in mine["home"]})            # Simon: on Custom Code itself
    place.update({k: (-2, MACHINE_HOME) for k in mine["machine"]})     # Simon: on Machine Settings itself
    under = {k: p["under"] for p in mine["pages"] for k in p["keys"] if p.get("under", "custom") != "custom"}
    # Simon (2026-12-02: "I want ONE more folder level allowable"): the owner's folders as a tree, empty ones too (a
    # folder holding only folders is made), told to every setting: (index, name, under, index of the folder it is in)
    ids = {p["id"]: n for n, p in enumerate(mine["pages"])}
    # Simon (2026-12-10): a folder's help line of the owner's rides as the fifth item ("" = PAD's, naming what is in it)
    tree = tuple((n, p["name"], p.get("under", "custom"), ids.get(p.get("in")), p.get("help") or "")
                 for n, p in enumerate(mine["pages"]))
    if place:
        at = {k: i for p in mine["pages"] for i, k in enumerate(p["keys"])}
        at.update({k: i for i, k in enumerate(mine["home"])})
        at.update({k: i for i, k in enumerate(mine["machine"])})
        out = [j for _n, j in sorted(enumerate(out), key=lambda x: (
            (0, place[x[1].KEY][0], at[x[1].KEY]) if x[1].KEY in place else (1, 0, x[0])))]
    # Simon (2026-12-02: "allow the user to click in a settings box to choose a value to set the setting at by
    # default. If the setting is put in the service menu it will inherit that setting. If they don't it will ALWAYS have
    # that setting"): the chosen value is the row's default; a setting the owner placed nowhere (the map's Settings
    # panel) has no row and keeps that value (menu_settings.plan_pages, FIXED_OK)
    laid_out = bool(mine["pages"] or mine["home"] or mine["machine"] or mine.get("cleared"))
    for j in out:
        extra = {}
        if j.KEY in mine["values"]:
            extra["default"] = mine["values"][j.KEY]
            if isinstance(getattr(j, "count", None), int) and j.count > 0:   # PAD-2068: a top lowered since
                extra["default"] = min(extra["default"], j.count)
        if laid_out and j.KEY not in place:
            extra["pool"] = True
        if j.KEY in place:
            extra["page"] = place[j.KEY]
            extra["pos"] = at[j.KEY]
        if j.KEY in under:
            extra["under"] = under[j.KEY]
        if mine["names"].get(j.KEY):
            extra["caption"] = mine["names"][j.KEY]
        if mine["helps"].get(j.KEY):                    # Simon (2026-12-10): the owner's help line for it
            extra["owner_help"] = mine["helps"][j.KEY]
        if tree:
            extra["tree"] = tree
        if mine["roots"]:
            extra["roots"] = dict(mine["roots"])          # Simon (2026-12-03): the top pages' own names
        if extra:
            _dress(j, extra)
    return out


def _dress(job, extra):
    """*job*'s ``wanted()`` with *extra* in its options (the owner's page and name for it)."""
    base = getattr(job, "_undressed", None) or job.wanted

    def wanted():
        w = tuple(base())
        if len(w) == 3:
            w += ({},)
        more = dict(extra)
        if "default" in more and not 1 <= int(more["default"]) <= int(w[1]):     # a value the setting no longer has
            more.pop("default")
        # Simon (2026-12-10): a stand-in row keeps saying it does nothing yet - the owner's help shows once it is set up
        if w[3].get("placeholder"):
            more.pop("owner_help", None)
        return w[:3] + (dict(w[3], **more),)
    job._undressed = base
    job.wanted = wanted


def _spare_help_room(t, spare):
    """The shortest help line of the game's spare rows *spare* (names): where a setting of ours puts its help."""
    rooms = []
    for name in spare:
        try:
            rooms.append(MS._row_places(t, t.by_name[name])[2])
        except Exception:                               # noqa: BLE001 - a row we cannot read: not counted
            continue
    return min(rooms, default=0) or 63


def _desc(t, i):
    return t._off(t.table_va + i * t.elem)


def _caption(t, i):
    row = MS._row_caption_line(t, i)
    if row is not None and row[1]:
        return row[1]
    return " ".join(w.capitalize() if w.isalpha() else w for w in menu_label(t, i).split())


def _help(t, i):
    try:
        if getattr(t, "wide", False):                 # Spike 3: the table names its fields
            return t._cstr(t.word(t.field_off(i, "help")), 200) or ""
        return t._cstr(struct.unpack_from("<I", t.data, _desc(t, i) + OFF_MENU_HELP)[0], 200) or ""
    except Exception:                                   # noqa: BLE001
        return ""


def _word(kind, v):
    """How the menu shows value *v* of display kind *kind* (``""`` when the game words it itself)."""
    k = kind & 0xffff
    if k in KIND_WORDS and v in (0, 1):
        return KIND_WORDS[k][v]
    if k == KIND_NUMBER:
        return str(v)
    return ""


def _game_row(t, i):
    e = t.entry(i)
    try:
        kind = MS._kind_at(t, i) if t.elem == MS._kind_elem(t) else 0
    except Exception:                                   # noqa: BLE001
        kind = 0
    word = _word(kind, e["default"])
    return {"id": i, "caption": _caption(t, i), "help": _help(t, i), "ours": False, "value": word,
            "default": word, "name": menu_label(t, i)}


def _our_row(s, kind_words):
    """One of ours: its values as the menu will show them (low..), default first."""
    words = kind_words.get(s.kind) if s.kind else None
    vals = [{"v": v, "text": (words[v] if words and v in (0, 1) else str(v))}
            for v in range(s.low, s.low + s.values * s.step, s.step)]
    text = next(x["text"] for x in vals if x["v"] == s.default)
    return {"id": s.id, "key": s.key, "caption": s.caption, "help": s.help, "ours": True, "values": vals,
            "value": text, "default": text, "name": MS.SETTINGS[s.key][1],
            **({"value_helps": list(s.live_help)} if s.live_help else {})}    # PAD-2846: the line at each value


def pages(raw, rows):
    """``{"pages": [...], "spare": n, "used": n, "shared": bool, "refused": {key: why}}`` for game program *raw*
    and the settings *rows* (:func:`wanted`). Each page: ``{"category", "name", "path", "rows"}``; a row:
    ``{"caption", "value", "default", "help", "ours", ...}``; the MORE SETTINGS row has ``options`` - each shared
    setting's row, which the row under it becomes when it is picked."""
    t = AdjustmentTable(raw, wide_ok=True)
    wide = bool(getattr(t, "wide", False))
    spare = MS.spare(t)
    out = {"pages": [], "spare": len(spare), "used": 0, "shared": False, "refused": {}, "wanted": [r[0] for r in rows],
           "wide": wide}
    settings, _w, cat, refused = MS.plan_many(t, rows) if rows else ([], {}, None, {})
    out["refused"] = {k: str(v) for k, v in refused.items()}
    table = cat if cat is not None else (MS.menu_table(t, MS.wide_consts(t)) if wide else MS.menu_table(t))
    if table is None:
        out["refused"] = {r[0]: "the game's operator menu pages could not be read" for r in rows}
        return out
    kinds = {}
    try:
        kinds[MS.onoff_kind(t)] = ("Off", "On")
    except MS.MenuSettingError:
        pass
    # Simon (2026-12-02): settings on sub-pages of Custom Code (menu_settings.plan_pages) - each page's rows are its
    # settings; Custom Code lists the pages
    subs = [s for s in settings if s.pages and not MS.is_slot(s)]
    out["fixed"] = {s.key: s.where for s in settings if MS.is_fixed(s)}     # Simon: no row, a value of its own
    slots = [s for s in settings if MS.is_slot(s)]
    sub_names = next((st.pages[9][2] for st in slots if len(st.pages) > 9), ())
    # Simon (2026-12-02): a sub-page hangs under Custom Code, Machine Settings or Adjustments
    parents = MS.page_parents(settings)
    # Simon (2026-12-13): the folders the card lists after their parent's settings (menu_settings.AFTER_ROWS_BIT)
    after = MS.pages_after(settings)
    machine_pg = MS.page_parent(t, MS.OWN_CATEGORY) if not wide else None
    adjust_pg = MS.page_parent(t, machine_pg) if machine_pg is not None else None
    # Simon (2026-12-03): the owner's names of Special Settings and Machine Settings, and the room each has
    roots = MS._roots(rows)
    out["root_room"] = {"custom": MS.page_name_room(t, MS.OWN_CATEGORY) if not wide else 0,
                        "machine": MS.page_name_room(t, machine_pg) if machine_pg is not None else 0}
    own_name = roots.get("custom") if roots.get("custom") and len(roots["custom"]) <= out["root_room"]["custom"] \
        else MS.OWN_PAGE
    out["roots"] = {"custom": own_name,
                    "machine": roots["machine"] if roots.get("machine")
                    and len(roots["machine"]) <= out["root_room"]["machine"] else MS.MACHINE_PAGE}
    own = [s for s in settings if not MS.is_shared(s) and not MS.is_slot(s)]
    shared = [s for s in settings if MS.is_shared(s) and not s.pages]
    out["used"] = len(own) + len(slots)
    out["shared"] = bool(shared)
    out["sub_pages"] = bool(subs)
    # Simon (2026-12-02): how many settings the sub-pages hold, so the tab can say when they no longer fit
    try:
        # Simon (2026-12-05, a card PAD gave folders): measured on the program as the Write plans it, the earlier
        # folders undone (menu_settings.ungrown) - read as left, it had no page tree and every folder looked full
        tr = t
        if not wide:
            undone = MS.ungrown(t)
            if undone is not None:
                tr = undone[0]
        cat0 = MS.menu_table(tr)
        tree = MS.page_tree(tr) if not wide else None
        free = MS.free_pages(tr, cat0) if tree else []
        got = MS._page_entries(tr) if tree else None
        # the Write adds pages when the game's page count can be raised (menu_settings.page_table_grow)
        grow = MS.MAX_NEW_PAGES if got and MS.page_count_word(tr, tree[0], got[1]) else 0
        pages_n = len(free) + grow
        # Simon (2026-12-03): on sub-pages EDITION is a shared setting (menu_settings.PAGES_NOT_SHARED) - it costs no
        # row of its own, so a folder holds as many with it as without; elsewhere it is still a row of the game's own
        mine = MS.PAGES_NOT_SHARED if pages_n else MS.NOT_SHARED
        n_own = len([r for r in rows if r[0] in mine and not (len(r) > 3 and r[3].get("pool"))])
        rows_a_page = max(0, min(len(MS.SLOT_KEYS), len(spare) - n_own))
        n_other = len([r for r in rows if r[0] in MS.NOT_SHARED and r[0] != MS.EDITION])
        out["rows_no_ed"] = max(0, min(len(MS.SLOT_KEYS), len(spare) - n_other))
        out["rows_ed"] = out["rows_no_ed"] if pages_n else max(0, min(len(MS.SLOT_KEYS), len(spare) - n_other - 1))
        out["sub_room"] = min(MS.MSET_MAX, pages_n * rows_a_page) if pages_n else 0
        out["rows_a_page"] = rows_a_page
        # Simon (2026-12-02): the most characters an owner's name for a setting may have - the shortest row's room
        out["name_room"] = min((st.pages[4] for st in slots), default=0) or min(
            (len(st.caption) for st in own if st.caption), default=16)
        out["sub_count"] = pages_n
        # Simon (2026-12-10): the most characters an owner's help line for a setting may have - the shortest help line
        # a setting of ours may land on (each sub-page row's, else each spare row's); a folder's is the runtime's own
        out["help_room"] = min(HELP_MAX, min((st.pages[2] for st in slots), default=0) or _spare_help_room(t, spare))
        out["folder_help_room"] = MS.FOLDER_HELP_ROOM
    except Exception:                                   # noqa: BLE001 - the tab says nothing of them then
        out["sub_room"] = out["sub_count"] = 0
    if isinstance(table, MS.StandardList):            # round 4: the games without a category table (22 of 53)
        out["pages"] = _standard_pages(t, table, own, shared, kinds)
        return out
    listed = {i for c, k, i in table.records if k == MS.KIND_ADJUSTMENT}
    names = ({c: n.replace("&trade;", "") for c, n in MS.wide_category_names(t).items()} if wide
             else category_names(t))
    # round 4: every Machine Settings page, in the menu's order, whether or not one of ours is on it (the menu as it
    # is, to see before adding to it), and any other page that carries one of ours after them
    filled = _category_rows(t)
    machine = _machine_pages(table, filled)
    # round 5: a page of our own (menu_settings.own_page) is listed in its place among them, by its new name
    machine = sorted(set(machine) | {s.category for s in own if s.category in MACHINE_PAGES})
    # Simon (2026-12-02): Custom Code is listed for its sub-pages too - when anything is left on it
    cc_used = any(s.category == MS.OWN_CATEGORY for s in own) or any(
        parents.get(sp, MS.OWN_CATEGORY) == MS.OWN_CATEGORY for sp, *_r in sub_names) or any(
        s.category == MS.OWN_CATEGORY for s in subs)
    if cc_used and (subs or sub_names) and not wide:
        machine = sorted(set(machine) | {MS.OWN_CATEGORY})
    if cc_used and not wide:
        names[MS.OWN_CATEGORY] = own_name
    if machine_pg is not None and not wide:
        names[machine_pg] = out["roots"]["machine"]
    out["own"] = own_name if cc_used else ""
    # the page's help on the Machine Settings list, as menu_settings.own_page writes it (Simon and David: an asterisk
    # on a setting that takes effect on the next power-up, and the help line saying so)
    out["own_help"] = (MS.OWN_HELP_POWER_UP[0] if any(s.key in MS.POWER_UP for s in own) else MS.OWN_HELP) \
        if out["own"] else ""
    out["machine_list"] = [names.get(c, "Page %d" % c) for c in machine]
    sub_ids = {sp for sp, *_r in sub_names}
    placed0 = [x for x in settings if not MS.is_slot(x) and not MS.is_fixed(x) and (x.pages or not MS.is_shared(x))]
    # Simon (2026-12-02): the pages of ours under Machine Settings and Adjustments (a page's pages come before its
    # rows at the machine), and the settings on Machine Settings itself
    out["machine_links"] = [{"name": sname, "link": sp, "help": _hp, "after": sp in after}
                            for sp, _l, _h, sname, _hp in sub_names
                            if machine_pg is not None and parents.get(sp) == machine_pg]
    out["adjust_links"] = [{"name": sname, "link": sp, "help": _hp, "after": sp in after}
                           for sp, _l, _h, sname, _hp in sub_names
                           if adjust_pg is not None and parents.get(sp) == adjust_pg]
    out["machine_rows"] = [_our_row(x, kinds) for x in placed0 if machine_pg is not None and x.category == machine_pg]
    # Simon (2026-12-02): a page's rows of ours in the order the card lists them (the owner's), EDITION wherever it is
    # put and settings on Custom Code itself among them
    placed = [x for x in settings if not MS.is_slot(x) and not MS.is_fixed(x) and (x.pages or not MS.is_shared(x))]
    if subs or sub_names:
        cats = machine + sorted(({x.category for x in own} | ({MS.OWN_CATEGORY} if cc_used else set()))
                                - set(machine) - sub_ids - {machine_pg})
    else:
        cats = machine + sorted({x.category for x in own} - set(machine))
    for category in cats:
        page = []
        for c, k, i in table.records:
            if c == category and k == MS.KIND_ADJUSTMENT and i not in {x.id for x in own} | {x.id for x in slots}:
                page.append(_game_row(t, i))
        if subs or sub_names:
            page += [_our_row(x, kinds) for x in placed if x.category == category]
        else:
            page += _ours_rows([x for x in own if x.category == category], shared, kinds)
        page += [_game_row(t, i) for i in filled.get(category, ()) if i not in listed]
        page_rank = machine.index(category) if category in machine else None
        name = names.get(category) or ((table.where(category) if hasattr(table, "where") else "") or "").split(
            " > ")[-1] or "Page %d" % category
        if category == MS.OWN_CATEGORY:
            # Simon (2026-12-02): the sub-pages, listed first - the machine lists a page's pages above its rows;
            # Simon (2026-12-13): those marked to come after the rows below them
            links = [{"id": None, "key": "page:%d" % sp, "caption": sname, "help": shelp, "ours": True,
                      "values": None, "value": "", "default": "", "link": sp, "name": sname}
                     for sp, _line, _hp, sname, shelp in sub_names
                     if parents.get(sp, MS.OWN_CATEGORY) == MS.OWN_CATEGORY]
            page = ([x for x in links if x["link"] not in after] + page
                    + [x for x in links if x["link"] in after])
        out["pages"].append({"category": category, "name": name, "rows": page, "rank": page_rank,
                             "path": "Adjustments > %s > %s" % (names.get(3, "Machine Settings"), name),
                             "ours": any(r["ours"] for r in page)})
    sub_name = {sp: sname for sp, _l, _h, sname, _hp in sub_names}

    def path_of(sp):
        dad = parents.get(sp, MS.OWN_CATEGORY)
        if dad == MS.OWN_CATEGORY:
            return "Adjustments > %s > %s > %s" % (names.get(3, "Machine Settings"), own_name, sub_name[sp])
        if dad == machine_pg:
            return "Adjustments > %s > %s" % (names.get(3, "Machine Settings"), sub_name[sp])
        if dad in sub_name and dad != sp:           # Simon (2026-12-02): a folder in a folder
            return "%s > %s" % (path_of(dad), sub_name[sp])
        return "Adjustments > %s" % sub_name[sp]

    def root_of(sp):
        dad = parents.get(sp, MS.OWN_CATEGORY)
        if dad in sub_name and dad != sp:
            return root_of(dad)
        return "custom" if dad == MS.OWN_CATEGORY else "machine" if dad == machine_pg else "adjust"
    for sp, _line, _hp, sname, _shelp in sub_names:
        # Simon (2026-12-02: "ONE more folder level"): a folder lists the folders in it first, as the machine does
        links = [{"id": None, "key": "page:%d" % c, "caption": cname, "help": chelp, "ours": True, "values": None,
                  "value": "", "default": "", "link": c, "name": cname}
                 for c, _l, _h, cname, chelp in sub_names if parents.get(c) == sp and c != sp]
        # Simon (2026-12-13): the folders marked to come after the folder's own settings list below them
        rows_here = ([x for x in links if x["link"] not in after]
                     + [_our_row(x, kinds) for x in placed if x.category == sp]
                     + [x for x in links if x["link"] in after])
        dad = parents.get(sp, MS.OWN_CATEGORY)
        out["pages"].append({"category": sp, "name": sname, "rows": rows_here, "rank": None, "parent": dad,
                             "under": root_of(sp), "path": path_of(sp), "ours": True})
    return out


def _ours_rows(own, shared, kinds):
    """The rows of ours *own* as the menu shows them: MORE SETTINGS with each shared setting as an option, the row under
    it as the first of them."""
    out = []
    for s in own:
        row = _our_row(s, kinds)
        if s.key == MS.MORE_SELECT:
            row["options"] = [dict(_our_row(o, kinds), setting=o.key) for o in shared]
            row["values"] = [{"v": k + 1, "text": str(k + 1)} for k in range(len(shared))]
            row["help"] = s.help
            # Simon (2026-12-02): its help names the setting each number picks, as the runtime writes it
            room = max(len(s.help), 63)
            row["pick_helps"] = [MS.pick_help(o.shared[0], o.caption, room) for o in shared]
        if s.key == MS.MORE_VALUE:
            first = shared[0]
            row = dict(_our_row(first, kinds), shared_value=True, key=MS.MORE_VALUE, setting=first.key)
        out.append(row)
    return out


#: round 4: a game without a category table (:class:`.menu_settings.StandardList`) has two Adjustments pages; ours go
#: at the end of Standard Adjustments (PAD-724)
STANDARD_PAGES = (("Standard Adjustments", "list"), ("Feature Adjustments", "range"))


def _standard_pages(t, table, own, shared, kinds):
    from . import menu_visibility as MV
    reading = MV.MenuVisibility(t)
    feature = []
    try:
        feature = next((list(ids) for kind, ids, _c, _a in reading._pages_raw() if kind == "range" and ids), [])
    except Exception:                                   # noqa: BLE001 - the Standard page alone, then
        feature = []
    ours = {s.id for s in own}
    std = [_game_row(t, i) for i in table.ids if i not in ours] + _ours_rows(own, shared, kinds)
    out = [{"category": -1, "name": "Standard Adjustments", "rows": std, "rank": STANDARD_RANK["Standard Adjustments"],
            "path": "Adjustments > Standard Adjustments", "ours": bool(own), "style": "dmd",
            "label": "STANDARD ADJUSTMENT"}]
    if feature:
        out.append({"category": -2, "name": "Feature Adjustments", "rows": [_game_row(t, i) for i in feature],
                    "rank": STANDARD_RANK["Feature Adjustments"], "path": "Adjustments > Feature Adjustments",
                    "ours": False, "style": "dmd", "label": "FEATURE ADJUSTMENT"})
    return out


#: where the two pages sit in Adjustments on those games, for the real menu's walk: its icons are STANDARD, FEATURE,
#: PREV, QUIT (Aerosmith LE 1.16 and Venom LE 1.07 in the emulator, a dot-matrix menu one adjustment a screen:
#: "STANDARD ADJUSTMENT #n", the row's caption, its value)
STANDARD_RANK = {"Standard Adjustments": 0, "Feature Adjustments": 1}


def category_names(t):
    """``{category: name}`` from the game's own table of page names (Spike 2): a line of five language pointers and a
    zero per category, category c c lines above the line that names INVALID (category 0) - read on Godzilla LE 1.16:
    9 Device Enables, 11 LCD/Lamp, 13 Audio Content, 16 Attract Mode, as its menu shows them. ``{}`` when not found."""
    raw = t.data
    out = {}
    zero = MS.category_name_line(t, 0)
    if zero is None:
        return out
    j = zero
    for c in range(1, 37):
        o = j - c * 24
        if o < 0:
            break
        w = struct.unpack_from("<6I", raw, o)
        if w[5] != 0 or t._off(w[0]) is None:
            break
        name = t._cstr(w[0], 60) or ""
        if not name or not all(32 <= ord(ch) < 127 for ch in name):
            break
        out[c] = name.replace("&trade;", "")
    return out


#: the category in a Spike 3 program's 64-byte row
OFF_CATEGORY_WIDE = 0x3a


def _category_rows(t):
    """``{category: [id, ...]}``: the rows the game puts on a page by the category each one carries, not by the table
    of pages (its devices, coils, its own sound and attract settings). PAD-2627: on Spike 3 the game takes them out of
    one range of ids and keeps some off by a mask (:class:`.menu_visibility.MenuVisibility64`)."""
    ids, off = (), OFF_CATEGORY
    if getattr(t, "wide", False):       # parity: dispatch, each era keeps the category in its own place
        from .menu_visibility import MenuVisibility64
        off, reading = OFF_CATEGORY_WIDE, MenuVisibility64(t)
        got = reading.range_getter()
        first, last = got[:2] if got is not None else (0, t.count - 1)
        off_menu = reading.hidden_rows()
        ids = [i for i in range(first, last + 1) if i not in off_menu]
    elif t.elem == 44:
        ids = range(FEATURE_FIRST, t.count)
    out = {}
    for i in ids:
        out.setdefault(struct.unpack_from("<H", t.data, _desc(t, i) + off)[0], []).append(i)
    return out


def _machine_pages(table, filled):
    """The Machine Settings pages, in the menu's order: categories 8-17 (:data:`MACHINE_PAGES`) that have rows, in the
    *table* of pages or by their own category (*filled*, :func:`_category_rows`). The machine leaves out the others."""
    have = {c for c, k, _i in table.records if k == MS.KIND_ADJUSTMENT} | set(filled)
    return sorted(c for c in have if c in MACHINE_PAGES)


# ---- which game program to read (round 4) ---------------------------------------------------------------------------
# David, trying the tab on his own project: "The card image could not be opened: ... No such file or directory:
# 'C:\\Users\\david\\OneDrive\\Desktop\\Godzilla Premium 1.16 Heisei Custom V1.99D Kaiju Edition.raw'" - "we need to
# make this work for all game images". A project outlives its card: the file it was extracted from is moved, renamed
# or deleted, while the same game and version sits in the project's own build folder, in the card library, or was read
# here before. The menu is the game program's, so any card of the project's game and version will do.
CARD_EXTS = (".raw", ".img", ".bin")
#: the most card files a search opens (each answer is cached per file size and time)
SEARCH_MAX = 80


def _settings_cards():
    """Card paths the app's settings name (every manufacturer's Extract input, Write original, Emulate card...)."""
    from ...core import config
    import json
    try:
        with open(config.SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o.lower().endswith(CARD_EXTS):
            out.append(o)
    walk(data)
    return out


def card_candidates(project, extra=()):
    """Card images that may hold *project*'s game program, best first: the cards the project records (its extract,
    its anchor's paths), then its own Write output (``build``), then *extra* and the app settings' cards, then every
    card file in the folders all of those are in. Paths only: whether each is there, and its game, is asked later."""
    from ...core import extract_source, project_file
    named = []
    try:
        rec = extract_source.read_extract_source(project) or {}
        named.append(rec.get("input_path") or "")
    except Exception:                                   # noqa: BLE001
        pass
    try:
        if project_file.has_anchor(project):
            a = project_file.load_anchor(project) or {}
            paths = a.get("paths") or {}
            named += [a.get("stock_image") or "", paths.get("write_original") or "", paths.get("extract_input") or "",
                      a.get("emulate_card") or ""]
    except Exception:                                   # noqa: BLE001
        pass
    build = os.path.join(project, "build")
    built = []
    if os.path.isdir(build):
        built = sorted((os.path.join(build, n) for n in os.listdir(build) if n.lower().endswith(CARD_EXTS)),
                       key=lambda p: -os.path.getmtime(p))
    known = list(extra) + _settings_cards()
    out, seen = [], set()

    def add(p):
        if not p:
            return
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            out.append(p)
    for p in named + built + known:
        add(p)
    folders = []
    for p in named + known:
        d = os.path.dirname(p)
        if d and os.path.isdir(d) and os.path.normcase(d) not in [os.path.normcase(x) for x in folders]:
            folders.append(d)
    for d in folders:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if n.lower().endswith(CARD_EXTS):
                add(os.path.join(d, n))
    return out


def _program_cache(game, version):
    from . import title_reader as TR
    from .mode_project import version_key
    return os.path.join(TR.cache_dir("menu_programs"), "%s-%s.elf" % (game, "_".join(map(str, version_key(version)))))


def find_program(project, extra=()):
    """``(elf bytes, where from)`` for *project*'s game, or raise ValueError saying why none was found. The card the
    project was made from when it is there; else another card of the same game and version (its build output, the
    library the app's settings point at), else the copy kept from the last read."""
    from . import mode_project as MP, title_reader as TR
    pc = MP.project_card(project)
    game = getattr(pc, "game_dir", "") or ""
    version = getattr(pc, "version", "") or ""
    recorded = getattr(pc, "image", "") or ""
    # Simon (2026-12-22, "in the service menu ... there's nothing showing!"): a card whose file was renamed ("GZ 1.17
    # Premium ... .raw") names no game until its own index is read, and nothing had read it yet - so the project's own
    # card was passed over and the page said it was not there
    if not game and os.path.isfile(recorded):
        g, v = MP.probe_card_title(recorded)
        game, version = g or "", v or version
        if not game:                        # no index to read: the game the project's saved modes name, if any
            pc = MP.project_card(project)
            game, version = pc.game_dir or "", pc.version or version
    tried = 0
    for card in card_candidates(project, extra):
        if not os.path.isfile(card):
            continue
        if os.path.normcase(card) != os.path.normcase(recorded) or not game:
            if not game or tried >= SEARCH_MAX:
                continue
            tried += 1
            g, v = MP.probe_card_title(card)
            if g != game or MP.version_key(v) != MP.version_key(version):
                continue
        try:
            got_game, got_version, elf = TR.game_program(card)
        except Exception:                               # noqa: BLE001 - the next card, then
            continue
        game, version = game or got_game, version or got_version
        try:
            with open(_program_cache(game, version), "wb") as f:
                f.write(elf)
        except OSError:
            pass
        return elf, card
    if game and version:
        try:
            with open(_program_cache(game, version), "rb") as f:
                elf = f.read()
            if elf[:4] == b"\x7fELF":
                return elf, "the copy of %s %s kept from an earlier read" % (game, version)
        except OSError:
            pass
    if not game and os.path.isfile(recorded):
        raise ValueError("The game on the card this project was made from could not be read (%s)." % recorded)
    if not game:
        raise ValueError("This project does not say which game it is for, and the card it was made from is not "
                         "there (%s)." % (recorded or "none recorded"))
    if os.path.isfile(recorded):
        raise ValueError("The card this project was made from could not be read (%s). Put a good copy of that card in "
                         "its place, or pick any card of %s %s on the Extract tab." % (recorded, game, version))
    raise ValueError("No card of %s %s was found: the card this project was made from is not there (%s). Put that "
                     "card back, or pick any card of the same game and version on the Extract tab."
                     % (game, version, recorded or "none recorded"))


#: Machine Settings lists the pages of these categories that have rows, in number order (Godzilla LE 1.16 in the
#: emulator: 8 Machine Operation ... 11 LCD/Lamp 4th, 13 Audio Content 6th, 16 Attract Mode 8th, 17 Test Menu Settings)
MACHINE_PAGES = range(8, 18)


def walk_names(page, row):
    """The names that take a Spike 3 game from attract to row *row* of *page* (``s3menuwalk.py``): the page's and the
    row's. That walk reads the menu's own text, so it goes by name: the running game leaves out rows its program lists
    (Location ID on Star Wars ELG), and a count of presses would land beside the row."""
    rows = page["rows"]
    return [page["name"], rows[int(row)]["caption"] if 0 <= int(row) < len(rows) else ""]


def walk(rank, row, style="list", count=0):
    """The presses (``menushot.sh`` steps) that take the game from attract to row *row* of the Machine Settings page
    at *rank*, as walked in the emulator on Godzilla LE 1.16: SELECT into the menu, Adjustments (5th), Machine
    Settings (3rd), the page, then the row (25 select, 26 plus/down; ``w<s>`` waits in game seconds)."""
    if style == "dmd":
        # the older dot-matrix menu (Aerosmith LE 1.16): its icons DIAG, AUD, ADJ (3rd), NET...; ADJ's STANDARD,
        # FEATURE...; then one adjustment a screen, MINUS from the first wrapping round to the last (where ours are)
        steps = ["25", "w2", "25", "w2", "26", "26", "25", "w2"] + ["26"] * int(rank) + ["25", "w2"]
        row, count = int(row), int(count or 0)
        steps += (["27"] * (count - row) if count and row > count // 2 else ["26"] * row) + ["w1"]
        return steps
    steps = ["25", "w2", "25", "w2"] + ["26"] * 4 + ["25", "w1.5"] + ["26"] * 2 + ["25", "w1.5"]
    steps += ["26"] * int(rank) + ["25", "w2"] + ["26"] * int(row) + ["w1"]
    return steps
