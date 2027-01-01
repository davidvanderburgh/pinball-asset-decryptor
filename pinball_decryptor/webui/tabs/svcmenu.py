"""Service menu: the game's operator menu as the machine will show it, with the app's own rows in it (PAD-1382).

David: "how does the user edit the service menu? I feel like we should have a visual render of the service menu in
our app so that it can be easily updated for the users." Each setting of ours (MUSIC MODE, EDITION, CO-OP PLAY,
HANDICAP, the picture settings) is switched on its own tab and the Write places it on a spare row of the game's; the
only word of where it went was a line of the build log, and since PAD-1382 several can share MORE SETTINGS and the
row under it. This page draws each page of the menu that carries one of ours, as the machine draws it
(:func:`.service_menu.pages`, planned exactly as a Write plans), lets the user step through MORE SETTINGS as the
operator will, and switches the rows on and off through the same actions the other tabs use."""

import hashlib
import json
import os
import tempfile
import threading
import time

from ...core.one_look import one_look
from .. import emulate_rig as rig
from .base import TabService, rpc
from ...plugins.stern import boot_flip as BF
from ...plugins.stern import game_history as GH
from ...plugins.stern import play_times as PT
from ...plugins.stern import quiet_hours as QH
from ...plugins.stern import race_best as RB
from ...plugins.stern import duel as DU
from ...plugins.stern import mode_select as MSel
from ...plugins.stern import timed_game as TG
from ...plugins.stern import split_battle as SB

INTRO = ("The game's service menu as this card will show it at the machine: the rows the app adds, where the Write "
         "puts them, and what the operator sees. Click a row for its help.")
#: the real menu: what ticking it does, and costs
REAL_NOTE = ("Shows the page as the game itself draws it, with this project's edits. The first page can take a minute or "
             "more while the game starts, hidden and muted. The next pages take a few seconds. Stop the emulator "
             "first if it is running.")


#: each setting of ours, its name, and where it is switched when not here
#: each setting of ours, its name, and what it is - the tick's tooltip (Simon, 2026-12-02: the notes were
#: "gobbledegook"; plain sentences, a value a line). The line under each tick only says where it is on the card.
SETTINGS = (
    ("music_mode", "Music Mode", "Set on the Audio tab: give a sound more than one music choice."),
    # PAD-1909 (DoomWalrus666): a loudness row for each music mode (1..8; shown for the modes the
    # project has, named after the mode: GAIN_TIP)
) + tuple(("music_gain_%d" % _m, "Mode %d Loudness" % _m, "") for _m in range(1, 9)) + (
    # PAD-1908: the profiles are made at the top of the Audio tab
    ("audio_profile", "Audio Profile", "Lets the operator pick which audio profile plays: each profile has its own "
                                       "loudness and EQ for the sounds. Make the profiles at the top of the Audio "
                                       "tab. Profile 1 by default."),
    # Simon (2026-12-03): "Edition allows the operator to choose the image which boots by default when the machine is
    # turned on on a Multiboot SD card" - an editions card shows no boot menu, so the one chosen is the one that starts
    ("edition", "Edition", "Lets the operator choose which image a Multi-boot SD card starts when the machine is next "
                           "turned on. Every image on the card must be an edition of this game. Name the editions on "
                           "the Write tab (Name the editions...)."),
    # Simon (2026-11-27, agreed with daveyvandy): "PAD - Item for coop play in service menu OFF/ON. SERVICE MENU - if
    # set to have the item on will be able to turn coop off/on.. thats it." - kept for Spike 3 (spike3_menu). Simon
    # (2026-12-02, with Nathan Hestley: "Alternative modes row is unnecessary"): a Spike 2 game has the three rows below
    # instead, each ticked on its own
    ("coop_play", "Co-op Play", "Co-op Play: lets the operator switch co-op play off or on (Spike 3 games).\nTicking it "
                                "switches co-op play on too."),
    ("alt_avail", "Modes Available", "Modes Available: which games the start menu offers.\n0 Standard only (co-op off)\n"
                                     "1 Co-op only\n2 Teams only\n3 All\nIt only offers what Play options > Co-op & "
                                     "Teams allows. The starting value is set there too."),
    ("alt_style", "Default Style", "Default Style: the style a game plays when the player does not choose one.\n"
                                   "0 Normal\n1 Characters\n2 Enhanced\nThe starting value is set on Play options > "
                                   "Co-op & Teams."),
    ("alt_pick", "Style Selection", "Style Selection: whether the player chooses the style.\n0 Default style only (no "
                                    "choice)\n1 Player choice\nThe starting value is set on Play options > Co-op & "
                                    "Teams."),
    ("online_coop", "Online Co-op", "Set up on the Network tab (Online co-op). Off: score reports leave out the "
                                    "online co-op counts, but the scores are still sent."),
    # Simon (2026-12-03, after a review of the co-op settings: "All five co-op settings please")
    ("coop_awards", "Co-op Awards", "Lets the operator switch the co-op awards off. Off: a co-op game ends with no "
                                    "awards. Choose the awards on Play options > Co-op & Teams (Awards...)."),
    ("coop_pick_time", "Character Pick Time", "How long a player has to pick a character: 15 to 90 seconds, or 0 for "
                                              "no limit. It starts at the time set on Play options > Co-op & Teams "
                                              "(Characters...)."),
    ("prolonged_comp", "Prolonged Competition", "Lets the operator take Prolonged Competition off the start menu. "
                                                "Off: it is not offered, and a running one ends at the next game. Set "
                                                "it up on the Play options tab."),
    ("difficulty", "Game Difficulty", "Sets how hard the game is for every player, from Very Easy to Extra Hard. "
                                      "Medium is the game's own settings, and the default. A player's handicap goes "
                                      "on top of it."),                                       # PAD-2061
    # Simon (2026-12-03): his words
    ("handicap", "Handicap", "Handicap: lets the operator switch player handicaps off or on. When on: each player "
                             "picks -3 to +3 at their first ball."),
    ("colour_blind", "Color Blind", "Play options tab: color-blind insert colors."),
    ("spoken_scores", "Spoken Scores", "Play options tab: the machine says each player's score."),
    ("captions", "Captions", "Shows each callout's words on the game's screen while it plays. Off by default."),
    ("caption_words", "Caption Word by Word",
     "Brings up each word of a caption as it is said. Off shows the whole line at once. On by default."),     # PAD-2565
    ("caption_size", "Caption Size", "How big the captions' letters are."),                          # PAD-2410
    ("caption_place", "Caption Place", "Shows the captions at the bottom or the top of the screen."),
    ("caption_color", "Caption Color", "The color of the captions' letters."),
    ("caption_back", "Caption Background", "What is behind the captions' words. None gives the letters a black outline."),
    # Simon (2026-12-16): "We need a new service item in there for THEMES"; Image Set "only should apply if we are
    # ONLY changing images"
    ("themes", "Themes", "Lets the operator pick a theme: its pictures, video look and music. It shows from the next "
                         "power-up. Picking a theme also sets Image Set and Music Mode to the theme's, and changing "
                         "either of those afterwards wins. Make the themes on the Themes tab."),
    ("image_set", "Image Set", "Lets the operator pick which theme's pictures the screens show, and nothing else. It "
                               "shows from the next power-up. Make the themes on the Themes tab."),
    ("brightness", "Picture settings", "Brightness, Contrast and Saturation (Write tab)."),
    ("saved_progress", "Saved Progress", "On the card when the project keeps progress from one game to the next (a "
                                         "variable saved between games). Clear wipes it, and so does a factory "
                                         "reset."),
    ("video_modes", "Video Modes", "On the card when the project has a video mode (Video modes tab). The operator "
                                   "picks 0 Off, 1 Short, 2 Normal (the default) or 3 Long."),
    ("battle_idle", "Battle Auto Quit", SB.IDLE_WHERE),               # PAD-2078 round 6
    *((_k, SB.ROWS[_k][1], SB.ROWS[_k][7]) for _k in SB.ROW_KEYS),   # PAD-2169: the battle's other rows
    ("game_history", "Game History", GH.WHERE),                     # PAD-1790
    ("quiet_hours", "Quiet Hours", QH.WHERE),                       # PAD-2339
    ("play_times", "Play Times", PT.WHERE),                         # PAD-2470
    ("race_best", "Race Your Best", RB.WHERE),                      # PAD-2461
    ("duel", "Duel", DU.WHERE),                                     # PAD-2600
    ("timed_game", "Timed Game", TG.WHERE),                         # PAD-2778
    ("mode_select", "Practice Mode", MSel.WHERE),                     # PAD-2004
    ("practice_save", "Practice Ball Save", MSel.SAVE_WHERE),         # PAD-2004 round 7
    ("practice_idle", "Practice Auto Quit", MSel.IDLE_WHERE),         # PAD-2069
    # Simon (2026-12-14): the start menu's countdown (Play options > Start menu)
    ("menu_countdown", "Menu Countdown", "How long the start menu waits before it closes: 10 to 60 seconds. It "
                                         "starts at the time set on the Start menu tab."),
    # Simon (2026-12-17: "make it very clear that this will allow the operator to completely turn off all custom code
    # Start menus and restore standard Stern ones")
    ("custom_menus", "Custom Start Menus", "Lets the operator switch off every custom start menu at the machine. Off: "
                                           "the start menu is the game's own, as Stern made it, with no practice, "
                                           "co-op or other entries added. On: the start menu made on the Start menu "
                                           "tab. On by default."),
    ("boot_show", "Boot Menu", BF.SHOW_WHERE),                      # Simon (2026-11-27)
    ("boot_timer", "Boot Menu Timer", BF.TIMER_WHERE),
    ("boot_flip", "Boot Menu Via Flipper", "For a multi-boot card (Multi-boot tab). Holding the right flipper for 5 "
                                       "seconds goes back to the boot menu. The value is how many seconds the "
                                       "machine must sit with no game running before that works, so it can't fire "
                                       "during play: 0 turns it off, 15 is the default and the recommended "
                                       "minimum, 120 the most. It overrides the Multi-boot tab's own setting."),
)

#: PAD-1909: a music mode loudness row's tooltip (the mode's name in it)
GAIN_TIP = ("Lets the operator turn the %s music up or down, from -12 to +12 dB. The value you pick is where it "
            "starts, on top of each file's own loudness boost on the Audio tab. Turning it down always works. Turning "
            "it up goes only as far as the files can get louder without distorting. Game music is already loud, so a "
            "lower value leaves more room to turn up. 0 by default.")


def _gain_name(key, project):
    """A loudness row's name on the tab ("Mode 2 Loudness (Orch)") and the mode's name for its tooltip."""
    from ...plugins.stern import menu_settings as MS
    from ...plugins.stern import sound_modes as SMo
    m = MS.gain_mode(key)
    try:
        names = SMo.load(project).menu_names()
    except Exception:                                   # noqa: BLE001 - by its number then
        names = []
    name = " ".join(str(names[m - 1]).split()) if m - 1 < len(names) else ""
    return ("Mode %d Loudness (%s)" % (m, name), name) if name else ("Mode %d Loudness" % m, "music mode %d" % m)


#: a ticked row with nothing behind it yet goes on the card with placeholder values (PR #40 review: shown after the
#: row's place, "On Custom Code. ...", so the owner sees it is one)
PLACEHOLDER_NOTE = "Nothing set up yet: on the machine it shows 0, \"Not set up yet\", and does nothing."

#: PAD-1393 round 2: what an unticked row of :data:`.service_menu.OFF_KEYS` means for the card
OFF_NOTES = {
    "music_mode": "Not on the card: each sound plays its usual music.",
    "audio_profile": "Not on the card: every sound plays as profile 1 sets it.",
    "edition": "Not on the card.",
    "image_set": "Not on the card: the screens show the project's own pictures.",
    "themes": "Not on the card: the themes' video looks and music are left off.",
}


def _coop_refusal(CP, project):
    """Why this project's title cannot take co-op play (its row cannot be ticked), or ``""``."""
    try:
        return CP.title_refusal(CP.project_title(project))
    except Exception as e:                              # noqa: BLE001 - said on the row
        return "Co-op play could not be checked for this game (%s)." % e


def project_menu(project):
    """``(why, menu)`` for *project*: :func:`.service_menu.pages` of its card's game program, or the reason none."""
    from ...plugins.stern import service_menu as SM
    if not project or not os.path.isdir(project):
        return "Open a project first.", None
    got = _ELF.get(project)
    if got is None:
        try:
            got = SM.find_program(project)
        except ValueError as e:
            return str(e), None
        _ELF.clear()
        _ELF[project] = got
    elf, source = got
    from ...plugins.stern.adjustments import is_wide
    wide = is_wide(elf)
    try:
        if wide:                                        # Spike 3: the rows its own Write puts on a card
            from ...plugins.stern import spike3_menu as S3
            rows = S3.rows_wanted(project, elf)
        else:
            rows = SM.wanted(project)
        menu = SM.pages(elf, rows)
    except Exception as e:                              # noqa: BLE001 - said on the page
        return "This game's service menu could not be read (%s)." % e, None
    menu["source"] = source
    return "", menu


_ELF = {}


def _room_refusal():
    from ...plugins.stern import menu_settings as MS
    return MS.ROOM_REFUSAL


class ServiceMenuTab(TabService):
    ns = "svcmenu"
    key = "Service Menu"
    label = "Service menu"
    group = "Make"
    icon = "list"

    def __init__(self, window):
        super().__init__(window)
        self._read_id = 0
        self._shots = {}                # (project, category, row) -> (what the project was, png): read this session
        self._real_project = ""         # the project the last of them was read for
        self.set(intro=INTRO, project="", reading=False, why="", menu=None, settings=[],
                 real_on=False, real_busy=False, real_png="", real_why="", real_for="",
                 real_note=REAL_NOTE,
                 none_why="Open or extract a Stern Spike 2 or Spike 3 card project first (Extract tab): the menu is its game's.")

    def _modes(self):
        return self.window.service("modes")

    def _project(self):
        modes = self._modes()
        return modes.project() if modes is not None else ""

    def _settings(self, project):
        """The app's settings that can have a row, in the owner's order (:func:`.service_menu.arrange`'s)."""
        from ...plugins.stern import coop_play as CP, handicap as HC, picture_settings as PS
        from ...plugins.stern import service_menu as SM
        out = []
        try:                                            # PAD-1393: the settings the project has, ticked or not
            got = SM.wanted(project, honour_off=False)
        except Exception as e:                          # noqa: BLE001 - shown as off then
            got = []
            # Simon (2026-12-05: "Yes, add logging"): once, just after a start, every setting showed "Not set up yet"
            # (Music Mode, Handicap...) and nothing said why; the reason now goes in the log, once per reason
            why = "%s: %s" % (type(e).__name__, e)
            if why != getattr(self, "_settings_why", None):
                self._settings_why = why
                import traceback
                where = traceback.extract_tb(e.__traceback__)[-1]
                self.log("[service menu] could not read this project's settings, so they show as not set up "
                         "(%s, at %s line %d). Read again may fix it." % (why, os.path.basename(where.filename),
                                                                         where.lineno), "warning")
        else:
            self._settings_why = None
        has = {w[0] for w in got}
        info = {w[0]: w for w in got}
        mine = SM.load(project)
        ticked = SM.on_keys(project)
        from .lights import project_is_spike3
        # parity: dispatch, Spike 3 and Spike 2 show different co-op rows
        spike3 = project_is_spike3(project)
        from ...core import preview
        for key, name, where in SETTINGS:
            if key == "brightness" and not PS.OFFERED:
                continue
            if key == "video_modes" and not preview.enabled("modes"):   # PAD-1668: part of the mode maker's preview
                continue
            # parity: dispatch, this row is Spike 3's; Spike 2 has its own co-op rows
            if key == "coop_play" and not spike3:
                continue                                # Simon (2026-12-02): Spike 3's row; PAD-2141: practice on both
            if key in SM.GAIN_KEYS:                     # PAD-1909: only for the music modes the project has
                if key not in has:
                    continue
                name, mode_name = _gain_name(key, project)
                where = GAIN_TIP % mode_name
            row = {"key": key, "name": name, "where": where, "can": False, "on": False, "note": "", "sub": False}
            if key in SM.OFF_KEYS:                      # PAD-1393 round 2: ticked/unticked here
                on = key in ticked                      # round 3: unticked until the owner ticks it
                if on and key not in has:               # Simon: a row can go on before there is anything behind it
                    note = PLACEHOLDER_NOTE
                elif on:
                    note = ""
                else:
                    note = OFF_NOTES[key]
                row.update(can=True, on=on, note=note)
            elif key in (SM.PSAVE_KEY, SM.PIDLE_KEY):   # PAD-2004 round 7, PAD-2069: go on with Practice Mode only
                on = key in ticked
                row.update(can=True, on=on, note="" if on and SM.MSEL_KEY in ticked else (
                    "Ticked, but Practice Mode is not, so it is not on the card." if on else "Not on the card."))
            # parity: Spike 3 goes back with BACK held on the coin door, not the flippers
            elif key == SM.FLIP_KEY and spike3:         # PAD-2141: Spike 3's way back is BACK held on the coin door
                row.update(note="Spike 2 cards only. On Spike 3, holding BACK on the coin door goes back to the boot "
                                "menu.")
            # parity: Spike 2 first (PAD-2600): Spike 3's menu writer has no DUEL row yet
            # parity: Spike 2 first (PAD-2778): Spike 3's menu writer has no TIMED GAME row yet
            elif key in (SM.DUEL_KEY, SM.TIMED_KEY) and spike3:
                row.update(note="Spike 2 cards only.")
            elif key in (SM.RACE_KEY, SM.DUEL_KEY, SM.TIMED_KEY):     # PAD-2461, PAD-2600: needs nothing in the project; unticked to start with
                on = key in ticked
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key in SM.BOOT_KEYS or key in (SM.HISTORY_KEY, SM.QUIET_KEY, SM.PLAY_KEY, SM.MSEL_KEY):   # needs nothing in the project; unticked to start with
                on = key in ticked
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key in SM.SMENU_KEYS:                  # Simon (2026-12-14): the start menu's countdown, the same
                on = key in ticked
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key == "coop_play":                    # Simon: ticking it here switches co-op play on too
                coop = CP.load(project)
                why = "" if coop else _coop_refusal(CP, project)
                on = CP.menu_asked(project)
                row.update(can=not why, on=on, note=why or ("" if on else (
                    "Not on the card: co-op play is always on." if coop else
                    "Not on the card.")))
            elif key in SM.ALT_SUB_KEYS:                # Simon (2026-12-02): each ticked on its own
                coop = CP.load(project)
                on = key in ticked
                row.update(can=coop or on, on=on, note=(
                    "" if on and coop else
                    "Ticked, but co-op play is off (Play options > Co-op & Teams), so it is not on the card." if on
                    else "Not on the card." if coop else
                    "Switch co-op play on first (Play options > Co-op & Teams)."))
            elif key == "online_coop":                  # Simon (2026-11-27): ticked here, needs online co-op set up
                from ...plugins.stern import online_coop as OC
                on = key in ticked
                set_up = bool(OC.wanted(project))
                row.update(can=set_up or on, on=on, note="" if on and set_up else (
                    "Ticked, but online co-op is not set up (Network tab), so it is not on the card." if on else
                    "Not on the card." if set_up else
                    "Set up online co-op on the Network tab first."))
            elif key in SM.GAIN_KEYS:                   # PAD-1909: ticked here, each on its own
                on = key in ticked
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key in SM.EXTRA_KEYS:                  # Simon (2026-12-03): ticked here, each on its own
                on = key in ticked
                set_up = _extra_set_up(project, key)
                row.update(can=True, on=on, note="" if on and set_up else (
                    PLACEHOLDER_NOTE if on else "Not on the card."))
            elif key == "handicap":
                on = HC.load(project)
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key == "difficulty":                   # PAD-2061: the Play options tab's tick
                on = HC.load_difficulty(project)
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key in ("colour_blind", "spoken_scores", "captions"):     # PAD-1589: the Play options tab's ticks
                from ...plugins.stern import accessibility as AC
                on = bool({"colour_blind": AC.load_cvd, "captions": AC.load_captions}.get(key, AC.load_spoken)(project))
                row.update(can=True, on=on, note="" if on else "Not on the card.")
            elif key.startswith("caption_"):             # PAD-2410: with the captions, not switched here
                from ...plugins.stern import accessibility as AC
                on = bool(AC.load_captions(project))
                row.update(on=on, note="" if on else "Not on the card: Captions is off.")
            elif key == "saved_progress":               # PAD-1402: follows the modes, not switched here
                on = key in has
                row.update(on=on, note="" if on else "Not on the card: the project saves nothing between games.")
            elif key == "video_modes":                  # PAD-1668: follows the video modes, not switched here
                on = key in has
                row.update(on=on, note="" if on else "Not on the card: the project has no video mode.")
            elif key == "battle_idle" or key in SB.ROWS:   # PAD-2078 round 6, PAD-2169: follow the battle
                on = key in has
                why = {"battle_combo": "the battle has no combo phase.", "battle_allies": "the battle has no allies.",
                       "battle_tourney": "the battle has no tournament.",
                       "battle_simple": "the battle has no simplified colors.",
                       "battle_helper": "the battle has no helper text."}.get(key) if SB.is_on(project) else None
                if key in SB.ROUND_ROWS and SB.is_on(project):       # round 23: a row needs two numbers to pick from
                    why = ("the battle has no tournament." if SB.ROUND_ROWS[key] and not SB.tourney_on_of(project) else
                           "every battle plays all its rounds. Set a lower Minimum number of rounds on the Split Flipper "
                           "Battle page to use this row.")
                row.update(on=on, note="" if on else "Not on the card: " + (why or "the project has no Split Flipper Battle."))
            # Simon (2026-12-02: "allow the user to click in a settings box to choose a value to set the setting at by
            # default"): the values it offers and the one chosen; "empty" when there is nothing behind it yet (it can go
            # in the menu with stand-in values, and does nothing)
            row["values"], row["value"] = _values_of(key, info.get(key) or _switched_off(key, project))
            row["value"] = mine["values"].get(key, row["value"])
            if row["value"] > len(row["values"]) and key in SM.MOST_KEYS:   # PAD-2068: the top was lowered since
                row["value"] = len(row["values"])
            if not 1 <= row["value"] <= len(row["values"]):
                row["value"] = 1
            if key in SM.MOST_KEYS:                     # PAD-2068: the owner picks the row's top value
                row["mosts"] = list(SM._most_choices(key))
                row["most"] = SM.most_of(project, key) or SM.most_default(key)
            row["empty"] = ((key in SM.OFF_KEYS or key in ("saved_progress", "video_modes", "battle_idle", *SB.ROW_KEYS)) and key not in has
                            or key in SM.ALT_SUB_KEYS and not CP.load(project)
                            or key == "online_coop" and not _online_set_up(project)
                            or key in SM.EXTRA_KEYS and not _extra_set_up(project, key))
            from ...plugins.stern import menu_settings as MS
            row["fixed_ok"] = key in MS.FIXED_OK
            if key == SM.QUIET_KEY and row["can"]:      # PAD-2339: its two times and the night volume
                from ...core import quiet_hours as Q
                row["quiet"] = dict(Q.load(project), volume_max=Q.VOLUME_MAX)
            if key == SM.PLAY_KEY and row["can"]:       # PAD-2470: its two times, PIN and minutes a day
                from ...core import play_times as P
                row["play"] = dict(P.load(project), minutes_max=P.MINUTES_MAX)
            out.append(row)
        rank = {k: n for n, k in enumerate(mine["order"])}
        out = [r for _n, r in sorted(enumerate(out), key=lambda x: (rank.get(x[1]["key"], len(rank)), x[0]))]
        return out

    @rpc
    def set_value(self, key, value):
        """Simon (2026-12-02): the value setting *key* starts at (its row's default; with no row, the value it keeps)."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        data = SM.load(project)
        values = dict(data["values"])
        values[str(key)] = max(1, int(value))
        data["values"] = values
        name = dict((k, n) for k, n, _w in SETTINGS).get(key, key)
        self._save(project, data, "value of %s" % name)
        from ...plugins.stern import menu_settings as MS
        modes = self._modes() if key in MS.CAPTION_LOOKS else None
        if modes is not None:                           # PAD-2410: Play options shows the same choice
            modes._publish_caption_look(project)
        return True

    @rpc
    def set_most(self, key, most):
        """PAD-2068: the top value row *key* offers on the machine (PRACTICE BALL SAVE: the most seconds)."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project or key not in SM.MOST_KEYS or int(most) not in SM._most_choices(key):
            return False
        data = SM.load(project)
        data["most"] = dict(data["most"], **{str(key): int(most)})
        name = dict((k, n) for k, n, _w in SETTINGS).get(key, key)
        self._save(project, data, "most of %s" % name)
        return True

    @rpc
    def set_quiet(self, start, end, volume):
        """PAD-2339: Quiet Hours' two times ("22:00") and its night volume (0 to 63)."""
        from ...core import quiet_hours as Q
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        try:
            Q.save(project, start, end, volume)
        except (TypeError, ValueError):                 # a box left empty: the tab shows the kept value again
            self.publish()
            return False
        self._save(project, SM.load(project), "times and volume of Quiet Hours")
        return True

    @rpc
    def set_play_times(self, open_, close, pin, minutes):
        """PAD-2470: Play Times' two times ("08:00"), its PIN (four digits) and its minutes a day (0: no limit)."""
        from ...core import play_times as P
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        try:
            P.save(project, open_, close, pin, minutes)
        except (TypeError, ValueError):                 # a box left empty, a short PIN: the kept value shows again
            self.publish()
            return False
        self._save(project, SM.load(project), "times and PIN of Play Times")
        return True

    @one_look()                                             # PAD-2581
    def publish(self):
        project = self._project()
        self._read_id += 1
        rid = self._read_id
        if not project:
            self.set(project="", menu=None, why="", reading=False, settings=[], real_png="", real_why="")
            return
        early = not self._game_known(project)
        self.set(project=project, reading=True, settings=self._settings(project), real_png="", real_why="")

        def work():
            try:
                why, menu = project_menu(project)
            except Exception as e:                      # noqa: BLE001 - said on the page
                why, menu = "This game's service menu could not be read (%s)." % e, None
            self.ctx.loop.post(lambda: self._done(rid, why, menu, early))
        threading.Thread(target=work, daemon=True, name="svcmenu-read").start()

    @staticmethod
    def _game_known(project):
        """False for a renamed card's project until the card's own index has been read."""
        from ...plugins.stern import mode_project as MP
        try:
            card = MP.project_card(project)
        except Exception:                               # noqa: BLE001 - find_program says why
            return True
        return card is None or bool(card.game_dir)

    def _done(self, rid, why, menu, early=False):
        if rid != self._read_id:
            return
        if early:       # PAD-2261: the settings were listed before the game was known (Spike 3's Co-op Play was refused)
            self.set(settings=self._settings(self._project()))
        # Simon (2026-12-03, Load layout... left the map as it was): the map keeps its own copy while a change saves, so
        # every reading is sent - stamped with its number - even when it equals the last one sent (a Redo's reading
        # overtaken by a Load's that put the menu back where it was before)
        lay = self._layout(self._project(), menu)
        if isinstance(lay, dict):
            lay = dict(lay, rev=rid)
        self.set(reading=False, why=why, menu=menu, layout=lay)
        # Simon (2026-12-05: what to show when nothing is set: "Answer is Example", and "Rows are fine" - each setting
        # whose feature is not set up goes on the card as a stand-in row): a project that never laid the menu out and has
        # nothing switched on starts with the Example layout, once (Clear empties it for good)
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if (isinstance(lay, dict) and lay.get("on") and project and SM.untouched(project)
                and not any(r.get("on") for r in (self.get("settings") or []))):
            self.log("[service menu] nothing was set up yet, so the menu starts with the Example layout")
            self.example_pages()

    # -- Simon (2026-12-02): "choose where things go on the service menu and be able to rename them within the
    # character limits you define" - the pages under Custom Code and the names, the owner's -------------------------
    @staticmethod
    def _no_room(project):
        """PAD-2745: the project's game is one whose menu can take no row of ours (Bond LE, Star Wars LE)."""
        from ...plugins.stern import editions as Ed, menu_settings as MS
        from ...plugins.stern.sound_modes import title_key
        prof = Ed.project_title(project, probe=True) if project else None
        return prof is not None and title_key(prof) in MS.NO_ROOM

    def _layout(self, project, menu):
        """The pages as the card will have them (the owner's, else PAD's own grouping) and the limits."""
        from ...plugins.stern import service_menu as SM
        mine = SM.load(project) if project else {"pages": [], "names": {}, "home": [], "machine": []}
        pages = (menu or {}).get("pages") or []
        # the menu as it will be: Custom Code's own rows of ours (not its pages), then each sub-page's
        home_page = next((p for p in pages if p.get("category") == 15 and not p.get("parent")), None)
        home = [r["key"] for r in (home_page or {}).get("rows", []) if r.get("ours") and not r.get("link")]
        shown = [{"name": p["name"], "category": p.get("category"), "under": p.get("under") or "custom",
                  "keys": [r["key"] for r in p["rows"] if r.get("ours")]}
                 for p in pages if p.get("parent") is not None]
        # Simon (2026-12-02: "Can we put new items ABOVE custom code in the tree?"): settings on Machine Settings itself
        machine = [r["key"] for r in (menu or {}).get("machine_rows") or [] if r.get("key")]
        # Simon (2026-12-02: "we do need to be able to create a new empty parent"): the owner's pages as saved - an empty
        # one is not on the card (nothing to show) but stays on the map - then any page PAD made for the rest
        on_card = [k for p in shown for k in p["keys"]] + home + machine
        pool = []
        if mine["pages"]:
            owner, taken = [], set()
            known = {x["key"] for x in (self.get("settings") or [])} | set(on_card)
            for p in mine["pages"]:
                # where the owner put it, written or not (a setting with nothing set up shows there as a filled tile)
                keys = [k for k in p["keys"] if k in known]
                got = next((q for q in shown if q["name"] == p["name"] and q["category"] not in taken
                            and q["under"] == p.get("under", "custom")), None)
                if got:
                    taken.add(got["category"])
                owner.append(dict({"name": p["name"], "under": p.get("under", "custom"), "keys": keys, "id": p["id"],
                                   "category": got["category"] if got else None},
                                  **({"in": p["in"]} if p.get("in") else {}),
                                  **({"help": p["help"]} if p.get("help") else {})))
            shown = owner
        else:
            shown = [dict(q, id="auto%d" % n) for n, q in enumerate(shown)]
            # Simon (2026-12-03): Special Settings is a folder like the others - PAD's own pages (nothing laid out yet)
            # and anything on the page itself show inside a Special Settings folder under Machine Settings
            if home or any(q["under"] == "custom" for q in shown):
                for q in shown:
                    if q["under"] == "custom":
                        q.update(under="machine", **({} if q.get("in") else {"in": SM.SPECIAL_ID}))
                shown.insert(0, {"name": SM.OWN_HOME, "category": 15, "under": "machine", "keys": list(home),
                                 "id": SM.SPECIAL_ID})
                home = []
        rows = self.get("settings") or []
        labels = {x["key"]: (mine["names"].get(x["key"]) or x["name"]) for x in rows}
        # Simon (2026-12-02): the map's two panels - "Settings", every setting switched on but placed nowhere (no row:
        # it keeps its chosen value), and "Not used", every setting switched off (not written at all)
        placed = {k for p in shown for k in p["keys"]} | set(home) | set(machine)
        pool = [x["key"] for x in rows if x["on"] and x["key"] not in placed]
        # Simon (2026-12-03, Example layout: "Stand-ins only"): a setting on the map whose feature is off is a stand-in
        # there, not one of the Not used panel's
        unused = [x["key"] for x in rows if not x["on"] and x["key"] not in placed]
        info = {x["key"]: {k: x.get(k) for k in ("on", "can", "empty", "values", "value", "fixed_ok", "note", "most", "quiet", "play",
                                                 "mosts")}
                for x in rows}
        for k in placed:
            if k in info and not info[k]["on"]:
                info[k] = dict(info[k], empty=True, standin=True)
        labels["brightness"] = labels.get("brightness") or "Brightness"
        for k in ("contrast", "saturation"):
            labels.setdefault(k, k.capitalize())
        return {"on": bool(menu and (menu.get("sub_pages") or (menu.get("sub_count") or 0) > 0) and not menu.get("wide")),
                "custom": bool(mine["pages"] or mine["home"] or mine["machine"]),
                # Simon (2026-12-05): "When example layout is being displayed make the Example button pulse red border
                # please. User needs to be aware it isnt really the best idea"
                "example": _is_example(mine, rows, menu),
                "pages": shown, "home": home, "machine": machine, "pool": pool, "unused": unused, "info": info,
                "names": mine["names"],
                # Simon (2026-12-10: "Currently we cannot alter the service menu helper text"): the owner's help lines
                # and the room the machine has for one (a setting's, a folder's)
                "helps": mine.get("helps") or {},
                "help_room": (menu or {}).get("help_room") or 63,
                "folder_help_room": (menu or {}).get("folder_help_room") or 63,
                "labels": labels,
                "rows_a_page": (menu or {}).get("rows_a_page") or 2, "page_max": SM.PAGE_NAME_MAX,
                # Simon (2026-12-02: "tell the user that Edition will remove the facility to have 3 options"): the
                # settings a folder holds with EDITION in the menu and without it
                "rows_ed": (menu or {}).get("rows_ed"), "rows_no_ed": (menu or {}).get("rows_no_ed"),
                "name_max": (menu or {}).get("name_room") or 16, "room": (menu or {}).get("sub_count") or 0,
                # Simon (2026-12-03): the names of Special Settings and Machine Settings, and the room each has
                "roots": (menu or {}).get("roots") or {}, "root_room": (menu or {}).get("root_room") or {},
                # PAD-1861: settings switched on that the card has no room for (the pages are full), and why
                "no_room": self._no_room(project),
                "left_off": {k: v for k, v in ((menu or {}).get("refused") or {}).items()
                             if str(v).startswith(_room_refusal())}}

    @rpc
    def set_root_name(self, which, name):
        """Simon (2026-12-03: "Make Special Settings and the other main panels name editable if this is possible"): the
        owner's name for Special Settings ("custom") or Machine Settings ("machine"); the game's own name ("" or the same)
        puts it back. Refused when it does not fit the room the name has on the machine."""
        from ...plugins.stern import menu_settings as MS
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project or which not in SM.ROOT_NAMES:
            return False
        name = SM._clean_name(name, SM.PAGE_NAME_MAX)
        room = int(((self.get("layout") or {}).get("root_room") or {}).get(which) or 0)
        game = MS.OWN_PAGE if which == "custom" else MS.MACHINE_PAGE
        if name and name != game and (not room or len(name) > room):
            self.toast("That name is too long: the machine has room for %d characters there." % room, "error")
            return False
        data = SM.load(project)
        roots = dict(data["roots"])
        if name and name != game:
            roots[which] = name
        else:
            roots.pop(which, None)
        data["roots"] = roots
        self._save(project, data, "name of %s" % game)
        return True

    @rpc
    def set_layout(self, home, pages, machine=None):
        """Simon (2026-12-02: drag and drop): the whole menu as the owner arranged it - Special Settings's own settings
        *home*, the *pages* ``[{"name", "keys", "under"}]`` (under Special Settings, Machine Settings or Adjustments) and
        the settings on Machine Settings itself (*machine*), in order. Refused when a page (or Special Settings or Machine
        Settings) holds more settings than its rows (EDITION is a row of its own, not one of them)."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        lay = self.get("layout") or {}

        def keys_of(v):
            return [k for k in (v or []) if isinstance(k, str)]
        home = keys_of(home)
        clean = []
        for p in pages or []:
            if not isinstance(p, dict):
                continue
            name = SM._clean_name(p.get("name"), SM.PAGE_NAME_MAX) or "New Page"
            clean.append(dict({"name": name, "keys": keys_of(p.get("keys")),
                               "under": p.get("under") if p.get("under") in SM.UNDER else "custom"},
                              **{k: str(p[k]) for k in ("id", "in") if p.get(k)},
                              **({"help": SM._clean_help(p["help"])} if SM._clean_help(p.get("help")) else {})))
        # Simon (2026-12-03): three folder levels, no deeper
        if _too_deep(clean):
            return False
        machine = keys_of(machine)
        boxes = [home, machine] + [p["keys"] for p in clean]
        most = _rows_a_folder(lay, any("edition" in keys for keys in boxes))      # PAD-1863: as the map counts them
        for keys in boxes:
            if _counted(keys, lay) > most:
                return False
        data = SM.load(project)
        data["home"], data["machine"] = home, machine
        data["pages"] = clean
        data["cleared"] = True              # Simon (2026-12-03): a map emptied by hand stays empty (kept only if so)
        self._save(project, data, "layout of the menu")
        return True

    # -- Simon (2026-12-03): "We need an undo feature (and redo) we also need a save and load please" -----------------
    LAYOUT_FILE_KIND = "pad-service-menu-layout"

    def _apply_layout(self, project, st, what):
        """The menu as *st* has it (the map's snapshot, or a saved layout file): folders, settings on Special Settings and
        Machine Settings, names, values, and which settings are used. Settings this project does not have are skipped;
        a folder over its rows is refused as set_layout refuses it. Returns how many were skipped, or None."""
        from ...plugins.stern import service_menu as SM
        if not isinstance(st, dict):
            return None
        rows = {x["key"]: x for x in (self.get("settings") or [])}
        known = set(rows)

        def listed(v):                                  # PR #62 review: a hand-edited file's odd values skipped
            return [k for k in v if isinstance(k, str)] if isinstance(v, list) else []

        def keys_of(v):
            return [k for k in listed(v) if k in known]
        mentioned = set(listed(st.get("home")) + listed(st.get("machine")))
        pages = []
        for pg in st.get("pages") if isinstance(st.get("pages"), list) else []:
            if not isinstance(pg, dict):
                continue
            mentioned.update(listed(pg.get("keys")))
            pages.append(dict({"name": SM._clean_name(pg.get("name"), SM.PAGE_NAME_MAX) or "New Folder",
                               "keys": keys_of(pg.get("keys")),
                               "under": pg.get("under") if pg.get("under") in SM.UNDER else "custom"},
                              **{k: str(pg[k]) for k in ("id", "in") if pg.get(k)},
                              **({"help": SM._clean_help(pg["help"])} if SM._clean_help(pg.get("help")) else {})))
        if _too_deep(pages):                            # as set_layout: three folder levels
            return None
        lay = self.get("layout") or {}
        off = set(listed(st.get("off")))
        on = set(listed(st.get("on")))
        ed = "edition" in on if "edition" in on | off else bool(rows.get("edition", {}).get("on"))
        # PR #62 review: a folder's rows as the map counts them (EDITION in the menu or not)
        most = _rows_a_folder(lay, ed)
        home, machine = keys_of(st.get("home")), keys_of(st.get("machine"))
        if any(_counted(keys, lay) > most for keys in [home, machine] + [p["keys"] for p in pages]):
            return None
        data = SM.load(project)
        data["home"], data["machine"], data["pages"] = home, machine, pages
        data["cleared"] = True              # an empty layout put back stays empty (kept only if so)
        if isinstance(st.get("roots"), dict):               # Simon (2026-12-03): the top pages' names
            data["roots"] = SM._roots_of(st["roots"])
        names = st.get("names") if isinstance(st.get("names"), dict) else {}
        room = int(lay.get("name_max") or 16)           # PR #62 review: as set_name, the game's room for a name
        data["names"] = {k: SM._clean_name(v, room) for k, v in names.items()
                         if k in known and SM._clean_name(v, room)}
        if isinstance(st.get("helps"), dict):           # Simon (2026-12-10): the owner's help lines
            hroom = int(lay.get("help_room") or 63)
            data["helps"] = {k: SM._clean_name(v, hroom) for k, v in st["helps"].items()
                             if k in known and SM._clean_name(v, hroom)}
        values = st.get("values") if isinstance(st.get("values"), dict) else {}
        data["values"] = dict(data["values"], **{k: int(v) for k, v in values.items()
                                                 if k in known and isinstance(v, int) and not isinstance(v, bool)
                                                 and v >= 1})
        if isinstance(st.get("most"), dict):            # PAD-2068: a row's top value
            data["most"] = dict(data["most"], **SM._mosts_of({k: v for k, v in st["most"].items() if k in known}))
        self._save(project, data, what)
        # which settings are used: "off" lists those switched off (a saved file also says "on")
        for key, row in rows.items():
            want = (key in on) if key in on | off else None
            if want is None and "on" not in st:
                want = key not in off
            if want is None or bool(row.get("on")) == want or row.get("can") is False:
                continue
            self.set_row(key, want)
        return len(mentioned - known)

    @rpc
    def apply_layout(self, st):
        """Undo / Redo on the map: the menu put back as the map remembered it."""
        project = self._project()
        if not project:
            return False
        return self._apply_layout(project, st, "layout of the menu (undo/redo)") is not None

    @rpc
    def save_layout(self):
        """The menu as it is, to a file: folders, where every setting sits, names, values, which settings are used."""
        import json
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        path = self.window.ask_save("svcmenu_layout", "Save the service menu layout", initialfile="Service menu layout.json",
                                    defaultextension=".json", filetypes=[("Service menu layout", "*.json"),
                                                                         ("All files", "*.*")])
        if not path:
            return False
        data = SM.load(project)
        rows = self.get("settings") or []
        out = {"kind": self.LAYOUT_FILE_KIND, "version": 1, "pages": data["pages"], "home": data["home"],
               "machine": data["machine"], "names": data["names"], "roots": data["roots"], "helps": data["helps"],
               "values": {x["key"]: x.get("value") for x in rows if x.get("value")}, "most": data["most"],
               "on": [x["key"] for x in rows if x.get("on")], "off": [x["key"] for x in rows if not x.get("on")]}
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=1)
        except OSError as e:
            self.toast("Could not save the layout: %s" % e, "error")
            return False
        self.toast("Saved %s" % os.path.basename(path), "success")
        return True

    @rpc
    def load_layout(self):
        """A layout saved before, onto this project (settings it does not have are skipped)."""
        import json
        project = self._project()
        if not project:
            return False
        path = self.window.ask_open("svcmenu_layout", "Load a service menu layout",
                                    filetypes=[("Service menu layout", "*.json"), ("All files", "*.*")])
        if not path:
            return False
        try:
            with open(path, encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError) as e:
            self.toast("Could not read the layout: %s" % e, "error")
            return False
        if not isinstance(st, dict) or st.get("kind") != self.LAYOUT_FILE_KIND:
            self.toast("That file is not a service menu layout.", "error")
            return False
        try:
            skipped = self._apply_layout(project, st, "layout loaded from %s" % os.path.basename(path))
        except Exception as e:                          # noqa: BLE001 - PR #62 review: a damaged file, told
            self.toast("Could not load the layout: %s" % e, "error")
            return False
        if skipped is None:
            self.toast("That layout does not fit this game. A folder holds more settings than this game allows, "
                       "or a folder inside a folder has folders of its own.", "error")
            return False
        self.toast("Loaded %s%s" % (os.path.basename(path), " (%d setting(s) this project does not have were skipped)"
                                    % skipped if skipped else ""), "success")
        return True

    @rpc
    def clear_pages(self):
        """Simon (2026-12-03): "we had better have a 'Clear' button" - no folders and no settings placed; the owner's
        names, values, top-box names and what is switched on stay."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        data = SM.load(project)
        data["pages"], data["home"], data["machine"] = [], [], []
        data["cleared"] = True
        self._save(project, data, "menu cleared")
        return True

    @rpc
    def auto_pages(self):
        """The switched-on settings laid out as the example layout (the names the owner gave the settings stay)."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        data = SM.load(project)
        # Simon (2026-12-02): "Back to automatic" lays the switched-on settings out as PAD's own layout (folders for
        # each kind under Custom Code), for the owner to adjust from
        lay = self.get("layout") or {}
        on = [x["key"] for x in (self.get("settings") or []) if x.get("on")]
        # a folder's size as it will be: EDITION in the layout (switched on) takes its row
        # Simon (2026-12-03: "build auto from this retaining all names as they stand"): his example layout, switched-on
        # settings only; his setting names go on where the owner has not named them
        auto = SM.auto_layout(on, _rows_a_folder(lay, "edition" in on))
        data["pages"], data["home"], data["machine"] = auto["pages"], auto["home"], auto["machine"]
        data["names"] = dict(auto["names"], **data["names"])
        self._save(project, data, "pages back to automatic")
        return True

    @rpc
    def example_pages(self):
        """Simon (2026-12-03): "lets have another button - Example layout. Automatic works with what the person
        currently has turned on" - every setting the project can have, in his example layout. Nothing is switched on or
        off ("Stand-ins only"): one whose feature is off goes on the card as a stand-in row that does nothing."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        data = SM.load(project)
        lay = self.get("layout") or {}
        keys = [x["key"] for x in (self.get("settings") or []) if x["key"] in SM.STANDIN_OK]
        # Simon (2026-12-03: "this for the time being is the 'Example' setting"): his own layout, every setting placed;
        # his names for settings go on only where the owner has not named them
        ex = SM.example_layout(keys, _rows_a_folder(lay, "edition" in keys))
        data["pages"], data["home"], data["machine"] = ex["pages"], ex["home"], ex["machine"]
        data["names"] = dict(ex["names"], **data["names"])
        self._save(project, data, "example layout of the menu")
        return True

    @rpc
    def set_name(self, key, name):
        """The owner's name for setting *key* ("" back to PAD's)."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        lay = self.get("layout") or {}
        data = SM.load(project)
        name = SM._clean_name(name, int(lay.get("name_max") or 16))
        names = dict(data["names"])
        if name:
            names[key] = name
        else:
            names.pop(key, None)
        data["names"] = names
        self._save(project, data, "name of %s" % key)
        return True

    @rpc
    def set_help(self, key, text):
        """Simon (2026-12-10: "Currently we cannot alter the service menu helper text. We need to be able to do this"):
        the owner's help line for setting *key* ("" back to PAD's). Refused when it does not fit the machine's room."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project or not isinstance(key, str):
            return False
        room = int((self.get("layout") or {}).get("help_room") or 63)
        text = SM._clean_name(text, SM.HELP_MAX)
        if len(text) > room:
            self.toast("That help is too long: the machine has room for %d characters there." % room, "error")
            return False
        data = SM.load(project)
        helps = dict(data["helps"])
        if text:
            helps[key] = text
        else:
            helps.pop(key, None)
        data["helps"] = helps
        label = ((self.get("layout") or {}).get("labels") or {}).get(key) or key
        self._save(project, data, "help line of %s" % label)
        return True

    @rpc
    def set_folder_help(self, folder_id, text):
        """Simon (2026-12-10): the owner's help line for the folder *folder_id* ("" back to PAD's, which names what is
        in the folder). A folder PAD made (nothing laid out yet) is the owner's from now: the map is saved as it shows."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        room = int((self.get("layout") or {}).get("folder_help_room") or 63)
        text = SM._clean_name(text, SM.HELP_MAX)
        if len(text) > room:
            self.toast("That help is too long: the machine has room for %d characters there." % room, "error")
            return False
        data = SM.load(project)
        pages = [dict(p) for p in data["pages"]]
        if not pages:                                   # PAD's own folders on the map: they become the owner's
            lay = self.get("layout") or {}
            pages = [dict({"name": p["name"], "keys": list(p["keys"]), "under": p.get("under") or "custom",
                           "id": p["id"]}, **({"in": p["in"]} if p.get("in") else {}))
                     for p in lay.get("pages") or []]
            data["home"], data["machine"] = list(lay.get("home") or []), list(lay.get("machine") or [])
        hit = next((p for p in pages if p.get("id") == folder_id), None)
        if hit is None:
            return False
        if text:
            hit["help"] = text
        else:
            hit.pop("help", None)
        data["pages"] = pages
        self._save(project, data, "help line of %s" % hit["name"])
        return True

    @rpc
    def set_row(self, key, on):
        """Switch one of our rows on or off, through the action its own tab uses."""
        from ...plugins.stern import service_menu as SM
        modes = self._modes()
        if modes is None:
            return False
        if key == "coop_play":
            ok = self._set_coop(modes, bool(on))
        elif key == "handicap":
            ok = modes.set_handicap(bool(on))
        elif key == "difficulty":                       # PAD-2061
            ok = modes.set_difficulty(bool(on))
        elif key == "colour_blind":                     # PAD-1589
            ok = modes.set_colour_blind(bool(on))
        elif key == "spoken_scores":
            ok = modes.set_spoken_scores(bool(on))
        elif key == "captions":                         # PAD-2337
            ok = modes.set_captions(bool(on))
        elif key in SM.TICK_KEYS:                        # PAD-1393 round 2: the row on or off the card, the setting kept
            project = self._project()
            if not project:
                return False
            data = SM.load(project)
            ticked = set(data["on"])
            if on:
                ticked.add(key)
            else:
                ticked.discard(key)
            data["on"] = sorted(ticked)
            name = dict((k, n) for k, n, _w in SETTINGS)[key]
            self._save(project, data, "%s %s" % (name, "on the card" if on else "left off the card"))
            if key in SM.ALT_SUB_KEYS and hasattr(modes, "_publish_coop"):    # Simon (2026-12-02): Play options shows
                try:                                                           # which co-op rows are on the card
                    modes._publish_coop(project)
                except Exception:                                              # noqa: BLE001 - its next publish
                    pass
            return True
        else:
            return False
        self.publish()
        return ok

    def _set_coop(self, modes, on):
        """CO-OP PLAY on or off the card (PAD-1393 round 3's, back for Simon). Ticked while the project has no co-op
        play, it switches co-op play on (the Modes tab's own switch, which refuses a title that cannot take it) and
        remembers that it did, so unticking it switches co-op play off again; co-op play switched on at the Modes tab
        stays on (always on, PAD-1443) when unticked."""
        from ...core import history_log
        from ...plugins.stern import coop_play as CP
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        data = SM.load(project)
        if on and not CP.load(project):
            if not modes.set_coop(True):
                return False
            data["coop"] = True
            SM.save(project, data)
        was = CP.menu_asked(project)
        if CP.load(project):
            CP.save(project, True, menu=on)
        hist = history_log.diff_scalar("service menu  co-op play", "on the card" if was else "left off the card",
                                       "on the card" if on else "left off the card")
        history_log.record(project, [hist] if hist else [])
        if was != on:
            self.log("[service menu] Co-op Play %s - the card gets it at the next Write"
                     % ("on the card" if on else "left off the card"))
        ok = True
        if not on and data["coop"]:
            data["coop"] = False
            SM.save(project, data)
            ok = modes.set_coop(False)
        return ok

    # -- the owner's order of the app's rows (round 3) ----------------------------------------------------------------
    def _save(self, project, data, what):
        from ...core import history_log
        from ...plugins.stern import service_menu as SM
        before = SM.load(project)
        SM.save(project, data)
        hist = history_log.diff_scalar("service menu  " + what, "", "changed")
        history_log.record(project, [hist] if hist else [])
        if before != data:
            self.log("[service menu] %s - the card gets it at the next Write" % what)
        modes = self._modes()
        if hasattr(modes, "_publish_timed"):            # PAD-2778: Play options shows the TIMED GAME row's tick and minutes
            modes._publish_timed(project)
        self.publish()

    @rpc
    def move(self, key, step):
        """Move one row up (-1) or down (+1) in the owner's order of the app's rows and their own."""
        from ...plugins.stern import service_menu as SM
        project = self._project()
        if not project:
            return False
        keys = [r["key"] for r in self._settings(project) if not r["sub"]]   # Nathan: the sub rows move with theirs
        if key not in keys:
            return False
        i = keys.index(key)
        j = max(0, min(len(keys) - 1, i + int(step)))
        keys[i], keys[j] = keys[j], keys[i]
        data = SM.load(project)
        data["order"] = keys
        self._save(project, data, "order of the rows")
        return True

    # -- the real menu, from the emulator (round 3; off unless ticked) ----------------------------------------------
    @rpc
    def set_real(self, on):
        self.set(real_on=bool(on), real_why="")
        if not on:
            self._real_over()
        return True

    def _real_over(self):
        """The hidden game the Emulate tab keeps waiting for the next page is not needed any more."""
        emulate = self.window.service("emulate")
        if emulate is not None and hasattr(emulate, "menu_run_end"):
            emulate.menu_run_end()

    @staticmethod
    def _real_stamp(project, menu):
        """What a picture was read from: the menu as this tab has it, and the project's files."""
        return (hashlib.sha1(json.dumps(menu, sort_keys=True, default=str).encode("utf-8")).hexdigest(),
                rig.assets_fingerprint(project))

    @rpc
    def render(self, page_index, row):
        """Read page *page_index*'s real look, row *row* picked, from the game itself in the emulator. The first read
        starts the game, hidden and muted, with the project's edits as Emulate prepares them; it then waits a while,
        and the next reads are a few seconds each. A page read before is shown again while the project is the same."""
        from ...plugins.stern import mode_project as MP
        from ...plugins.stern import service_menu as SM
        project = self._project()
        menu = self.get("menu") if hasattr(self, "get") else None
        menu = menu or {}
        pages = menu.get("pages") or []
        if not project or not (0 <= int(page_index) < len(pages)) or self.get("real_busy"):
            return False
        page = pages[int(page_index)]
        if page.get("rank") is None:
            self.set(real_why="The real menu can be read for the Machine Settings pages only.")
            return False
        key = (project, page["category"], int(row))
        got = MP.project_card(project)
        card = getattr(got, "image", "") if got is not None else ""
        emulate = self.window.service("emulate")
        if not card or emulate is None or not hasattr(emulate, "menu_shot"):
            self.set(real_why="The emulator is not available for this card.")
            return False
        folder = os.path.join(tempfile.gettempdir(), "spike2_svcmenu")
        os.makedirs(folder, exist_ok=True)
        # a name of its own each time: the page would show the old picture again under the old one
        png = os.path.join(folder, "%s-%d.png" % (hashlib.sha1(repr(key).encode("utf-8")).hexdigest()[:16],
                                                  time.time() * 1000))
        spike3 = bool(menu.get("wide"))
        # parity: dispatch, a Spike 3 page is found by its names (a running game leaves rows out), a Spike 2 one by count
        steps = (SM.walk_names(page, int(row)) if spike3
                 else SM.walk(page["rank"], int(row), page.get("style", "list"), len(page["rows"])))
        self._real_project = project
        self.set(real_busy=True, real_why="", real_png="")

        def work():
            stamp, why, shown = None, "", png
            try:
                stamp = self._real_stamp(project, menu)
                was, old = self._shots.get(key) or (None, "")
                if was == stamp and os.path.isfile(old):
                    shown = old
                else:
                    why = emulate.menu_shot(card, project, steps, png, game=getattr(got, "game_dir", "") or "",
                                            spike3=spike3)
                    if old and os.path.isfile(old):
                        os.remove(old)
                    # preparing the edits writes notes of its own into the project: as it is now is what was read
                    stamp = self._real_stamp(project, menu)
            except Exception as e:                      # noqa: BLE001 - said on the page
                why = "The emulator could not show the menu: %s" % e
            self.ctx.loop.post(lambda: self._real_done(key, stamp, shown, why, page["name"]))
        threading.Thread(target=work, daemon=True, name="svcmenu-real").start()
        return True

    def _real_done(self, key, stamp, png, why, name):
        self._shots.pop(key, None)
        if not why:
            self._shots[key] = (stamp, png)
        self.set(real_busy=False, real_why=why, real_png="" if why else png, real_for=name)

    @rpc
    def refresh(self):
        self.publish()
        return True

    def on_show(self):
        self.publish()

    # PAD-1546: behind another tab nothing is read, on_show reads it
    def on_project(self, folder):
        if self._real_project and self._real_project != self._project():
            self._real_project = ""
            self._real_over()
        if self.shown():
            self.publish()

    def on_manufacturer(self, mfr):
        if self.shown():
            self.publish()


TAB = ServiceMenuTab


def _values_of(key, wanted):
    """``([label, ...], default)``: what setting *key* offers, as its row shows them, and the value it starts at (1 the
    first) - from its job's ``wanted()`` (:func:`.service_menu.wanted`); a setting with nothing behind it yet offers the
    stand-in values."""
    from ...plugins.stern import menu_settings as MS
    from ...plugins.stern import service_menu as SM
    if not wanted:
        return list(SM.PLACEHOLDER_VALUES), 1
    _key, n, names, *rest = wanted
    opts = rest[0] if rest else {}
    n = int(n)
    step = MS.STEPS.get(key, 1)
    if opts.get("onoff"):
        labels = ["Off", "On"]
    elif opts.get("signed"):                            # PAD-1909: -12 .. +12
        low = MS.low_of(opts, n)
        labels = ["%+d" % v if v else "0" for v in range(low, low + n)]
    elif names:
        labels = [str(x) for x in list(names)[:n]] + [str(i + 1) for i in range(len(names), n)]
    elif opts.get("from_zero"):                         # Simon (2026-12-14): MENU COUNTDOWN starts at 10
        low = MS.low_of(opts, n)
        labels = [str(low + i * step) for i in range(n)]
        from ...plugins.stern import accessibility as AC
        if key in AC.CAPTION_LOOK_OF:                   # PAD-2410: the machine shows the number, so say what it is
            labels = ["%s %s" % (v, c[0]) for v, c in zip(labels, AC.CAPTION_LOOK[AC.CAPTION_LOOK_OF[key]]["choices"])]
    else:
        low = MS.low_of(opts, n)                        # PAD-2078 round 23: the battle's rounds from the owner's fewest
        labels = [str(low + i) for i in range(n)]
    return labels, int(opts.get("default", 1))


def _switched_off(key, project):
    """The ``wanted()`` of a setting switched off on its own tab (Handicap, Colour Blind, Spoken Scores), for its values."""
    from ...plugins.stern import engine as E
    try:
        if key in ("menu_countdown", "custom_menus"):   # Simon (2026-12-14, 2026-12-17): the start menu's rows
            return E._StartMenuRowMenu(key, project, None).wanted()
        if key in ("coop_awards", "prolonged_comp"):     # Simon (2026-12-03): Off / On, On first
            return E._ExtraRowMenu(key, 2, "", 2, {"onoff": True}, None).wanted()
        if key == "practice_save":                      # PAD-2004 round 7: Off, 5 .. the owner's top (PAD-2068)
            from ...plugins.stern import service_menu as SM
            return E._PracticeSaveMenu(lambda *a, **k: None, SM.most_of(project, key)).wanted()
        if key == TG.KEY:                               # PAD-2778: 2 to 15 minutes
            return E._TimedGameMenu(lambda *a, **k: None, project).wanted()
        if key == "battle_idle":                        # PAD-2078 round 6: 0 Off, 5 .. 120, the battle's own time
            from ...plugins.stern import split_battle as SB
            return E._BattleIdleMenu(lambda *a, **k: None, SB.idle_of(project)).wanted()
        from ...plugins.stern import split_battle as _SBr
        if key in _SBr.ROWS:                            # PAD-2169: the battle's other rows
            return E._BattleRowMenu(key, lambda *a, **k: None, project).wanted()
        if key == "practice_idle":                      # PAD-2069: 0 Off, 5 .. the owner's top (120 s by default)
            from ...plugins.stern import service_menu as SM
            return E._PracticeIdleMenu(lambda *a, **k: None, SM.most_of(project, key)).wanted()
        if key == "coop_pick_time":
            from ...plugins.stern import coop_play as CP
            return E._ExtraRowMenu(key, CP.PICK_ROW_VALUES, "", CP.pick_row_default(project), {"from_zero": True},
                                   None).wanted()
        if key in ("alt_avail", "alt_style", "alt_pick"):   # PR #62 review: unticked, its own values (not NULL1)
            from ...plugins.stern import coop_play as CP
            for k, n, h, d in CP.alt_rows(project, every=True):
                if k == key:
                    return E._AltRowMenu(k, n, h, d, None).wanted()
        if key == "handicap":
            return E._HandicapMenu(None).wanted()
        if key == "difficulty":                         # PAD-2061
            return E._DifficultyMenu(None).wanted()
        if key == "spoken_scores":
            return E._SpokenScoresMenu(None).wanted()
        if key == "captions":
            return E._CaptionsMenu(None).wanted()
        from ...plugins.stern import accessibility as _ACl
        if key in _ACl.CAPTION_LOOK_OF:                 # PAD-2410
            look = _ACl.CAPTION_LOOK_OF[key]
            return E._CaptionLookMenu(look, _ACl.caption_look(project)[look], None).wanted()
        if key == "colour_blind":
            from ...plugins.stern import accessibility as AC
            return E._ColourBlindMenu(AC.load_cvd(project) or AC.DEFAULT_PRESET, None).wanted()
    except Exception:                                   # noqa: BLE001 - the stand-in values then
        return None
    return None


def _is_example(mine, rows, menu):
    """Simon (2026-12-05): the map is laid out as Example layout lays it (:meth:`ServiceMenuTab.example_pages`) - the
    same folders, nested the same way, holding the same settings. Names the owner gave the settings do not count."""
    from ...plugins.stern import service_menu as SM
    if not (mine["pages"] or mine["machine"]):
        return False
    keys = [x["key"] for x in rows if x["key"] in SM.STANDIN_OK]
    most = _rows_a_folder({"rows_ed": (menu or {}).get("rows_ed"), "rows_no_ed": (menu or {}).get("rows_no_ed"),
                           "rows_a_page": (menu or {}).get("rows_a_page")}, "edition" in keys)
    return SM.layout_shape(mine) == SM.layout_shape(SM.example_layout(keys, most))


def _rows_a_folder(lay, edition_in):
    """PAD-1863: how many settings a folder holds, as the map counts them - rows_ed with EDITION in the menu, rows_no_ed
    without it. The layout's rows_a_page (measured with EDITION as the card has it now) only for a layout without them."""
    most = lay.get("rows_ed") if edition_in else lay.get("rows_no_ed")
    return int(most if most is not None else (lay.get("rows_a_page") or 2))


def _too_deep(pages):
    """Simon (2026-12-03): a folder more than three levels down (service_menu.FOLDER_DEPTH)."""
    from ...plugins.stern import service_menu as SM
    ins = {p.get("id"): p.get("in") for p in pages}
    for p in pages:
        d, at = 1, p.get("in")
        while at and d <= SM.FOLDER_DEPTH:
            d, at = d + 1, ins.get(at)
        if d > SM.FOLDER_DEPTH:
            return True
    return False


def _counted(keys, lay):
    """Simon (2026-12-03): how many of a folder's rows *keys* take - EDITION is left out only where it is a row of the
    game's own (the layout's rows_ed below rows_no_ed); on a game with sub-pages it is a setting like any other."""
    ed_own = lay.get("rows_ed") is not None and lay.get("rows_no_ed") is not None and lay["rows_ed"] < lay["rows_no_ed"]
    return len([k for k in keys if k != "edition" or not ed_own])


def _extra_set_up(project, key):
    """Simon (2026-12-03): whether the project has what CO-OP AWARDS, CHARACTER PICK TIME or PROLONGED COMPETITION
    switches."""
    try:
        if key == "prolonged_comp":
            from ...plugins.stern import prolonged_comp as PCo
            return bool(PCo.load(project))
        from ...plugins.stern import coop_play as CP
        return CP.extra_set_up(project, key)
    except Exception:                                   # noqa: BLE001 - not set up then
        return False


def _online_set_up(project):
    from ...plugins.stern import online_coop as OC
    try:
        return bool(OC.wanted(project))
    except Exception:                                   # noqa: BLE001 - not set up then
        return False
