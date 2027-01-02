"""A setting of the app's own in a Spike 2 game's operator menu (PAD-494: MUSIC MODE).

A tester building two editions of one retheme (an orchestral score and a standard one) asked for
one card and "a service menu setting [that] allows the user to select a MUSIC MODE". A game's
adjustments cannot be added to: each one's value lives in the board's NVRAM mirror (``.nonvol``,
eight bytes an id), and a new id would move that layout. So the setting TAKES OVER one the game
carries and never reads - a DEPRECATED adjustment, the firmware's own word for it:

  * Godzilla Premium/LE and Pro 1.16 carry ``AD_GI_MAX_BRIGHTNESS`` ("DEPRECATED GI LED MAX
    BRIGHTNESS", id 31) and two siblings (33, 35). Measured at the desk on both programs: no call to
    the adjustment getter names id 31 (LE 0x2b3614, Pro 0x286e00; every other id 30-36 has one or
    two), its value's address is in the program once - in its own descriptor - and no menu lists it.

WHAT THE MENU SHOWS, read in the emulator on Godzilla Premium/LE 1.16 (System 4.35, 2026-10-09).
The operator's Adjustments are pages of a category each (Machine Settings > LCD/Lamp, Audio
Content, ...; the category names are a 37-line text table, "Audio Content" is category 13). A
page lists:

  * the game's own (feature) adjustments, ids 160-384, whose descriptor names that category
    (``u16 @ +0x26``) - Audio Content is Theme Music (160), 163, 201, 202 and 245;
  * and the SYSTEM ones a table says: 107 records ``{u32 category, u32 kind, u32 id}`` (kind 3 =
    an adjustment row) in ``.rodata`` that the menu manager copies into a vector of its own at
    start - ``operator new(1284)`` and ``memcpy`` from a literal, the size loaded twice by
    ``movw`` and the vector's end made as ``add r5, r0, #0x500; add r5, r5, #4`` (LE 0x1fb02c,
    Pro 0x260680). An id in neither is on no page: giving id 31 category 13 alone did not show it.

So the setting goes on a page by a 108th record ``{13, 3, 31}``: the table, one record longer, in
the game program's extension segment, the literal pointed at it and the three constants made
1296. Each row's caption is NOT the descriptor's: it is line ``count - 1 - id`` of a text table of
its own (five language pointers and a zero a line, "GI LED Max Brightness" for id 31). Its help -
the right-hand panel - IS the descriptor's ``+0x20`` string ("Sets the overall brightness of
..."). So the row's caption ("Music Mode"), the descriptor's caption ("MUSIC MODE", which the
machine keys a stored setting by: the SHA1 of the caption, tools/spike2_emu/codeselect/nvm.h) and
the help (the modes' names: "1 = Standard, 2 = Orchestral") are each rewritten IN PLACE, every
string being its own; the descriptor's default/min/max/step become 1, 1, n, 1. The modes' names
live in the help only, so renaming a mode never loses the operator's pick.

Everything but the table is the same size as what it replaces; :func:`plan` returns those writes
and the table to place, :func:`table_writes` the code writes once its address is known. Anything
that does not read the way it was measured is refused with the reason, rather than guessed at:
this edits the game program, and a menu that lists a wrong id is not something an operator would
notice until the machine was in front of them.

The value is read on the machine by the mode runtime (pad_mode_runtime.c "music modes"), from the
setting's own eight bytes, whose address :func:`plan` returns.

PAD-537: BRIGHTNESS, CONTRAST and SATURATION (:mod:`.picture_settings`) take no adjustment of their
own: each takes whichever DEPRECATED one the card's other settings of ours leave (``SETTINGS``
names None for them), so a card with neither MUSIC MODE nor EDITION has all three, one with both
has BRIGHTNESS only. Their range is 1..9 with 5 (normal) the default, and their help is a line of
their own rather than a list of names.

PAD-1321: a Spike 3 game program (64-bit ARM, ``AdjustmentTable(raw, wide_ok=True)``) is read the
same way: the same DEPRECATED settings (ids 31/33/35 on Star Wars ELG 1.10), a 64-byte descriptor
whose fields the table names (``table.fields``), its row caption a five-pointer line the descriptor
points at (``+0x28``), and the menu's category records (111 on ELG, the same ``{category, kind, id}``)
found through the ``adrp``/``add`` that address them. :func:`plan` gives the same-size writes; the
category table cannot be grown on a 64-bit program yet (:class:`WideCategoryTable` refuses, with the
reason), so :func:`offered` says no for one whose menu does not already list the setting.
"""
from __future__ import annotations

import dataclasses
import struct
from dataclasses import dataclass

from .adjustments import (OFF_DEFAULT, OFF_MAX, OFF_MENU_HELP, OFF_MENU_LABEL, OFF_MIN, OFF_STEP,
                          menu_label)

MUSIC_MODE = "music_mode"
#: PAD-1908: which of the project's audio profiles (:mod:`.audio_profiles`, loudness and EQ for each sound) plays: 1..n
AUDIO_PROFILE = "audio_profile"
#: PAD-495: which of a multi-boot card's editions of the game boots at the next power-up
#: (tools/spike2_emu/codeselect reads it off the NVM mirror before the game starts)
EDITION = "edition"
#: PAD-537: the picture settings (:mod:`.picture_settings`)
BRIGHTNESS = "brightness"
CONTRAST = "contrast"
SATURATION = "saturation"
#: PAD-1017 round 2: co-op play switched in the service menu (:mod:`.coop_play`): Off/On (stored 0, 1)
COOP_PLAY = "coop_play"
#: Simon (2026-11-28, with Nathan Hestley): the same row where the Modes tab's co-op style is picked as "Alternative
#: Modes" (:data:`.coop_play.PLACES` ``alt``): ALTERNATIVE MODES, 0 Off / 1 On / 2 Enhanced
ALT_MODES = "alt_modes"
#: Simon (2026-11-27): ONLINE CO-OP (:mod:`.online_coop`), Off / On - Off, the machine's score feed reports carry no
#: online co-op fields (the scores still go)
#: Nathan Hestley (2026-12-01): the rows that follow ALTERNATIVE MODES, read at its 2 (:func:`.coop_play.alt_rows`)
ALT_AVAIL = "alt_avail"
ALT_STYLE = "alt_style"
ALT_PICK = "alt_pick"
ONLINE_COOP = "online_coop"
#: PAD-1033: a handicap for each player (:mod:`.handicap`), switched in the service menu: Off/On (stored 0, 1)
HANDICAP = "handicap"
#: PAD-2061: the game difficulty for every player (:mod:`.handicap`'s presets): 0 Very Easy .. 4 Extra Hard, Medium (2)
#: the game's own settings
DIFFICULTY = "difficulty"
#: PAD-1390: which of the project's image sets (:mod:`.scene_variants`, scene variants) the screens show: 1..n by name
IMAGE_SET = "image_set"
#: Simon (2026-12-16): "We need a new service item in there for THEMES" - the whole theme (pictures, video look, music);
#: IMAGE SET then picks the pictures only, and a change of THEMES sets IMAGE SET and MUSIC MODE to the theme's
THEMES = "themes"
#: PAD-1402: SAVED PROGRESS (:mod:`.saved_progress`): 1 Keep, 2 Clear - Clear the default, so a factory reset clears the
#: modes' saved progress with the game's settings; the mode runtime clears it and puts the row back to Keep
SAVED_PROGRESS = "saved_progress"
#: PAD-1668: VIDEO MODES (:mod:`.video_modes_setting`): 0 Off, 1 Short, 2 Normal, 3 Long (from zero), Normal to start
#: with - on a card only when it carries a video mode; the modes read it with pm_video_modes()
VIDEO_MODES = "video_modes"
#: PAD-1589: color-blind insert colors (:mod:`.accessibility`): 0 Off, 1 red-green, 2 blue-yellow (from zero)
COLOUR_BLIND = "colour_blind"
#: PAD-1589: spoken scores: Off/On (stored 0, 1), Off to start with
SPOKEN_SCORES = "spoken_scores"
#: PAD-2337: captions: Off/On (stored 0, 1), Off to start with
CAPTIONS = "captions"
#: PAD-2410: how the captions look (core.accessibility CAPTION_LOOK), values from zero; their rows give way
#: (:func:`plan_many` ``yields``) to every other setting when a game's menu is full
CAPTION_LOOKS = ("caption_words", "caption_size", "caption_place", "caption_color", "caption_back")
#: Simon (2026-11-25): BOOT MENU FLIPPER (:mod:`.boot_flip`): a multi-boot card's right flipper hold back to the boot menu,
#: seconds with no game on before the hold counts, 0 Off (2026-11-26) - read by padmenu.so, not by the runtime
BOOT_FLIP = "boot_flip"
#: Simon (2026-11-27): 'No boot menu with facility to enable/disable via service menu. Boot menu with ditto. Bootmenu - no service menu option (always boots to menu). We should also be able to set boot menu timer OFF/15 seconds. 30 seconds'.
#: BOOT MENU: whether a multi-boot card shows its boot menu at power-up (Off / On, stored 0 / 1); BOOT MENU TIMER: the
#: menu's countdown, seconds (0 Off = wait for START, 15, 30). One value for the whole card, the last change in any
#: game's menu (padmenu.so keeps /data/padmenu.boot, codeselect reads it at power-up) - :mod:`.boot_flip`
BOOT_SHOW = "boot_show"
BOOT_TIMER = "boot_timer"
#: PAD-1790: GAME HISTORY (:mod:`.game_history`): the machine's own game history, Off / On / Clear (stored 0, 1, 2)
GAME_HISTORY = "game_history"
#: PAD-2339: QUIET HOURS (:mod:`.quiet_hours`): quieter between two times, Off / On (stored 0, 1)
QUIET_HOURS = "quiet_hours"
#: PAD-2470: PLAY TIMES (:mod:`.play_times`): a PIN to start a game outside the hours, Off / On (stored 0, 1)
PLAY_TIMES = "play_times"
#: PAD-2461: RACE YOUR BEST (:mod:`.race_best`): ahead of or behind the best game, Off / On (stored 0, 1)
RACE_BEST = "race_best"
#: PAD-2600: DUEL (:mod:`.duel`): two machines race the same game, Off / On (stored 0, 1)
DUEL = "duel"
#: PAD-2778: TIMED GAME (:mod:`.timed_game`): the minutes each player of a timed game gets (stored 2 .. 15, no Off)
TIMED_GAME = "timed_game"
#: PAD-2004: MODE SELECT (:mod:`.mode_select`): the game's own modes on the start menu, Off / On (stored 0, 1)
MODE_SELECT = "mode_select"
#: PAD-2004 round 7: PRACTICE BALL SAVE (:mod:`.mode_select`): seconds added to a practice ball's save (0 Off, 5, 10 ..
#: the owner's top, 60 by default; PAD-2068)
PRACTICE_SAVE = "practice_save"
#: PAD-2069: PRACTICE AUTO QUIT (:mod:`.mode_select`): seconds with no flipper before a practice game quits (0 Off, 5 .. 120)
PRACTICE_IDLE = "practice_idle"
#: PAD-2078 round 6: BATTLE AUTO QUIT (:mod:`.split_battle`): seconds with no flipper before the Split Flipper Battle
#: ends the game (0 Off, 5 .. 120), on a card that carries the battle
BATTLE_IDLE = "battle_idle"
#: PAD-2169 (DoomWalrus666): SPLIT FLIPPER BATTLE (Off / On, its start menu entry), BATTLE ROUNDS (1 - 3), BATTLE COMBO
#: PHASE and BATTLE ABILITIES (Off / On) - :data:`.split_battle.ROWS`, with the battle, read by battle_mode.c
BATTLE_MENU, BATTLE_ROUNDS, BATTLE_COMBO, BATTLE_POWER = "battle_menu", "battle_rounds", "battle_combo", "battle_power"
#: PAD-2078 round 18: BATTLE ALLIES and BATTLE TOURNAMENT (Off / On), shown only when the battle carries them
BATTLE_ALLIES, BATTLE_TOURNEY = "battle_allies", "battle_tourney"
#: round 23: NUMBER OF ROUNDS: TOURNAMENT, beside BATTLE_ROUNDS' NUMBER OF ROUNDS: NORMAL (the owner's fewest to all)
BATTLE_TROUNDS = "battle_trounds"
#: round 20: BATTLE SIMPLE COLORS and BATTLE HELPER TEXT (Off / On), the same way
BATTLE_SIMPLE, BATTLE_HELPER = "battle_simple", "battle_helper"
BATTLE_ROWS = (BATTLE_MENU, BATTLE_ROUNDS, BATTLE_TROUNDS, BATTLE_COMBO, BATTLE_POWER, BATTLE_ALLIES, BATTLE_TOURNEY,
               BATTLE_SIMPLE, BATTLE_HELPER)
#: Simon (2026-12-03, after a review of the co-op settings: "All five co-op settings please"): CO-OP AWARDS (Off / On,
#: the awards after a co-op game) and CHARACTER PICK TIME (seconds, 0 no limit, :data:`STEPS`) - coop.cfg ``awards_row``
#: / ``pick_row`` - and PROLONGED COMPETITION (Off / On, its start menu entry; comp.cfg ``setting``). Idle Pause is the
#: game's own ALLOW INACTIVITY TO PAUSE TIMERS, which the runtime already obeys; CHARACTER ON BONUS was taken out again
#: (Simon, 2026-12-03: "Please remove the setting")
COOP_AWARDS = "coop_awards"
COOP_PICK_TIME = "coop_pick_time"
PROLONGED_COMP = "prolonged_comp"
#: Simon (2026-12-14: "Set the menu countdown 10-60 seconds, no OFF"): MENU COUNTDOWN, the seconds the start menu
#: waits (10, 15 ... 60, :data:`STEPS`, :data:`LOWS`) - startmenu.cfg (:mod:`.start_menu`)
MENU_COUNTDOWN = "menu_countdown"
#: Simon (2026-12-17: "This entire system should have an off facility. On by default"): CUSTOM START MENUS, Off / On
#: (On by default) - Off, the start menu is the game's own as Stern made it (startmenu.cfg ``menus_row``, :mod:`.start_menu`)
CUSTOM_MENUS = "custom_menus"
#: PAD-1909 (DoomWalrus666): MODE 1 LOUDNESS .. MODE 8 LOUDNESS, a music mode's loudness in dB, -12..+12 around the
#: level the build gave its files (the owner's pick on the Service menu tab, 0 by default) - stored signed, each row
#: 25 values (:data:`CEILINGS`); the mode runtime turns the mode's voices down (or back up) live (sounds.cfg ``mgain``).
#: Mode 1's row covers the Audio tab's own replacements on the slots the other modes give files to (the reporter's
#: second ask: an owner may put replacement music in mode 1 too).
MUSIC_GAINS = tuple("music_gain_%d" % _m for _m in range(1, 9))
GAIN_RANGE = 12
GAIN_VALUES = 2 * GAIN_RANGE + 1


def gain_key(mode):
    """The loudness row of music mode *mode* (1..8)."""
    return "music_gain_%d" % int(mode)


def gain_mode(key):
    """The music mode of loudness row *key*, or 0."""
    return int(key.rsplit("_", 1)[1]) if key in MUSIC_GAINS else 0


#: each setting of ours: the adjustment it takes over, its descriptor caption, its row caption and
#: the menu category whose page lists it. EDITION sits on Attract Mode (16), beside the game's own
#: BOOT SCREEN and 70TH BOOT SCREEN, which is where an operator already picks how the game looks.
#: The picture settings take no adjustment of their own (None: a spare one, :func:`plan_many`) and
#: sit on LCD/Lamp (11), beside the game's own LCD BRIGHTNESS.
SETTINGS = {
    MUSIC_MODE: ("AD_GI_MAX_BRIGHTNESS", "MUSIC MODE", "Music Mode", 13),
    AUDIO_PROFILE: (None, "AUDIO PROFILE", "Audio Profile", 13),         # PAD-1908
    EDITION: ("AD_LED_MAX_BRIGHTNESS", "EDITION", "Edition", 16),
    BRIGHTNESS: (None, "BRIGHTNESS", "Brightness", 11),
    CONTRAST: (None, "CONTRAST", "Contrast", 11),
    SATURATION: (None, "SATURATION", "Saturation", 11),
    COOP_PLAY: (None, "CO-OP PLAY", "Co-op Play", 16),
    ALT_MODES: (None, "ALTERNATIVE MODES", "Alternative Modes", 16),   # Simon (2026-11-28): Off / On / Enhanced
    ALT_AVAIL: (None, "MODES AVAILABLE", "Modes Available", 16),       # Nathan Hestley (2026-12-01): 0-3
    ALT_STYLE: (None, "DEFAULT STYLE", "Default Style", 16),           # ... 0 Normal, 1 Characters, 2 Enhanced
    ALT_PICK: (None, "STYLE SELECTION", "Style Selection", 16),        # ... 0 Default only, 1 Player choice
    ONLINE_COOP: (None, "ONLINE CO-OP", "Online Co-op", 16),            # Simon (2026-11-27): Off / On
    HANDICAP: (None, "HANDICAP", "Handicap", 16),
    DIFFICULTY: (None, "GAME DIFFICULTY", "Game Difficulty", 16),     # PAD-2061
    IMAGE_SET: (None, "IMAGE SET", "Image Set", 16),
    THEMES: (None, "THEMES", "Themes", 16),
    SAVED_PROGRESS: (None, "SAVED PROGRESS", "Saved Progress", 16),
    VIDEO_MODES: (None, "VIDEO MODES", "Video Modes", 16),              # PAD-1668: Off / Short / Normal / Long
    COLOUR_BLIND: (None, "COLOR BLIND", "Color Blind", 16),
    SPOKEN_SCORES: (None, "SPOKEN SCORES", "Spoken Scores", 16),
    CAPTIONS: (None, "CAPTIONS", "Captions", 16),
    "caption_words": (None, "CAPTION WORD BY WORD", "Caption Word by Word", 16),   # PAD-2565
    "caption_size": (None, "CAPTION SIZE", "Caption Size", 16),                    # PAD-2410
    "caption_place": (None, "CAPTION PLACE", "Caption Place", 16),
    "caption_color": (None, "CAPTION COLOR", "Caption Color", 16),
    "caption_back": (None, "CAPTION BACKGROUND", "Caption Background", 16),
    BOOT_FLIP: (None, "BOOT MENU VIA FLIPPER", "Boot Menu Via Flipper", 16),   # Simon 2026-11-27: "Via"
    BOOT_SHOW: (None, "BOOT MENU", "Boot Menu", 16),
    BOOT_TIMER: (None, "BOOT MENU TIMER", "Boot Menu Timer", 16),
    GAME_HISTORY: (None, "GAME HISTORY", "Game History", 16),
    QUIET_HOURS: (None, "QUIET HOURS", "Quiet Hours", 16),                          # PAD-2339
    PLAY_TIMES: (None, "PLAY TIMES", "Play Times", 16),                             # PAD-2470
    RACE_BEST: (None, "RACE YOUR BEST", "Race Your Best", 16),                      # PAD-2461
    DUEL: (None, "DUEL", "Duel", 16),                                                # PAD-2600
    TIMED_GAME: (None, "TIMED GAME", "Timed Game", 16),                              # PAD-2778
    MODE_SELECT: (None, "PRACTICE MODE", "Practice Mode", 16),                      # PAD-2004
    PRACTICE_SAVE: (None, "PRACTICE BALL SAVE", "Practice Ball Save", 16),          # PAD-2004 round 7
    PRACTICE_IDLE: (None, "PRACTICE AUTO QUIT", "Practice Auto Quit", 16),          # PAD-2069
    BATTLE_IDLE: (None, "BATTLE AUTO QUIT", "Battle Auto Quit", 16),                # PAD-2078 round 6
    BATTLE_MENU: (None, "SPLIT FLIPPER BATTLE", "Split Flipper Battle", 16),        # PAD-2169
    BATTLE_ROUNDS: (None, "NUMBER OF ROUNDS: NORMAL", "Number of Rounds: Normal", 16),       # round 23
    BATTLE_TROUNDS: (None, "NUMBER OF ROUNDS: TOURNAMENT", "Number of Rounds: Tournament", 16),
    BATTLE_COMBO: (None, "BATTLE COMBO PHASE", "Battle Combo Phase", 16),
    BATTLE_POWER: (None, "BATTLE ABILITIES", "Battle Abilities", 16),
    BATTLE_ALLIES: (None, "BATTLE ALLIES", "Battle Allies", 16),                    # PAD-2078 round 18
    BATTLE_TOURNEY: (None, "BATTLE TOURNAMENT", "Battle Tournament", 16),
    BATTLE_SIMPLE: (None, "BATTLE SIMPLE COLORS", "Battle Simple Colors", 16),       # round 20
    BATTLE_HELPER: (None, "BATTLE HELPER TEXT", "Battle Helper Text", 16),
    COOP_AWARDS: (None, "CO-OP AWARDS", "Co-op Awards", 16),                    # Simon (2026-12-03)
    COOP_PICK_TIME: (None, "CHARACTER PICK TIME", "Character Pick Time", 16),
    PROLONGED_COMP: (None, "PROLONGED COMPETITION", "Prolonged Competition", 16),
    MENU_COUNTDOWN: (None, "MENU COUNTDOWN", "Menu Countdown", 16),             # Simon (2026-12-14)
    CUSTOM_MENUS: (None, "CUSTOM START MENUS", "Custom Start Menus", 16),       # Simon (2026-12-17)
}
SETTINGS.update({gain_key(_m): (None, "MODE %d LOUDNESS" % _m, "Mode %d Loudness" % _m, 13) for _m in range(1, 9)})

#: Simon (2026-12-18: "Aren't we supposed to be pulling all this stuff? What if more stuff is added later?"): what each
#: setting changes on the start menu, so the start menu map links every box to the rows an operator switches it with
#: (practice_menu.screen "svc_rows"). The tags: "menu" the whole start menu, "practice" practice entries and folders,
#: "standard" / "competition" / "challenge" the game's own games, "coop" co-op and team games. A new setting goes in
#: here or in NOT_START_MENU: a test refuses one in neither, so nobody forgets to decide.
START_MENU = {
    CUSTOM_MENUS: ("menu",), MENU_COUNTDOWN: ("menu",),
    MODE_SELECT: ("practice",), PRACTICE_SAVE: ("practice",),
    ALT_AVAIL: ("standard", "challenge", "coop"), ALT_STYLE: ("standard", "challenge", "coop"),
    ALT_PICK: ("standard", "challenge", "coop"), COOP_PICK_TIME: ("standard", "challenge", "coop"),
    COOP_AWARDS: ("coop",), COOP_PLAY: ("coop",), ALT_MODES: ("coop",),
    ONLINE_COOP: ("standard", "competition", "challenge", "coop"),
    PROLONGED_COMP: ("competition",),
    TIMED_GAME: ("timed",),                                   # PAD-2778: its own entry
    # PAD-2169's battle: its start menu entry and its tournament's
    BATTLE_MENU: ("challenge",), BATTLE_TOURNEY: ("challenge",),
}
NOT_START_MENU = frozenset((MUSIC_MODE, AUDIO_PROFILE, EDITION, BRIGHTNESS, CONTRAST, SATURATION, HANDICAP, DIFFICULTY,
                            IMAGE_SET, SAVED_PROGRESS, VIDEO_MODES, COLOUR_BLIND, SPOKEN_SCORES, CAPTIONS, *CAPTION_LOOKS, BOOT_FLIP,
                            BOOT_SHOW,
                            BOOT_TIMER, GAME_HISTORY, QUIET_HOURS, PLAY_TIMES, RACE_BEST, DUEL, THEMES, PRACTICE_IDLE, BATTLE_IDLE, BATTLE_ROUNDS, BATTLE_TROUNDS,
                            BATTLE_COMBO, BATTLE_POWER, BATTLE_ALLIES,
                            BATTLE_SIMPLE, BATTLE_HELPER) + tuple(gain_key(_m) for _m in range(1, 9)))


#: names an earlier version gave a setting of ours: a card it wrote still has them
OLD_LABELS = frozenset(("BATTLE ROUNDS",))


def our_labels():
    """Every name a Write of ours gives, or gave, one of the game's settings."""
    return {v[1] for v in SETTINGS.values()} | OLD_LABELS


#: PAD-2078 round 23: the shorter names a row can get, longest first, in a game whose menu has no room for its own
#: (Godzilla's sub-pages, Aerosmith, Elvira and Turtles give a row 23 to 27 letters)
SHORT_ROWS = {BATTLE_ROUNDS: ("# of Rounds: Normal", "Rounds: Normal"),
              BATTLE_TROUNDS: ("# of Rounds: Tournament", "Rounds: Tournament")}


def caption_of(key):
    """The menu's caption of setting *key* ("CO-OP PLAY"), for the Write's words about it."""
    got = SETTINGS.get(key)
    return got[1] if got else str(key).replace("_", " ").upper()


#: PAD-1382: when a card wants more settings of ours than the game has spare rows, they all SHARE two: MORE SETTINGS
#: picks one (its help names them) and the row under it is that one's value. The mode runtime keeps every value in a
#: file on the card (pad_mode_runtime.c "more settings": /dump/pad_settings.state; it writes the picked setting's
#: caption, help, range and value over the second row, and an accepted change there is that setting's), and each
#: setting's reader is handed the runtime's word for it (SHARED_BASE + 4 x its number, in the setting's cfg line) in
#: place of a row's address. On Attract Mode, beside where CO-OP PLAY and HANDICAP sit with rows of their own.
MORE_SELECT = "more_select"
MORE_VALUE = "more_value"
SETTINGS[MORE_SELECT] = (None, "MORE SETTINGS", "More Settings", 16)
SETTINGS[MORE_VALUE] = (None, "SETTING VALUE", "Setting Value", 16)
#: Simon (2026-12-02): "Adjusting the more settings row to change the row below it is a bit confusing" - with five or
#: six settings sharing it, a help line listing them cut each name to a few letters ("1 Music M 2 Alterna 3 Availab").
#: Then (screenshots, "the two do not appear to be connected in any way"): MORE SETTINGS' help names the setting its
#: number picks, and says where to change it - rewritten by the runtime at each step (settings.cfg ``pick``), so the
#: number and the row under it read as one
PICK_HELP = "%d = %s: change it on the row below"
MORE_HELP = "Picks the setting the row below shows. Change it there"


def pick_help(k, caption, room):
    """MORE SETTINGS' help line while it reads *k*: the picked setting's *caption* and where to change it, in *room*
    characters (the name cut first, the words after it kept)."""
    name = " ".join(str(caption or "Setting").split())
    text = PICK_HELP % (k, name)
    if len(text) > room:
        tail = len(PICK_HELP % (k, ""))
        name = name[:max(1, room - tail)].rstrip()
        text = (PICK_HELP % (k, name))[:room]
    return text
#: never shared: EDITION is read off the board's store before the game (and the runtime) starts (codeselect)
NOT_SHARED = frozenset({EDITION, MORE_SELECT, MORE_VALUE})
#: Simon (2026-12-03: Edition "changes nothing with functionality it is fine"): on sub-pages (folders) EDITION is a setting
#: like the others - kept as a runtime value in /dump/pad_settings.state, which the card's boot program reads at power-up
#: (codeselect, images.conf edition=pad|...) - so it no longer takes a spare row of its own. Everywhere else (a row of
#: its own, MORE SETTINGS, Spike 3) it stays the game's own row, read off the NVM mirror as before (PAD-495)
PAGES_NOT_SHARED = frozenset({MORE_SELECT, MORE_VALUE})
#: a shared setting's address in its cfg line: SHARED_BASE + 4 x its number on MORE SETTINGS (above the user space of
#: a 32-bit process, so never a .nonvol address)
SHARED_BASE = 0xFADE0000
#: the runtime's table of the shared rows, beside the mode runtime
SHARED_CFG = "settings.cfg"
#: the start of the reason a setting gets when every spare row is taken
NO_SPARE = "the game has no spare setting left for"
#: PAD-1382 round 5 (David: "it's really weird to shove in these settings into the 'attract mode' tab. can't we add our
#: own 'custom code' tab with our own settings there?"): every row of ours goes on a Machine Settings page of its own. The
#: menu lists the categories 8-17 that have rows, and on every one of the 38 newest builds with category pages, category
#: 15 (Wireless Audio Devices) has none - so the page is never shown. Our rows take it, and its name is rewritten in place.
OWN_CATEGORY = 15
OWN_PAGE = "Special Settings"
#: and the Machine Settings list's help line for it
OWN_HELP = "Settings added by this card's custom code."
#: Simon and David (2026-11-18): "When we know an item will require a reboot we should put an asterisk on it" - the
#: settings a change of shows only from the next power-up: IMAGE SET (the auto_loaded scenes are read at boot, before
#: the game reads its settings) and EDITION (read off the board's store before the game starts, NOT_SHARED). Their
#: row caption gets " (*)" where it has room, and the page's help line says what the mark means (Simon's words)
POWER_UP = frozenset({IMAGE_SET, THEMES, EDITION, BOOT_SHOW, BOOT_TIMER})     # Simon: the boot menu's, read at power-up
POWER_UP_MARK = " (*)"
OWN_HELP_POWER_UP = ("Settings added by custom code. Items with (*) take effect on next power up",
                     "Items with (*) take effect on next power up.")


def shown_caption(key, room=None):
    """Setting *key*'s row caption as the menu shows it: a :data:`POWER_UP` one marked "Image Set (*)" when *room*
    (characters, None: any) holds the mark, else its plain caption. One of :data:`SHORT_ROWS` is its shorter name when the plain one
    does not fit."""
    plain = SETTINGS[key][2]
    if key in POWER_UP and (room is None or len(plain) + len(POWER_UP_MARK) <= room):
        return plain + POWER_UP_MARK
    if room is not None and len(plain) > room:
        plain = next((n for n in SHORT_ROWS.get(key, ()) if len(n) <= room), plain)
    return plain if room is None else plain[:room]
#: the firmware's own word for an adjustment nothing reads any more
DEPRECATED = "DEPRECATED"
#: how many values a setting of ours may offer (the picture settings' 9 are their own)
MAX_VALUES = 8
#: the most any setting of ours offers
VALUES_CEILING = 9
#: PAD-1909: the settings that offer more (a music mode's loudness: -12..+12)
CEILINGS = {k: GAIN_VALUES for k in MUSIC_GAINS}
#: PAD-2078 round 23: how many settings MORE SETTINGS picks from. It was 8, and the battle has nine rows of its own
MAX_SHARED = 16
CEILINGS[MORE_SELECT] = MAX_SHARED
#: PAD-2068: PRACTICE BALL SAVE, 0 to 120 seconds in steps of 5 (mode_select.SAVE_CEILING)
CEILINGS[PRACTICE_SAVE] = 120 // 5 + 1
#: PAD-2069: PRACTICE AUTO QUIT, 0 to 120 seconds in steps of 5 (mode_select.IDLE_VALUES)
CEILINGS["practice_idle"] = 120 // 5 + 1
#: PAD-2078 round 6: BATTLE AUTO QUIT, 0 to 120 seconds in steps of 5 (split_battle.IDLE_VALUES)
CEILINGS[BATTLE_IDLE] = 120 // 5 + 1
#: Simon (2026-12-14): MENU COUNTDOWN, 10 to 60 seconds in steps of 5
CEILINGS[MENU_COUNTDOWN] = (60 - 10) // 5 + 1
#: PAD-2778: TIMED GAME, 2 to 15 minutes (timed_game.MENU_VALUES)
CEILINGS[TIMED_GAME] = 15 - 2 + 1


def ceiling_of(key, opts):
    """How many values setting *key* may offer with options *opts*."""
    return CEILINGS.get(key) or (MAX_VALUES if (opts or {}).get("help_text") is None else VALUES_CEILING)


def low_of(opts, values):
    """The stored value of a setting's first value: 0 for Off/On and from-zero rows, 1 for the others, and PAD-1909 for
    a *signed* row its values centred on 0 (25 values: -12)."""
    opts = opts or {}
    if opts.get("low") is not None:                     # Simon (2026-12-14): MENU COUNTDOWN starts at 10 (LOWS)
        return int(opts["low"])
    if opts.get("signed"):
        return -((int(values) - 1) // 2)
    return 0 if opts.get("onoff") or opts.get("from_zero") else 1
#: Simon (2026-11-26): BOOT MENU FLIPPER is seconds, and "I'd rather the row jump to off from 15": the game's own step
#: (the high scores step by a million) - 0 Off, 15, 30 ... 120. A setting here offers its values that far apart on a
#: row of its own; on the shared MORE SETTINGS rows (the runtime's value row has no step) it is every value between,
#: and its reader rounds (padmenu.so: 1 to 14 is 15).
STEPS = {"boot_flip": 15, "boot_timer": 15,         # BOOT MENU TIMER: 0 Off, 15, 30 (Simon)
         "coop_pick_time": 15,                          # Simon (2026-12-03): 0 no limit, 15, 30 ... 90
         PRACTICE_SAVE: 5,                              # PAD-2068: 0 Off, 5, 10 ... the owner's top (mode_select)
         "practice_idle": 5,                            # PAD-2069: 0 Off, 5, 10 ... 120
         BATTLE_IDLE: 5,                                # PAD-2078 round 6: 0 Off, 5, 10 ... 120
         MENU_COUNTDOWN: 5}                             # Simon (2026-12-14): 10, 15 ... 60
#: Simon (2026-12-14): a setting whose first value is not 0 or 1 - MENU COUNTDOWN has no Off ("10-60 seconds, no OFF")
LOWS = {MENU_COUNTDOWN: 10, TIMED_GAME: 2}           # PAD-2778: nor has TIMED GAME, 2 to 15 minutes
#: a category table record: {category, kind, id}; kind 3 is an adjustment row
REC = 12
KIND_ADJUSTMENT = 3
_MOVW = 0x03000000
_ADD_IMM = 0x02800000


def _new_rows(table, settings):
    """``[(category, id)]`` of *settings* the menu *table* does not list yet, each once, in order (PAD-1382: the
    settings sharing MORE SETTINGS all name the row under it, which the menu must list once - a Standard Adjustments
    list listed it once per shared setting, five times on Aerosmith LE 1.16 in the emulator)."""
    out = []
    for st in settings:
        row = (st.category, st.id)
        if row not in out and not table.has(st.category, st.id):
            out.append(row)
    return out


def _records_without(records, rows):
    """PAD-1394: *records* (``(category, kind, id)``) less the adjustment ones *rows* (``{(category, id)}``) names."""
    rows = set(rows)
    return tuple(r for r in records if not (r[1] == KIND_ADJUSTMENT and (r[0], r[2]) in rows))


def _shrunk_in_place(table, va, records, keep):
    """PAD-1394: ``{file offset: bytes}`` writing the records *keep* over *records* at *va*, the rest zeroed."""
    new = b"".join(struct.pack("<3I", *r) for r in keep)
    return {table._off(va): new + b"\x00" * (len(records) * REC - len(new))}


def listed_rows(cat):
    """PAD-1394: the ``(category, id)`` of each adjustment row the menu *cat* lists (a Standard Adjustments list's
    category is None: it has no pages)."""
    if isinstance(cat, StandardList):
        return [(None, i) for i in cat.ids]
    return [(c, i) for c, k, i in cat.records if k == KIND_ADJUSTMENT]


def stale_rows(table, cat, settings=()):
    """PAD-1394: the rows of ours the menu *cat* lists that *settings* (this Write's :class:`MenuSetting` s) no longer
    want: each row whose adjustment an earlier Write captioned for a setting of ours (no game's own menu row carries one
    of those captions: the 60 Spike 2 cards of the library, read), unless one of *settings* is on that row - on that
    page, where the menu has pages (a setting moved to another page leaves its old record behind too).
    ``[(category, id)]``."""
    ours = our_labels()
    keep_ids = {s.id for s in settings}
    keep = {(s.category, s.id) for s in settings}
    out = []
    for c, i in listed_rows(cat):
        if (c, i) in out or not (i in keep_ids or menu_label(table, i) in ours):
            continue
        if (i not in keep_ids) if c is None else ((c, i) not in keep):
            out.append((c, i))
    return out


def retire(table, settings=()):
    """PAD-1394: ``({file offset: bytes}, [caption])``: the same-size writes that take the rows of ours *settings* no
    longer want off the program's menu (:func:`stale_rows`), and those rows' captions; ``({}, [])`` when there are
    none. A Write that wants no setting of ours at all calls it with none."""
    cat = menu_table(table)
    if cat is None:
        return {}, []
    rows = stale_rows(table, cat, settings)
    if not rows:
        return {}, []
    return cat.shrink_writes(table, rows), [menu_label(table, i) for _c, i in rows]


class MenuSettingError(ValueError):
    """The program cannot take the setting; the message says why, in the user's words."""


@dataclass(frozen=True)
class MenuSetting:
    key: str
    id: int                 # the adjustment id taken over
    caption: str            # the row's caption
    help: str               # its help line, as written
    values: int             # 1..values
    live: int               # the address of its value in the running game (.nonvol)
    category: int           # the page that lists it
    default: int = 1        # the value a fresh store starts at
    where: str = ""         # PAD-724: where the operator finds it ("Adjustments > ...")
    low: int = 1            # PAD-1017: the lowest value stored (0 for an Off/On one: 0 Off, 1 On)
    kind: int = 0           # PAD-1017: the display kind written (an Off/On one's), 0 when left as it was
    #: PAD-1382: a setting on the shared rows: (its number on MORE SETTINGS,). MORE_VALUE's own: where the runtime
    #: rewrites it - (descriptor, help string, help room, row caption string, caption room, default/min/max/kind
    #: offsets in the descriptor, kind's -1 when it has none)
    shared: tuple = ()
    step: int = 1           # STEPS: how far apart its values are (low, low + step, ...); values counts them
    #: Simon (2026-12-02): on a sub-page of Custom Code (:func:`plan_pages`) - a setting's (page, row), a turned row's
    #: places as ``shared`` holds them for MORE SETTINGS' value row
    pages: tuple = ()
    #: PAD-2846: the help line for each value (the lowest first), which the runtime puts in place of ``help`` as the
    #: value changes; empty when ``help`` says it all
    live_help: tuple = ()
    help_at: tuple = ()     # PAD-2846: a row of its own: (its help string, the room it has)

    @property
    def shown_help(self):
        """The help line the machine shows at the default value."""
        n = (self.default - self.low) // (self.step or 1)
        return self.live_help[n] if 0 <= n < len(self.live_help) else self.help


@dataclass(frozen=True)
class CategoryTable:
    """The menu manager's category records and the code that copies them (one build's)."""
    va: int                 # where the records are
    records: tuple          # ((category, kind, id), ...)
    literal_off: int        # file offset of the word holding ``va``
    size_offs: tuple        # file offsets of the two ``movw rd, #size``
    end_off: int            # file offset of ``add rd, rd, #lo`` (the vector's end: hi + lo = size)
    end_hi: int             # the ``add rd, r0, #hi`` before it
    hi_off: int = -1        # PAD-2077: file offset of that ``add rd, r0, #hi``

    def has(self, category, ident):
        return any(c == category and k == KIND_ADJUSTMENT and i == ident for c, k, i in self.records)

    def lists(self, ident):
        return any(k == KIND_ADJUSTMENT and i == ident for c, k, i in self.records)

    def where(self, category):
        return "Adjustments > Machine Settings > %s" % CATEGORY_NAMES.get(category, "?")

    def blob(self, *settings):
        recs = list(self.records) + [(c, KIND_ADJUSTMENT, i) for c, i in _new_rows(self, settings)]
        return b"".join(struct.pack("<3I", *r) for r in recs)

    def records_with(self, *settings):
        return len(self.records) + len(_new_rows(self, settings))

    def without(self, rows):
        """PAD-1394: this table less the adjustment records *rows* (``{(category, id)}``)."""
        return dataclasses.replace(self, records=_records_without(self.records, rows))

    def shrink_writes(self, table, rows):
        """PAD-1394: ``{file offset: bytes}`` that take *rows* off the menu in place: the shorter table over the old one
        (its tail zeroed) and the copy's sizes made the shorter one's."""
        keep = _records_without(self.records, rows)
        out = _shrunk_in_place(table, self.va, self.records, keep)
        out.update(self.writes_for(table, self.va, len(keep)))
        return out

    def writes(self, table, new_va, *settings):
        return self.writes_for(table, new_va, self.records_with(*settings))

    def writes_for(self, table, new_va, n_records):
        size = n_records * REC
        lo = size - self.end_hi
        hi = None
        if not 0 <= lo <= 0xFF and self.hi_off >= 0 and size <= 0xFFFF:
            # PAD-2077: the low add holds a byte only, so the end the game built (Godzilla 0x500 + 4) stopped the table
            # at 127 records, and a 128th row dropped every row of ours. The high add is re-pointed too: size's upper
            # byte as an ARM rotated immediate (imm8 ror 24 = imm8 << 8), the low add its lower byte.
            hi, lo = size & 0xFF00, size & 0xFF
        if not 0 <= lo <= 0xFF or size > 0xFFFF:
            # Simon (2026-12-20): not only an encoding limit - rewriting #hi as well let Godzilla Pro 1.17 take 129
            # records, and its service menu then hung on opening (126 worked). Kept as the limit.
            raise MenuSettingError("the menu's category table cannot grow to %d records" % n_records)
        data = table.data
        out = {self.literal_off: struct.pack("<I", new_va)}
        if hi is not None:
            w = struct.unpack_from("<I", data, self.hi_off)[0]
            out[self.hi_off] = struct.pack("<I", (w & ~0xFFF) | 0xC00 | (hi >> 8))
        for o in self.size_offs:
            w = struct.unpack_from("<I", data, o)[0]
            out[o] = struct.pack("<I", (w & ~0x000F0FFF) | ((size & 0xF000) << 4) | (size & 0xFFF))
        w = struct.unpack_from("<I", data, self.end_off)[0]
        out[self.end_off] = struct.pack("<I", (w & ~0xFFF) | lo)
        return out


@dataclass(frozen=True)
class StandardList:
    """PAD-724: the menu of the games without a category table (Aerosmith, Elvira 3, Foo
    Fighters, Guardians, Led Zeppelin, Mandalorian, Munsters, Rush, Sword of Rage, TMNT, Venom:
    22 of the 53 newest builds). Their Adjustments are two pages, Standard Adjustments and
    Feature Adjustments (:mod:`.menu_visibility`); Standard Adjustments is a NUL-ended ``u16`` id
    list in ``.rodata`` its page reaches through a getter of its own (``movw r0 / movt r0 /
    bx lr``). A setting goes on that page by a list one id longer, in the extension segment, the
    getter's two immediates pointed at it. The page lists its ids in order, so ours come last,
    after the game's SERVICE MENU B.BOX BRIGHTNESS."""
    va: int                 # where the list is
    ids: tuple              # the game's ids, in page order
    getter_off: int         # file offset of the getter's ``movw r0``

    def has(self, category, ident):
        return ident in self.ids

    def lists(self, ident):
        return ident in self.ids

    def where(self, category):
        return "Adjustments > Standard Adjustments, at the end"

    def blob(self, *settings):
        ids = list(self.ids) + [i for _c, i in _new_rows(self, settings)]
        out = struct.pack("<%dH" % (len(ids) + 1), *(ids + [0]))
        return out + b"\x00" * (-len(out) % 4)

    def without(self, rows):
        """PAD-1394: this list less the ids of *rows* (``{(category, id)}``; the list has no pages)."""
        drop = {i for _c, i in rows}
        return dataclasses.replace(self, ids=tuple(i for i in self.ids if i not in drop))

    def shrink_writes(self, table, rows):
        """PAD-1394: the shorter list over the old one, NUL-ended, its tail zeroed (the page reads to the NUL)."""
        keep = self.without(rows).ids
        old = 2 * (len(self.ids) + 1)
        new = struct.pack("<%dH" % (len(keep) + 1), *(list(keep) + [0]))
        return {table._off(self.va): new + b"\x00" * (old - len(new))}

    def writes(self, table, new_va, *settings):
        data = table.data
        w0, w1 = struct.unpack_from("<2I", data, self.getter_off)
        lo, hi = new_va & 0xFFFF, new_va >> 16
        return {self.getter_off: struct.pack("<2I", (w0 & ~0x000F0FFF) | ((lo & 0xF000) << 4) | (lo & 0xFFF),
                                             (w1 & ~0x000F0FFF) | ((hi & 0xF000) << 4) | (hi & 0xFFF))}


@dataclass(frozen=True)
class WideCategoryTable:
    """PAD-1321: the category records of a 64-bit (Spike 3) program. The menu manager copies them at
    start as Spike 2's does (``adrp``/``add x1`` names them, ``mov x2, #size`` the copy), so a row is
    added by giving the table one more record in an appended read-only segment and re-pointing the
    copy (:func:`grow_wide_program`) - there is no same-size ``writes`` as there is for Spike 2
    (the append and the re-point are one step, they need the new segment's address), so
    :meth:`writes` is not used for this kind."""
    va: int
    records: tuple
    #: PAD-1394: how many records the program's copy says (its size constants) once :meth:`without` made *records*
    #: fewer; 0 = ``len(records)``
    code_records: int = 0

    def has(self, category, ident):
        return any(c == category and k == KIND_ADJUSTMENT and i == ident for c, k, i in self.records)

    def lists(self, ident):
        return any(k == KIND_ADJUSTMENT and i == ident for c, k, i in self.records)

    def where(self, category):
        return "Adjustments"

    def without(self, rows):
        """PAD-1394: this table less the adjustment records *rows*; the copy's size constants still read the old count."""
        return dataclasses.replace(self, records=_records_without(self.records, rows),
                                   code_records=self.code_records or len(self.records))

    def shrink_writes(self, table, rows):
        """PAD-1394: the shorter table over the old one, its tail zeroed, and the copy's sizes made the shorter one's
        (the stack buffer it copies into stays as large as it was)."""
        keep = _records_without(self.records, rows)
        sites = wide_copy_sites(table, self)
        out = _shrunk_in_place(table, self.va, self.records, keep)
        size = len(keep) * REC
        for kind, o in sites["size_offs"]:
            w = struct.unpack_from("<I", table.data, o)[0]
            out[o] = struct.pack("<I", _w_set_movz(w, size) if kind == "movz" else _w_set_imm12(w, size))
        return out

    def blob(self, *settings):
        recs = list(self.records) + [(c, KIND_ADJUSTMENT, i) for c, i in _new_rows(self, settings)]
        return b"".join(struct.pack("<3I", *r) for r in recs)

    def records_with(self, *settings):
        return len(self.records) + len(_new_rows(self, settings))

    def writes(self, table, new_va, *settings):
        # a 64-bit program's menu is grown by :func:`grow_wide_program`, not a same-size write
        raise MenuSettingError("use grow_wide_program for a Spike 3 menu")


#: the default reason a 64-bit program's menu cannot take a new row (a build whose menu-copy does
#: not match the compiler's pattern :func:`wide_copy_sites` reads; the finder gives a specific one)
WIDE_GROW_REFUSAL = "this Spike 3 game's operator-menu copy could not be read to add a row"


#: the category names (the menu's 37-line text table) of the pages our settings go on
CATEGORY_NAMES = {11: "LCD/Lamp", 13: "Audio Content", 15: OWN_PAGE, 16: "Attract Mode"}

#: PAD-724: ``<game>-<version>`` of the builds where MUSIC MODE and EDITION were SEEN working: the
#: latest build of every Stern Spike 2 game in the image library, each swept in the emulator (a set
#: built by Write's own code with both settings; the slot's sound fired in attract, both rows found
#: in the operator menu and set to 2 there, the sound fired again: mode 1's file before, mode 2's
#: after, and both values in the machine's NVM mirror; docs/plans/pad-724-editions-music-modes-
#: every-title.md). Not here: the three whose program cannot grow (:data:`NO_ROOM`) and every build
#: older than its game's latest.
PROVEN = frozenset({
    # PAD-1555 2026-11-25 (newbuild/musicjob.sh; a set built by Write: a slot one request plays a 500 Hz tone, MUSIC MODE
    # mode 2 1000 Hz, EDITION two editions, both ticked): the request fired twice (500 Hz), the operator menu walked
    # (service_menu.walk) to Machine Settings > Custom Code, Music Mode and Edition set to 2 (the page shows both 2), the
    # runtime "music modes: mode 2 from here on", fired twice more (1000 Hz) - in its game's earlier build's place
    # and the store read back (codeselect/nvm.c records: MUSIC MODE = 2, EDITION = 2) - musiccheck.py; Foo Fighters' rows
    # are the last two of its Standard Adjustments (the DMD-style list), the others' on Custom Code
    "king_kong_le-1.01", "king_kong_pro-1.01", "avengers_infinity_le-1.12", "avengers_infinity_pro-1.12",
    "foo_fighters_le-1.05", "foo_fighters_pro-1.05", "metallica_spike-1.05",
    # D&D 1.11 in 1.10's place (newbuild/edjob.sh): EDITION walked on Custom Code, set to 2, stored 2; a MUSIC MODE file
    # has no room on either (image.bin and its own bank fill the machine's memory, sound_modes.BANK_SONG_NO_ROOM) - Write
    # refuses it with the room message on 1.10 as on 1.11 (the same build, PAD-1555)
    "dungeons_and_dragons_le-1.11", "dungeons_and_dragons_pro-1.11",
    "aerosmith-1.16", "aerosmith_le-1.16", "batman-1.14", "beatles-1.29", "deadpool_le-1.16", "deadpool_pro-1.16",
    "elvira3-1.13",
    "godzilla_le-1.16", "godzilla_pro-1.16",
    # PAD-2185 2026-12-16 (musicjob.sh, stock 1.17 cards, rig at 1x): MUSIC MODE and EDITION walked on Special Settings, set
    # to 2; "music modes: mode 2 from here on", the slot's 500 Hz before and the mode 2 file's 1000 Hz after; stored 2 and 2
    "godzilla_le-1.17", "godzilla_pro-1.17",
    "guardians-1.15", "guardians_le-1.15", "iron_maiden_le-1.18", "iron_maiden_pro-1.18",
    "james_bond_pro-1.06", "jaws_le-1.02", "jaws_pro-1.02", "john_wick_le-1.02", "john_wick_pro-1.02",
    "jurassic_park_le-1.16", "jurassic_park_pro-1.16", "jurassic_park_the_pin-1.05",
    "led_zeppelin_le-1.22", "led_zeppelin_pro-1.22",
    "mando_le-1.45", "mando_pro-1.45", "munsters_le-1.28", "munsters_pro-1.28",
    "rush_le-1.19", "rush_pro-1.19", "star_wars_elg-1.10", "star_wars_pro-1.31",
    "stranger_things-1.13", "stranger_things_le-1.13", "sword_of_rage_le-1.19",
    "sword_of_rage_pro-1.19", "turtles_le-1.59", "turtles_pro-1.59", "uncanny_xmen_le-0.98",
    "uncanny_xmen_pro-0.98", "venom_le-1.07", "venom_pro-1.07",
})
#: PAD-724: the latest builds whose game program has no address space free between its code and
#: its data (the engine's program-text growth never maps above its .bss), so no menu table of ours
#: can be placed: every other growth of their program text is refused the same way
NO_ROOM = frozenset({"james_bond_le-1.06", "james_bond_60th_le-1.11", "star_wars_le-1.31"})
#: PAD-724: the games whose Adjustments are Standard Adjustments and Feature Adjustments (no
#: category table, :class:`StandardList`): our rows are the last of Standard Adjustments
STANDARD_MENU = frozenset({
    "aerosmith", "aerosmith_le", "elvira3", "foo_fighters_le", "foo_fighters_pro", "guardians",
    "guardians_le", "led_zeppelin_le", "led_zeppelin_pro", "mando_le", "mando_pro", "munsters_le",
    "munsters_pro", "rush_le", "rush_pro", "sword_of_rage_le", "sword_of_rage_pro", "turtles_le",
    "turtles_pro", "venom_le", "venom_pro",
})


def menu_path(game_dir, key):
    """Where the operator finds setting *key* on game *game_dir*'s menu (``"Adjustments > ..."``)."""
    if game_dir in STANDARD_MENU:
        return "Adjustments > Standard Adjustments, at the end"
    return "Adjustments > Machine Settings > %s" % CATEGORY_NAMES[SETTINGS[key][3]]


#: the same, for a text that names no game
ANY_MENU_PATH = {
    MUSIC_MODE: "Adjustments > Machine Settings > Audio Content, or at the end of Standard "
                "Adjustments on a game whose Adjustments have that page",
    EDITION: "Adjustments > Machine Settings > Attract Mode, or at the end of Standard "
             "Adjustments on a game whose Adjustments have that page",
    COOP_PLAY: "Adjustments > Machine Settings > Attract Mode, or at the end of Standard "
               "Adjustments on a game whose Adjustments have that page",
    HANDICAP: "Adjustments > Machine Settings > Attract Mode, or at the end of Standard "
              "Adjustments on a game whose Adjustments have that page",
    DIFFICULTY: "Adjustments > Machine Settings > Attract Mode, or at the end of Standard "
                "Adjustments on a game whose Adjustments have that page",
}


def _refs(data, va, consts=None, wide=False, skip=()):
    """How many times the program names address *va*: as a literal word, and (with *consts*, the
    menu reading's movw/movt map, or a 64-bit program's adrp/add one) as an address it builds.
    *skip* is the file ranges left out: a 64-bit PIE's relocation tables, which repeat every
    pointer they relocate as an addend (:func:`rela_spans`)."""
    pat = struct.pack("<Q" if wide else "<I", va)
    n = data.count(pat) - sum(data.count(pat, a, b) for a, b in skip)
    if not wide and n > 1:
        n -= _u16_run_lookalikes(data, pat, skip)
    if consts is not None:
        n += len(consts.get(va, ()))
    return n


def _u16_run_lookalikes(data, pat, skip=()):
    """How many of the 4-byte matches of *pat* in *data* are not an address at all but two entries of a table of rising
    16-bit numbers. Simon (2026-12-20): Godzilla Pro 1.17's DEPRECATED FLASHER LED MAX BRIGHTNESS caption sits at
    0x5e005c, and a table in the program's .flash section runs ...0x58, 0x5a, 0x5c, 0x5e... - its words 0x005e005c read
    as a second use of the caption, so the spare row was refused and the service menu's folders could not be made.
    A match counts as such an entry when it and the two words before it are six 16-bit numbers each 1 to 8 above the
    last. Real pointers side by side cannot be: they share their high half. Matches inside *skip* are left out here:
    the caller has taken them off already."""
    n = 0
    at = data.find(pat)
    while at >= 0:
        if at % 4 == 0 and at >= 8 and not any(a <= at and at + len(pat) <= b for a, b in skip):
            seq = []
            for o in (at - 8, at - 4, at):
                w = struct.unpack_from("<I", data, o)[0]
                seq += [w & 0xFFFF, w >> 16]
            if all(1 <= b - a <= 8 for a, b in zip(seq, seq[1:])):
                n += 1
        at = data.find(pat, at + 1)
    return n


def _room(table, va, consts):
    """How many characters fit at *va* in place: the string there and the NULs after it that
    nothing names, less the one NUL that ends it."""
    o = table._off(va)
    if o is None:
        return 0
    end = table.data.find(b"\x00", o)
    if end < 0:
        return 0
    k = end + 1
    wide = getattr(table, "wide", False)
    skip = rela_spans(table) if wide else ()
    while k < len(table.data) and table.data[k] == 0 and not _refs(table.data, table._va(k), consts, wide, skip):
        k += 1
    return k - o - 1


def _imm12(w):
    rot = ((w >> 8) & 0xF) * 2
    v = w & 0xFF
    return ((v >> rot) | (v << (32 - rot))) & 0xFFFFFFFF if rot else v


def rela_spans(table):
    """PAD-1321: the file ranges of a 64-bit program's relocation tables (``DT_RELA``/``DT_RELASZ``
    and ``DT_JMPREL``/``DT_PLTRELSZ`` of its ``PT_DYNAMIC``). Every pointer the loader relocates is
    stored in place AND as the addend of its relocation, so counting who names an address leaves
    these out."""
    spans = getattr(table, "_rela_spans", None)
    if spans is not None:
        return spans
    data = table.data
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x36)
    dyn = None
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        if struct.unpack_from("<I", data, o)[0] == 2:                       # PT_DYNAMIC
            dyn = struct.unpack_from("<Q", data, o + 8)[0], struct.unpack_from("<Q", data, o + 0x20)[0]
    tags = {}
    if dyn:
        for k in range(dyn[1] // 16):
            tag, val = struct.unpack_from("<2Q", data, dyn[0] + 16 * k)
            if tag == 0:
                break
            tags[tag] = val
    spans = []
    for at, size in ((7, 8), (23, 2)):                    # DT_RELA/DT_RELASZ, DT_JMPREL/DT_PLTRELSZ
        if at in tags and size in tags and table._off(tags[at]) is not None:
            a = table._off(tags[at])
            spans.append((a, a + tags[size]))
    table._rela_spans = tuple(spans)
    return table._rela_spans


#: PAD-1324: a 64-bit program's menu page record: {name line, 0, help, flags}, each 8 bytes
_W_PAGE_REC = 32
#: R_AARCH64_RELATIVE: the loader stores the load address plus the addend
_R_AARCH64_RELATIVE = 0x403


def _relative_addends(table):
    """PAD-1324: ``{pointer's file-va: addend}`` of every R_AARCH64_RELATIVE relocation of a 64-bit
    program (its ``DT_RELA`` table): where a PIE's pointer tables really point."""
    got = getattr(table, "_rel_addends", None)
    if got is not None:
        return got
    out = {}
    for a, b in rela_spans(table):
        for r_off, info, addend in struct.iter_unpack("<QQq", table.data[a:a + (b - a) // 24 * 24]):
            if info == _R_AARCH64_RELATIVE:
                out[r_off] = addend
    table._rel_addends = out
    return out


def _page_score(names):
    """How like the menu's page table a run of names is: the pages of ours it names, then its length
    (other tables start with INVALID too: ELG's wire colours are 187 records)."""
    want = {v.lower() for v in CATEGORY_NAMES.values()}
    return sum(1 for n in names.values() if n.strip().lower() in want), len(names)


def wide_category_names(table):
    """PAD-1324: ``{category number: name}`` of a 64-bit (Spike 3) program's operator-menu pages.

    The menu names each page by a record of :data:`_W_PAGE_REC` bytes, numbered from 0
    (``INVALID``) in category order: its first word points at the page's five-language name line
    (``char*[5]``, English first), so record 13 is "Audio Content" on every Spike 3 build that has
    the page (Star Wars ELG 1.10, Fallout LE 0.82, Transformers LE 0.96), and a title's own pages
    follow the system's (Fallout's 24.. are its features). In a PIE those pointers are relocations,
    so they are read off their addends. ``{}`` when the table is not found."""
    got = getattr(table, "_wide_cat_names", None)
    if got is not None:
        return got
    rel = _relative_addends(table)
    by_target = {}
    for at, a in rel.items():
        by_target.setdefault(a, []).append(at)

    def name(rec):
        line = rel.get(rec)
        return table._cstr(rel[line], 80) if line in rel else None

    out = {}
    o = table.data.find(b"\x00INVALID\x00")
    while o >= 0 and not out:
        va = table._va(o + 1)
        for line in (by_target.get(va) or ()):
            for rec in by_target.get(line) or ():
                k, names = 0, {}
                while True:
                    n = name(rec + k * _W_PAGE_REC)
                    if not n:
                        break
                    names[k] = n
                    k += 1
                if _page_score(names) > _page_score(out):
                    out = names
        o = table.data.find(b"\x00INVALID\x00", o + 1)
    if not _page_score(out)[0]:           # a table that names none of our pages is another one
        out = {}
    table._wide_cat_names = out
    return out


def wide_category(table, key):
    """PAD-1324: the category number a 64-bit program's menu calls the page setting *key* goes on
    (Spike 2's name for it, :data:`CATEGORY_NAMES`), found by the page's NAME: a Spike 3 build
    numbers its pages its own way. The first page of that name (Fallout LE 0.82 has two "Attract
    Mode" pages, the system's and its own). Raises :class:`MenuSettingError` when it has none."""
    want = CATEGORY_NAMES[SETTINGS[key][3]]
    names = wide_category_names(table)
    if not names:
        raise MenuSettingError("the game's operator menu page names could not be read")
    for num in sorted(names):
        if names[num].strip().lower() == want.lower():
            return num
    raise MenuSettingError("the game's operator menu has no %s page" % want)


def wide_consts(table):
    """PAD-1321: ``{va: [file offsets]}`` of every address a 64-bit program's code builds as
    ``adrp xd`` then ``add xd, xd, #lo12`` within the next eight instructions (how it names a
    string or a table), over its executable segments."""
    cached = getattr(table, "_wide_consts", None)
    if cached is not None:
        return cached
    import numpy as np
    data = table.data
    out = {}
    for po, pv, fsz in table._loads:
        base = (po + 3) & ~3
        n = (po + fsz - base) // 4
        if n <= 0:
            continue
        w = np.frombuffer(data, dtype="<u4", count=n, offset=base)
        adrp = np.flatnonzero((w & 0x9F000000) == 0x90000000)
        if not len(adrp):
            continue
        rd = w[adrp] & 0x1F
        imm = (((w[adrp] >> 29) & 3) | (((w[adrp] >> 5) & 0x7FFFF) << 2)).astype(np.int64)
        imm[imm >= (1 << 20)] -= 1 << 21
        pc = pv + (base - po) + 4 * adrp.astype(np.int64)
        page = (pc & ~0xFFF) + (imm << 12)
        for step in range(1, 9):
            k = adrp + step
            ok = k < n
            kk, rr, pp = k[ok], rd[ok], page[ok]
            a = w[kk]
            hit = ((a & 0xFFC00000) == 0x91000000) & ((a & 0x1F) == rr) & (((a >> 5) & 0x1F) == rr)
            for o, va in zip((base + 4 * kk[hit]).tolist(), (pp[hit] + ((a[hit] >> 10) & 0xFFF)).tolist()):
                out.setdefault(int(va), []).append(int(o))
    table._wide_consts = out
    return out


def wide_category_table(table, consts=None):
    """The :class:`WideCategoryTable` of a 64-bit program, or ``None``: an address its code builds
    into ``x1`` whose ``mov x2, #size`` follows within four instructions, *size* / 12 records
    ``{category < 64, kind 1..8, id < count}`` there (50 to 500 of them), exactly one such."""
    consts = wide_consts(table) if consts is None else consts
    data = table.data
    found = {}
    for va, offs in consts.items():
        o = table._off(va)
        if o is None:
            continue
        for off in offs:
            if data[off] & 0x1F != 1:
                continue
            for q in range(1, 5):
                if off + 4 * q + 4 > len(data):
                    break
                m = struct.unpack_from("<I", data, off + 4 * q)[0]
                if (m & 0xFFE0001F) != 0xD2800002:            # movz x2, #imm16
                    continue
                size = (m >> 5) & 0xFFFF
                if size % REC or not 50 * REC <= size <= 500 * REC or o + size > len(data):
                    continue
                recs = tuple(struct.unpack_from("<3I", data, o + REC * r) for r in range(size // REC))
                if all(c < 64 and 1 <= kd <= 8 and i < table.count for c, kd, i in recs):
                    found[va] = recs
    if len(found) != 1:
        return None
    va, recs = next(iter(found.items()))
    return WideCategoryTable(va, recs)


# ---------------------------------------------------------------------------
# PAD-1321: grow a 64-bit (Spike 3) program's menu by one or more records.
#
# The menu manager copies the category table (a literal run of {category, kind, id}) into a
# std::vector at start-up: ``adrp``/``add`` forms the table address, ``movz x2, #size`` and
# ``movz x0, #size`` give the ``memcpy`` and the ``operator new`` sizes, ``add x21, x0, #size`` the
# vector's end, and the table is staged through a stack buffer (``sub sp, sp, #F``) before the heap.
# The three Spike 3 row-taking builds (Star Wars ELG, Fallout, Transformers) share this exact
# codegen. To add a record: append the grown table as a read-only segment, re-point the ``adrp``/
# ``add`` at it, and raise the three size constants.
#
# The one hazard is the stack buffer: the compiler puts the function's STACK CANARY in the eight
# bytes at the top of that buffer (``[sp, #F-8]``), written at the prologue and re-checked on EVERY
# exit path (the normal return AND the exception landing pad). A longer copy would overwrite it, so
# the frame is grown by ``D`` (16-aligned) and the canary - every one of its accesses - moves up
# with it. A build whose menu-copy does not match this pattern, or that keeps some other local in
# the bytes the longer copy would cover, is refused rather than mis-patched.
# ---------------------------------------------------------------------------
_W_PAGE = 0x1000


def _w_adrp(rd, pc, tgt):
    d = ((tgt & ~0xFFF) - (pc & ~0xFFF)) >> 12
    return 0x90000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def _w_adrp_target(w, pc):
    d = (((w >> 5) & 0x7FFFF) << 2) | ((w >> 29) & 3)
    if d >= (1 << 20):
        d -= 1 << 21
    return (pc & ~0xFFF) + (d << 12)


def _w_is_addimm(w):
    return (w & 0xFFC00000) == 0x91000000


def _w_addimm_fields(w):
    return (w >> 10) & 0xFFF, (w >> 5) & 0x1F, w & 0x1F


def _w_is_movz(w):
    return (w & 0xFFE00000) == 0xD2800000


def _w_is_ldst_sp(w):
    return (w & 0xFFC003E0) in (0xF90003E0, 0xF94003E0)       # str/ldr x, [sp, #imm*8]


def _w_ldst_off(w):
    return ((w >> 10) & 0xFFF) * 8


def _w_set_imm12(w, imm):                                     # add/sub #imm12, or scaled ld/st off
    return (w & ~(0xFFF << 10)) | ((imm & 0xFFF) << 10)


def _w_set_movz(w, imm16):
    return (w & ~(0xFFFF << 5)) | ((imm16 & 0xFFFF) << 5)


def wide_copy_sites(table, cat):
    """Everything :func:`grow_wide_program` must patch to give *cat* one more record, read from the
    ELF, or raise :class:`MenuSettingError` when the build does not match the compiler's menu-copy
    pattern (so it is left alone rather than mis-patched). PAD-1321."""
    import numpy as np
    data = table.data
    va, size = cat.va, (getattr(cat, "code_records", 0) or len(cat.records)) * REC
    # the single adrp/add pair that forms the table address, and the segment it is in
    pairs, seg_of = [], {}
    for po, pv, fsz in table._loads:
        b = (po + 3) & ~3
        nn = (po + fsz - b) // 4
        if nn <= 0:
            continue
        ww = np.frombuffer(data, dtype="<u4", count=nn, offset=b)
        for k in np.flatnonzero((ww & 0x9F000000) == 0x90000000).tolist():
            pc = pv + (b - po) + 4 * k
            page, rd = _w_adrp_target(int(ww[k]), pc), int(ww[k]) & 0x1F
            for j in range(k + 1, min(nn, k + 9)):
                if _w_is_addimm(int(ww[j])):
                    imm, rn, rdj = _w_addimm_fields(int(ww[j]))
                    if rn == rd and rdj == rd and page + imm == va:
                        pairs.append((b + 4 * k, b + 4 * j))
                        seg_of[b + 4 * j] = (po, b, nn, ww)
                        break
    if len(pairs) != 1:
        raise MenuSettingError("the menu table's address is formed %d times, not once" % len(pairs))
    adrp_off, add_off = pairs[0]
    _po, base, n, w = seg_of[add_off]
    ai = (add_off - base) // 4
    # the memcpy/alloc sizes and the vector-end add, in the window after the address is formed
    size_offs = []
    for j in range(ai + 1, min(n, ai + 24)):
        wj = int(w[j])
        if _w_is_movz(wj) and ((wj >> 5) & 0xFFFF) == size:
            size_offs.append(("movz", base + 4 * j))
        elif _w_is_addimm(wj) and _w_addimm_fields(wj)[0] == size:
            size_offs.append(("add", base + 4 * j))
    kinds = [k for k, _ in size_offs]
    if kinds.count("movz") < 2 or kinds.count("add") < 1:
        raise MenuSettingError("the menu copy's size constants do not match the known pattern")
    # the stack buffer frame and its canary (the slot at F-8, checked on every exit path)
    sub_i = next((j for j in range(ai, max(0, ai - 400), -1) if (int(w[j]) & 0xFFC003FF) == 0xD10003FF), None)
    if sub_i is None:
        raise MenuSettingError("the menu copy's stack buffer could not be found")
    F = ((int(w[sub_i]) >> 10) & 0xFFF)
    add_sp_i = next((j for j in range(ai, min(n, ai + 400))
                     if (int(w[j]) & 0xFFC003FF) == 0x910003FF and ((int(w[j]) >> 10) & 0xFFF) == F), None)
    if add_sp_i is None:
        raise MenuSettingError("the menu copy's stack frame restore could not be found")
    canary_off = F - 8
    end = add_sp_i
    for j in range(add_sp_i + 1, min(n, ai + 600)):
        if (int(w[j]) & 0xFFE003E0) == 0xA98003E0:            # the next function's prologue
            break
        end = j
    saved, intruder = [], []
    for j in range(sub_i + 1, end + 1):
        wj = int(w[j])
        if _w_is_ldst_sp(wj):
            o = _w_ldst_off(wj)
            if o == canary_off:
                saved.append(base + 4 * j)
            elif size <= o < F:
                intruder.append(o)
    if intruder:
        raise MenuSettingError("the menu copy keeps a local where the longer table would go")
    if not saved:
        raise MenuSettingError("the menu copy's stack canary could not be found")
    return {"adrp": adrp_off, "add": add_off, "size_offs": size_offs,
            "F": F, "canary_off": canary_off, "sub": base + 4 * sub_i,
            "add_sp": base + 4 * add_sp_i, "saved": saved}


def _wide_append_segment(buf, blob):
    """Append *blob* (page-padded) to *buf* and map it read-only at an unclaimed vaddr above every
    PT_LOAD (so the load order stays ascending), repurposing PT_GNU_STACK, else PT_NOTE. Returns the
    virtual address. Raises :class:`MenuSettingError` when there is no advisory header to reuse."""
    e_phoff = struct.unpack_from("<Q", buf, 0x20)[0]
    phes, phn = struct.unpack_from("<HH", buf, 0x36)
    slot = hi = None
    for want in (0x6474E551, 4):                               # PT_GNU_STACK, then PT_NOTE
        for i in range(phn):
            o = e_phoff + i * phes
            if struct.unpack_from("<I", buf, o)[0] == want:
                slot = o
                break
        if slot is not None:
            break
    if slot is None:
        raise MenuSettingError("the program has no advisory header to map the grown menu table")
    hi = 0
    for i in range(phn):
        o = e_phoff + i * phes
        if struct.unpack_from("<I", buf, o)[0] == 1:
            hi = max(hi, struct.unpack_from("<Q", buf, o + 16)[0] + struct.unpack_from("<Q", buf, o + 40)[0])
    new_va = (hi + _W_PAGE - 1) & ~(_W_PAGE - 1)
    off = (len(buf) + _W_PAGE - 1) & ~(_W_PAGE - 1)
    want_sz = (len(blob) + _W_PAGE - 1) & ~(_W_PAGE - 1)
    buf.extend(b"\0" * (off - len(buf)))
    buf.extend(bytearray(blob) + b"\0" * (want_sz - len(blob)))
    struct.pack_into("<II", buf, slot, 1, 4)                   # p_type=PT_LOAD, p_flags=R
    struct.pack_into("<QQQQQ", buf, slot + 8, off, new_va, new_va, want_sz, want_sz)
    struct.pack_into("<Q", buf, slot + 48, _W_PAGE)
    return new_va


def grow_wide_program(table, cat, *settings):
    """Return a copy of the 64-bit program *table* whose operator menu lists *settings*' rows: the
    grown category table in an appended read-only segment, the start-up copy re-pointed at it, its
    size constants raised and its stack frame grown so the longer copy clears the canary. Raises
    :class:`MenuSettingError` when the build cannot be grown (:func:`wide_copy_sites`). PAD-1321."""
    add = [s for s in settings if not cat.has(s.category, s.id)]
    if not add:
        return bytes(table.data)
    sites = wide_copy_sites(table, cat)
    buf = bytearray(table.data)
    blob = cat.blob(*settings)
    new_size = cat.records_with(*settings) * REC        # PAD-2141: each new row once (the shared rows' settings
                                                         # all name the value row)
    new_va = _wide_append_segment(buf, blob)
    # re-point the copy at the grown table
    struct.pack_into("<I", buf, sites["adrp"], _w_adrp(1, sites["adrp"], new_va))
    aw = struct.unpack_from("<I", buf, sites["add"])[0]
    struct.pack_into("<I", buf, sites["add"], _w_set_imm12(aw, new_va & 0xFFF))
    for kind, o in sites["size_offs"]:
        wv = struct.unpack_from("<I", buf, o)[0]
        struct.pack_into("<I", buf, o, _w_set_movz(wv, new_size) if kind == "movz" else _w_set_imm12(wv, new_size))
    # grow the frame so the longer copy does not reach the canary, moving every canary access up
    F, canary = sites["F"], sites["canary_off"]
    D = (((new_size - canary) + 15) & ~15) if new_size > canary else 0
    if D:
        for off in (sites["sub"], sites["add_sp"]):
            struct.pack_into("<I", buf, off, _w_set_imm12(struct.unpack_from("<I", buf, off)[0], F + D))
        for off in sites["saved"]:
            wv = struct.unpack_from("<I", buf, off)[0]
            struct.pack_into("<I", buf, off, _w_set_imm12(wv, (canary + D) // 8))
    return bytes(buf)


def category_table(table):
    """The :class:`CategoryTable` of this program, or ``None``: two ``movw rd, #size`` (r0 for the
    allocation, r2 for the copy) a few words apart, a literal load into r1 between them naming a run
    of ``size / 12`` records ``{category < 64, kind 1..8, id < count}``, and the vector's end made
    as ``add rd, r0, #hi`` + ``add rd, rd, #lo`` with hi + lo = size."""
    data = table.data
    po, pv, fsz = table._loads[0]
    base = (po + 3) & ~3
    n = (po + fsz - base) // 4
    words = memoryview(data)[base:base + n * 4].cast("I")
    found = []
    for k in range(n):
        w = words[k]
        if (w & 0x0FF00000) != _MOVW or (w >> 12) & 0xF != 0:
            continue
        size = ((w >> 4) & 0xF000) | (w & 0xFFF)
        if size % REC or not 50 * REC <= size <= 500 * REC:
            continue
        for j in range(k + 1, min(n, k + 12)):
            wj = words[j]
            if (wj & 0x0FF00000) != _MOVW or (wj >> 12) & 0xF != 2 \
                    or (((wj >> 4) & 0xF000) | (wj & 0xFFF)) != size:
                continue
            lit = hi = lo_at = None
            for q in range(k + 1, min(n, j + 4)):
                wq = words[q]
                if (wq & 0x0F7F0000) == 0x051F0000 and (wq >> 12) & 0xF == 1:
                    imm = wq & 0xFFF
                    lit = table._va(base + 4 * q) + 8 + (imm if wq & 0x00800000 else -imm)
                elif (wq & 0x0FF00000) == _ADD_IMM and (wq >> 16) & 0xF == 0:
                    hi, hi_rd, hi_at = _imm12(wq), (wq >> 12) & 0xF, base + 4 * q
                elif hi is not None and (wq & 0x0FF00000) == _ADD_IMM \
                        and (wq >> 16) & 0xF == hi_rd and (wq >> 12) & 0xF == hi_rd \
                        and hi + _imm12(wq) == size and not (wq & 0xF00):
                    lo_at = base + 4 * q
            if lit is None or lo_at is None or table._off(lit) is None:
                continue
            va = struct.unpack_from("<I", data, table._off(lit))[0]
            o = table._off(va)
            if o is None or o + size > len(data):
                continue
            recs = tuple(struct.unpack_from("<3I", data, o + REC * r) for r in range(size // REC))
            if all(c < 64 and 1 <= kd <= 8 and i < table.count for c, kd, i in recs):
                found.append(CategoryTable(va, recs, table._off(lit), (base + 4 * k, base + 4 * j),
                                           lo_at, hi, hi_at))
    return found[0] if len(found) == 1 else None


def standard_list(table):
    """The :class:`StandardList` of a program without a category table, or ``None``: exactly one
    id-list page, its list reached through a ``movw r0 / movt r0 / bx lr`` getter that no other
    code calls. The game's own list stays where it is, so anything else that names it (Led
    Zeppelin LE 1.22 has a word of that value, in a pool of pc-relative offsets) reads it as
    before."""
    from . import menu_visibility as MV
    reading = MV.MenuVisibility(table)
    lists = [(ids, a) for kind, ids, _c, a in reading._pages_raw() if kind == "list"]
    if len(lists) != 1:
        return None
    ids, args = lists[0]
    r0 = args.get(0)
    if r0 is None or r0.form != "getter":
        return None
    getter = reading._bl_target(r0.off)
    go = table._off(getter) if getter is not None else None
    if go is None or reading._trivial_getter(getter) != r0.value:
        return None
    if len(reading._bls.get(getter, ())) != 1:
        return None
    return StandardList(r0.value, tuple(ids), go)


def menu_table(table, consts=None):
    """The menu this program lists its adjustments by: its :class:`CategoryTable`, else its
    :class:`StandardList` (PAD-724), else ``None``. PAD-1321: a 64-bit program's
    :class:`WideCategoryTable`."""
    if getattr(table, "wide", False):
        return wide_category_table(table, consts)
    return category_table(table) or standard_list(table)


def _row_caption_line(table, i):
    """``(file offset of the string, its text)`` of adjustment *i*'s row caption: line
    ``count - 1 - i`` of the text table of exactly ``count`` lines (five language pointers and a
    zero each), when all five name one string; else ``None``. PAD-1321: a 64-bit descriptor points
    at its line itself (``+0x28``)."""
    data = table.data
    if getattr(table, "wide", False):
        line = table._off(table.word(table.field_off(i, "row")))
        if line is None or line + 48 > len(data):
            return None
        ptrs = struct.unpack_from("<6Q", data, line)
        if ptrs[5] != 0 or len(set(ptrs[:5])) != 1:
            return None
        o = table._off(ptrs[0])
        if o is None:
            return None
        end = data.find(b"\x00", o)
        return o, data[o:end].decode("latin1")
    # PAD-1382: the table is found once a program and remembered (the Service menu tab asks for every row's caption:
    # a scan of the whole program per row was 58 s for Elvira 3's 386 rows)
    found = getattr(table, "_pad_row_lines", False)
    if found is False:
        found = _row_caption_table(table)
        try:
            table._pad_row_lines = found
        except AttributeError:
            pass
    if found is None:
        return None
    ptrs = struct.unpack_from("<5I", data, found + 24 * (table.count - 1 - i))
    if len(set(ptrs)) != 1:
        return None
    o = table._off(ptrs[0])
    if o is None:
        return None
    end = data.find(b"\x00", o)
    return o, data[o:end].decode("latin1")


def _row_caption_table(table):
    """The file offset of the row captions' text table (``count`` lines of five language pointers and a zero), or
    None."""
    data = table.data
    for po, pv, fsz in table._loads:
        base = (po + 3) & ~3
        n = (po + fsz - base) // 4
        words = memoryview(data)[base:base + n * 4].cast("I")
        k = 0
        while k + 6 <= n:
            w = words[k]
            if not (w and words[k + 1] == w and words[k + 4] == w and words[k + 5] == 0
                    and table._off(w) is not None):
                k += 1
                continue
            run = k
            while run + 6 <= n and words[run + 5] == 0 and words[run] and table._off(words[run]) is not None:
                run += 6
            if (run - k) // 6 == table.count:
                return base + 4 * k
            k = run if run > k else k + 1
    return None


def _names_whole(names, room):
    """Every name whole with its number, in the widest form *room* characters hold, or ``""``."""
    for sep, eq in ((", ", " = "), (", ", " "), (" ", " ")):
        s = sep.join("%d%s%s" % (i + 1, eq, n) for i, n in enumerate(names))
        if len(s) <= room:
            return s
    return ""


def help_line(names, room):
    """The help line that names the modes - "1 = Standard, 2 = Orchestral" - in at most *room*
    characters (shorter forms first, then the names cut: the short ones kept whole, and a word
    several names share cut before the word that tells them apart - "2 Cust A 3 Cust B")."""
    names = [" ".join(str(n or "").split()) or "Mode %d" % (i + 1) for i, n in enumerate(names)]
    whole = _names_whole(names, room)
    if whole:
        return whole
    budget = room - sum(len("%d " % (i + 1)) for i in range(len(names))) - (len(names) - 1)
    each = max(1, max(len(n) for n in names))
    while each > 1 and sum(min(len(n), each) for n in names) > budget:
        each -= 1
    words = [n.lower().split() for n in names]
    shared = {w for i, ws in enumerate(words) for w in ws
              if any(w in other for j, other in enumerate(words) if j != i)}
    out = [_shortened(n, each, shared) for n in names]
    return " ".join("%d %s" % (i + 1, n) for i, n in enumerate(out))[:room]


def _shortened(name, n, shared):
    """*name* in at most *n* characters: words in *shared* cut (then left out) first, the
    others after."""
    words = name.split()
    common = [w.lower() in shared for w in words]
    while len(" ".join(words)) > n and len(words) > 1 and any(common):
        k = max((k for k in range(len(words)) if common[k]), key=lambda k: len(words[k]))
        if len(words[k]) > 1:
            words[k] = words[k][:-1]
        else:
            del words[k], common[k]
    return " ".join(words)[:n].rstrip()


def spare(table, taken=()):
    """The adjustments a setting of ours may take (PAD-537): every one the game captions as
    DEPRECATED, and every one a previous Write already gave a caption of ours, by name, highest id
    first, less the ids in *taken*."""
    ours = our_labels()
    out = []
    for name, i in sorted(table.by_name.items(), key=lambda kv: -kv[1]):
        if i in taken:
            continue
        label = menu_label(table, i)
        if label.upper().startswith(DEPRECATED) or label in ours:
            out.append(name)
    return out


#: PAD-1017: the descriptor word saying how the menu shows a value (2 a number, 9 Yes/No, 1 Off/On - CUSTOM MESSAGE's,
#: values 0 and 1, on every latest build); only the 44-byte descriptors have it
OFF_KIND = 0x24
ONOFF_ROW = "AD_CUSTOM_MESSAGE"


def _kind_elem(table):
    """The descriptor size that carries a display kind: 44 bytes on Spike 2, 64 on Spike 3."""
    return 64 if getattr(table, "wide", False) else 44


def _kind_at(table, i):
    """Descriptor *i*'s display kind: a u32 on Spike 2, the u16 below the category on Spike 3."""
    return struct.unpack_from("<H" if table.wide else "<I", table.data, table.field_off(i, "kind"))[0]


def _kind_bytes(table, kind):
    return struct.pack("<H" if table.wide else "<I", kind)


def onoff_kind(table):
    """The display kind of the game's own Off/On row (CUSTOM MESSAGE), or raise :class:`MenuSettingError`."""
    if table.elem != _kind_elem(table) or ONOFF_ROW not in table.by_name:
        raise MenuSettingError("the game has no Off/On setting to show this one like")
    i = table.by_name[ONOFF_ROW]
    low, high = (struct.unpack_from("<I", table.data, table.field_off(i, f))[0] for f in ("min", "max"))
    kind = _kind_at(table, i)
    if (low, high) != (0, 1) or not 0 < kind < 64:
        raise MenuSettingError("the game's own Off/On setting reads %d..%d, kind %d" % (low, high, kind))
    return kind


#: PAD-1042: a row of numbers from 0 (CO-OP PLAY's 0 Off, 1 Co-op, 2 Team 2v2) shows its value the way the game's own
#: GAME ID does: a plain number (kind 2 on every latest build); the help line names what each number is
NUMBER_ROW = "AD_GAME_ID"


def number_kind(table):
    """The display kind of the game's own plain-number row (GAME ID), or raise :class:`MenuSettingError`."""
    if table.elem != _kind_elem(table) or NUMBER_ROW not in table.by_name:
        raise MenuSettingError("the game has no numbered setting to show this one like")
    kind = _kind_at(table, table.by_name[NUMBER_ROW])
    if not 0 < kind < 64:
        raise MenuSettingError("the game's own numbered setting reads kind %d" % kind)
    return kind


def _row_kind(table, opts):
    """The display kind a shared or paged setting with options *opts* shows its value as (as its own row would)."""
    if opts.get("onoff"):
        return onoff_kind(table)
    if table.elem != _kind_elem(table):
        return 0
    return number_kind(table)


#: PAD-2846 (DoomWalrus666): what the help line of a row says when its change only shows after a restart, the first one
#: the game's help line has room for
RESTART_HELP = {THEMES: ("Restart required to apply theme change", "Restart required"),
                IMAGE_SET: ("Restart required to apply image set change", "Restart required")}
#: the fewest characters of a name worth showing beside it
_NAME_MIN = 6


def _restart_help(key, names, values, room):
    """PAD-2846: ``(help line, line per value)`` of row *key* in *room* characters. Every name beside the restart note
    when they fit whole, and no lines per value; else the note alone, and a line per value naming that one. ``None`` for a
    row with no such note, or no room for one."""
    names = [" ".join(str(n or "").split()).encode("ascii", "replace").decode() or "Mode %d" % (i + 1)
             for i, n in enumerate(list(names)[:values] + [""] * (values - len(names)))]
    for note in RESTART_HELP.get(key, ()):
        whole = _names_whole(names, room - len(note) - 2)
        if whole:
            return "%s. %s" % (whole, note), ()
        left = room - len(note) - 2 - len("%d = " % values)
        if left >= _NAME_MIN:
            return note, tuple("%d = %s. %s" % (i + 1, n[:left].rstrip(" ."), note) for i, n in enumerate(names))
    return None


def live_help(key, names, values, help_text, room, owner=None):
    """PAD-2846: the help line of each value of row *key*, for the runtime to show as the value changes; ``()`` when its
    one line stays (the owner's always does)."""
    got = None if owner or help_text is not None else _restart_help(key, names, values, room)
    return got[1] if got else ()


def _help_text(names, values, help_text, room, owner=None, key=None):
    """A setting's help line in *room* characters: the owner's (Simon, 2026-12-10), else its own line, or its values'
    names (with the restart note of row *key*, :data:`RESTART_HELP`)."""
    if owner:
        help_text = owner
    if help_text is not None:
        return " ".join(str(help_text).split())[:room].rstrip()
    noted = _restart_help(key, names, values, room)
    if noted:
        return noted[0]
    return help_line(list(names)[:values] + ["Mode %d" % (k + 1) for k in range(len(names), values)], room)


def plan(table, key, values, names=(), ad=None, default=1, help_text=None, onoff=False, from_zero=False,
         category=None, caption=None, page=None, pos=None, under=None, tree=None, pool=None, roots=None,
         placeholder=False, signed=False, owner_help=None, low=None):
    """``(MenuSetting, {file offset: bytes}, CategoryTable or None)``: the same-size writes that
    make setting *key* (values 1..*values*, its help naming *names*), and the category table to
    give one more record (:func:`table_writes`) - ``None`` when a previous Write already did. Raises
    :class:`MenuSettingError` when this program cannot take it (the reason is the message).
    PAD-537: *ad* is the adjustment to take over (a picture setting's, :func:`plan_many` picks
    one), *default* the value a fresh store starts at, *help_text* a help line of the setting's
    own in place of the names. PAD-1017: *onoff* shows the two values as Off and On, the way the game's own CUSTOM
    MESSAGE does (stored 0 and 1; *default* still counts from 1: 1 Off, 2 On). PAD-1042: *from_zero* stores and shows
    the values as plain numbers from 0 (the help line says what each is; *default* still counts from 1), so a row that
    was Off/On (0 and 1) keeps an operator's pick when it grows a value. PAD-1909: *signed* stores the values centred
    on 0 (-12..+12) as plain numbers (the game's own BUILDING STEPPER STALL, -63..64, is one: its MUSIC
    ATTENUATION kind shows a value with its sign turned over, -6 as +6)."""
    from . import menu_visibility as MV
    owner_name = caption                            # Simon (2026-12-02): the owner's name (the caption below is PAD's)
    if key not in SETTINGS:
        raise MenuSettingError("no such setting: %s" % key)
    fixed, caption, row_caption, own_category = SETTINGS[key]
    category = own_category if category is None else int(category)     # PAD-1382: the page of our own
    if getattr(table, "wide", False):
        category = wide_category(table, key)        # PAD-1324: the page by its name on Spike 3
    ad = ad or fixed
    if ad is None:
        raise MenuSettingError("the game has no spare setting left for %s" % caption)
    values = int(values)
    ceiling = ceiling_of(key, {"help_text": help_text})
    if not (1 if placeholder else 2) <= values <= ceiling:      # Simon (2026-12-03): a stand-in has one value
        raise MenuSettingError("a setting of ours offers 2 to %d values, not %d" % (ceiling, values))
    if not 1 <= int(default) <= values:
        raise MenuSettingError("a default of %s is not one of the values 1 to %d" % (default, values))
    if onoff and values != 2:
        raise MenuSettingError("an Off/On setting has two values, not %d" % values)
    signed = signed and not placeholder
    kind = onoff_kind(table) if onoff else number_kind(table) if signed or from_zero else 0
    low = low_of({"onoff": onoff, "from_zero": from_zero, "signed": signed,
                  "low": None if placeholder else LOWS.get(key, low)}, values)
    if ad not in table.by_name:
        raise MenuSettingError("the game has no %s to take over" % ad)
    i = table.by_name[ad]
    desc = table._off(table.table_va + i * table.elem)
    f = getattr(table, "fields", None) or {"default": OFF_DEFAULT, "min": OFF_MIN, "max": OFF_MAX,
                                            "step": OFF_STEP, "label": OFF_MENU_LABEL,
                                            "help": OFF_MENU_HELP, "kind": OFF_KIND}
    wide = getattr(table, "wide", False)
    label = menu_label(table, i)
    # a previous Write's caption of ours (PAD-537: a spare one may have held another of ours)
    ours = label in our_labels()
    if not ours and not label.upper().startswith(DEPRECATED):
        raise MenuSettingError("the game's %s is \"%s\", not a setting it says it no longer uses"
                               % (ad, label))
    skip = ()
    if wide:
        consts = wide_consts(table)
        skip = rela_spans(table)
    else:
        reading = MV.MenuVisibility(table)
        reading._scan()
        consts = reading._consts
    data = table.data
    live = table.word(desc) if wide else struct.unpack_from("<I", data, desc)[0]
    if _refs(data, live, consts, wide, skip) != 1:
        raise MenuSettingError("the game's program reads %s's value directly" % ad)
    cat = menu_table(table, consts) if wide else menu_table(table)
    if cat is None:
        raise MenuSettingError("the game's operator menu pages could not be read")
    if not ours and cat.lists(i):
        raise MenuSettingError("the game's menu already lists %s" % ad)
    row = _row_caption_line(table, i)
    if row is None:
        raise MenuSettingError("the game's menu captions could not be read")
    if wide:
        cap_va, help_va = table.word(desc + f["label"]), table.word(desc + f["help"])
    else:
        cap_va = struct.unpack_from("<I", data, desc + OFF_MENU_LABEL)[0]
        help_va = struct.unpack_from("<I", data, desc + OFF_MENU_HELP)[0]
    for what, va in (("caption", cap_va), ("help line", help_va)):
        if table._off(va) is None or _refs(data, va, consts, wide, skip) != 1:
            raise MenuSettingError("%s's %s is shared with other settings" % (ad, what))
    row_va = table._va(row[0])
    if _refs(data, row_va, consts, wide, skip) != 5:
        raise MenuSettingError("%s's row caption is shared with other text" % ad)
    cap_room, help_room = _room(table, cap_va, consts), _room(table, help_va, consts)
    row_room = _room(table, row_va, consts)
    if owner_name:                                  # Simon (2026-12-02): the owner's name for it
        row_caption = owner_caption(key, owner_name, row_room)
    elif row_room >= len(row_caption) or key in SHORT_ROWS:
        row_caption = shown_caption(key, row_room)  # "Image Set (*)": a change shows from the next power-up
    if cap_room < len(caption) or row_room < len(row_caption):
        raise MenuSettingError("%s's caption has no room for \"%s\"" % (ad, row_caption))
    if help_room < 12:
        raise MenuSettingError("%s's help line has no room to name the modes" % ad)
    text = _help_text(names, values, help_text, help_room, owner_help, key)
    writes = {
        table._off(cap_va): caption.encode("ascii") + b"\x00" * (cap_room + 1 - len(caption)),
        row[0]: row_caption.encode("ascii") + b"\x00" * (row_room + 1 - len(row_caption)),
        table._off(help_va): text.encode("ascii", "replace") + b"\x00" * (help_room + 1 - len(text)),
    }
    step = 1 if placeholder else STEPS.get(key, 1)      # Simon (2026-12-03): a stand-in is the one value 0
    for off, v in ((f["default"], (int(default) - 1) * step + low), (f["min"], low),
                   (f["max"], (values - 1) * step + low), (f["step"], step)):
        writes[desc + off] = struct.pack("<i", v)
    if kind:
        writes[desc + f["kind"]] = _kind_bytes(table, kind) if wide else struct.pack("<i", kind)
    where = cat.where(category)
    if wide:            # PAD-1324: the page by its own name (Spike 3 lists it under Machine Settings)
        where = "Adjustments > Machine Settings > %s" % wide_category_names(table).get(category, "?")
    setting = MenuSetting(key, i, row_caption, text, values, live, category, (int(default) - 1) * step + low,
                          where, low, kind, step=step, live_help=live_help(key, names, values, help_text, help_room, owner_help),
                          help_at=(help_va, help_room))
    return setting, writes, (None if cat.has(category, i) else cat)


def category_name_line(table, category):
    """PAD-1382: the file offset of *category*'s line in the game's table of page names (five language pointers and a
    zero; category c c lines above the line that names INVALID, category 0), or None (Spike 2's 44-byte programs)."""
    raw = table.data
    if getattr(table, "wide", False) or table.elem != 44:
        return None
    found = getattr(table, "_pad_invalid_line", False)
    if found is False:
        found = None
        k = raw.find(b"INVALID\x00")              # the linker shares tails: it may end a longer string
        while k >= 0 and found is None:
            va = table._va(k)
            r = raw.find(struct.pack("<I", va)) if va else -1
            while r >= 0:
                if r % 4 == 0 and r + 24 <= len(raw):
                    w = struct.unpack_from("<6I", raw, r)
                    if w[5] == 0 and all(table._off(x) is not None for x in w[:5]):
                        found = r
                        break
                r = raw.find(struct.pack("<I", va), r + 1)
            k = raw.find(b"INVALID\x00", k + 1)
        try:
            table._pad_invalid_line = found
        except AttributeError:
            pass
    if found is None or found - category * 24 < 0:
        return None
    return found - category * 24


def _category_rows(table, cat, category):
    """The ids the menu lists on *category*'s page: its records, and the feature rows whose descriptor names it."""
    ids = [i for c, k, i in cat.records if c == category and k == KIND_ADJUSTMENT]
    listed = {i for _c, k, i in cat.records if k == KIND_ADJUSTMENT}
    if table.elem == 44:
        for i in range(160, table.count):
            if i not in listed and struct.unpack_from("<H", table.data, table._off(table.table_va + i * table.elem)
                                                     + 0x26)[0] == category:
                ids.append(i)
    return ids


def name_room(table, va):
    """Simon (2026-12-03): how many characters the string at *va* can hold when rewritten in place: the string and the
    zeros after it but the last, so a card an earlier Write gave a shorter name keeps the room the game's own had -
    stopping before any byte something in the program points at."""
    o = table._off(va)
    if o is None:
        return 0
    data = table.data
    end = data.find(b"\x00", o)
    pad = end
    while pad + 1 < len(data) and data[pad + 1] == 0:
        va1 = table._va(pad + 1)
        if va1 and data.find(struct.pack("<I", va1)) >= 0:       # an empty string of someone else's: not ours
            break
        pad += 1
    return pad - o


def page_name_writes(table, page, name):
    """Simon (2026-12-03): ``{file offset: bytes}`` that rename the game's *page* (its line in the table of page names:
    five language pointers) to *name*, each string rewritten in place. Raises :class:`MenuSettingError` when a string
    is used elsewhere too or has no room."""
    line = category_name_line(table, page)
    if line is None:
        raise MenuSettingError("the game's table of page names could not be read")
    ptrs = struct.unpack_from("<5I", table.data, line)
    writes = {}
    for va in set(ptrs):
        o = table._off(va)
        if o is None:
            raise MenuSettingError("the page's name is not in the program")
        old = table.data[o:table.data.find(b"\x00", o)]
        if table.data.count(struct.pack("<I", va)) != ptrs.count(va):
            raise MenuSettingError("the page's name \"%s\" is used elsewhere too" % old.decode("latin1"))
        room = name_room(table, va)
        if room < len(name):
            raise MenuSettingError("the page's name has room for %d characters, not \"%s\"" % (room, name))
        writes[o] = name.encode("ascii") + b"\x00" * (room + 1 - len(name))
    return writes


def page_name_room(table, page):
    """The most characters *page*'s name can be (the shortest of its strings' rooms), or 0 when it cannot be renamed
    (a string used elsewhere, or no line)."""
    line = category_name_line(table, page)
    if line is None:
        return 0
    ptrs = struct.unpack_from("<5I", table.data, line)
    if any(table.data.count(struct.pack("<I", va)) != ptrs.count(va) for va in set(ptrs)):
        return 0
    return min(name_room(table, va) for va in set(ptrs))


def own_page(table, starred=False, name=None):
    """PAD-1382: ``{file offset: bytes}`` that name :data:`OWN_CATEGORY`'s page :data:`OWN_PAGE` in the game's own table
    of page names, or raise :class:`MenuSettingError` when this program cannot have a page of our own (its rows go on the
    pages each setting names, as before): a category table (not the older Standard Adjustments list, nor a 64-bit
    program), nothing but ours on that page, and each of its name strings the line's alone, with room."""
    if getattr(table, "wide", False):
        raise MenuSettingError("a 64-bit game's menu pages are not renamed yet")
    cat = menu_table(table)
    if not isinstance(cat, CategoryTable):
        raise MenuSettingError("the game's menu has no pages of categories")
    ours = our_labels()
    for i in _category_rows(table, cat, OWN_CATEGORY):
        if menu_label(table, i) not in ours:
            raise MenuSettingError("the game lists its own %s on that page" % menu_label(table, i))
    line = category_name_line(table, OWN_CATEGORY)
    if line is None:
        raise MenuSettingError("the game's table of page names could not be read")
    ptrs = struct.unpack_from("<5I", table.data, line)
    writes = {}
    for va in set(ptrs):
        o = table._off(va)
        if o is None:
            raise MenuSettingError("the page's name is not in the program")
        end = table.data.find(b"\x00", o)
        old = table.data[o:end]
        refs = table.data.count(struct.pack("<I", va))
        if refs != ptrs.count(va):
            raise MenuSettingError("the page's name \"%s\" is used elsewhere too" % old.decode("latin1"))
        # Simon (2026-12-03): the owner's name for the page, in the room the game's own name had
        own = name or OWN_PAGE
        room = name_room(table, va)
        if room < len(own):
            raise MenuSettingError("the page's name has no room for \"%s\"" % own)
        writes[o] = own.encode("ascii") + b"\x00" * (room + 1 - len(own))
    # the Machine Settings list's help for the page ("Wireless audio devices, such as headphones, can be connected to
    # this game." on Godzilla LE 1.16 in the emulator): the menu entry that names the page's name line has it two
    # words after, a string of its own - rewritten in place when it is the entry's alone and has room
    line_va = table._va(line)
    r = table.data.find(struct.pack("<I", line_va)) if line_va else -1
    while 0 <= r <= len(table.data) - 12:
        help_va = struct.unpack_from("<I", table.data, r + 8)[0]
        o = table._off(help_va) if r % 4 == 0 else None
        if o is not None and table.data.count(struct.pack("<I", help_va)) == 1:
            end = table.data.find(b"\x00", o)
            # its room: the string and the zeros after it but the last (a card an earlier Write gave the shorter
            # help keeps the stock line's room in those zeros)
            pad = end
            while pad + 1 < len(table.data) and table.data[pad + 1] == 0:
                pad += 1
            room = pad - o
            # a power-up setting on the page: the help says what its asterisk means, in the longest form with room
            text = next((t for t in (OWN_HELP_POWER_UP if starred else ()) + (OWN_HELP,) if len(t) <= room), None)
            if text is not None:
                writes[o] = text.encode("ascii") + b"\x00" * (room - len(text))
            break
        r = table.data.find(struct.pack("<I", line_va), r + 1)
    return writes


def ungrown(table):
    """Simon (2026-12-05, a card written from one PAD gave folders - "Standard - able to extract the card and
    reform"): ``(table, {file offset: bytes})`` - *table*'s program with an earlier Write's folders undone, and the
    writes that undo them; None when no earlier Write grew its page table (:func:`page_table_grow`).

    That Write moved the game's page table to a copy in the program's extension segment (the menu's references
    re-pointed at it, the page count raised) and put hidden pages under Special Settings or under its own folders, so a
    second Write could not find the table where the game has it (:func:`page_tree` None: "the game's menu pages could
    not be read for sub-pages"), nor its free pages. Undone here: the references point at the game's own table again,
    the count is the game's own, each page the earlier Write moved under page 15 or one of its own new pages goes back
    beside page 15 (as a free page stands, :func:`free_pages`), and every row of ours comes off the menu (:func:`retire`);
    the plan then lays the folders out afresh."""
    from .adjustments import AdjustmentTable
    got = _page_entries(table)
    if got is None or getattr(table, "wide", False) or page_tree(table) is not None:
        return None
    at, n = got
    raw = bytearray(table.data)
    va0 = table._va(at)
    entry0 = bytes(raw[at:at + 20])
    pairs, copy_va = [], None
    pos = bytes(raw).find(entry0)
    while pos >= 0 and not pairs:
        if pos != at and pos % 4 == 0:
            v = table._va(pos)
            if v is not None:
                for fo, _fva, size in table._loads:
                    pairs += list(_movw_movt(bytes(raw), fo, fo + size, v))
                copy_va = v if pairs else None
        pos = bytes(raw).find(entry0, pos + 1)
    if not pairs:
        return None
    undo = {}

    def put(off, b):
        raw[off:off + len(b)] = b
        undo[off] = bytes(b)
    for o in pairs:
        for off, b in _movw_movt_set(bytes(raw), o, va0).items():
            put(off, b)
    t2 = AdjustmentTable(bytes(raw))
    tree = page_tree(t2)
    if tree is None:
        return None
    # the page count: the word the tree's builder addresses that holds the grown count
    for total in range(n + 1, n + MAX_NEW_PAGES + 1):
        count_va = page_count_word(t2, tree[0], total)
        if count_va:
            put(t2._off(count_va), struct.pack("<I", n))
            break
    home = struct.unpack_from("<H", raw, at + 20 * OWN_CATEGORY + 12)[0]
    dads = [struct.unpack_from("<H", raw, at + 20 * p + 12)[0] for p in range(n)]
    # PR #69 review: a folder inside a folder (Boot Menu > Flipper) is a free page under a free page the earlier
    # Write moved - back beside page 15 too, or both stay taken and every later Write grows two more pages. A free
    # page has no page of its own on the game's menu (free_pages), so a page under a moved one is always ours.
    moved = set()
    while True:
        more = [p for p in range(n) if p not in moved and p != OWN_CATEGORY and dads[p] != p
                and (dads[p] == OWN_CATEGORY or dads[p] >= n or dads[p] in moved)]
        if not more:
            break
        for p in more:
            put(at + 20 * p + 12, struct.pack("<H", home))
            moved.add(p)
    t3 = AdjustmentTable(bytes(raw))
    ov, _captions = retire(t3)
    for off, b in ov.items():
        put(off, b)
    del copy_va
    return AdjustmentTable(bytes(raw)), undo


#: why a setting that gives way has no row
YIELDED = "the other settings need the room in this game's menu"
#: the settings that give way, the first to go first
YIELD_ORDER = ("caption_back", "caption_color", "caption_place", "caption_size", "caption_words")


def plan_many(table, wanted, share=True):
    """:func:`_plan_all`, and PAD-2410: a setting whose options say ``yields`` never costs another one its row. The
    menu is planned without them first; they go in when that refuses nothing more, else fewer of them do
    (:data:`YIELD_ORDER`), and one left out is refused with :data:`YIELDED`."""
    rows = [tuple(w) + ({},) if len(w) == 3 else tuple(w) for w in wanted]
    give = [r[0] for r in rows if r[3].get("yields")]
    rows = [r[:3] + ({k: v for k, v in r[3].items() if k != "yields"},) for r in rows]
    if not give:
        return _plan_all(table, wanted, share)
    got = _plan_all(table, rows, share)
    if not got[3]:
        return got                                          # all of them fit (one plan takes seconds on a real game)
    base = _plan_all(table, [r for r in rows if r[0] not in give], share) if len(rows) > len(give) else ([], {}, None, {})
    took = {s.key for s in base[0]}
    left = sorted(give, key=lambda k: YIELD_ORDER.index(k) if k in YIELD_ORDER else -1)
    out = []
    while left:
        if out:
            got = _plan_all(table, [r for r in rows if r[0] not in out], share)
        if took <= {s.key for s in got[0]} and not any(k in got[3] for k in left):
            return got[:3] + ({**got[3], **{k: YIELDED for k in out}},)
        out.append(left.pop(0))
    return base[:3] + ({**base[3], **{k: YIELDED for k in out}},)


def _plan_all(table, wanted, share=True):
    """:func:`_plan_many`, and PAD-1394: the rows an earlier Write gave settings of ours that this one no longer wants
    (:func:`stale_rows`: EDITION or HANDICAP turned off, settings moved onto the shared rows or onto another page) are
    taken off the menu - left out of the table to grow when one grows, else by same-size writes in *writes*. The same
    ``(settings, writes, cat, refused)``. Simon (2026-12-05): on a program an earlier Write gave folders, they are
    undone first (:func:`ungrown`) and the plan made on the game's own menu."""
    undo = {}
    try:
        got = ungrown(table) if SUB_PAGES else None
    except Exception:                                   # noqa: BLE001 - planned as it is, as before
        got = None
    if got is not None:
        table, undo = got
    settings, writes, cat, refused = _plan_many_on(table, wanted, share)
    if undo:
        writes = {**undo, **writes}
    return settings, writes, cat, refused


def _plan_many_on(table, wanted, share=True):
    settings, writes, cat, refused = _plan_many(table, wanted, share)
    if not settings:
        return settings, writes, cat, refused
    settings, writes = _root_names(table, wanted, settings, writes)
    try:
        current = menu_table(table)
        rows = stale_rows(table, current, settings) if current is not None else []
        if rows and cat is not None:
            cat = cat.without(rows)
        elif rows:
            writes = {**writes, **current.shrink_writes(table, rows)}
    except MenuSettingError:                # a copy that cannot be re-sized keeps its rows, as before
        pass
    return settings, writes, cat, refused


#: Simon (2026-12-03): the game's own name of Machine Settings, as the "where" lines say it
MACHINE_PAGE = "Machine Settings"


def _roots(wanted):
    """The owner's names of the top pages (``{"custom": ..., "machine": ...}``), from the settings' options."""
    for w in wanted:
        if len(w) > 3 and isinstance(w[3].get("roots"), dict):
            return w[3]["roots"]
    return {}


def _root_names(table, wanted, settings, writes):
    """Simon (2026-12-03: "Make Special Settings and the other main panels name editable"): the owner's names of
    Special Settings (written over the page's name instead of :data:`OWN_PAGE`) and Machine Settings (the game's own
    page, rewritten in place when its strings are its own), in the writes and in every setting's "where". A name that
    does not fit is left as it was."""
    roots = _roots(wanted)
    own, mach = roots.get("custom"), roots.get("machine")
    if not (own or mach) or getattr(table, "wide", False):
        return settings, writes
    writes = dict(writes)
    if own and _uses_own_page(settings):            # never because a folder of the owner's is named Special Settings
        try:
            writes.update(own_page(table, starred=any(s.key in POWER_UP for s in settings), name=own))
        except MenuSettingError:
            own = None
    mpage = page_parent(table, OWN_CATEGORY) if mach else None
    if mach and mpage is not None:
        try:
            writes.update(page_name_writes(table, mpage, mach))
        except MenuSettingError:
            mach = None
    else:
        mach = None

    def where(w):
        if own:
            w = w.replace("> %s" % OWN_PAGE, "> %s" % own)
        if mach:
            w = w.replace("> %s" % MACHINE_PAGE, "> %s" % mach)
        return w
    return [dataclasses.replace(s, where=where(s.where)) if s.where else s for s in settings], writes


def _plan_many(table, wanted, share=True):
    """Several settings of ours at once, each on a row of its own (:func:`_plan_rows`) - or, PAD-1382, when the game
    has too few spare rows for them, all but EDITION on the two shared rows (:func:`plan_shared`), when it can give
    those. *share* False never shares. The same ``(settings, writes, cat, refused)``.

    PAD-1382 round 5: when the program can have a page of our own (:func:`own_page`), every row goes on it, the page's
    name written with the rows."""
    page = {}
    if wanted:
        try:
            page = own_page(table, starred=any(w[0] in POWER_UP for w in wanted))
        except MenuSettingError:
            page = {}
    # Simon (2026-12-02): the owner laid the menu out on the Service menu tab's map (folders, settings with no row) -
    # that layout, even when every setting would have a row of its own
    laid = [w for w in wanted if len(w) > 3 and (w[3].get("tree") or w[3].get("page") or w[3].get("pool"))]
    # Simon (2026-12-03: "Stern could break all this in an update and it may not work in other Stern spike 2 games if
    # they use that folder"): an owner's layout needs no page of our own - Special Settings is a folder like the others
    # - so the owner's folders are planned whether or not the unused page can be ours, and the page is renamed only
    # when something of ours is on it (an old layout's settings or folders there)
    laid_rows = [tuple(w) + ({},) if len(w) == 3 else tuple(w) for w in wanted]
    if page:                                        # rows of their own: all on the page of our own
        wanted = [(w[0], w[1], w[2], dict(w[3] if len(w) > 3 else {}, category=OWN_CATEGORY)) for w in wanted]
    rows = [tuple(w) + ({},) if len(w) == 3 else tuple(w) for w in wanted]

    def with_page(got):
        if page and got[0]:
            return got[0], {**got[1], **page}, got[2], got[3]
        return got

    def on_pages(owner=False):
        try:
            if owner:
                got = plan_pages(table, laid_rows)
                if page and got[0] and _uses_own_page(got[0]):
                    return got[0], {**got[1], **page}, got[2], got[3]
                return got
            return with_page(plan_pages(table, rows))
        except MenuSettingError:
            return None

    def rows_or_shared():
        return with_page(_shared_after(table, rows, _plan_rows(table, wanted), share))

    def best(subs):
        # PAD-1861: sub-pages that had to leave settings off for room against the two shared rows (MORE SETTINGS, up to
        # MAX_SHARED settings) - whichever leaves fewer off, the sub-pages when it is a tie
        if not any(str(v).startswith(ROOM_REFUSAL) for v in subs[3].values()):
            return subs
        other = rows_or_shared()
        return other if len(other[3]) < len(subs[3]) else subs
    many = len([r for r in rows if r[0] not in PAGES_NOT_SHARED]) >= 2
    # Simon (2026-12-02): the owner laid the menu out on the Service menu tab's map (folders, settings with no row) -
    # that layout, even when every setting would have a row of its own
    if SUB_PAGES and share and laid and not getattr(table, "wide", False) and many:
        subs = on_pages(owner=True)
        if subs is not None:
            return best(subs)
    got = with_page(_plan_rows(table, wanted))
    if not share:
        return got
    # Simon (2026-12-02): too many for rows of their own - on sub-pages of Custom Code first, where the menu allows
    # (PAD-2141: a Spike 3 program goes straight to MORE SETTINGS: the sub-pages' runtime is 32-bit)
    if (SUB_PAGES and page and not getattr(table, "wide", False) and any(k not in PAGES_NOT_SHARED for k in got[3])
            and many):
        subs = on_pages()
        if subs is not None:
            return best(subs)
    return with_page(_shared_after(table, rows, got, share))


def _shared_after(table, rows, got, share=True):
    """:func:`_plan_rows`' *got* - or, when a shareable setting was refused a row of its own, every setting but EDITION
    on the two shared rows (:func:`plan_shared`) when it can give those; each refusal says why it could not."""
    settings, writes, cat, refused = got
    refused = dict(refused)
    # a shareable setting refused a row of its own - no spare left, or the spare it last tried cannot be used (Iron
    # Maiden Pro 1.18's first shares its row caption: the library sweep, round 4) - is tried on the shared rows
    if (not share or not any(k not in NOT_SHARED for k in refused)                 # PAD-2141: Spike 3's too
            or len([r for r in rows if r[0] not in NOT_SHARED]) < 2):
        return settings, writes, cat, refused
    try:
        return plan_shared(table, rows)
    except MenuSettingError as e:
        for key in refused:
            refused[key] = "%s; nor can the settings share two rows: %s" % (str(refused[key]).rstrip("."), e)
        return settings, writes, cat, refused


def _uses_own_page(settings):
    """Whether anything of ours is on the unused page (:data:`OWN_CATEGORY`): a setting, or a folder in it."""
    return (any(s.category == OWN_CATEGORY for s in settings if not is_slot(s))
            or OWN_CATEGORY in page_parents(settings).values())


def _plan_rows(table, wanted):
    """Several settings of ours at once (PAD-495: MUSIC MODE and EDITION on one card).

    *wanted* is ``[(key, values, names), ...]``, or ``(key, values, names, options)`` with
    *options* :func:`plan`'s ``default``/``help_text``. Returns ``(settings, writes, cat,
    refused)``: the :class:`MenuSetting` of each that this program can take, their same-size
    writes merged, the category table to grow (``None`` when every one of them is already
    listed) and ``{key: reason}`` for the ones it cannot. One setting refused never stops another.

    PAD-537: the settings with an adjustment of their own go first; then each picture setting
    takes the first spare one (:func:`spare`) none of them took, its own from a previous Write
    first, in the order *wanted* names them."""
    settings, writes, refused, cat = [], {}, {}, None
    taken = set()
    rows = [tuple(w) + ({},) if len(w) == 3 else tuple(w) for w in wanted]
    fixed = [r for r in rows if SETTINGS.get(r[0], (None,))[0] is not None or r[0] not in SETTINGS]
    pooled = [r for r in rows if r not in fixed]
    for key in [r[0] for r in fixed] + [r[0] for r in pooled]:
        row = next(r for r in rows if r[0] == key)
        _k, values, names, opts = row
        ad = None
        if row in pooled:
            caption = SETTINGS[key][1]
            free = spare(table, taken)
            mine = [n for n in free if menu_label(table, table.by_name[n]) == caption]
            # PAD-1393: a spare an earlier Write captioned for another setting of ours is held back only while that
            # setting is wanted on this card too; one this Write no longer wants is free (a card the app wrote with
            # MUSIC MODE, EDITION and HANDICAP had no spare left for IMAGE SET once HANDICAP and EDITION were off).
            # Tried after the DEPRECATED ones, so the old caption is kept while there is room.
            ours = our_labels()
            others = {SETTINGS[r[0]][1] for r in rows if r[0] != key and r[0] in SETTINGS}
            labels = {n: menu_label(table, table.by_name[n]) for n in free}
            free = (mine + [n for n in free if labels[n] not in ours]
                    + [n for n in free if labels[n] in ours and labels[n] not in others and n not in mine])
            if not free:
                refused[key] = ("%s %s (the card's other menu settings of ours use them)"
                                % (NO_SPARE, caption))
                continue
        # PAD-1017: a spare one this program cannot give (Iron Maiden Pro 1.18's first shares its row caption) is passed
        # over for the next
        tries = free if row in pooled else [None]
        setting = None
        for ad in tries:
            try:
                setting, w, c = plan(table, key, values, names, ad=ad, **opts)
                break
            except MenuSettingError as e:
                refused[key] = str(e)
        if setting is None:
            continue
        refused.pop(key, None)
        taken.add(setting.id)
        settings.append(setting)
        writes.update(w)
        if c is not None:
            cat = c
    order = [r[0] for r in rows]
    settings.sort(key=lambda st: order.index(st.key))
    return settings, writes, cat, refused


def _row_places(table, i):
    """Where the runtime rewrites row *i*: ``(descriptor, help string, its room, row caption string, its room)`` as
    addresses in the running game (PAD-2141: a Spike 3 program's as the file has them; the runtime adds the load base)."""
    if getattr(table, "wide", False):
        consts = wide_consts(table)
        desc = table.table_va + i * table.elem
        help_va = table.word(table._off(desc) + table.fields["help"])
        row = _row_caption_line(table, i)
        if row is None or table._off(help_va) is None:
            raise MenuSettingError("the game's menu captions could not be read")
        row_va = table._va(row[0])
        return desc, help_va, _room(table, help_va, consts), row_va, _room(table, row_va, consts)
    from . import menu_visibility as MV
    reading = MV.MenuVisibility(table)
    reading._scan()
    consts = reading._consts
    desc = table.table_va + i * table.elem
    help_va = struct.unpack_from("<I", table.data, table._off(desc) + OFF_MENU_HELP)[0]
    row = _row_caption_line(table, i)
    if row is None:
        raise MenuSettingError("the game's menu captions could not be read")
    row_va = table._va(row[0])
    return desc, help_va, _room(table, help_va, consts), row_va, _room(table, row_va, consts)


def plan_shared(table, rows):
    """PAD-1382: the settings of *rows* (``(key, values, names, options)``) on the two shared rows, EDITION on a row of
    its own: ``(settings, writes, cat, refused)`` as :func:`plan_many`. *settings* holds MORE SETTINGS and the row
    under it, then each shared setting with ``live`` its runtime word (``SHARED_BASE + 4k``) and ``shared`` ``(k,)``;
    :func:`shared_cfg_text` writes the runtime's table of them. Raises :class:`MenuSettingError` when the program
    cannot give the two rows; a setting that cannot be shown on them is refused on its own."""
    own = [r for r in rows if r[0] in NOT_SHARED]
    share, refused = [], {}
    for key, values, names, opts in [r for r in rows if r[0] not in NOT_SHARED]:
        values, default = int(values), int(opts.get("default", 1))
        ceiling = ceiling_of(key, opts)
        try:
            if key not in SETTINGS:
                raise MenuSettingError("no such setting: %s" % key)
            if not (1 if opts.get("placeholder") else 2) <= values <= ceiling:
                raise MenuSettingError("a setting of ours offers 2 to %d values, not %d" % (ceiling, values))
            if not 1 <= default <= values:
                raise MenuSettingError("a default of %s is not one of the values 1 to %d" % (default, values))
            if opts.get("onoff") and values != 2:
                raise MenuSettingError("an Off/On setting has two values, not %d" % values)
            # the row shows each one as its own row would: Off/On, or a plain number
            kind = _row_kind(table, opts)
        except MenuSettingError as e:
            refused[key] = str(e)
            continue
        if key in STEPS and not opts.get("placeholder"):   # the shared value row steps by one: every value between
            opts = dict(opts, default=(default - 1) * STEPS[key] + 1)
            values = (values - 1) * STEPS[key] + 1
        share.append((key, values, names, opts, kind))
    if len(share) < 2:
        raise MenuSettingError("fewer than two of them can be shown there")
    if len(share) > MAX_SHARED:
        raise MenuSettingError("more than %d settings of ours cannot share them" % MAX_SHARED)
    first = share[0]
    picks = [SETTINGS[k][2] for k, *_ in share]
    on = {"category": first[3]["category"]} if "category" in first[3] else {}      # the page of our own
    # the value row is planned as one of them, but the runtime gives it each pick's own range as it is picked: plan it
    # as the one with the fewest values (Simon, 2026-11-27: BOOT MENU FLIPPER first, its 121 seconds, refused the lot)
    tmpl = min(share, key=lambda e: e[1])
    settings, writes, cat, own_refused = _plan_rows(
        table, own + [(MORE_SELECT, len(share), picks, dict(on, help_text=pick_help(1, SETTINGS[share[0][0]][2], 63))),
                      (MORE_VALUE, tmpl[1], tmpl[2], dict(tmpl[3], **on))])
    refused.update({k: v for k, v in own_refused.items() if k not in (MORE_SELECT, MORE_VALUE)})
    by_key = {st.key: st for st in settings}
    pick, value = by_key.get(MORE_SELECT), by_key.get(MORE_VALUE)
    if pick is None or value is None:
        raise MenuSettingError(own_refused.get(MORE_SELECT) or own_refused.get(MORE_VALUE) or "unknown")
    desc, help_va, help_room, row_va, row_room = _row_places(table, value.id)
    f = getattr(table, "fields", None) or {"default": OFF_DEFAULT, "min": OFF_MIN, "max": OFF_MAX, "kind": OFF_KIND}
    kind_off = f["kind"] if table.elem == _kind_elem(table) else -1     # PAD-2141: Spike 3's u16 at 0x38
    _pd, pick_help_va, pick_help_room, _pr, _prr = _row_places(table, pick.id)      # Simon (2026-12-02)
    value = dataclasses.replace(value, shared=(desc, help_va, help_room, row_va, row_room, f["default"], f["min"],
                                               f["max"], kind_off, pick_help_va, pick_help_room))
    pick = dataclasses.replace(pick, help=pick_help(1, shown_caption(share[0][0], row_room), pick_help_room))
    out = [st for st in settings if st.key not in (MORE_SELECT, MORE_VALUE)] + [pick, value]
    for k, (key, values, names, opts, kind) in enumerate(share, 1):
        low = low_of(opts, values)
        out.append(MenuSetting(
            key, value.id, shown_caption(key, row_room), _help_text(names, values, opts.get("help_text"), help_room,
                                                                           opts.get("owner_help"), key),
            values, SHARED_BASE + 4 * k, value.category, int(opts.get("default", 1)) - 1 + low,
            "%s, %s %d" % (pick.where, SETTINGS[MORE_SELECT][1], k), low, kind, (k,),
            live_help=live_help(key, names, values, opts.get("help_text"), help_room, opts.get("owner_help"))))
    return out, writes, cat, refused


def shared_cfg_text(settings):
    """``settings.cfg``, the runtime's table of the shared rows (pad_mode_runtime.c "more settings") for *settings*
    from :func:`plan_many`; ``""`` when none share. Simon (2026-12-02): or of the sub-pages (:func:`pages_cfg_text`)."""
    if any(is_slot(st) for st in settings):
        return pages_cfg_text(settings)
    by_key = {st.key: st for st in settings}
    pick, value = by_key.get(MORE_SELECT), by_key.get(MORE_VALUE)
    opts = sorted((st for st in settings if is_shared(st)), key=lambda st: st.shared[0])
    if pick is None or value is None or not opts:
        return ""

    def clean(t):
        return " ".join(str(t).replace("\t", " ").split())

    lines = ["# PAD-1382: settings of ours sharing MORE SETTINGS and the row under it"]
    desc, help_va, help_room, row_va, row_room, o_def, o_min, o_max, o_kind = value.shared[:9]
    pick_va, pick_room = value.shared[9:11] if len(value.shared) >= 11 else (0, 0)
    lines += ["select\t0x%08x\t%d" % (pick.live, len(opts)),
              "value\t0x%08x\t0x%08x\t0x%08x\t%d\t0x%08x\t%d" % (value.live, desc, help_va, help_room, row_va,
                                                                  row_room),
              "fields\t%d\t%d\t%d\t%d" % (o_def, o_min, o_max, o_kind)]
    for st in opts:
        lines.append("option\t%d\t%s\t%d\t%d\t%d\t%d\t%s\t%s" % (
            st.shared[0], st.key, st.low, st.values - 1 + st.low, st.default, st.kind,
            clean(st.caption) or "Setting", clean(st.help)))
    if pick_va and pick_room:                   # Simon (2026-12-02): MORE SETTINGS' help names each number's setting
        lines.append("selhelp\t0x%08x\t%d" % (pick_va, pick_room))
        for st in opts:
            lines.append("pick\t%d\t%s" % (st.shared[0], clean(pick_help(st.shared[0], st.caption, pick_room))))
    return "\n".join(lines) + "\n"


def is_shared(setting):
    """PAD-1382: does *setting* (a :class:`MenuSetting`) live on the shared rows? (Simon, 2026-12-02: or on a
    sub-page - its value is the runtime's word all the same)"""
    return bool(setting is not None and setting.shared and setting.key not in (MORE_SELECT, MORE_VALUE)
                and setting.key not in SLOT_KEYS)


# ---- Simon (2026-12-02): SUB-PAGES under Custom Code ----------------------------------------------------------------
# "When you change 1 to 2 the line below changes. the problem is is that the two do not appear to be be connected in
# any way." - then, the page-swap check (emulator, Godzilla LE 1.16) and "Yes, build it". A game's spare rows cannot be
# added to (three on Godzilla 1.16), but its menu has hidden pages (no rows) that can be moved under Custom Code by their
# PARENT word, and ONE adjustment can be listed on several pages. So: the settings go on sub-pages of Custom Code, a
# page each for a kind of setting (Co-op & Teams, Players, Picture ...), and the spare rows are listed on every one of
# them. The runtime (pad_mode_runtime.c "sub-pages") reads the open page off the menu's navigation stack and turns
# each row into that page's setting - its caption, help, range and value - as MORE SETTINGS' value row is turned into
# the picked setting. Every setting keeps its own value (SHARED_BASE + 4k, as on the shared rows). EDITION keeps a row
# of its own on Custom Code (codeselect reads it before the game runs). Tried before MORE SETTINGS; a game whose menu
# cannot be read this way, or with too many settings for its pages, shares MORE SETTINGS as before.
SLOT_KEYS = ("page_slot_1", "page_slot_2", "page_slot_3")
#: sub-pages before MORE SETTINGS (False: MORE SETTINGS only, as before - its own tests turn them off)
SUB_PAGES = True
# each its own caption: the game refuses to start on two adjustments of one name ("FATAL: error 249 (NVMigration:
# ADJUSTMENT hash is NOT UNIQUE)", Godzilla LE 1.16 in the emulator, both captioned SETTING)
for _n, _k in enumerate(SLOT_KEYS, 1):
    SETTINGS[_k] = (None, "SETTING %d" % _n, "Setting %d" % _n, OWN_CATEGORY)
#: a page for each kind of setting, in this order; its name on the menu and the help Custom Code shows for it
PAGE_KINDS = (
    ("Co-op & Teams", "Co-op and team games: which are offered and how", (ALT_AVAIL, ALT_STYLE, ALT_PICK, ONLINE_COOP,
                                                                          COOP_PLAY, ALT_MODES)),
    ("Players", "Handicap and the players' own settings", (DIFFICULTY, HANDICAP, COLOUR_BLIND, SPOKEN_SCORES,
                                                           CAPTIONS, *CAPTION_LOOKS)),
    ("Picture", "The screen's brightness, contrast and saturation", (BRIGHTNESS, CONTRAST, SATURATION)),
    ("Boot Menu", "The multi-boot card's menu", (BOOT_SHOW, BOOT_TIMER, BOOT_FLIP)),
    ("Game Extras", "Music, themes, video modes and saved progress", (MUSIC_MODE, AUDIO_PROFILE, THEMES, IMAGE_SET,
                                                                        VIDEO_MODES, BATTLE_IDLE, *BATTLE_ROWS,
                                                                        SAVED_PROGRESS)),
)
#: the navigation stack (a std::deque of 28-byte entries {page, cursor, ...}) sits after the page nodes' vector:
#: its start iterator 20 bytes on, its finish iterator 36 bytes on (Mpna, Godzilla LE 1.16: nodes +332, +352, +368)
PAGE_STACK_START = 20
PAGE_STACK_FINISH = 36


def _page_entries(table):
    """``(file offset of page 0's entry, count)``: the game's page table, a 20-byte entry a page - {name line, fn, help,
    u16 parent, u16 flags, u32 type} - its first word naming the page's line in the table of page names
    (:func:`category_name_line`). None when it cannot be read."""
    line0 = category_name_line(table, 0)
    if line0 is None:
        return None
    raw = table.data
    va0 = table._va(line0)
    at = raw.find(struct.pack("<I", va0))
    while at >= 0 and at % 4:
        at = raw.find(struct.pack("<I", va0), at + 1)
    if at < 0:
        return None
    n = 0
    while n < 256:
        line = category_name_line(table, n)
        if line is None or at + 20 * n + 20 > len(raw):
            break
        if struct.unpack_from("<I", raw, at + 20 * n)[0] != table._va(line):
            break
        n += 1
    return (at, n) if n > OWN_CATEGORY else None


def page_parent(table, page):
    got = _page_entries(table)
    return None if got is None else struct.unpack_from("<H", table.data, got[0] + 20 * page + 12)[0]


def free_pages(table, cat=None):
    """The hidden pages a sub-page can be made of: beside Special Settings (the same parent), no rows, no pages of their own.
    Godzilla LE 1.16: System Settings (7), Accessories (18), Stern Insider Connected (19), Topper (24)."""
    got = _page_entries(table)
    cat = cat or menu_table(table)
    if got is None or not isinstance(cat, CategoryTable):
        return []
    at, n = got
    parents = [struct.unpack_from("<H", table.data, at + 20 * c + 12)[0] for c in range(n)]
    home = parents[OWN_CATEGORY]
    out = []
    for c in range(1, n):
        if c == OWN_CATEGORY or parents[c] not in (home, OWN_CATEGORY) or c in parents[1:c] + parents[c + 1:]:
            continue
        if any(i for i in _category_rows(table, cat, c) if menu_label(table, i) not in
               our_labels()):
            continue
        out.append(c)
    return out


def _movw_movt(raw, start, end, va):
    """File offsets of each ``movw rd, #lo`` whose ``movt rd, #hi`` (within six words) makes *va*."""
    lo, hi = va & 0xFFFF, va >> 16
    out = []
    for o in range(start, end - 4, 4):
        w = struct.unpack_from("<I", raw, o)[0]
        if (w & 0x0FF00000) != 0x03000000 or (((w >> 4) & 0xF000) | (w & 0xFFF)) != lo:
            continue
        rd = (w >> 12) & 0xF
        for o2 in range(o + 4, min(o + 28, end), 4):
            w2 = struct.unpack_from("<I", raw, o2)[0]
            if (w2 & 0x0FF00000) == 0x03400000 and (w2 >> 12) & 0xF == rd:
                if (((w2 >> 4) & 0xF000) | (w2 & 0xFFF)) == hi:
                    out.append(o)
                break
    return out


def page_tree(table):
    """``(va of the function that builds the menu's page tree, offset of its page nodes in the menu object)``: the
    runtime hooks it to know the menu object (its first argument), whose navigation stack names the open page. Found as
    the function that addresses the page table (:func:`_page_entries`) and opens by loading its nodes' vector
    (``ldr rX, [r0, #n]``). None when not found once."""
    got = _page_entries(table)
    if got is None:
        return None
    raw = table.data
    va = table._va(got[0])
    found = {}
    for fo, fva, size in getattr(table, "_loads", ()):
        for o in _movw_movt(raw, fo, fo + size, va):
            s = o
            while s > fo and (struct.unpack_from("<I", raw, s)[0] & 0xFFFF4000) != 0xE92D4000:
                s -= 4
            if o - s > 4096:
                continue
            for k in range(1, 6):
                w = struct.unpack_from("<I", raw, s + 4 * k)[0]
                if (w & 0xFFFF0000) == 0xE5900000 and (w & 0xFFF) >= 64:      # ldr rX, [r0, #n]
                    key = (table._va(s), w & 0xFFF)
                    found[key] = found.get(key, 0) + 1
                    break
    # Godzilla LE 1.16: the tree's builder (0x1f6e00, two references) and a page lookup (0x1f6318, one), both opening
    # with the nodes' vector at +332 - the builder, which addresses the table most, is the one hooked
    if len({n for _f, n in found}) != 1:
        return None
    return max(found, key=lambda k: (found[k], -k[0]))


#: Simon (2026-12-13: "if a setting is above the settings that a "lower" folder has then that setting should appear above
#: the folder(s) in the service menu"): the bit of a page entry's u16 at +18 that lists the page AFTER its parent's rows.
#: The tree's builder adds a page's children as its pages without the bit, then its rows, then its pages with the bit
#: (Godzilla LE 1.16, 0x1f6e00; stock never sets it). Proven in the emulator: Music Mode and Audio Profile above both
#: level folders, and between two folders; stepping, opening, BACK and a value change all as before.
AFTER_ROWS_OFF = 18
AFTER_ROWS_BIT = 0x40


def settings_first_ok(table, tree):
    """True when the page tree's builder *tree* (:func:`page_tree`) reads :data:`AFTER_ROWS_BIT` - both its loops over
    the pages test it (``ldrh rX, [rY, #38]`` then ``tst rX, #64``: the entry after the one addressed, at +18)."""
    if not tree:
        return False
    try:
        start = table._off(tree[0])
    except Exception:                                   # noqa: BLE001
        return False
    raw, seen = table.data, 0
    for o in range(start + 4, min(len(raw) - 8, start + 2048), 4):
        w = struct.unpack_from("<I", raw, o)[0]
        if (w & 0xFFFF4000) == 0xE92D4000:              # the next function's push
            break
        if (w & 0x0FF00FFF) == 0x01D002B6:              # ldrh rX, [rY, #38]
            rx = (w >> 12) & 0xF
            for k in (1, 2):
                t = struct.unpack_from("<I", raw, o + 4 * k)[0]
                if (t & 0x0FFFFFFF) == (0x03100040 | (rx << 16)):        # tst rX, #64
                    seen += 1
                    break
    return seen >= 2


def page_layout(keys, slots, pages):
    """``[(name, help, [key, ...])]``: *keys* (in order) on at most *pages* sub-pages of *slots* rows each - a page for
    each kind of setting (:data:`PAGE_KINDS`, a big kind over two), else plain "More Settings n" pages; None when they
    do not fit."""
    if slots < 1 or pages < 1:
        return None
    out, left = [], list(keys)
    for name, help_text, kind in PAGE_KINDS:
        mine = [k for k in keys if k in kind]
        left = [k for k in left if k not in kind]
        for n in range(0, len(mine), slots):
            part = mine[n:n + slots]
            out.append(("%s %d" % (name, n // slots + 1) if len(mine) > slots else name, help_text, part))
    for n in range(0, len(left), slots):
        out.append(("Other Settings", "More settings added by custom code", left[n:n + slots]))
    # Simon (2026-12-02: Boot Menu ticked turned the pages into "Settings 1..3"): more kinds than pages - the smallest
    # pages that fit together share one, named for both ("Players & Boot Menu")
    groups = [([name], part) for name, _h, part in out]
    while len(groups) > pages:
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                size = len(groups[i][1]) + len(groups[j][1])
                # the fewest settings, then names that read well together ("Co-op & Teams" is kept to itself)
                amp = sum("&" in n for n in groups[i][0] + groups[j][0])
                if size <= slots and (best is None or (size, amp) < best[0]):
                    best = ((size, amp), i, j)
        if best is None:
            break
        _size, i, j = best
        groups[i] = (groups[i][0] + groups[j][0], groups[i][1] + groups[j][1])
        del groups[j]
    out = [(names[0] if len(names) == 1 else ", ".join(names[:-1]) + " & " + names[-1], "", part)
           for names, part in groups]
    if len(out) > pages:
        # too many kinds for the pages: filled in order, a page named for what is on it (its help lists them)
        order = [k for _n, _h, kind in PAGE_KINDS for k in keys if k in kind] + [k for k in keys if k not in
                                                                                 {x for p in PAGE_KINDS for x in p[2]}]
        out = [("Settings %d" % (n // slots + 1), "", order[n:n + slots]) for n in range(0, len(order), slots)]
        if len(out) > pages:
            return None
    # the help Custom Code shows for a page names what is on it
    return [(name, ", ".join(SETTINGS[k][2] for k in part)[:63], part) for name, _h, part in out]


def owner_caption(key, name, room):
    """Simon (2026-12-02): the owner's *name* for setting *key* as its row shows it - its " (*)" kept when there is
    room, cut to *room*; PAD's own (:func:`shown_caption`) when *name* is empty."""
    name = " ".join("".join(c if 32 <= ord(c) < 127 else " " for c in str(name or "")).split())
    if not name:
        return shown_caption(key, room)
    if key in POWER_UP and not name.endswith(POWER_UP_MARK) and len(name) + len(POWER_UP_MARK) <= room:
        name += POWER_UP_MARK
    return name[:room].rstrip()


def _caption_for(key, opts, room):
    return owner_caption(key, opts.get("caption"), room) if opts.get("caption") else shown_caption(key, room)


def owner_layout(share, slots, pages, keep=None):
    """Simon (2026-12-02): the owner's pages for *share* (``(key, values, names, opts, kind)``; ``opts["page"]`` is
    ``(index, name)``) as :func:`page_layout` gives PAD's - each page in the owner's order, a page over *slots* over
    two ("Name 2"), the settings the owner placed nowhere on PAD's pages after them; None when they do not fit."""
    groups, order = {}, []
    loose = []
    for idx, name in (keep or {}).items():          # a page of the owner's that holds only EDITION
        groups[idx] = (str(name) or "Settings", [])
        order.append(idx)
    for s in sorted(share, key=lambda s: s[3].get("pos", 0)):
        got = s[3].get("page")
        if got and got[0] < 0:                      # on Custom Code or Machine Settings itself: plan_pages places it
            continue
        if got:
            if got[0] not in groups:
                groups[got[0]] = (str(got[1]) or "Settings", [])
                order.append(got[0])
            groups[got[0]][1].append(s[0])
        else:
            loose.append(s[0])
    out = []
    for idx in sorted(order):                       # the owner's page order, whatever order the settings came in
        name, keys = groups[idx]
        for n in range(0, max(1, len(keys)), slots):
            out.append((name if n == 0 else ("%s %d" % (name, n // slots + 1))[:24], "", keys[n:n + slots]))
    if loose:
        rest = page_layout(loose, slots, pages - len(out))
        if rest is None:
            return None
        out += [(n, "", k) for n, _h, k in rest]
    return out if len(out) <= pages else None


def _share_checks(table, rows):
    """The settings of *rows* that can be shown on a row the runtime turns into them (each as its own row would show
    it): ``([(key, values, names, opts, kind)], refused)``."""
    share, refused = [], {}
    for key, values, names, opts in rows:
        values, default = int(values), int(opts.get("default", 1))
        ceiling = ceiling_of(key, opts)
        try:
            if key not in SETTINGS:
                raise MenuSettingError("no such setting: %s" % key)
            if not (1 if opts.get("placeholder") else 2) <= values <= ceiling:
                raise MenuSettingError("a setting of ours offers 2 to %d values, not %d" % (ceiling, values))
            if not 1 <= default <= values:
                raise MenuSettingError("a default of %s is not one of the values 1 to %d" % (default, values))
            if opts.get("onoff") and values != 2:
                raise MenuSettingError("an Off/On setting has two values, not %d" % values)
            kind = _row_kind(table, opts)
        except MenuSettingError as e:
            refused[key] = str(e)
            continue
        if key in STEPS and not opts.get("placeholder"):
            opts = dict(opts, default=(default - 1) * STEPS[key] + 1)
            values = (values - 1) * STEPS[key] + 1
        share.append((key, values, names, opts, kind))
    return share, refused


def plan_pages(table, rows):
    """Simon (2026-12-02): the settings of *rows* on sub-pages of Special Settings, EDITION on a row of its own there: the
    same ``(settings, writes, cat, refused)`` as :func:`plan_many`. *settings* holds EDITION's, each row the runtime
    turns (:data:`SLOT_KEYS`, ``pages`` its places and - the first - the menu's) and each setting on its page
    (``shared`` ``(k,)``, ``live`` SHARED_BASE + 4k, ``category`` its sub-page, ``pages`` ``(page, slot)``). Raises
    :class:`MenuSettingError` when the program cannot have them."""
    if getattr(table, "wide", False) or table.elem != 44:
        raise MenuSettingError("this game's menu pages cannot be read for sub-pages")
    cat = menu_table(table)
    if not isinstance(cat, CategoryTable):
        raise MenuSettingError("the game's menu has no pages of categories")
    got, tree = _page_entries(table), page_tree(table)
    if got is None or tree is None:
        raise MenuSettingError("the game's menu pages could not be read for sub-pages")
    pages = free_pages(table, cat)
    free0 = list(pages)
    # Simon (2026-12-02: "Ideally in custom code we could do with more initial pages"): the page table grown - new
    # pages after the game's own, when its page count is the one number the menu reads (page_count_word)
    count_va = page_count_word(table, tree[0], got[1])
    extra = MAX_NEW_PAGES if count_va else 0
    own = [r for r in rows if r[0] in PAGES_NOT_SHARED]
    share, refused = _share_checks(table, [r for r in rows if r[0] not in PAGES_NOT_SHARED])
    # Simon (2026-12-02: "If they don't it will ALWAYS have that setting"): a setting left in the map's Settings panel
    # has no row; the runtime keeps its value at the one chosen (FIXED_OK) - the rest are not written then
    for r in [r for r in own if r[3].get("pool")]:
        refused[r[0]] = FIXED_NOT
        own.remove(r)
    for s in [s for s in share if s[3].get("pool") and s[0] not in FIXED_OK]:
        refused[s[0]] = FIXED_NOT
        share.remove(s)
    fixed = [s for s in share if s[3].get("pool")]
    if len(share) < 2:
        raise MenuSettingError("fewer than two settings for sub-pages")
    slots = min(len(SLOT_KEYS), len(spare(table)) - len(own))
    # Simon (2026-12-02: "drag and drop anything to anywhere (within the limitations we have) So music mode should be
    # placeable under custom code"): settings on Custom Code itself - its rows turned as a sub-page's are - and EDITION
    # on any page
    home = sorted((s for s in share if (s[3].get("page") or (None,))[0] == -1), key=lambda s: s[3].get("pos", 0))
    # Simon (2026-12-03): with no layout of the owner's, EDITION (now a shared setting) goes on Custom Code itself, as
    # PAD's own layout puts it (service_menu.DEFAULT_HOME) - not on a page of PAD's for "other settings"
    if not any(s[3].get("page") or s[3].get("tree") for s in share):
        home += [s for s in share if s[0] == EDITION and not s[3].get("pool") and s not in home]
    if len(home) > slots:
        raise MenuSettingError("Special Settings holds %d settings of its own, not %d" % (slots, len(home)))
    # Simon (2026-12-02: "Can we put new items ABOVE custom code in the tree?" - proven in the emulator): pages under
    # Machine Settings and under Adjustments, settings on Machine Settings itself (the Adjustments list shows pages only)
    machine_pg = page_parent(table, OWN_CATEGORY)
    adjust_pg = page_parent(table, machine_pg) if machine_pg is not None else None
    parent_of = {"custom": OWN_CATEGORY, "machine": machine_pg, "adjust": adjust_pg}
    mach = sorted((s for s in share if (s[3].get("page") or (None,))[0] == -2), key=lambda s: s[3].get("pos", 0))
    if mach and machine_pg is None:
        raise MenuSettingError("the game's Machine Settings page could not be found")
    if len(mach) > slots:
        raise MenuSettingError("Machine Settings holds %d settings of ours, not %d" % (slots, len(mach)))
    ed = next((r for r in own if r[0] == EDITION), None)
    ed_at = (ed[3].get("page") or (None,))[0] if ed is not None else None
    ed_page = ed[3]["page"] if ed_at is not None and ed_at >= 0 else None
    loose = [s for s in share if s not in home and s not in mach and s not in fixed]
    # Simon (2026-12-02: "I want ONE more folder level allowable"): the owner's folders as a tree (one in another)
    otree = next((r[3].get("tree") for r in list(share) + list(own) if r[3].get("tree")), None)
    owned = bool(any(s[3].get("page") for s in loose) or ed_page)

    def lay_out(loose):
        if otree:
            order = _tree_layout(otree, loose, ed, slots, len(pages) + extra)
            return order, None if order is None else [o[:3] for o in order]
        if owned:                                   # Simon (2026-12-02): the owner's own pages
            return None, owner_layout(loose, slots, len(pages) + extra, keep=dict([ed_page]) if ed_page else None)
        return None, page_layout([s[0] for s in loose], slots, len(pages) + extra) if loose else []
    # PAD-1861: more settings than the sub-pages hold (the runtime keeps MSET_MAX; the pages hold so many rows) - the
    # ones that fit stay on them and only the rest are refused, last first and the ones the owner placed nowhere before
    # those placed on a page (all of them used to be refused but the three on the spare rows)
    over = (sorted((s for s in loose if not s[3].get("page")), key=lambda s: -loose.index(s))
            + sorted((s for s in loose if s[3].get("page")), key=lambda s: -loose.index(s))
            + list(reversed(fixed)))
    dropped = []
    while len(share) - len(dropped) > MSET_MAX and over:
        dropped.append(over.pop(0))
    order, layout = lay_out([s for s in loose if s not in dropped])
    while layout is None and over and over[0] in loose:
        dropped.append(over.pop(0))
        order, layout = lay_out([s for s in loose if s not in dropped])
    if layout is None or len(share) - len(dropped) > MSET_MAX:
        raise MenuSettingError("%d settings do not fit on %d sub-pages of %d rows" % (len(share), len(pages) + extra,
                                                                                     slots))
    if dropped:
        room = len(share) - len(dropped)
        for s in dropped:
            refused[s[0]] = ROOM_REFUSAL + (" (this game has room for %d of the app's settings)" % room)
        share = [s for s in share if s not in dropped]
        loose = [s for s in loose if s not in dropped]
        fixed = [s for s in fixed if s not in dropped]
    by = {s[0]: s for s in share}
    # each page's parent: its settings' (one page's settings share it), an EDITION-only page EDITION's - a parent of the
    # menu's ("custom", "machine", "adjust") or the position of the folder it is in
    refs = []
    for n, (_name, _h, keys) in enumerate(layout):
        if order is not None:                       # the tree says: a folder it is in, else a parent of the menu's
            refs.append(order[n][3])
        else:
            o = by[keys[0]][3] if keys else (ed[3] if ed is not None else {})
            refs.append(o.get("under") or "custom")
    # Simon's emulator round (2026-12-02): the menu lists a page's pages by number, so a folder of ours under Machine
    # Settings numbered 7 came above Machine Operation (8) - each folder takes the lowest free number above every page
    # of the game's own under the same parent (Godzilla 1.16 Machine Settings: above 17), so it lists after them, and
    # the folders under one parent keep the owner's order (each takes the next number up)
    game_pages = set(range(got[1])) - set(pages)
    game_last = {}
    for c in game_pages:
        dad_c = struct.unpack_from("<H", table.data, got[0] + 20 * c + 12)[0]
        if dad_c != c:
            game_last[dad_c] = max(game_last.get(dad_c, -1), c)
    pool = sorted(pages) + list(range(got[1], got[1] + extra))
    pages, under = [], []
    for n, ref in enumerate(refs):
        dad = pages[ref] if isinstance(ref, int) else parent_of.get(ref)
        if dad is None:
            raise MenuSettingError("the game's Adjustments pages could not be found")
        pick = next((c for c in pool if c > game_last.get(dad, -1)), None)
        if pick is None:
            raise MenuSettingError("%d settings do not fit on the game's free pages" % len(share))
        pool.remove(pick)
        pages.append(pick)
        under.append(dad)
    new_pages = sorted(c for c in pages if c >= got[1])
    if new_pages != list(range(got[1], got[1] + len(new_pages))):
        raise MenuSettingError("the new pages are not the next ones")
    parents = {pages[n]: under[n] for n in range(len(layout))}
    pnames = {pages[n]: layout[n][0][:24] for n in range(len(layout))}
    # Simon (2026-12-10): the owner's help lines for the folders (only the tree's: PAD's own pages carry its own words)
    phelps = {pages[n]: order[n][1] for n in range(len(layout)) if order is not None and order[n][1]}
    # every page holding settings, Custom Code's and Machine Settings' own rows first: (page, name, keys)
    placed = (([(OWN_CATEGORY, OWN_PAGE, [s[0] for s in home])] if home else [])
              + ([(machine_pg, "Machine Settings", [s[0] for s in mach])] if mach else [])
              + [(pages[n], name, keys) for n, (name, _h, keys) in enumerate(layout)])
    used = max([len(p[2]) for p in placed] or [0])
    ed_cat = OWN_CATEGORY
    if ed_at == -2:
        ed_cat = machine_pg
    elif ed_page and order is not None:
        ed_cat = next((pages[n] for n, o in enumerate(order) if o[4] == ed_page[0]), OWN_CATEGORY)
    elif ed_page:
        ed_cat = next((pages[n] for n, (name, _h, _k) in enumerate(layout) if name == str(ed_page[1])[:24]),
                      OWN_CATEGORY)
    # Simon (2026-12-13): the map draws a folder's own settings above the folders in it, so the machine lists them that
    # way too - each folder of ours inside a page that has rows of ours is marked to come after those rows
    # (AFTER_ROWS_BIT). Every free page's bit is written, so a page an earlier Write marked is cleared when it no
    # longer needs it.
    with_rows = {p for p, _nm, keys in placed if keys} | ({ed_cat} if ed is not None else set())
    after = ({pg for pg in pages if parents.get(pg) in with_rows} if settings_first_ok(table, tree) else set())
    flag_writes = {}
    for c in free0:
        if c >= got[1]:
            continue
        at_flags = got[0] + 20 * c + AFTER_ROWS_OFF
        v = struct.unpack_from("<H", table.data, at_flags)[0]
        nv = (v & ~AFTER_ROWS_BIT) | (AFTER_ROWS_BIT if c in after else 0)
        if nv != v:
            flag_writes[at_flags] = struct.pack("<H", nv)
    plan_rows = [tuple(r[:3]) + (dict(r[3], category=ed_cat if r[0] == EDITION else OWN_CATEGORY),) for r in own]
    for i in range(used):
        first = next(n for n, p in enumerate(placed) if len(p[2]) > i)
        part = [by[k] for p in placed for k in p[2][i:i + 1]]
        # Simon (2026-12-05, a Heisei project's folders all came out as one flat "Special Settings" page): BOOT MENU
        # VIA FLIPPER was the only setting third in any folder, and its every-second values (121, the runtime turns
        # the row to them) went on the spare row itself - more than a row may offer, so the whole layout was refused.
        # The row is only a template the runtime turns, so it takes a setting that fits a row, else a plain 2 values.
        fits = [e for e in part
                if (1 if e[3].get("placeholder") else 2) <= int(e[1])
                <= (MAX_VALUES if e[3].get("help_text") is None else VALUES_CEILING)]
        tmpl = min(fits, key=lambda e: e[1]) if fits else (part[0][0], 2, (), {"default": 1})
        plan_rows.append((SLOT_KEYS[i], tmpl[1], tmpl[2], dict(tmpl[3], category=placed[first][0])))
    settings, writes, cat2, own_refused = _plan_rows(table, plan_rows)
    writes.update(flag_writes)
    slot_st = [next((s for s in settings if s.key == SLOT_KEYS[i]), None) for i in range(used)]
    if any(s is None for s in slot_st):
        raise MenuSettingError(next(iter(own_refused.values()), "no spare row for the sub-pages"))
    refused.update({k: v for k, v in own_refused.items() if k not in SLOT_KEYS})
    places = [_row_places(table, s.id) for s in slot_st]
    kind_off = OFF_KIND if table.elem == _kind_elem(table) else -1
    names = []
    out = [s for s in settings if s.key not in SLOT_KEYS]
    k = 0
    for page, name, keys in placed:
        help_text = ""
        name = name[:24]
        # the help Custom Code shows for a page names what is on it, by the names its rows show (the owner's too)
        help_text = ", ".join(_caption_for(key, by[key][3], 40).replace(POWER_UP_MARK, "") for key in keys)[:63]
        inner = [(nm, pg in after) for pg, nm in pnames.items() if parents.get(pg) == page and pg != page]
        if inner:                                   # the folders in it are named too (Simon: "ONE more folder level")
            # Simon (2026-12-13): in the order the page lists them - the folders after its settings named after them
            help_text = ", ".join([nm for nm, late in inner if not late] + ([help_text] if help_text else [])
                                  + [nm for nm, late in inner if late])[:63]
        if phelps.get(page):                        # Simon (2026-12-10): the owner's own help line for the folder
            help_text = " ".join(str(phelps[page]).split())[:FOLDER_HELP_ROOM]
        if page in (OWN_CATEGORY, machine_pg):      # Custom Code or Machine Settings itself: its own name, no move
            pass
        elif page in new_pages:                     # a page of the grown table: named where it is made
            names.append((page, 0, 0, name, help_text))
        else:
            line = category_name_line(table, page)
            entry = got[0] + 20 * page
            writes[entry + 12] = struct.pack("<H", parents[page])      # the page under its parent
            names.append((page, table._va(line), table._va(entry + 8), name, help_text))
        for slot, key in enumerate(keys):
            k += 1
            _k, values, nms, opts, kind = by[key]
            desc, help_va, help_room, row_va, row_room = places[slot]
            low = low_of(opts, values)
            out.append(MenuSetting(
                key, slot_st[slot].id, _caption_for(key, opts, row_room),
                _help_text(nms, values, opts.get("help_text"), help_room, opts.get("owner_help"), key), values,
                SHARED_BASE + 4 * k, page,
                int(opts.get("default", 1)) - 1 + low,
                _page_path(page, name, parents, machine_pg, pnames),
                low, kind, (k,), pages=(page, slot),
                live_help=live_help(key, nms, values, opts.get("help_text"), help_room, opts.get("owner_help"))))
    # Simon (2026-12-02): the settings with no row - each a value of the runtime's, never shown, so never changed
    for key in [s[0] for s in fixed]:
        if not slot_st:
            refused[key] = FIXED_NOT
            continue
        k += 1
        _k, values, nms, opts, kind = by[key]
        low = low_of(opts, values)
        value = int(opts.get("default", 1)) - 1 + low
        out.append(MenuSetting(
            key, slot_st[0].id, _caption_for(key, opts, places[0][4]), _help_text(nms, values, opts.get("help_text"),
                                                                                  places[0][2], opts.get("owner_help"), key),
            values, SHARED_BASE + 4 * k, placed[next(n for n, p in enumerate(placed) if p[2])][0], value,
            "not in the menu: always %s" % (nms[value - low] if 0 <= value - low < len(nms) else value),
            low, kind, (k,), pages=(None, 0)))
    # the game reads the grown copy: the free pages' help on Custom Code goes in it too (the runtime's help pointers are
    # the old table's), their names stay the runtime's (the lines of names are not moved)
    grow = ((got[0], got[1], count_va, tuple((p, nm, hp, parents[p], p in after) for p, _l, _h, nm, hp in names
                                             if p in new_pages),
             tuple((p, hp) for p, _l, _h, _nm, hp in names if p not in new_pages))
            if new_pages else None)
    meta = (tree[0], tree[1], tuple(names), grow, tuple(sorted(parents.items())), tuple(sorted(after)))
    for i, s in enumerate(slot_st):
        out.append(dataclasses.replace(s, pages=places[i] + (OFF_DEFAULT, OFF_MIN, OFF_MAX, kind_off)
                                       + ((meta,) if i == 0 else ())))
    # each page's rows in the owner's order (the menu lists a page's records as the table has them): EDITION where its
    # place among them says
    ed_pos = ed[3].get("pos", -1) if ed is not None else -1
    rank = {}
    for page, _name, keys in placed:
        for n, key in enumerate(keys):
            rank[(page, key)] = n + (1 if page == ed_cat and n >= ed_pos >= 0 else 0)
    if ed is not None:
        rank[(ed_cat, EDITION)] = ed_pos if ed_pos >= 0 else -1
    out = [s for _n, s in sorted(enumerate(out), key=lambda x: (rank.get((x[1].category, x[1].key), 99), x[0]))]
    cat2 = cat2 or cat
    if not _new_rows(cat2, out):
        cat2 = None
    return out, writes, cat2, refused


def _page_path(page, name, parents, machine_pg, names=None):
    """Where a setting on *page* is at the machine (Simon, 2026-12-02: pages under Special Settings, Machine Settings or
    Adjustments, or in another page)."""
    if page == OWN_CATEGORY:
        return "Adjustments > Machine Settings > %s" % OWN_PAGE
    if page == machine_pg:
        return "Adjustments > Machine Settings"
    dad = parents.get(page, OWN_CATEGORY)
    if dad == OWN_CATEGORY:
        return "Adjustments > Machine Settings > %s > %s" % (OWN_PAGE, name)
    if dad == machine_pg:
        return "Adjustments > Machine Settings > %s" % name
    if dad in parents and dad != page:              # a folder in a folder
        return "%s > %s" % (_page_path(dad, (names or {}).get(dad, "Page %d" % dad), parents, machine_pg, names), name)
    return "Adjustments > %s" % name


#: The help line a folder of ours shows (Simon, 2026-12-10: the owner may write it): the runtime keeps a folder's help in
#: its own strings, PAD's own help for one was always cut to this
FOLDER_HELP_ROOM = 63


def _tree_layout(tree, loose, ed, slots, room):
    """Simon (2026-12-02: "I want ONE more folder level allowable"): the owner's folders *tree* (``(index, name, under,
    index of the folder it is in or None)``) as pages, each before the folders in it: ``[(name, help, keys, parent,
    index)]`` - *parent* a parent of the menu's ("custom", "machine", "adjust") or the position of the folder it is in -
    then PAD's own pages under Special Settings for the settings placed in none. A folder with nothing in it (no settings, no
    folder that has any) is not made. None when they do not fit in *room* pages."""
    nodes = {t[0]: t for t in tree}
    keys = {t[0]: [] for t in tree}
    rest = []
    for s in sorted(loose, key=lambda s: s[3].get("pos", 0)):
        got = s[3].get("page")
        if got and got[0] in keys:
            keys[got[0]].append(s[0])
        else:
            rest.append(s[0])
    ed_idx = None
    if ed is not None and (ed[3].get("page") or (None,))[0] in keys:
        ed_idx = ed[3]["page"][0]
    kids = {}
    for t in tree:
        if t[3] in nodes and t[3] != t[0]:
            kids.setdefault(t[3], []).append(t[0])

    def needed(i, seen=()):
        return bool(keys[i]) or i == ed_idx or any(needed(c, seen + (i,)) for c in kids.get(i, []) if c not in seen)
    order = []

    def walk(i, ref, depth):
        if not needed(i):
            return
        if len(keys[i]) > slots:
            raise MenuSettingError("%s holds %d settings, not %d" % (nodes[i][1], len(keys[i]), slots))
        n = len(order)
        # Simon (2026-12-10): the owner's help line for the folder (the tree's fifth item), else "" (PAD's)
        order.append((str(nodes[i][1])[:24] or "Settings", str(nodes[i][4] if len(nodes[i]) > 4 else "") or "",
                      keys[i], ref, i))
        if depth < 3:                           # Simon (2026-12-03): three folder levels
            for c in kids.get(i, []):
                walk(c, n, depth + 1)
    for t in tree:
        if t[3] not in nodes or t[3] == t[0]:
            walk(t[0], t[2] if t[2] in ("custom", "machine", "adjust") else "custom", 1)
    if rest:
        auto = page_layout(rest, slots, room - len(order))
        if auto is None:
            return None
        order += [(nm, "", k, "custom", None) for nm, _h, k in auto]
    return order if len(order) <= room else None


def page_parents(settings):
    """``{page: parent page}`` of the sub-pages *settings* (:func:`plan_pages`) make; {} when none."""
    for st in settings:
        if is_slot(st) and len(st.pages) > 9 and len(st.pages[9]) > 4:
            return dict(st.pages[9][4])
    return {}


def pages_after(settings):
    """The sub-pages *settings* (:func:`plan_pages`) list after their parent page's rows (Simon, 2026-12-13); empty
    when none (or the game's menu cannot)."""
    for st in settings:
        if is_slot(st) and len(st.pages) > 9 and len(st.pages[9]) > 5:
            return set(st.pages[9][5])
    return set()


#: Simon (2026-12-02): the settings that can be left with no row at a value of their own - every setting kept as a
#: runtime value (each feature reads that word); EDITION is a row of the game's, and the boot menu's three are kept on
#: the card by the boot menu (padmenu), so those are not written when left out of the menu
# Simon (2026-12-03): EDITION too, now a runtime value on sub-pages - left out of the menu, the card boots the edition
# chosen (the boot program falls back to the default the card names when the settings file has no "edition" line)
FIXED_OK = frozenset(k for k in SETTINGS if k not in ("boot_flip", "boot_show", "boot_timer"))
FIXED_NOT = "left in the Settings panel: this one cannot run at a fixed value without a row, so it is not written"


def is_fixed(setting):
    """A setting with no row (left in the map's Settings panel), kept at its value by the runtime."""
    return setting is not None and bool(setting.pages) and setting.pages[0] is None and not is_slot(setting)


def is_slot(setting):
    return setting is not None and setting.key in SLOT_KEYS


def pages_cfg_text(settings):
    """``settings.cfg`` for settings on sub-pages (:func:`plan_pages`): the runtime's table of them; "" when none."""
    slots = [st for st in settings if is_slot(st)]
    opts = sorted((st for st in settings if st.pages and not is_slot(st)), key=lambda st: st.shared[0])
    if not slots or not opts:
        return ""

    def clean(t):
        return " ".join(str(t).replace("\t", " ").split())

    meta = next(st.pages[9] for st in slots if len(st.pages) > 9)
    lines = ["# Simon (2026-12-02): settings of ours on sub-pages of Special Settings, the spare rows turned into each",
             "fields\t%d\t%d\t%d\t%d" % slots[0].pages[5:9]]
    for st in opts:
        # a setting with no row: its range is its one value, so a value kept from when it had a row is not read back
        lo, hi = (st.default, st.default) if is_fixed(st) else (st.low, st.values - 1 + st.low)
        lines.append("option\t%d\t%s\t%d\t%d\t%d\t%d\t%s\t%s" % (
            st.shared[0], st.key, lo, hi, st.default, st.kind,
            clean(st.caption) or "Setting", clean(st.help)))
    for n, st in enumerate(slots):
        desc, help_va, help_room, row_va, row_room = st.pages[:5]
        lines.append("slot\t%d\t0x%08x\t0x%08x\t0x%08x\t%d\t0x%08x\t%d" % (n, st.live, desc, help_va, help_room, row_va,
                                                                             row_room))
    for st in opts:
        if not is_fixed(st):
            lines.append("onpage\t%d\t%d\t%d" % (st.pages[0], st.pages[1], st.shared[0]))
    lines.append("pmenu\t0x%08x\t%d\t%d\t%d" % (meta[0], meta[1] + PAGE_STACK_START, meta[1] + PAGE_STACK_FINISH,
                                                OWN_CATEGORY))
    for page, line_va, help_ptr_va, name, help_text in meta[2]:
        lines.append("pname\t%d\t0x%08x\t0x%08x\t%s\t%s" % (page, line_va, help_ptr_va, clean(name), clean(help_text)))
    return "\n".join(lines) + "\n"


#: the most settings the runtime keeps (pad_mode_runtime.c MSET_N). PAD-2078: 72, more than PAD has (65) - it was 24,
#: and a map with more on it (DoomWalrus666: 24 on rows, 2 in the Settings panel) lost the last two placed off the card
#: as "the pages under Special Settings are full"
MSET_MAX = 72
#: the bytes of settings.cfg the runtime reads (pad_mode_runtime.c MSET_CFG less its end byte)
MSET_CFG_MAX = 65535
#: PAD-1861: why a setting past the sub-pages' room is left off the card (the Service menu tab shows it)
ROOM_REFUSAL = "the pages under Special Settings are full"
#: the most pages a Write adds to the game's page table. Simon (2026-12-15: "how hard was that limit?"): the 8 (11
#: folders with Godzilla LE 1.16's 3 free pages) was ours, not the game's - 30 added pages (33 folders, 3 deep) were
#: proven in the emulator, every folder listed and opened and its values kept; the runtime names up to MSUB_PAGES
MAX_NEW_PAGES = 30


def page_count_word(table, tree_fn, count):
    """The address of the word holding the game's page count (Godzilla LE 1.16: 0x5eef8c, 37), found as the one the
    page tree's builder addresses (movw/movt) that holds *count*; None when not exactly one does."""
    raw = table.data
    start = table._off(tree_fn)
    if start is None:
        return None
    found = set()
    for o in range(start, min(start + 4096, len(raw) - 4), 4):
        w = struct.unpack_from("<I", raw, o)[0]
        if o > start and (w & 0xFFFF4000) == 0xE92D4000:              # the next function's push
            break
        if (w & 0x0FF00000) != 0x03000000:
            continue
        rd, lo = (w >> 12) & 0xF, ((w >> 4) & 0xF000) | (w & 0xFFF)
        for o2 in range(o + 4, o + 28, 4):
            w2 = struct.unpack_from("<I", raw, o2)[0]
            if (w2 & 0x0FF00000) == 0x03400000 and (w2 >> 12) & 0xF == rd:
                va = ((((w2 >> 4) & 0xF000) | (w2 & 0xFFF)) << 16) | lo
                off = table._off(va)
                if off is not None and off + 4 <= len(raw) and struct.unpack_from("<I", raw, off)[0] == count:
                    found.add(va)
                break
    return next(iter(found)) if len(found) == 1 else None


def _movw_movt_set(raw, o, value):
    """``{file offset: bytes}``: the ``movw`` at *o* and its ``movt`` making *value*."""
    w = struct.unpack_from("<I", raw, o)[0]
    rd = (w >> 12) & 0xF
    lo, hi = value & 0xFFFF, value >> 16
    out = {o: struct.pack("<I", (w & 0xFFF0F000) | ((lo & 0xF000) << 4) | (lo & 0xFFF))}
    for o2 in range(o + 4, o + 28, 4):
        w2 = struct.unpack_from("<I", raw, o2)[0]
        if (w2 & 0x0FF00000) == 0x03400000 and (w2 >> 12) & 0xF == rd:
            out[o2] = struct.pack("<I", (w2 & 0xFFF0F000) | ((hi & 0xF000) << 4) | (hi & 0xFFF))
            break
    return out


def page_table_grow(table, writes, grow, at_va):
    """Simon (2026-12-02): ``({file offset: bytes}, blob)`` placing the game's page table, grown by *grow*'s new pages
    (:func:`plan_pages`), at *at_va*: a copy of its entries (with *writes*' changes to them - the free pages moved under
    Special Settings), each new page an entry like Special Settings's own under it, its line of name pointers and its name and
    help; the menu's references to the table moved to the copy and its page count raised. Proven in the emulator on
    Godzilla LE 1.16 (37 pages to 41, the new ones listed under Special Settings and opened)."""
    at, n, count_va, new = grow[:4]
    helps = grow[4] if len(grow) > 4 else ()
    raw = table.data
    copy = bytearray(raw[at:at + 20 * n])
    for off, b in (writes or {}).items():
        if at <= off < at + 20 * n:
            copy[off - at:off - at + len(b)] = b
    pages = [p for p, *_r in new]
    if pages != list(range(n, n + len(pages))):
        raise MenuSettingError("the new pages are not the next ones")
    total = n + len(new)
    lines_at = 20 * total
    strs_at = lines_at + 24 * len(new)
    strs = bytearray()
    blob = bytearray(copy)
    template = bytes(copy[20 * OWN_CATEGORY:20 * OWN_CATEGORY + 20])
    spots = []
    for _p, name, help_text, *_dad in new:
        spots.append((len(strs), None))
        strs += name.encode("ascii", "replace") + b"\x00"
        spots[-1] = (spots[-1][0], len(strs))
        strs += (help_text or name).encode("ascii", "replace") + b"\x00"
    for k, (_p, _nm, _hp, *dad) in enumerate(new):
        e = bytearray(template)
        struct.pack_into("<I", e, 0, at_va + lines_at + 24 * k)
        struct.pack_into("<I", e, 8, at_va + strs_at + spots[k][1])
        struct.pack_into("<H", e, 12, dad[0] if dad else OWN_CATEGORY)     # Simon: under its parent
        # Simon (2026-12-13): listed after its parent's rows when the plan says so (AFTER_ROWS_BIT)
        flags = struct.unpack_from("<H", e, AFTER_ROWS_OFF)[0] & ~AFTER_ROWS_BIT
        struct.pack_into("<H", e, AFTER_ROWS_OFF, flags | (AFTER_ROWS_BIT if len(dad) > 1 and dad[1] else 0))
        blob += e
    for k in range(len(new)):
        blob += struct.pack("<6I", *([at_va + strs_at + spots[k][0]] * 5 + [0]))
    for page, help_text in helps:                   # a free page's help, Custom Code's line for it
        struct.pack_into("<I", blob, 20 * page + 8, at_va + strs_at + len(strs))
        strs += (help_text or "").encode("ascii", "replace") + bytes(1)
    blob += strs
    blob += bytes(-len(blob) % 4)
    out = {}
    entries_va = table._va(at)
    for fo, _fva, size in getattr(table, "_loads", ())[:1]:
        for o in _movw_movt(raw, fo, fo + size, entries_va):
            out.update(_movw_movt_set(raw, o, at_va))
    if not out:                                     # PR #62 review: a count raised over the old table would run
        raise MenuSettingError("no reference to the page table to move")     # the menu off its end
    out[table._off(count_va)] = struct.pack("<I", total)
    return out, bytes(blob)


def page_grow_of(settings):
    """The page table growth *settings* (:func:`plan_pages`) ask for, or None."""
    for st in settings:
        if is_slot(st) and len(st.pages) > 9 and len(st.pages[9]) > 3:
            return st.pages[9][3]
    return None


def table_blob(cat, *settings):
    """The menu's table (a :class:`CategoryTable` or a :class:`StandardList`) with the settings
    added (those it does not list yet): the bytes to place (4-byte aligned)."""
    return cat.blob(*settings)


def table_writes(table, cat, new_va, *settings):
    """``{file offset: bytes}`` that point the menu at its table grown by *settings*, placed at
    *new_va*: a category table's literal, both sizes and the vector's end; a Standard
    Adjustments list's getter. Raises :class:`MenuSettingError` when the new size cannot be
    encoded the way the old one was."""
    return cat.writes(table, new_va, *settings)


def check(raw, setting):
    """Read the setting back out of a finished program *raw*: ``[]`` when its descriptor, its
    captions, its help and its row on the category page all say what the build wrote, else what
    does not."""
    from .adjustments import AdjustmentTable
    bad = []
    try:
        t = AdjustmentTable(raw, wide_ok=True)
        e = t.entry(setting.id)
        got_help = t._cstr(t.word(t.field_off(setting.id, "help")), 200)
        cat = menu_table(t)
        row = _row_caption_line(t, setting.id)
    except Exception as ex:                                   # noqa: BLE001
        return ["the program does not read back (%s)" % ex]
    if (e["default"], e["min"], e["max"], e["step"]) != (setting.default, setting.low,
                                                          (setting.values - 1) * setting.step + setting.low,
                                                          setting.step):
        bad.append("its range reads %d..%d" % (e["min"], e["max"]))
    if setting.kind and _kind_at(t, setting.id) != setting.kind:
        bad.append("it does not show its values as written")
    if menu_label(t, setting.id) != SETTINGS[setting.key][1]:
        bad.append("its caption reads \"%s\"" % menu_label(t, setting.id))
    if row is None or row[1] != setting.caption:
        bad.append("its row caption reads \"%s\"" % (row[1] if row else "?"))
    if got_help != setting.help:
        bad.append("its help reads \"%s\"" % got_help)
    if cat is None or not cat.has(setting.category, setting.id):
        bad.append("no menu page lists it")
    return bad


def offered(elf_bytes, key=MUSIC_MODE):
    """``""`` when this program can take setting *key*, else the reason it cannot."""
    from .adjustments import AdjustmentTable
    try:
        t = AdjustmentTable(elf_bytes, wide_ok=True)
        _s, _w, cat = plan(t, key, 2)
        # PAD-1321: a 64-bit program's menu must be growable too (the row is placed by growing the
        # category table, not a same-size write) - check its menu-copy matches the known pattern
        if isinstance(cat, WideCategoryTable):
            wide_copy_sites(t, cat)
    except MenuSettingError as e:
        return str(e)
    except ValueError as e:
        return "the game's settings could not be read (%s)" % e
    return ""
