"""Split Flipper Battle on a Spike 2 card (PAD-2078; docs/plans/pad2078_split_flipper_battle.md).

DoomWalrus666 (Godzilla; Stern's Transformers "Optimus vs Megatron" his reference): two players at one machine, player
1 on the left flipper and player 2 on the right. Each picks a fighter, they pick a place, a head-to-head intro plays and
three timed rounds follow (round 23: 1 to 9, the owner's number), with a button-combo phase before the last. A lit shot
hurts the rival and fills its owner's power bar by the harm it does; a full bar gives the fighter's ability. More health
left after the last round wins.

It is an entry of its own on the game's Challenge menu, played by the mode runtime (``battle.c``, in the prebuilt
object), drawn with moving pictures. This module is the app's half: the project's settings (the sidecar's ``battle``,
edited on Play options > Split Flipper Battle), the presets (``battle_presets/<title stem>.json``), the shots each
player has by default (the port's insert places), and ``battle.cfg``, the runtime's file.
"""
import colorsys
import copy
import functools
import json
import operator
import os
import re

#: the project sidecar's key (core.staged_changes)
STAGED_KEY = "battle"
#: the presets beside this module, one per game: ``battle_presets/<title stem>.json``
PRESET_DIR = "battle_presets"
#: where the owner's pictures and music for the battle are kept in the project
ASSET_DIR = "battle"

#: the most fighters a side has (the select grid: two rows of five), and places
MAX_FIGHTERS = 10
MAX_LOCATIONS = 8
#: the glass's lettering: names and words are kept to what fits
NAME_MAX = 14
TITLE_MAX = 28
ABILITY_NAME_MAX = 16
BIO_MAX = 180   # round 14: the select screen wraps it into a box under the portrait
SUB_MAX = 60

#: what a fighter's ability can do: kind -> (the Fighters dialog's label, what its value is, the value's
#: range and default, what it does in the player's words with {v} the value). The runtime's battle.c knows each kind.
ABILITIES = {
    "blast": ("Blast", "% of health", (5, 50, 15), "The rival loses {v}% of their health at once."),
    "freeze": ("Freeze a flipper", "seconds", (2, 10, 5), "The rival's flipper goes dead for {v} seconds."),
    "steal": ("Steal shots", "seconds", (5, 20, 10), "For {v} seconds the rival's lit shots count for you."),
    "shield": ("Shield", "seconds", (5, 20, 10), "For {v} seconds the rival's hits do you no damage."),
    "heal": ("Heal", "% of health", (5, 50, 20), "You get back {v}% of your health."),
    "double": ("Double damage", "seconds", (5, 20, 10), "For {v} seconds your hits do twice the damage."),
    "drain": ("Drain power", "", (0, 0, 0), "The rival's power bar empties."),
    "lightall": ("Light every shot", "seconds", (5, 20, 10), "For {v} seconds every one of your shots is lit."),
    "addball": ("Add a ball", "balls", (1, 2, 1), "{v} more ball(s) join the fight."),
    # round 18 (DoomWalrus666: "Mind Control: P2's flipper is controlled by P1's button presses")
    "mind": ("Mind Control", "seconds", (3, 15, 6),
             "For {v} seconds the rival's flipper flips when you press your button, and theirs does nothing."),
}

#: round 18: what an ally can do - every fighter ability, and one of its own
ALLY_KINDS = dict(ABILITIES, power=("Power boost", "% of the bar", (10, 100, 50), "Fills your power bar by {v}%."))

#: round 18 (DoomWalrus666: "a trigger the author chooses (time, health, the Action button, plus more)"): when an
#: ally comes in. key -> (label, unit, (lo, hi, default) or None, when it comes, in a sentence)
TRIGGERS = {
    "time": ("After a set time", "seconds", (10, 90, 30), "Comes in every {v} seconds of a round."),
    "health": ("Low health", "% of health", (10, 75, 30), "Comes in when your health drops below {v}%."),
    "action": ("Action button", "", None, "Comes in when you hold your flipper and press Action."),
    "hits": ("Every few hits", "hits", (3, 20, 8), "Comes in after every {v} hits you land."),
    "behind": ("Falling behind", "% of health", (10, 60, 25), "Comes in when you fall {v}% of health behind."),
    "ko": ("Knockout save", "", None, "Saves you from a knockout, with 1 health left."),
}
MAX_ALLIES = 3
ALLY_USES = (1, 3, 2)
#: the allies a battle starts with, when its preset names none
ALLY_DEFAULTS = (
    ({"name": "FIELD MEDIC", "color": "#40ff80", "kind": "heal", "value": 20, "trigger": "health", "tvalue": 30},
     {"name": "TANK SQUAD", "color": "#c0c040", "kind": "blast", "value": 10, "trigger": "hits", "tvalue": 8},
     {"name": "PSYCHIC", "color": "#c060ff", "kind": "mind", "value": 6, "trigger": "action", "uses": 1}),
    ({"name": "REPAIR DRONE", "color": "#40c0ff", "kind": "heal", "value": 20, "trigger": "health", "tvalue": 30},
     {"name": "CHARGER", "color": "#ffa020", "kind": "power", "value": 50, "trigger": "time", "tvalue": 30},
     {"name": "GUARDIAN", "color": "#e0e0ff", "kind": "shield", "value": 8, "trigger": "ko", "uses": 1}),
)

#: how a round lights each player's shots: all of them, a few at a time moving on every few seconds, or a few at
#: random
LIT_KINDS = ("all", "rotate", "random")
#: PAD-2078 round 6: a round's bonus shots (any round, the owner's number of them for each player): worth 2x or 3x,
#: their lamps blinking or fading in and out, and how they move to another lit shot: never, once hit, every few
#: seconds, or both. Round 7: a round has a 2x group ("bonus*") and a 3x group ("bonus3*"), each with its own count,
#: look and movement, so both can be lit at once. Round 14 (DoomWalrus666: "please allow for 4x shots as well"): a 4x
#: group too ("bonus4*"), given the lit shots first, then the 3x, then the 2x
BONUS_MAX = 4
#: round 15 (DoomWalrus666: "Besides blinking and fading what other animations can we do with the LEDs"): strobe (three
#: quick flashes, then a rest), a heartbeat (two beats, then a rest), colour and white (the player's colour, then white,
#: in turn) and a chase (one insert of the group at a time, stepping on)
BONUS_LOOKS = ("blink", "fade", "strobe", "beat", "white", "chase")
LOOK_LABELS = {"blink": "Blinking", "fade": "Fading", "strobe": "Strobe", "beat": "Heartbeat",
               "white": "Color and white", "chase": "Chasing"}
BONUS_MOVES = ("stay", "hit", "time", "both")
#: PAD-2078 round 9 (DoomWalrus666: "some shots on the playfield to rotate between players"): a round's swap shots
#: belong to one player for `swap_every` seconds, then to the other, back and forth, starting with player
#: `swap_first`. They stay lit for whoever holds them (in that player's colour) and blink for the last 2 s before
#: they change hands. Any shot can swap, whoever it belongs to in the other rounds. An empty list: no swapping
SWAP_EVERY = (2, 120, 10)

#: the three rounds DoomWalrus666 asked for: 75 s all lit; 60 s two at a time moving every 10 s, two balls added half
#: way; 30 s at random with one worth double, multiball (three balls) all round
_NO_BONUS = {"bonus": 0, "bonus_look": "blink", "bonus_move": "hit", "bonus_every": 10,
             "bonus3": 0, "bonus3_look": "blink", "bonus3_move": "hit", "bonus3_every": 10,
             "bonus4": 0, "bonus4_look": "blink", "bonus4_move": "hit", "bonus4_every": 10,
             "swap": [], "swap_every": SWAP_EVERY[2], "swap_first": 1}
#: the bonus groups: their key prefix and what a hit on one is worth
BONUS_GROUPS = (("bonus", 2), ("bonus3", 3), ("bonus4", 4))
ROUNDS = [
    dict({"seconds": 75, "lit": "all", "count": 0, "every": 0, "balls": 1, "add_balls": 0, "add_at": 0}, **_NO_BONUS),
    dict({"seconds": 60, "lit": "rotate", "count": 2, "every": 10, "balls": 1, "add_balls": 2, "add_at": 30},
         **_NO_BONUS),
    dict({"seconds": 30, "lit": "random", "count": 2, "every": 0, "balls": 3, "add_balls": 0, "add_at": 0},
         **dict(_NO_BONUS, bonus=1)),
]
#: round 23 (DoomWalrus666: "Number of Rounds ... drop-down menu, from 1 to 9 rounds, default is 3"): a set of fight
#: numbers always keeps ROUNDS_MAX rounds, and plays its first ``n_rounds``, so a lower number forgets nothing. The
#: rounds past the third start as round 2 is
ROUNDS_MAX = 9
ROUNDS += [copy.deepcopy(ROUNDS[1]) for _k in range(ROUNDS_MAX - len(ROUNDS))]
#: the combo phase before the last round: three combos a player, the first 3 buttons long and each pair one longer.
#: Each is shown `show` s and hidden, then entered in `seconds` s; player 2's is never player 1's. Whoever makes more
#: gets back `heal` % of full health. PAD-2078 round 6: `intro` s of both players' portraits first, and `pause` s
#: before each turn showing whose it is, so the players can change places (0: none)
COMBO = {"on": True, "count": 3, "first": 3, "grow": 1, "seconds": 3, "show": 3, "heal": 20, "intro": 4, "pause": 3}
#: the numbers of the fight: health each starts with, a lit shot's harm to the rival, and round 23 (DoomWalrus666:
#: "Power Bar Damage to Fill") the harm a player's lit shots do that fills the power bar once; how many rounds, and the
#: fewest the operator may set
NUMBERS = {"health": 100, "damage": 5, "power_fill": 25, "n_rounds": 3, "min_rounds": 3, "idle": 60}
#: round 23: their ranges. Harm goes in tenths ("start at .1 and be adjustable by .1")
HEALTH = (1, 1000)
HARM = (0.1, 50)
POWER_FILL = (0.5, 1000)
#: PAD-2078 round 6 (DoomWalrus666: "Add an option to have the mode automatically turn off after a certain amount of
#: time if the flippers have not been pressed"): `idle` is the seconds with no flipper press after which the battle
#: ends the game, 0 never, IDLE_MAX at most in steps of IDLE_STEP. The card's operator menu gets BATTLE AUTO QUIT
#: (menu_settings.BATTLE_IDLE, stored as the seconds) starting at the owner's time; battleidle.cfg says where it keeps
#: its value and the mode reads it (pm_cfg_setting); with no row the mode keeps the owner's time
#: PAD-2078 round 10 ("make the on-screen characters much larger"): the fighters' height on the fight screen, in
#: percent of the first build's 380 px. 200 is about the screen's full height (the mode keeps them on it).
SIZE = (100, 200)
SIZE_DEFAULT = 200
#: PAD-2078 round 11 ("adjust different characters on-screen size ... Ghidorah bigger than Godzilla"): each
#: fighter's own size, percent of SIZE; the mode keeps the tallest of them on the screen, the rest shrink with it
FIGHTER_SIZE = (50, 150)
FIGHTER_SIZE_DEFAULT = 100
#: PAD-2078 round 14 (DoomWalrus666: "Please add a setting for how long to show the round objectives ... This goes by
#: too quickly for most players to read"): the seconds each round's card shows before the round starts. A card built
#: before it has no "card" line and the mode keeps its old 3 s.
CARD = (2, 15)
CARD_DEFAULT = 5
#: PAD-2200 (DoomWalrus666: "a loading screen for the mode ... that the author can choose"): the owner's picture shown
#: full screen from the pick on the Challenge list until the battle is ready (every picture on the screen's memory), and
#: at least this many seconds. With no picture the fighter select comes up as soon as it can, as before.
LOADING = (0, 10)
LOADING_DEFAULT = 2
#: round 15 (DoomWalrus666: "allow the author to choose the length of countdown of the victory screen"): the seconds the
#: victory screen (and the auto quit's BATTLE OVER) stays up before the game ends. A card built before it has no "end"
#: line and the mode keeps its old 8 s.
VICTORY = (3, 30)
VICTORY_DEFAULT = 8
#: round 21 (DoomWalrus666: "timed in a way for all players to be ready to watch it"): the seconds the winner glows and
#: shakes once the balls have drained, before the victory screen; how fast its building push plays, in percent. A card
#: built before them has no "winwait" / "winspeed" line and the mode uses these defaults.
WIN_WAIT = (0, 10)
WIN_WAIT_DEFAULT = 2
#: PAD-2844 (DoomWalrus666: "I missed who won the round every time"): the seconds a tournament round's winner shows, with
#: the health each player had left, before the next round's card. 0 goes straight on. A card built before it has no
#: "roundwin" line and the mode uses 3
ROUND_WIN = (0, 10)
ROUND_WIN_DEFAULT = 3
WIN_SPEED = (25, 200)
WIN_SPEED_DEFAULT = 100
#: round 15 ("Although I tried to make two different blue colors ... pre-selected colors ... that will all appear very
#: distinct from each other on the playfield. 12 minimum please"): colours far apart in hue, at full strength, so two
#: of them side by side on the inserts never look alike. The colour wheel stays for any other colour.
PRESET_COLOURS = (("#ff0000", "Red"), ("#ff6000", "Orange"), ("#ffc000", "Yellow"), ("#8cff00", "Lime"),
                  ("#00ff30", "Green"), ("#00ffff", "Cyan"), ("#0078ff", "Sky blue"), ("#0000ff", "Blue"),
                  ("#8000ff", "Purple"), ("#ff00ff", "Magenta"), ("#ff0070", "Pink"), ("#ffffff", "White"))
#: round 15 ("Please add different font options for the authors for different parts of the mode"): each part of the
#: screen has its own font, a face of the computer's (FONT_FACES, the first file of it found) or a font file of the
#: owner's kept in the project (``battle/fonts_<part>.ttf``). Titles: the big words (VS, ROUND 1, X WINS!, COMBO
#: BATTLE). Names: the fighters' names. Text: everything else (bios, abilities, the round's objectives, the hints).
FONT_PARTS = (("title", "Titles"), ("name", "Names"), ("text", "Other text"))
FONT_DEFAULTS = {"title": "impact", "name": "impact", "text": "standard"}
FONT_EXTS = (".ttf", ".otf")
#: round 16 ("Have black or white outlines on text, author's choice"): the rim round every word on the screen. Black by
#: default (the reporter found it easier to read); a card built before it has no "outline" line and keeps white.
OUTLINES = (("black", "Black", "000000"), ("white", "White", "ffffff"))
OUTLINE_DEFAULT = "black"
#: round 23 (DoomWalrus666: "text that is not player specific should be white with a black outline ... dark gray text
#: with a black outline on MECHAGODZILLA ... hard to read"): the words in a fighter's own colour. ``easy`` draws them in
#: that colour made lighter (a white outline: darker) until it stands out from the outline by READ_RATIO, the contrast
#: the accessibility guides ask of text (WCAG 1.4.3, Xbox Accessibility Guideline 102). Lights and borders keep the
#: picked colour
TEXT_COLORS = (("easy", "Easy to read"), ("exact", "Exactly as picked"))
TEXT_SMALL = (("normal", "Normal", 100), ("large", "Large", 125))
READ_RATIO = 7.0


def _luminance(rgb):
    lin = [(v / 255.0) / 12.92 if v / 255.0 <= 0.04045 else ((v / 255.0 + 0.055) / 1.055) ** 2.4 for v in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    """Round 23: the contrast ratio of two ``#rrggbb`` colours (1 to 21)."""
    la, lb = (_luminance([int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]) for c in (a, b))
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def readable(color, outline=OUTLINE_DEFAULT):
    """Round 23: *color* (``#rrggbb``) as words with that *outline* are drawn to be easy to read."""
    rim = "#" + dict((k, h) for k, _l, h in OUTLINES).get(outline, "000000")
    to = 0 if _luminance([int(rim[i:i + 2], 16) for i in (1, 3, 5)]) > 0.5 else 255
    rgb = [int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    for step in range(0, 101, 2):
        got = "#%02x%02x%02x" % tuple(int(round(v + (to - v) * step / 100.0)) for v in rgb)
        if contrast(got, rim) >= READ_RATIO:
            return got
    return got


def word_colour(cfg, color):
    """Round 23: how the battle draws words picked in *color*."""
    return color if (cfg or {}).get("text_colors") == "exact" else readable(color, (cfg or {}).get("outline"))


#: round 20 (DoomWalrus666: "SIMPLIFIED INSERT COLORS ... select a single color for player 1 and a color for player 2"):
#: one colour for everything of a player's (names, borders, inserts, allies) in place of the picked fighter's own
SIMPLE_DEFAULTS = ("#0078ff", "#ff0000")
#: round 20 ("HELPER TEXT ... allow for them to write a message (example: SHOOT FOR GREEN SHOTS)"): the longest message
HELPER_MAX = 40
#: round 16 ("Have a sound for each character's special move and a sound for victory"): a fighter's own sounds, a
#: .wav each, played as the code mode's calls (sharing the mode's calls with the intro videos' sounds)
#: round 17 (the same ask: "... and when selected on the character select screen"): a third, when the fighter is picked
FIGHTER_SOUNDS = ("sound_special", "sound_win", "sound_pick")
_WIN = r"C:\Windows\Fonts" + "\\"
_MAC = "/System/Library/Fonts/Supplemental/"
_MS = "/usr/share/fonts/truetype/msttcorefonts/"
FONT_FACES = (
    ("standard", "Standard (Arial Bold)", (_WIN + "arialbd.ttf", _WIN + "segoeuib.ttf", _MAC + "Arial Bold.ttf",
                                           "/Library/Fonts/Arial Bold.ttf", _MS + "Arial_Bold.ttf",
                                           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                                           "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf")),
    ("impact", "Impact (movie poster)", (_WIN + "impact.ttf", _MAC + "Impact.ttf", "/Library/Fonts/Impact.ttf",
                                         _MS + "Impact.ttf")),
    ("arial_black", "Arial Black", (_WIN + "ariblk.ttf", _MAC + "Arial Black.ttf", _MS + "Arial_Black.ttf")),
    ("segoe_black", "Segoe UI Black", (_WIN + "seguibl.ttf",)),
    ("bahnschrift", "Bahnschrift (narrow)", (_WIN + "bahnschrift.ttf",)),
    ("franklin", "Franklin Gothic", (_WIN + "framd.ttf", _MAC + "Franklin Gothic Medium.ttf")),
    ("stencil", "Stencil (army)", (_WIN + "STENCIL.TTF", _MAC + "Stencil.ttf")),
    ("copperplate", "Copperplate", (_WIN + "COPRGTB.TTF", "/System/Library/Fonts/Supplemental/Copperplate.ttc")),
    ("trebuchet", "Trebuchet Bold", (_WIN + "trebucbd.ttf", _MAC + "Trebuchet MS Bold.ttf", _MS + "Trebuchet_MS_Bold.ttf")),
    ("georgia", "Georgia Bold (serif)", (_WIN + "georgiab.ttf", _MAC + "Georgia Bold.ttf", _MS + "Georgia_Bold.ttf")),
    ("ink_free", "Ink Free (hand drawn)", (_WIN + "Inkfree.ttf",)),
    ("comic", "Comic Sans Bold", (_WIN + "comicbd.ttf", _MAC + "Comic Sans MS Bold.ttf", _MS + "Comic_Sans_MS_Bold.ttf")),
)
_FACE_KEYS = {k for k, _l, _p in FONT_FACES}


def face_file(key):
    """The first file of face *key* on this computer, or ""."""
    for k, _label, paths in FONT_FACES:
        if k == key:
            return next((p for p in paths if os.path.isfile(p)), "")
    return ""


def clean_fonts(v):
    """Each part's font: a face key, or the owner's font file (``battle/<name>.ttf``); the default for anything else."""
    v = v if isinstance(v, dict) else {}
    out = {}
    for part, _label in FONT_PARTS:
        x = str(v.get(part) or "")
        own = x.startswith(ASSET_DIR + "/") and os.path.splitext(x)[1].lower() in FONT_EXTS and ".." not in x
        out[part] = x if (x in _FACE_KEYS or own) else FONT_DEFAULTS[part]
    return out


def clean_loading(v):
    """The loading picture: the owner's kept picture (``battle/loading.png``), "" for anything else."""
    x = str(v or "")
    ok = x.startswith(ASSET_DIR + "/") and os.path.splitext(x)[1].lower() in PICTURE_EXTS and ".." not in x
    return x if ok else ""


def clean_building(v):
    """Round 17: the victory screen's building, the owner's kept picture (``battle/building.png``), "" for the app's own
    (the same rule as the loading picture)."""
    return clean_loading(v)


def font_file(project, choice):
    """The font file for a part's *choice* (a face key or the owner's file), "" when there is none here (the build then
    takes the standard face)."""
    if choice in _FACE_KEYS:
        return face_file(choice)
    return asset_path(project, choice) if project and choice else ""


#: round 26 (DoomWalrus666: "a beep or bell ... for the last 5 seconds", "the timer numbers bold and flashing red ...
#: author can choose the color and how many seconds", "a sound when the timer hits zero"): the end of a round. The sounds
#: are the app's own (battle_end.py makes them) or the owner's WAV; both are off until picked
TICK_SECS = (1, 15)
TICK_SOUNDS = (("beep", "Beep"), ("bell", "Bell"), ("chime", "Chime"), ("alarm", "Alarm"), ("tick", "Clock tick"))
TIMEUP_SOUNDS = (("buzzer", "Buzzer"), ("gong", "Gong"), ("horn", "Horn"), ("bell", "Bell"), ("alarm", "Alarm"))
#: PAD-2844 (DoomWalrus666: "add a loudness boost option"; "sounds for when GET READY and ATTACK appear"): every one of
#: these sounds can play louder by so many dB, and the tiebreaker has two of its own
END_BOOST = (0, 12)
TIE_READY_SOUNDS = (("chime", "Chime"), ("bell", "Bell"), ("gong", "Gong"), ("beep", "Beep"), ("alarm", "Alarm"))
TIE_ATTACK_SOUNDS = (("horn", "Horn"), ("buzzer", "Buzzer"), ("alarm", "Alarm"), ("gong", "Gong"), ("bell", "Bell"))
TIMER_SECS = (0, 15)
TIMER_DEFAULT = {"secs": 5, "color": "#ff2020"}


def clean_end_sound(v, sounds, secs=False):
    """One of the end-of-round sounds: on or off, the app's own sound picked for it, the owner's file in its place, and
    for the countdown the seconds it plays for. ``boost``: how many dB louder it plays."""""
    v = v if isinstance(v, dict) else {}
    f = str(v.get("file") or "")
    ok = f.startswith(ASSET_DIR + "/") and os.path.splitext(f)[1].lower() == ".wav" and ".." not in f
    out = {"on": bool(v.get("on")), "sound": v.get("sound") if v.get("sound") in dict(sounds) else sounds[0][0],
           "file": f if ok else "", "boost": _int(v.get("boost"), END_BOOST[0], END_BOOST[1], 0)}
    if secs:
        out["secs"] = _int(v.get("secs"), TICK_SECS[0], TICK_SECS[1], 5)
    return out


#: round 26 (DoomWalrus666: "a TIEBREAKER phase"): when a battle ends level, the first player to press their flipper
#: button after ATTACK wins it. Each text's (label, words, color, font, seconds); a title or how-to left empty is skipped
TIE_TEXTS = {
    "title": ("Title", "WHO WILL BE THE CHAMPION?", "#ffd040", "impact", 4),
    "how": ("How to play", "When you see ATTACK, press your own flipper button before your rival does. Press it too soon "
            "and you lose.", "#ffffff", "standard", 7),
    "ready": ("Get ready", "GET READY...", "#ffffff", "impact", 3),
    "attack": ("Attack", "ATTACK", "#ff5a10", "impact", 0),
}
TIE_WAIT = (0.5, 60.0)
TIE_WAIT_DEFAULT = (3.0, 10.0)
TIE_SECS = (1, 15)
TIE_WORDS_MAX = {"title": 80, "how": 160, "ready": 40, "attack": 20}


def _hundredths(v, lo, hi, dflt):
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = float(dflt)
    if v != v:
        v = float(dflt)
    v = round(min(max(v, lo), hi), 2)
    return int(v) if v == int(v) else v


def clean_tie(v):
    """The tiebreaker's settings, every field there and in range."""
    v = v if isinstance(v, dict) else {}
    lo = _hundredths(v.get("min"), TIE_WAIT[0], TIE_WAIT[1], TIE_WAIT_DEFAULT[0])
    out = {"on": bool(v.get("on", True)), "min": lo,
           "max": max(lo, _hundredths(v.get("max"), TIE_WAIT[0], TIE_WAIT[1], TIE_WAIT_DEFAULT[1])),
           "picture": clean_loading(v.get("picture"))}
    for key, (_label, words, color, font, secs) in TIE_TEXTS.items():
        t = v.get(key) if isinstance(v.get(key), dict) else {}
        said = _clip(_words(t.get("words", words)), TIE_WORDS_MAX[key])
        f = str(t.get("font") or "")
        own = f.startswith(ASSET_DIR + "/") and os.path.splitext(f)[1].lower() in FONT_EXTS and ".." not in f
        out[key] = {"words": said or (words if key in ("ready", "attack") else ""), "color": _colour(t.get("color"), color),
                    "font": f if f in _FACE_KEYS or own else font}
        if secs:
            out[key]["secs"] = _dec(t.get("secs"), TIE_SECS[0], TIE_SECS[1], secs)
    return out


def tie_words(cfg, key):
    """The words of the tiebreaker's text *key*; the how-to nobody rewrote names the ATTACK text as the owner has it."""
    words = cfg["tie"][key]["words"]
    if key == "how" and words == TIE_TEXTS["how"][1]:
        words = words.replace("ATTACK", cfg["tie"]["attack"]["words"])
    return words


def _end_lines(cfg, end_sounds):
    """Round 26: battle.cfg's lines for the end of a round and the tiebreaker. *end_sounds* are the cues of the sounds
    the code mode carries (``tick``, ``timeup``, ``tieready``, ``tieattack``)."""
    L = []
    if "tick" in end_sounds:
        L.append("tick %d tick" % cfg["tick"]["secs"])
    if "timeup" in end_sounds:
        L.append("timeup timeup")
    L.append("timer %d %s" % (cfg["timer"]["secs"], _rgb(cfg["timer"]["color"])))
    if cfg["gi_dark"]:
        L.append("gidark 1")
    t = cfg["tie"]
    if t["on"]:
        L.append("tie 1 " + " ".join("%d" % round(v * 1000) for v in (
            t["min"], t["max"], *(t[k]["secs"] if t[k]["words"] else 0 for k in ("title", "how", "ready")))))
        L.extend("tiesay %s %s" % (k, tie_words(cfg, k)) for k in TIE_TEXTS if t[k]["words"])
        L.extend("tiesound %s %s" % (k, "tie" + k) for k in ("ready", "attack") if "tie" + k in end_sounds)
    return L


IDLE_STEP = 5
IDLE_MAX = 120
IDLE_VALUES = IDLE_MAX // IDLE_STEP + 1
IDLE_KEY = "battle_idle"
IDLE_CFG = "battleidle.cfg"
IDLE_HELP = "Ends the battle after this many seconds with no flipper. 0 Off"
IDLE_WHERE = ("On the card when the project has the Split Flipper Battle. When nobody presses a flipper for this many "
              "seconds, the battle ends the game and the machine goes back to attract mode. 0 turns it off. It "
              "starts at the battle's own Auto quit time.")


def idle_clean(v, dflt=NUMBERS["idle"]):
    """*v* as the battle's idle seconds: 0 (never) to IDLE_MAX, to the nearest IDLE_STEP."""
    try:
        v = int(v)
    except (TypeError, ValueError):
        return dflt
    v = max(0, min(IDLE_MAX, v))
    return (v + IDLE_STEP // 2) // IDLE_STEP * IDLE_STEP


def idle_of(project):
    """The owner's idle seconds kept for *project*'s battle (the default when none)."""
    if not project:
        return NUMBERS["idle"]
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001
        return NUMBERS["idle"]
    return idle_clean(raw.get("idle", NUMBERS["idle"])) if isinstance(raw, dict) else NUMBERS["idle"]


def idle_cfg_text(setting):
    """``battleidle.cfg``: where BATTLE AUTO QUIT keeps its value *setting* (an address, or the runtime's word on the
    shared MORE SETTINGS rows), for ``pm_cfg_setting``."""
    return ("# PAD-2078: the service menu's BATTLE AUTO QUIT, in seconds (pad_mode_runtime.c pm_cfg_setting)\n"
            "setting 0x%x\n" % int(setting))
#: PAD-2169 (DoomWalrus666: "Please add a series of settings for split flipper battle in the service menu for the
#: operator to adjust"): four more rows the card's operator menu gets with the battle, beside BATTLE AUTO QUIT. Each
#: keeps its value where its cfg file beside the runtime says (``setting 0x<addr>``), and battle_mode.c reads it with
#: pm_cfg_setting: the start menu's entry about once a second in attract, the other three as each fight starts. With
#: no row the battle plays as the owner made it.
#:   key: (caption, tab label, cfg file, values, default (1-based), menu options, help line on the machine, tooltip)
ROWS = {
    "battle_menu": ("SPLIT FLIPPER BATTLE", "Split Flipper Battle", "battlemenu.cfg", 2, 2, {"onoff": True},
                    "On: the battle is on the start menu. Off: it is taken off",
                    "Lets the operator take the Split Flipper Battle off the start menu. On by default. On the card "
                    "when the project has the battle."),
    # round 23: the values and the default of these two are the project's (row_spec)
    "battle_rounds": ("NUMBER OF ROUNDS: NORMAL", "Number of Rounds: Normal", "battlerounds.cfg", 3, 3, {},
                      "How many rounds a battle plays before the winner is named",
                      "Lets the operator pick how many rounds a normal battle plays, from the lowest number you allow "
                      "to all of them. All of them by default. With fewer, the battle leaves out its last rounds."),
    "battle_trounds": ("NUMBER OF ROUNDS: TOURNAMENT", "Number of Rounds: Tournament", "battletrounds.cfg", 3, 3, {},
                       "How many rounds a tournament plays, one fighter in each",
                       "Lets the operator pick how many rounds a tournament plays, from the lowest number you allow "
                       "to all of them. All of them by default. Each player picks a fighter for every round."),
    "battle_combo": ("BATTLE COMBO PHASE", "Battle Combo Phase", "battlecombo.cfg", 2, 2, {"onoff": True},
                     "On: the button combos play before the last round",
                     "Lets the operator switch off the button combo phase. On by default. It plays before the "
                     "battle's last round, so a 1-round battle has none. On the card when the battle has a combo "
                     "phase."),
    "battle_power": ("BATTLE ABILITIES", "Battle Abilities", "battlepower.cfg", 2, 2, {"onoff": True},
                     "On: lit shots fill the power bar and fire abilities",
                     "Lets the operator switch off the power bars. On by default. Off: lit shots only do damage, and "
                     "no fighter fires a special ability."),
    "battle_allies": ("BATTLE ALLIES", "Battle Allies", "battleallies.cfg", 2, 2, {"onoff": True},
                      "On: each player picks an ally that helps in the fight",
                      "Lets the operator switch off the battle's allies. On by default. On: each player picks an "
                      "ally, which comes in to help when its trigger happens. On the card when the battle has allies."),
    "battle_tourney": ("BATTLE TOURNAMENT", "Battle Tournament", "battletourney.cfg", 2, 2, {"onoff": True},
                       "On: the start menu also offers the battle tournament",
                       "Lets the operator take the battle tournament off the start menu. On by default. In the "
                       "tournament each player picks a fighter for every round, with full health every round. "
                       "On the card when the battle has a tournament."),
    "battle_simple": ("BATTLE SIMPLE COLORS", "Battle Simple Colors", "battlesimple.cfg", 2, 2, {"onoff": True},
                      "On: each player has one color, whichever fighter they pick",
                      "Lets the operator switch off the simplified colors. On by default. On: each player's names, borders "
                      "and lit shots use one color. Off: they use the picked fighter's color. On the card when the "
                      "battle has simplified colors."),
    "battle_helper": ("BATTLE HELPER TEXT", "Battle Helper Text", "battlehelper.cfg", 2, 2, {"onoff": True},
                      "On: a short message under each player's name says what to do",
                      "Lets the operator switch off the helper text. On by default. On: a short message under each "
                      "player's name says what to shoot for. On the card when the battle has helper text."),
}
ROW_KEYS = tuple(ROWS)


def _staged_raw(project):
    if not project:
        return {}
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001
        return {}
    return raw if isinstance(raw, dict) else {}


def allies_on_of(project):
    """Round 18: whether the project's battle has allies (the BATTLE ALLIES row goes on only then)."""
    return bool(_staged_raw(project).get("allies_on"))


def tourney_on_of(project):
    """Round 18: whether the project's battle has a tournament (the BATTLE TOURNAMENT row goes on only then)."""
    return bool(_staged_raw(project).get("tournament"))


def simple_on_of(project):
    """Round 20: whether the project's battle has simplified colours (the BATTLE SIMPLE COLORS row goes on then)."""
    return bool(_staged_raw(project).get("simple_on"))


def helper_on_of(project):
    """Round 20: whether the project's battle has helper text to show (the BATTLE HELPER TEXT row goes on then)."""
    raw = _staged_raw(project)
    return bool(raw.get("helper_on")) and any(helper_words(raw))


def combo_on_of(project):
    """PAD-2169: whether the project's battle has a combo phase (the BATTLE COMBO PHASE row goes on only then)."""
    if not project:
        return bool(COMBO["on"])
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001
        return bool(COMBO["on"])
    combo = raw.get("combo") if isinstance(raw, dict) and isinstance(raw.get("combo"), dict) else {}
    return bool(combo.get("on", COMBO["on"]))


#: round 23: the two rounds rows, and whether each is the tournament's
ROUND_ROWS = {"battle_rounds": False, "battle_trounds": True}


def rounds_range(project, tour=False):
    """Round 23: ``(fewest, all)``: the rounds the operator may set the project's normal battle (*tour*: its
    tournament) to."""
    cfg = clean(_staged_raw(project))
    cfg = tour_of(cfg) if tour else cfg
    return cfg["min_rounds"], cfg["n_rounds"]


def row_spec(key, project):
    """Row *key* of :data:`ROWS` as *project*'s card has it: round 23, the two rounds rows run from the owner's fewest
    rounds to all of them, and start at all of them."""
    spec = ROWS[key]
    if key in ROUND_ROWS:
        lo, hi = rounds_range(project, ROUND_ROWS[key])
        spec = spec[:3] + (hi - lo + 1, hi - lo + 1, dict(spec[5], low=lo)) + spec[6:]
    return spec


def _rounds_row_on(project, key):
    lo, hi = rounds_range(project, ROUND_ROWS[key])
    return lo < hi and (not ROUND_ROWS[key] or tourney_on_of(project))


def row_keys_of(project):
    """PAD-2169: the :data:`ROWS` the card gets for *project*'s battle, in order (no combo row without combos; round
    23: no rounds row with one number to pick)."""
    return tuple(k for k in ROW_KEYS
                 if (k not in ROUND_ROWS or _rounds_row_on(project, k))
                 and (k != "battle_combo" or combo_on_of(project)) and (k != "battle_allies" or allies_on_of(project))
                 and (k != "battle_tourney" or tourney_on_of(project))
                 and (k != "battle_simple" or simple_on_of(project))
                 and (k != "battle_helper" or helper_on_of(project)))


def row_cfg_text(key, setting):
    """PAD-2169: row *key*'s cfg file: where it keeps its value *setting*, for the battle's ``pm_cfg_setting``."""
    return ("# PAD-2169: the service menu's %s (pad_mode_runtime.c pm_cfg_setting)\nsetting 0x%x\n"
            % (ROWS[key][0], int(setting)))


#: the music slots (round 23: rounds 4 to 9 after the ones there were)
MUSIC_SLOTS = ("select", "intro", "round1", "round2", "combo", "round3", "tie", "ending") + tuple(
    "round%d" % _k for _k in range(4, ROUNDS_MAX + 1))
MUSIC_LABELS = dict({"select": "Fighter select", "intro": "Intro", "combo": "Combo phase", "tie": "Tiebreaker", "ending": "Ending"},
                    **{"round%d" % _k: "Round %d" % _k for _k in range(1, ROUNDS_MAX + 1)})


def rounds_in_play(cfg):
    """Round 23: the most rounds either kind of the battle plays."""
    return max([cfg["n_rounds"]] + ([tour_of(cfg)["n_rounds"]] if cfg.get("tournament") else []))


def music_slots_of(cfg):
    """Round 23: the music slots these settings play, in the order the fight plays them (the combo phase comes before
    the last round, round 27's tiebreaker after it while it is on)."""
    n = rounds_in_play(cfg)
    rounds = ["round%d" % (k + 1) for k in range(n)]
    return tuple(["select", "intro"] + rounds[:-1] + ["combo"] + rounds[-1:]
                 + (["tie"] if (cfg.get("tie") or {}).get("on") else []) + ["ending"])


#: round 7: the parts whose timing wants a word on the Music card
MUSIC_TIPS = {"select": "Plays while the players pick their fighters and the place.",
              **{"round%d" % _k: "With no music of its own, this round goes on with the music of the round before it."
                 for _k in range(4, ROUNDS_MAX + 1)},
              "intro": "Plays from the intro videos and the VS screen until round 1. With no Fighter select music, "
                       "it also plays while the fighters are picked.",
              "tie": "Plays from the tiebreaker's first text until the victory screen. With none, the last round's "
                     "music plays on."}
#: PAD-2078 round 6: each part's music can differ in music modes 2.. (the card's MUSIC MODE setting), up to this one;
#: kept as "<slot>@<mode>" beside the slot's own (music mode 1)
MUSIC_MODES_MAX = 8                 # round 7: every music mode a card can have (sound_modes.MAX_MODES)


def music_key(slot, mode):
    """The settings' key of *slot*'s file in music mode *mode* (1: the slot's own)."""
    return slot if int(mode) <= 1 else "%s@%d" % (slot, int(mode))


MUSIC_KEYS = tuple(music_key(s, m) for m in range(1, MUSIC_MODES_MAX + 1) for s in MUSIC_SLOTS)

#: shots that are no one's to light: the slings, lanes, pops and skill shot, and the cabinet's buttons
_NOT_SIDES = re.compile(r"(?i)sling|return lane|outlane|inlane|in lane|out lane|pop bumper|skill shot|button|trough")
#: round 10 (DoomWalrus666: "add the pop bumper as a shot option"): what the page's shot picker leaves out - the pops
#: are offered (no one's by default; the battle counts a shot at most twice a second, so a pop's kicks count as one)
_NOT_PICKED = re.compile(r"(?i)sling|return lane|outlane|skill shot|button|trough")


class BattleError(ValueError):
    """The battle settings cannot go on the card; the message says why."""


# ---- presets ------------------------------------------------------------------------------------------------------

#: PAD-2251: the edition words a game folder ends in (``star_wars_le``, ``metallica_spike``, ``james_bond_60th_le``);
#: one preset serves every edition of a title
_EDITION = re.compile(r"_(le|pro|prem|premium|spike|60th|se|home)$")


def preset_names(game):
    """PAD-2251: the preset names tried for a game folder, best first: the folder less its edition words, then each
    shorter ``_`` prefix (``star_wars_2025_le`` -> star_wars_2025, star_wars, star)."""
    g = (game or "").strip().lower()
    while _EDITION.search(g):
        g = _EDITION.sub("", g)
    parts = [x for x in g.split("_") if x]
    return ["_".join(parts[:n]) for n in range(len(parts), 0, -1)]


def preset_path(game):
    """The preset file for a game folder (``godzilla_le`` -> ``godzilla.json``, ``star_wars_2025_le`` ->
    ``star_wars.json``), or "" when there is none."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), PRESET_DIR)
    for name in preset_names(game):
        p = os.path.join(here, name + ".json")
        if os.path.isfile(p):
            return p
    return ""


def preset(game):
    """The game's preset as a dict, or None."""
    p = preset_path(game)
    if not p:
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def offered(game):
    """True when the battle is offered on this game (it has a preset)."""
    return bool(preset_path(game))


# ---- the shots each player has ------------------------------------------------------------------------------------

#: PAD-2251: switches of the switch drain that are no shot at all
_NOT_SHOTS = re.compile(r"(?i)trough|shooter|plunger|tilt|coin|door|button|start|launch")
_ROLE = re.compile(r"(?i)\b(enter|entry|made|exit|hold|hit)\b")
_DONE = ("made", "exit")


def _switch_group(name):
    """(the shot a switch belongs to, its role word): ``(B)attle target`` -> ("Battle target", ""), ``Left ramp made 1
    opto`` -> ("Left ramp", "made"), ``Lower left target-top`` -> ("Lower left target", "")."""
    n = re.sub(r"\(([A-Za-z])\)", r"\1", name)
    n = re.sub(r"(?i)\s*\((l|r|c)\)\s*$", "", n)
    n = re.sub(r"(?i)-(top|mid|middle|bot|bottom|upper|lower|l\.?|r\.?|left|right|center|centre)$", "", n)
    n = re.sub(r"(?i)\b(opto|sw|switch)\b", "", n)
    n = re.sub(r"\s+", " ", n).strip()
    n = re.sub(r"(?i)\s+(\d+|[lr])(?=\s|$)", "", n)          # Radroach 2 target, U/P target 1 l: the bank's
    m = _ROLE.search(n)
    role = m.group(1).lower() if m else ""
    if m:
        n = (n[:m.start()] + n[m.end():])
    n = re.sub(r"\s+", " ", n).strip(" -")
    return (n[:1].upper() + n[1:]) if n else name, role


def port_shots(port_text):
    """PAD-2251: ``[(shot name, mask)]``, the shots a battle player can have: the port's ``shot`` lines; a port with
    none (every Spike 3 port, most Spike 2 ones) has its switch drain's ``switch <id> <mask> <name>`` lines, one shot
    per playfield feature (a drop bank's letters, a ramp's switches). A ramp's own made / exit switches stand for it
    when it has them: the battle counts each switch's bit, so its enter switch as well would count one shot twice."""
    shots, named = [], {}
    for line in (port_text or "").splitlines():
        m = re.match(r"shot\s+(0x[0-9a-fA-F]+)\s+(.+?)\s*$", line)
        if not m:
            continue
        name = re.sub(r"\s*\(0x[0-9a-fA-F]+\)$", "", m.group(2))       # Avengers' Tower (0x100000000) ... one shot
        if re.match(r"(?i)shot 0x[0-9a-f]+$", name):                  # no name: no player could tell which it is
            shots.append(None)
            continue
        if name in named:
            i = named[name]
            shots[i] = (name, shots[i][1] | int(m.group(1), 16))
        else:
            named[name] = len(shots)
            shots.append((name, int(m.group(1), 16)))
    if shots:
        return [s for s in shots if s]
    groups = {}
    for line in (port_text or "").splitlines():
        m = re.match(r"switch\s+\d+\s+(0x[0-9a-fA-F]+)\s+(.+?)\s*(#.*)?$", line)
        if not m or _NOT_SHOTS.search(m.group(2)):
            continue
        name, role = _switch_group(m.group(2))
        g = groups.setdefault(name.lower(), [name, []])
        g[1].append((role, int(m.group(1), 16)))
    out = []
    for name, members in groups.values():
        done = [b for r, b in members if r in _DONE]
        mask = 0
        for b in (done or [b for _r, b in members]):
            mask |= b
        if mask:
            out.append((name, mask))
    return out


def _name_words(s):
    s = re.sub(r"\(([A-Za-z])\)", r"\1", s or "").lower()
    return set(re.findall(r"[a-z]+", s)) - {"target", "targets", "the", "a", "of", "shot", "sw", "opto", "l", "r"}


def _lamps(port_text):
    """[(mask, name, name words, x, y)] for the port's ``lamp`` lines (x, y None when the insert has no place)."""
    out = []
    for line in (port_text or "").splitlines():
        m = re.match(r"lamp\s+\S+\s+(0x[0-9a-fA-F]+|0)\s+([^#]*?)\s*(#.*)?$", line)
        if not m:
            continue
        p = re.search(r"\bat (\d+),(\d+)", m.group(3) or "")
        x, y = (int(p.group(1)), int(p.group(2))) if p else (0, 0)
        out.append((int(m.group(1), 16), m.group(2), _name_words(m.group(2)),
                    x if (x or y) else None, y if (x or y) else None))
    return out


def _scale(port_text, lamps):
    """(width, height) of the port's lamp places: Spike 2's ``shot`` ports place on 300 x 600; the others on their own
    scale (Spike 3's Pokemon up to 375 x 836), taken from the farthest insert."""
    xs = [x for _m, _n, _w, x, _y in lamps if x is not None]
    ys = [y for _m, _n, _w, _x, y in lamps if y is not None]
    if re.search(r"(?m)^shot\s+0x", port_text or "") or not xs:
        return 300.0, 600.0
    return max(xs) / 0.95 or 300.0, (max(ys) / 0.95 if ys else 600.0) or 600.0


def shot_lamps(port_text):
    """PAD-2251: ``{shot name: ([lamp index], tied)}``, each shot's inserts: the ones its ``lamp`` lines tie to its
    mask (tied True), else the ones named most nearly as it is, every word of the shot in the insert's name (``Right
    ramp`` -> RIGHT RAMP X, RIGHT RAMP ARROW; never LEFT RAMP ...). Most ports tie few inserts to their switches, so
    without the names a lit shot would show nothing."""
    lamps = _lamps(port_text)
    out = {}
    for name, mask in port_shots(port_text):
        tied = [i for i, (lm, _n, _w, _x, _y) in enumerate(lamps) if lm & mask]
        if tied:
            out[name] = (tied, True)
            continue
        want = _name_words(name)
        best, got = 0.0, []
        for i, (_lm, _n, lw, _x, _y) in enumerate(lamps):
            if not want or not want <= lw:
                continue
            score = len(want) / float(len(lw))
            if score > best + 1e-9:
                best, got = score, [i]
            elif abs(score - best) < 1e-9:
                got.append(i)
        if got:
            out[name] = (got, False)
    return out


def shot_points(port_text):
    """PAD-2251: ``{shot name: (x, y)}`` on the 300 x 600 playfield for each shot an insert of it has a place."""
    lamps = _lamps(port_text)
    w, h = _scale(port_text, lamps)
    out = {}
    for name, (idx, _tied) in shot_lamps(port_text).items():
        pts = [(lamps[i][3], lamps[i][4]) for i in idx if lamps[i][3] is not None]
        if pts:
            out[name] = (sum(p[0] for p in pts) / len(pts) * 300.0 / w, sum(p[1] for p in pts) / len(pts) * 600.0 / h)
    return out


def shot_inserts(port_text):
    """PAD-2251: ``[(mask, insert name)]``, the inserts a shot has by name only: ``battle.cfg``'s ``insert`` lines tie
    them to it, so the battle lights them."""
    lamps = _lamps(port_text)
    masks = dict(port_shots(port_text))
    return [(masks[n], lamps[i][1]) for n, (idx, tied) in shot_lamps(port_text).items() if not tied for i in idx]


def port_shot_places(port_text):
    """[(shot name, x or None)]: where each shot is across the playfield (0-300, 150 the middle), from its inserts or,
    with none, the left / right in its name."""
    pts = shot_points(port_text)
    out = []
    for name, _mask in port_shots(port_text):
        x = pts[name][0] if name in pts else None
        if x is None:
            w = set(re.findall(r"[a-z]+", name.lower()))
            x = 75.0 if "left" in w and "right" not in w else 225.0 if "right" in w and "left" not in w else None
        out.append((name, x))
    return out


def one_colour_shots(port_text):
    """Round 10: the shots whose inserts are all one-colour lamps (a ``lamp`` line with a single id): lit, they glow
    in the colour of their own lens whatever the fighter's colour is (Godzilla's Shield ramp spinner, its Maser)."""
    shots = dict(port_shots(port_text))
    rgb, mono = set(), set()
    for line in (port_text or "").splitlines():
        m = re.match(r"lamp\s+(\S+)\s+(0x[0-9a-fA-F]+)\s", line)
        if not m:
            continue
        mask = int(m.group(2), 16)
        for name, bit in shots.items():
            if mask & bit:
                (rgb if "," in m.group(1) else mono).add(name)
    return sorted(mono - rgb)


#: PAD-2251: the fewest shots a player has by default
MIN_SIDE_SHOTS = 3


def default_sides(port_text):
    """The shots each player has by default: player 1 (the left flipper) the right side of the playfield, player 2 the
    left, each shot by where its inserts are (or the side its name says). The slings, lanes, pops and buttons are no
    one's. PAD-2251: a player left with fewer than three gets the unplaced shots, then the other's middle ones; on a
    port that places fewer than half its shots (Fallout's inserts are all at 0,0) every unplaced shot is dealt out
    evenly."""
    p1, p2, loose = [], [], []
    xs = {}
    for name, x in port_shot_places(port_text):
        if _NOT_SIDES.search(name):
            continue
        if x is None:
            loose.append(name)
            continue
        xs[name] = x
        (p1 if x > 150 else p2).append(name)
    placed = 2 * len(shot_points(port_text)) >= len(port_shots(port_text))     # most shots have a place
    if placed and min(len(p1), len(p2)) >= MIN_SIDE_SHOTS:
        return [p1, p2]
    for name in loose:
        if placed and min(len(p1), len(p2)) >= MIN_SIDE_SHOTS:
            break
        (p1 if len(p1) <= len(p2) else p2).append(name)
    while min(len(p1), len(p2)) < MIN_SIDE_SHOTS and abs(len(p1) - len(p2)) > 1:
        big, small = (p1, p2) if len(p1) > len(p2) else (p2, p1)
        mid = min((n for n in big if n in xs), key=lambda n: abs(xs[n] - 150), default=big[-1])
        big.remove(mid)
        small.append(mid)
    return [p1, p2]


# ---- the settings -------------------------------------------------------------------------------------------------

def _clip(s, n):
    return str(s or "").strip()[:n]


def _int(v, lo, hi, dflt):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return dflt
    return max(lo, min(hi, v))


def _at(v, k):
    """Item *k* of the list *v*, None when there is none."""
    return v[k] if isinstance(v, (list, tuple)) and k < len(v) else None


def helper_words(cfg):
    """Round 20: each player's helper message; player 2's left blank is player 1's. PAD-2257: the color's place in it is
    always written COLOR_TOKEN, however the author typed it."""
    one, two = (_clip(_COLOR_TOKEN_RE.sub(COLOR_TOKEN, _words(_at(cfg.get("helper"), k))), HELPER_MAX)
                for k in range(2))
    return one, two or one


#: PAD-2257 (DoomWalrus666: "have the text name the color itself, and allow for the author to define the color word"):
#: where a helper message has this, the machine shows the color word of the player's fighter, or the player's simplified
#: color word while the operator has the simplified colors on
COLOR_TOKEN = "{COLOR}"
_COLOR_TOKEN_RE = re.compile(r"\{\s*colou?r\s*\}", re.I)
COLOR_WORD_MAX = 16


def colour_name(rgb):
    """The quick color nearest to *rgb*, in capitals: what a color word left blank says. The hue decides, so a dark or a
    pale shade keeps its color's name; a color with next to no hue (white, the greys, black) is WHITE."""
    v = _colour(rgb)
    h, sat, val = colorsys.rgb_to_hsv(*(int(v[i:i + 2], 16) / 255.0 for i in (1, 3, 5)))
    if sat < 0.15 or val < 0.05:
        return "WHITE"

    def gap(c):
        d = abs(colorsys.rgb_to_hsv(*(int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5)))[0] - h)
        return min(d, 1 - d)
    return min((p for p in PRESET_COLOURS if p[1] != "White"), key=lambda p: gap(p[0]))[1].upper()


def _color_word(v):
    return _clip(_words(v), COLOR_WORD_MAX)


def fighter_word(f):
    """The color word of fighter *f*: the author's, or the name of its color."""
    return _color_word(f.get("color_word")) or colour_name(f.get("color"))


def simple_word(cfg, k):
    """The word of player *k*'s simplified color: the author's, or the color's name."""
    return _color_word(_at(cfg.get("simple_words"), k)) or colour_name(_at(cfg.get("simple_colors"), k))


def _word_lines(cfg):
    """The color words of a cleaned *cfg* for battle.cfg; none when no helper message names the color."""
    if not (cfg["helper_on"] and any(COLOR_TOKEN in w for w in helper_words(cfg))):
        return []
    out = ["cword %d %d %s" % (k + 1, i + 1, fighter_word(f))
           for k, side in enumerate(cfg["fighters"]) for i, f in enumerate(side)]
    if cfg["simple_on"]:
        out += ["simpleword %d %s" % (k + 1, simple_word(cfg, k)) for k in range(2)]
    return out


def _colour(v, dflt="#ffffff"):
    v = str(v or "").strip()
    return v.lower() if re.fullmatch(r"#[0-9a-fA-F]{6}", v) else dflt


#: a fighter's animations on the fight screen (PAD-2078 round 2): standing, a hit of theirs, their ability
SPRITE_STATES = ("idle", "hit", "special", "hurt")     # round 10: "hurt", shown as the rival hits it
SPRITE_FPS_MAX = 30
#: round 11 (DoomWalrus666: "adjust how long the special attack image is held ... vibrated"): the seconds a fighter's
#: special move stays on screen at the least (a longer animation plays out), and whether it shakes while it shows
SPECIAL_HOLD = (1, 6)
SPECIAL_HOLD_DEFAULT = 2


def clean_sprite(sp):
    """A fighter's own animation files (``idle``, ``hit``, ``special``, ``hurt``: a picture, an animated GIF / PNG / WebP or a
    video clip), ``fps`` (0: each file's own speed), ``flip`` (mirror them), ``hold`` (the seconds its special move
    shows at the least), ``shake`` (the special move shakes) and ``front`` (PAD-2844: it stands in front of its rival)."""
    sp = sp if isinstance(sp, dict) else {}
    out = {k: str(sp.get(k) or "") for k in SPRITE_STATES}
    out["fps"] = _int(sp.get("fps"), 0, SPRITE_FPS_MAX, 0)
    out["flip"] = bool(sp.get("flip"))
    out["hold"] = _int(sp.get("hold"), SPECIAL_HOLD[0], SPECIAL_HOLD[1], SPECIAL_HOLD_DEFAULT)
    out["shake"] = bool(sp.get("shake", True))
    out["front"] = bool(sp.get("front"))
    return out


#: round 10 (DoomWalrus666: "portraits are badly framed"): a portrait's framing - its zoom in percent, and the point of
#: the picture (percent across, down) at the middle of its card. The default fills the card from the picture's middle
FRAME_ZOOM = (100, 300)
FRAME_DEFAULT = {"zoom": 100, "x": 50, "y": 50}


def clean_frame(fr):
    fr = fr if isinstance(fr, dict) else {}
    return {"zoom": _int(fr.get("zoom"), FRAME_ZOOM[0], FRAME_ZOOM[1], 100),
            "x": _int(fr.get("x"), 0, 100, 50), "y": _int(fr.get("y"), 0, 100, 50)}


def does_text(kind, value):
    """What a fighter's special ability does, in a sentence (the select screen shows it under the ability's name)."""
    a = ABILITIES.get(kind) or ABILITIES["blast"]
    if kind == "addball":
        return "1 more ball joins the fight." if int(value) == 1 else "%d more balls join the fight." % int(value)
    return a[3].replace("{v}", str(value))


def ally_does_text(kind, value):
    """Round 18: what an ally does when it comes in, in a sentence."""
    if kind == "power":
        return ALLY_KINDS["power"][3].replace("{v}", str(value))
    return does_text(kind, value)


def when_text(trigger, tvalue, uses=1):
    """Round 18: when an ally comes in, in a sentence."""
    t = TRIGGERS.get(trigger) or TRIGGERS["time"]
    return t[3].replace("{v}", str(tvalue))


#: round 22 (DoomWalrus666: "choose an image for each ally, as well as a special move image for each ally"): an ally's own
#: pictures in the fight - its key in the settings, the state on battle.cfg's ``aanim`` line
ALLY_STATES = (("stand", "idle"), ("special", "special"))


def clean_ally(a):
    """Round 18: one ally, every field there and in range."""
    a = a if isinstance(a, dict) else {}
    kind = a.get("kind") if a.get("kind") in ALLY_KINDS else "heal"
    lo, hi, dflt = ALLY_KINDS[kind][2]
    trig = a.get("trigger") if a.get("trigger") in TRIGGERS else "time"
    tr = TRIGGERS[trig][2] or (0, 0, 0)
    return {
        "name": _clip(a.get("name"), NAME_MAX).upper() or "ALLY",
        "color": _colour(a.get("color")),
        "picture": str(a.get("picture") or ""),
        "stand": str(a.get("stand") or ""), "special": str(a.get("special") or ""),      # round 22
        "flip": bool(a.get("flip")),
        "sound": str(a.get("sound") or ""),
        "kind": kind, "value": _int(a.get("value"), lo, hi, dflt),
        "trigger": trig, "tvalue": _int(a.get("tvalue"), tr[0], tr[1], tr[2]),
        "uses": _int(a.get("uses"), ALLY_USES[0], ALLY_USES[1], ALLY_USES[2]),
    }


def clean_fighter(f):
    """One fighter, every field there and in range."""
    f = f if isinstance(f, dict) else {}
    ab = f.get("ability") if isinstance(f.get("ability"), dict) else {}
    kind = ab.get("kind") if ab.get("kind") in ABILITIES else "blast"
    lo, hi, dflt = ABILITIES[kind][2]
    out = {
        "name": _clip(f.get("name"), NAME_MAX).upper() or "FIGHTER",
        "sub": _clip(f.get("sub"), SUB_MAX),
        "bio": _clip(f.get("bio"), BIO_MAX),
        "color": _colour(f.get("color")),
        "color_word": _color_word(f.get("color_word")),             # PAD-2257: "" the color's own name
        "picture": str(f.get("picture") or ""),
        "sprite": clean_sprite(f.get("sprite")),
        "intro": str(f.get("intro") or ""),
        "sound_special": str(f.get("sound_special") or ""),
        "sound_win": str(f.get("sound_win") or ""),
        "sound_pick": str(f.get("sound_pick") or ""),
        "size": _int(f.get("size"), FIGHTER_SIZE[0], FIGHTER_SIZE[1], FIGHTER_SIZE_DEFAULT),
        "frame": clean_frame(f.get("frame")),
        "ability": {"name": _clip(ab.get("name"), ABILITY_NAME_MAX).upper() or ABILITIES[kind][0].upper(),
                    "kind": kind, "value": _int(ab.get("value"), lo, hi, dflt)},
        # PAD-2738: ticked, its own number fills its power bar instead of the battle's; the number is kept while it is not
        "power_own": bool(f.get("power_own")),
        "power_fill": _dec(f.get("power_fill"), POWER_FILL[0], POWER_FILL[1], NUMBERS["power_fill"]),
    }
    out["tour"] = clean_tour_fighter(out, f.get("tour"))
    return out


#: round 28 (DoomWalrus666: "change elements of the fighters based on whether it is normal version or tournament
#: version"): what a fighter can have another value of in the tournament, by its path under the fighter, and the key of
#: its ``tour`` that holds it. The names, pictures, sounds and bios are both versions'.
TOUR_FIGHTER = {"power_own": "power", "power_fill": "power", "ability.kind": "ability", "ability.value": "ability",
                "ability.name": "ability_name", "size": "size", "sprite.hold": "hold", "sprite.shake": "shake",
                "sprite.front": "front"}


def clean_tour_fighter(f, t):
    """Round 28: the tournament's own values *t* of the fighter *f* (cleaned), in range. Only the ones it has are in it:
    the others are the normal battle's, and follow it. One that is the same as the normal battle's now is kept, so the
    normal number can be stepped past it; :func:`set_path` drops it when the tournament's is set back."""
    t = t if isinstance(t, dict) else {}
    out = {}
    if isinstance(t.get("power"), dict):
        out["power"] = {"own": bool(t["power"].get("own")),
                        "fill": _dec(t["power"].get("fill"), POWER_FILL[0], POWER_FILL[1], f["power_fill"])}
    if isinstance(t.get("ability"), dict) and t["ability"].get("kind") in ABILITIES:
        lo, hi, dflt = ABILITIES[t["ability"]["kind"]][2]
        out["ability"] = {"kind": t["ability"]["kind"], "value": _int(t["ability"].get("value"), lo, hi, dflt)}
    name = _clip(t.get("ability_name"), ABILITY_NAME_MAX).upper()
    if name:
        out["ability_name"] = name
    if t.get("size") is not None:
        out["size"] = _int(t["size"], FIGHTER_SIZE[0], FIGHTER_SIZE[1], f["size"])
    if t.get("hold") is not None:
        out["hold"] = clean_sprite({"hold": t["hold"]})["hold"]
    if t.get("shake") is not None:
        out["shake"] = bool(t["shake"])
    if t.get("front") is not None:
        out["front"] = bool(t["front"])
    return out


def fighter_of(f, tour=False):
    """Round 28: the fighter *f* (cleaned) as the normal battle plays it, or with *tour* as the tournament does: the same
    fields with the tournament's own values in them."""
    out = {k: copy.deepcopy(v) for k, v in f.items() if k != "tour"}
    t = (f.get("tour") or {}) if tour else {}
    if "power" in t:
        out["power_own"], out["power_fill"] = t["power"]["own"], t["power"]["fill"]
    if "ability" in t:
        out["ability"].update(t["ability"])
    if "ability_name" in t:
        out["ability"]["name"] = t["ability_name"]
    if "size" in t:
        out["size"] = t["size"]
    for k in ("hold", "shake", "front"):
        if k in t:
            out["sprite"][k] = t[k]
    return out


def _tour_group(f, key):
    """The value of ``tour``'s *key* that the fighter *f* (:func:`fighter_of`) plays by."""
    return {"power": lambda: {"own": f["power_own"], "fill": f["power_fill"]},
            "ability": lambda: {k: f["ability"][k] for k in ("kind", "value")},
            "ability_name": lambda: f["ability"]["name"], "size": lambda: f["size"],
            "hold": lambda: f["sprite"]["hold"], "shake": lambda: f["sprite"]["shake"],
            "front": lambda: f["sprite"]["front"]}[key]()


def _set_tour_fighter(cfg, keys, value):
    """Round 28: ``tour.fighters.<side>.<index>.<field>``: *cfg* (cleaned here) with that field the tournament's own, or
    the normal battle's again when *value* is the normal one. With no field, None clears all the fighter's own ones."""
    out = clean(cfg)
    path = ".".join(str(k) for k in ["tour", "fighters"] + keys)
    if len(keys) < 2 or keys[0] not in (0, 1) or not isinstance(keys[1], int) \
            or not 0 <= keys[1] < len(out["fighters"][keys[0]]):
        raise BattleError("No such field: %s" % path)
    f, field = out["fighters"][keys[0]][keys[1]], ".".join(str(k) for k in keys[2:])
    if not field and value is None:
        f["tour"] = {}
        return out
    if field not in TOUR_FIGHTER or value is None:
        raise BattleError("No such field: %s" % path)
    key, now = TOUR_FIGHTER[field], fighter_of(f, True)
    node, last = now, field
    if "." in field:
        part, last = field.split(".")
        node = now[part]
    node[last] = value
    if field == "ability.kind" and value in ABILITIES:          # as the normal battle's: the kind's default value
        node["value"] = ABILITIES[value][2][2]
    f["tour"][key] = _tour_group(now, key)
    f["tour"] = clean_tour_fighter(f, f["tour"])
    mine, theirs = f["tour"].get(key), _tour_group(f, key)
    if mine == theirs or (key == "power" and not mine["own"] and not theirs["own"]):
        f["tour"].pop(key, None)
    return out


def clean_round(r, dflt):
    r = r if isinstance(r, dict) else {}
    out = dict(dflt)
    out["seconds"] = _int(r.get("seconds"), 10, 300, dflt["seconds"])
    out["lit"] = r.get("lit") if r.get("lit") in LIT_KINDS else dflt["lit"]
    out["count"] = _int(r.get("count"), 1, 6, dflt["count"] or 2) if out["lit"] != "all" else 0
    out["every"] = _int(r.get("every"), 3, 60, dflt["every"] or 10) if out["lit"] == "rotate" else 0
    out.pop("double", None)
    # PAD-2078 round 6: bonus shots in any round; a round saved with the old "one double" keeps one
    old = r.get("double")
    want = r.get("bonus", (1 if old else 0) if old is not None else dflt["bonus"])
    out.pop("bonus_x", None)
    src = dict(r, bonus=want)
    if r.get("bonus_x") in (3, "3") and "bonus3" not in r:     # round 7: a round saved as one 3x group keeps it
        src = dict(r, bonus=0, bonus3=want, bonus3_look=r.get("bonus_look"), bonus3_move=r.get("bonus_move"),
                   bonus3_every=r.get("bonus_every"))
    for g, _x in BONUS_GROUPS:
        out[g] = _int(src.get(g), 0, BONUS_MAX, dflt[g])
        out[g + "_look"] = src.get(g + "_look") if src.get(g + "_look") in BONUS_LOOKS else dflt[g + "_look"]
        out[g + "_move"] = src.get(g + "_move") if src.get(g + "_move") in BONUS_MOVES else dflt[g + "_move"]
        out[g + "_every"] = _int(src.get(g + "_every"), 2, 60, dflt[g + "_every"])
    sw = r.get("swap") if isinstance(r.get("swap"), list) else dflt["swap"]
    out["swap"] = list(dict.fromkeys(str(x) for x in sw if str(x)))
    out["swap_every"] = _int(r.get("swap_every"), SWAP_EVERY[0], SWAP_EVERY[1], dflt["swap_every"])
    out["swap_first"] = 2 if str(r.get("swap_first", dflt["swap_first"])) == "2" else 1
    out["balls"] = _int(r.get("balls"), 1, 4, dflt["balls"])
    out["add_balls"] = _int(r.get("add_balls"), 0, 3, dflt["add_balls"])
    out["add_at"] = _int(r.get("add_at"), 0, out["seconds"], dflt["add_at"]) if out["add_balls"] else 0
    return out


def defaults(game, port_text=""):
    """The whole battle as it starts for a game: its preset, the default rounds and numbers, and each player's shots
    from the port. None when the game has no preset."""
    p = preset(game)
    if p is None:
        return None
    sides = default_sides(port_text) if port_text else [[], []]
    return clean({
        "on": False, "title": p.get("title") or "SPLIT FLIPPER BATTLE",
        "sides": [dict(p["sides"][k], shots=sides[k]) for k in range(2)],
        "fighters": p["fighters"], "locations": p["locations"],
        "rounds": copy.deepcopy(ROUNDS), "combo": dict(COMBO), "music": {},
        "allies": p.get("allies") or [list(x) for x in ALLY_DEFAULTS],
        "tie": {"title": {"words": p["tie_title"]}} if p.get("tie_title") else {},          # round 26
        **NUMBERS,
    })


#: round 19 (DoomWalrus666: "all the game elements can be set differently for tournament setup"): the fight numbers
#: the Battle Tournament has a set of its own of (``tour_set``); the show (allies, fonts, music) is shared, and a fighter
#: has the values of its own it plays the tournament with in its ``tour`` (round 28)
TOUR_KEYS = ("n_rounds", "min_rounds", "health", "health_var", "round_health", "damage", "harm_var", "shot_harm",
             "power_fill", "card", "victory", "win_wait", "win_speed", "rounds", "combo")


def tour_of(cfg):
    """The numbers the tournament plays by: its own set over the normal battle's (all of them when it has none)."""
    own = cfg.get("tour_set") if isinstance(cfg.get("tour_set"), dict) else {}
    return {k: copy.deepcopy(own[k] if k in own else cfg.get(k)) for k in TOUR_KEYS}


def _newer(d, fewest):
    """Round 23: a saved set of fight numbers from before it (it has the "Power per shot" percent, ``power``) in
    today's keys, so it plays as it did: the bar fills at the harm that many shots did, and three rounds, the operator's
    row going down to *fewest*."""
    if not isinstance(d, dict) or "power" not in d:
        return d
    d = dict(d)
    pct = _int(d.pop("power"), 5, 100, 20)
    d.setdefault("power_fill", _dec(d.get("damage"), HARM[0], HARM[1], NUMBERS["damage"]) * 100.0 / pct)
    for k, v in (("n_rounds", 3), ("min_rounds", fewest), ("health_var", False), ("round_health", []),
                 ("harm_var", False), ("shot_harm", {})):
        d.setdefault(k, v)
    return d


def _dec(v, lo, hi, dflt):
    """Round 23: a number in tenths, within its range."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = float(dflt)
    if v != v:
        v = float(dflt)
    v = round(min(max(v, lo), hi), 1)
    return int(v) if v == int(v) else v


def clean(cfg):
    """The settings with every field there and in range (what is saved and what the card gets)."""
    cfg = _newer(cfg, 1) if isinstance(cfg, dict) else {}
    out = _clean(cfg)
    own = _newer(cfg.get("tour_set"), 3) if isinstance(cfg.get("tour_set"), dict) else {}
    if own:             # round 19: cleaned with the same ranges, over the normal set; none = the normal set
        t = _clean(dict(cfg, **{k: own[k] for k in TOUR_KEYS if k in own}))
        out["tour_set"] = {k: t[k] for k in TOUR_KEYS}
    else:
        out["tour_set"] = {}
    return out


def _clean(cfg):
    sides = cfg.get("sides") if isinstance(cfg.get("sides"), list) else []
    out_sides = []
    for k in range(2):
        s = sides[k] if k < len(sides) and isinstance(sides[k], dict) else {}
        shots = [str(x) for x in s.get("shots") or [] if str(x)]
        out_sides.append({"title": _clip(s.get("title"), 28).upper() or ("CHOOSE YOUR FIGHTER"),
                          "shots": list(dict.fromkeys(shots))})
    fighters = cfg.get("fighters") if isinstance(cfg.get("fighters"), list) else []
    out_f = [[clean_fighter(f) for f in (fighters[k] if k < len(fighters) and isinstance(fighters[k], list)
                                          else [])][:MAX_FIGHTERS] for k in range(2)]
    locs = [{"name": _clip(x.get("name"), NAME_MAX + 6).upper(), "picture": str(x.get("picture") or "")}
            for x in (cfg.get("locations") or []) if isinstance(x, dict) and _clip(x.get("name"), 20)]
    rounds = cfg.get("rounds") if isinstance(cfg.get("rounds"), list) else []
    out_r = [clean_round(rounds[k] if k < len(rounds) else {}, ROUNDS[k]) for k in range(ROUNDS_MAX)]
    n_rounds = _int(cfg.get("n_rounds"), 1, ROUNDS_MAX, NUMBERS["n_rounds"])
    health = _int(cfg.get("health"), HEALTH[0], HEALTH[1], NUMBERS["health"])
    by_round = cfg.get("round_health") if isinstance(cfg.get("round_health"), list) else []
    by_round = [_int(v, HEALTH[0], HEALTH[1], health) for v in by_round[:ROUNDS_MAX]]
    if by_round or cfg.get("health_var"):       # round 23: a round without a value takes the one before it's
        by_round += [by_round[-1] if by_round else health] * (ROUNDS_MAX - len(by_round))
    own_harm = cfg.get("shot_harm") if isinstance(cfg.get("shot_harm"), dict) else {}
    combo = cfg.get("combo") if isinstance(cfg.get("combo"), dict) else {}
    music = cfg.get("music") if isinstance(cfg.get("music"), dict) else {}
    allies = cfg.get("allies") if isinstance(cfg.get("allies"), list) else []
    timer = cfg.get("timer") if isinstance(cfg.get("timer"), dict) else {}
    out_a = [[clean_ally(a) for a in (allies[k] if k < len(allies) and isinstance(allies[k], list) else [])
              ][:MAX_ALLIES] for k in range(2)]
    return {
        "on": bool(cfg.get("on")),
        "title": _clip(cfg.get("title"), TITLE_MAX).upper() or "SPLIT FLIPPER BATTLE",
        "sides": out_sides, "fighters": out_f, "locations": locs[:MAX_LOCATIONS],
        "rounds": out_r,
        "combo": {"on": bool(combo.get("on", COMBO["on"])), "count": _int(combo.get("count"), 1, 8, COMBO["count"]),
                  "first": _int(combo.get("first"), 2, 8, COMBO["first"]),
                  "grow": _int(combo.get("grow"), 0, 3, COMBO["grow"]),
                  "seconds": _int(combo.get("seconds"), 2, 30, COMBO["seconds"]),
                  "show": _int(combo.get("show"), 1, 10, COMBO["show"]),
                  "heal": _int(combo.get("heal"), 0, 100, COMBO["heal"]),
                  "intro": _int(combo.get("intro"), 0, 15, COMBO["intro"]),
                  "pause": _int(combo.get("pause"), 0, 15, COMBO["pause"])},
        "n_rounds": n_rounds,                                       # round 23
        "min_rounds": min(n_rounds, _int(cfg.get("min_rounds"), 1, ROUNDS_MAX, NUMBERS["min_rounds"])),
        "health": health, "health_var": bool(cfg.get("health_var")), "round_health": by_round,
        "damage": _dec(cfg.get("damage"), HARM[0], HARM[1], NUMBERS["damage"]),
        "harm_var": bool(cfg.get("harm_var")),
        "shot_harm": {str(k): _dec(v, HARM[0], HARM[1], NUMBERS["damage"]) for k, v in own_harm.items()
                      if str(k) and v is not None},
        "power_fill": _dec(cfg.get("power_fill"), POWER_FILL[0], POWER_FILL[1], NUMBERS["power_fill"]),
        "idle": idle_clean(cfg.get("idle", NUMBERS["idle"])),
        "size": _int(cfg.get("size"), SIZE[0], SIZE[1], SIZE_DEFAULT),
        "card": _int(cfg.get("card"), CARD[0], CARD[1], CARD_DEFAULT),
        "victory": _int(cfg.get("victory"), VICTORY[0], VICTORY[1], VICTORY_DEFAULT),
        "win_wait": _int(cfg.get("win_wait"), WIN_WAIT[0], WIN_WAIT[1], WIN_WAIT_DEFAULT),
        "round_win": _int(cfg.get("round_win"), ROUND_WIN[0], ROUND_WIN[1], ROUND_WIN_DEFAULT),      # PAD-2844
        "win_speed": _int(cfg.get("win_speed"), WIN_SPEED[0], WIN_SPEED[1], WIN_SPEED_DEFAULT),
        "loading": clean_loading(cfg.get("loading")),
        "building": clean_building(cfg.get("building")),            # round 17
        "loading_secs": _int(cfg.get("loading_secs"), LOADING[0], LOADING[1], LOADING_DEFAULT),
        "fonts": clean_fonts(cfg.get("fonts")),
        "outline": cfg.get("outline") if cfg.get("outline") in dict((k, 1) for k, _l, _h in OUTLINES)
        else OUTLINE_DEFAULT,
        "text_colors": "exact" if cfg.get("text_colors") == "exact" else "easy",            # round 23
        "text_back": bool(cfg.get("text_back", True)),
        "text_small": "large" if cfg.get("text_small") == "large" else "normal",
        "music": {k: str(music.get(k) or "") for k in MUSIC_KEYS if music.get(k)},
        "tick": clean_end_sound(cfg.get("tick"), TICK_SOUNDS, True),          # round 26
        "timeup": clean_end_sound(cfg.get("timeup"), TIMEUP_SOUNDS),
        "tieready": clean_end_sound(cfg.get("tieready"), TIE_READY_SOUNDS),         # PAD-2844
        "tieattack": clean_end_sound(cfg.get("tieattack"), TIE_ATTACK_SOUNDS),
        "timer": {"secs": _int(timer.get("secs"), TIMER_SECS[0], TIMER_SECS[1], TIMER_DEFAULT["secs"]),
                  "color": _colour(timer.get("color"), TIMER_DEFAULT["color"])},
        "gi_dark": bool(cfg.get("gi_dark")),
        "tie": clean_tie(cfg.get("tie")),
        "allies_on": bool(cfg.get("allies_on")),                   # round 18
        "allies": out_a,
        "tournament": bool(cfg.get("tournament")),
        "simple_on": bool(cfg.get("simple_on")),                   # round 20
        "simple_colors": [_colour(_at(cfg.get("simple_colors"), k), SIMPLE_DEFAULTS[k]) for k in range(2)],
        "simple_words": [_color_word(_at(cfg.get("simple_words"), k)) for k in range(2)],      # PAD-2257
        "helper_on": bool(cfg.get("helper_on")),
        "helper": [_clip(_words(_at(cfg.get("helper"), k)), HELPER_MAX) for k in range(2)],
    }


def load(project, game="", port_text=""):
    """The project's battle: what its sidecar says over the game's defaults. None when the game has no preset."""
    base = defaults(game, port_text)
    if base is None:
        return None
    raw = {}
    if project:
        from ...core import staged_changes
        try:
            got = staged_changes.load(project).get(STAGED_KEY)
            raw = got if isinstance(got, dict) else {}
        except Exception:                               # noqa: BLE001 - an unreadable sidecar: the defaults
            raw = {}
    raw = _newer(raw, 1)                                # round 23: numbers saved before it, before they go over the new
    merged = dict(base)
    merged.update({k: v for k, v in raw.items() if k in base})
    if str(merged.get("title") or "").strip().upper() in (preset(game) or {}).get("old_titles", ()):
        merged["title"] = base["title"]                 # the preset's own title from before it was renamed
    return clean(merged)


def is_on(project):
    """Whether the project's sidecar asks for the battle."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001
        return False
    return bool(isinstance(raw, dict) and raw.get("on"))


def save(project, cfg):
    """Keep the settings in the project's sidecar (cleaned). Returns what was saved."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    out = clean(cfg)
    data[STAGED_KEY] = out
    staged_changes.save(project, data)
    return out


def set_on(project, on):
    """Tick or untick the battle, keeping everything else the owner set."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    was = bool(raw.get("on"))
    raw = dict(raw, on=bool(on))
    data[STAGED_KEY] = raw
    staged_changes.save(project, data)
    return was


# ---- checks -------------------------------------------------------------------------------------------------------

def problems(cfg, shot_names=None):
    """What keeps these settings off a card, in the owner's words ([] = none)."""
    out = []
    names = set(shot_names) if shot_names is not None else None
    for k in range(2):
        who = "Player %d" % (k + 1)
        if len(cfg["fighters"][k]) < 1:
            out.append("%s has no fighters to pick from." % who)
        if not cfg["sides"][k]["shots"]:
            out.append("%s has no shots to light." % who)
        if names is not None:
            bad = [s for s in cfg["sides"][k]["shots"] if s not in names]
            if bad:
                out.append("%s's shot%s %s %s not on this game." % (who, "s" if len(bad) > 1 else "", ", ".join(bad),
                                                                   "are" if len(bad) > 1 else "is"))
    sets = [("", cfg["rounds"][:cfg["n_rounds"]])]
    if cfg.get("tournament") and cfg.get("tour_set"):
        t = tour_of(cfg)                                                  # round 19
        sets.append(("Battle Tournament: ", t["rounds"][:t["n_rounds"]]))
    for pre, rounds in sets:
        for k, r in enumerate(rounds):
            bad = [s for s in r.get("swap") or [] if names is not None and s not in names]
            if bad:
                out.append("%sRound %d's swapping shot%s %s %s not on this game." % (
                    pre, k + 1, "s" if len(bad) > 1 else "", ", ".join(bad), "are" if len(bad) > 1 else "is"))
    both = set(cfg["sides"][0]["shots"]) & set(cfg["sides"][1]["shots"])
    if both:
        out.append("%s cannot belong to both players." % ", ".join(sorted(both)))
    if not cfg["locations"]:
        out.append("There is no place to fight.")
    return out


def warnings(cfg):
    """Round 23 (DoomWalrus666: "a warning should appear if there are more rounds than characters"): what the owner
    should know, though the card takes it ([] = nothing)."""
    out = []
    if cfg.get("tournament"):
        n = tour_of(cfg)["n_rounds"]
        for k in range(2):
            have = len(cfg["fighters"][k])
            if 0 < have < n:
                out.append("The tournament has %d rounds, but Player %d has only %d character%s. Some will have to "
                           "fight more than once." % (n, k + 1, have, "" if have == 1 else "s"))
    return out


def harm_shots(cfg, numbers=None):
    """Round 23: ``[(shot, whose)]``: the shots that can have a harm of their own - each player's, and the ones that
    change hands in a round *numbers* (:func:`tour_of`; none: the normal battle's) plays."""
    numbers = numbers or cfg
    out = {s: "Player %d" % (k + 1) for k in range(2) for s in cfg["sides"][k]["shots"]}
    for r in numbers["rounds"][:numbers["n_rounds"]]:
        for s in r.get("swap") or []:
            out.setdefault(s, "Changes hands")
    return list(out.items())


def health_fight(cfg, port_text, tour=False):
    """PAD-2801: the battle as core/battle_health.recommend plays it out: the normal one's numbers, or the tournament's."""
    n = tour_of(cfg) if tour else cfg
    masks = dict(port_shots(port_text))
    mask = lambda names: functools.reduce(operator.or_, (masks.get(x, 0) for x in names), 0)     # noqa: E731
    tenths = lambda v: int(round(v * 10))                                                        # noqa: E731
    rounds = []
    for r in n["rounds"][:n["n_rounds"]]:
        rounds.append({**{k: r[k] for k in ("seconds", "lit", "count", "every", "balls", "add_balls", "add_at",
                                            "swap_every")},
                       "bonus": [(r[g], r[g + "_move"], r[g + "_every"]) for g, _x in BONUS_GROUPS],
                       "swap": mask(r["swap"]), "swap_first": r["swap_first"] - 1})
    sides = [mask(s["shots"]) for s in cfg["sides"]]
    spin = mask(x for x in masks if "spinner" in x.lower())
    bounce = mask(x for x in masks if "pop" in x.lower())
    return {
        "tour": bool(tour), "rounds": rounds, "min_rounds": n["min_rounds"], "sides": sides,
        "spin": spin, "bounce": bounce,
        "reach": functools.reduce(operator.or_, (r["swap"] for r in rounds), sides[0] | sides[1] | spin | bounce),
        "damage": tenths(n["damage"]),
        "harm": [(masks[s], tenths(n["shot_harm"][s])) for s, _who in harm_shots(cfg, n)
                 if s in n["shot_harm"] and s in masks] if n["harm_var"] else [],
        "fighters": [[(f["ability"]["kind"], f["ability"]["value"],
                       max(1, tenths(f["power_fill"] if f["power_own"] else n["power_fill"])))
                      for f in (fighter_of(x, tour) for x in side)] for side in cfg["fighters"]],
        "allies": [[(a["kind"], a["value"], a["trigger"], a["tvalue"], a["uses"]) for a in side]
                   for side in cfg["allies"]] if cfg["allies_on"] else [[], []],
        "combo": (n["combo"]["on"], n["combo"]["count"], n["combo"]["heal"]),
        # the runtime holds a flipper with these three (pad_mode_runtime.c fz_helper); without them a freeze hits
        "can_freeze": all(re.search(r"(?m)^site\s+%s\s" % x, port_text or "")
                          for x in ("flippers_off", "flippers_on", "flipper_query_call")),
    }


# ---- the card's battle.cfg ----------------------------------------------------------------------------------------

def _rgb(c):
    return c.lstrip("#").lower()


def _words(s):
    """Words for a cfg line's text: no line breaks, no '|' (the field separator)."""
    return re.sub(r"[|\s]+", " ", str(s or "")).strip()


def picture_name(side, index):
    """The picture set's name for a fighter's portrait (side 0/1, index from 0)."""
    return "f%d_%d" % (side + 1, index + 1)


def simple_picture_name(side, index):
    """Round 20: the drawn card of a fighter with no picture, in its player's simplified colour."""
    return picture_name(side, index) + "s"


def sprite_picture_name(side, index, state):
    """The picture set's name for a fighter's animation sheet (*state* one of :data:`SPRITE_STATES`)."""
    return "s%d_%d_%s" % (side + 1, index + 1, state)


def ally_picture_name(side, index):
    """Round 18: the picture set's name for an ally's picture."""
    return "a%d_%d" % (side + 1, index + 1)


def ally_sprite_name(side, index, state):
    """Round 22: the picture set's name for an ally's own picture in the fight (*state* ``idle`` or ``special``)."""
    return "as%d_%d_%s" % (side + 1, index + 1, state)


def ally_cue(side, index):
    """Round 18: the call of an ally's sound on the code mode."""
    return "a%d_%d" % (side + 1, index + 1)


def place_picture_name(index):
    return "place_%d" % (index + 1)


def intro_cue(side, index):
    """The cue of a fighter's intro video, its clip and its sound's call on the code mode (not "intro" / "start",
    which play by themselves as the mode starts)."""
    return "f%d_%d" % (side + 1, index + 1)


def cfg_text(cfg, shot_masks, buttons=None, music=None, gfx="battle.padgfx", flippers=None, anims=(), intros=(),
             sounds=(), ally_sounds=(), inserts=(), ally_anims=(), end_sounds=()):
    """``battle.cfg``: the runtime's whole battle. *shot_masks* maps a shot's name to its mask (the title's profile);
    *buttons* the cabinet's switch ids (``left``, ``right``, ``action``, ``start``, ``lane``), *music* maps a slot to
    the name of the music bed the mode switches to for it (``music`` = its own first bed, else the slot's name: the
    code mode's ``assets.json``, :mod:`.battle_build`) for the slots that have one. *flippers* is each player's
    flipper mask (the game's flipper list: bit 0 its first flipper), the ones a freeze stops (the preset's
    ``flippers``). *anims* are the fighters' animation sheets on the set: ``(side, index, state, picture, frame_w,
    frame_h, columns, frames, fps, loop)`` (:func:`.battle_build.sprite_sheets`). *intros* are the ``(side, index)``
    of the fighters whose intro video the code mode carries (as the clip of :func:`intro_cue`). *sounds* are the
    ``(side, index, "special"|"win", cue)`` of the fighters' own sounds the code mode carries as calls;
    *ally_sounds* the ``(side, index, cue)`` of the allies whose sound it carries (``(side, index)``: the call
    :func:`ally_cue`). PAD-2251: *inserts* are the ``(mask, insert name)`` a shot has by name only
    (:func:`shot_inserts`): an ``insert`` line each ties it to the shot, so the battle lights it. Round 26:
    *end_sounds* are the cues of the end-of-round sounds it carries (:func:`_end_lines`)."""
    cfg = clean(cfg)
    bad = problems(cfg, list(shot_masks))
    if bad:
        raise BattleError(bad[0])
    L = ["# PAD-2078: the split flipper battle (pinball_decryptor/plugins/stern/split_battle.py)",
         "battle on", "title %s" % _words(cfg["title"]), "gfx %s" % gfx]
    if flippers:
        L.append("flippers %d %d" % (int(flippers[0]) & 0xff, int(flippers[1]) & 0xff))
    for k, v in (buttons or {}).items():
        if v:
            L.append("button %s %d" % (k, int(v)))
    L.extend(_number_lines(cfg, cfg, shot_masks))
    L.append("idle %d" % cfg.get("idle", NUMBERS["idle"]))       # PAD-2078 round 6: 0 never
    L.append("size %d" % cfg.get("size", SIZE_DEFAULT))           # round 10: the fighters' size, %
    L.append("card %d" % cfg.get("card", CARD_DEFAULT))           # round 14: seconds a round's card shows
    L.append("end %d" % cfg.get("victory", VICTORY_DEFAULT))       # round 15: seconds the victory screen stays up
    L.append("winwait %d" % cfg.get("win_wait", WIN_WAIT_DEFAULT))       # round 21: seconds the winner glows before it
    L.append("winspeed %d" % cfg.get("win_speed", WIN_SPEED_DEFAULT))    # round 21: its building push's speed, %
    if cfg.get("loading"):                                       # PAD-2200: the loading picture's least seconds
        L.append("loading %d" % cfg.get("loading_secs", LOADING_DEFAULT))
    L.append("outline %s" % dict((k, h) for k, _l, h in OUTLINES)[cfg["outline"]])   # round 16: the text's rim
    if cfg["text_colors"] != "exact":                            # round 23: the colours whose words are drawn lighter
        cols = [f["color"] for side in cfg["fighters"] for f in side] + [a["color"] for s in cfg["allies"] for a in s]
        for c in dict.fromkeys(cols + list(cfg["simple_colors"])):
            if _rgb(word_colour(cfg, c)) != _rgb(c):
                L.append("ink %s %s" % (_rgb(c), _rgb(word_colour(cfg, c))))
    L.extend(_end_lines(cfg, end_sounds))                        # round 26
    L.append("back %d" % int(cfg["text_back"]))
    L.append("small %d" % dict((k, v) for k, _l, v in TEXT_SMALL)[cfg["text_small"]])
    if cfg["simple_on"]:                                         # round 20: one colour a player
        L.append("simple %s %s" % tuple(_rgb(c) for c in cfg["simple_colors"]))
    if cfg["helper_on"]:
        L.extend("helper %d %s" % (k + 1, w) for k, w in enumerate(helper_words(cfg)) if w)
    L.extend(_word_lines(cfg))                                   # PAD-2257: the words for {COLOR} in them
    L.extend(_round_lines(cfg, shot_masks))
    for mask, name in inserts:
        if mask and name:
            L.append("insert 0x%x %s" % (int(mask), _words(name)))
    for k, s in enumerate(cfg["sides"]):
        mask = 0
        for n in s["shots"]:
            mask |= int(shot_masks[n])
        L.append("side %d 0x%x %s" % (k + 1, mask, _words(s["title"])))
    for k, side in enumerate(cfg["fighters"]):
        for i, f in enumerate(side):
            a = f["ability"]
            L.append("fighter %d %s %s %d %d %s %s|%s|%s|%s|%s" % (      # round 16: what its ability does, last
                k + 1, _rgb(f["color"]), a["kind"], a["value"], 1, picture_name(k, i),
                _words(f["name"]), _words(f["sub"]), _words(a["name"]), _words(f["bio"]),
                _words(does_text(a["kind"], a["value"]))))
            if f.get("size", FIGHTER_SIZE_DEFAULT) != FIGHTER_SIZE_DEFAULT:   # round 11: its own size
                L.append("fsize %d %d %d" % (k + 1, i + 1, f["size"]))
            if f.get("power_own"):                       # PAD-2738: its own power bar damage to fill, in tenths
                L.append("fpower %d %d %d" % (k + 1, i + 1, int(round(f["power_fill"] * 10))))
            sp = clean_sprite(f.get("sprite"))           # round 11: how long its special move holds, and its shake
            L.append("special %d %d %d %d" % (k + 1, i + 1, sp["hold"] * 1000, int(sp["shake"]))
                     + (" 1" if sp["front"] else ""))        # PAD-2844: it stands in front of its rival
            if not f.get("picture"):                     # PAD-2169: the app draws its card; the battle writes
                L.append("drawn %d %d" % (k + 1, i + 1))   # the ability on it while BATTLE ABILITIES is On
                if cfg["simple_on"]:                     # round 20: the same card in the simplified colour
                    L.append("spic %d %d %s" % (k + 1, i + 1, simple_picture_name(k, i)))
    for a in anims:
        L.append("anim %d %d %s %s %d %d %d %d %d %d" % (a[0] + 1, a[1] + 1, a[2], a[3], a[4], a[5], a[6], a[7],
                                                        int(round(a[8])), int(bool(a[9]))))
    for k, i in intros:
        L.append("intro %d %d %s" % (k + 1, i + 1, intro_cue(k, i)))
    for k, i, which, cue in sounds:              # round 16: "fsound <side> <fighter> special|win|pick <cue>"
        L.append("fsound %d %d %s %s" % (k + 1, i + 1, which, cue))
    L.append("allies %s" % ("on" if cfg["allies_on"] else "off"))      # round 18
    L.append("tournament %s" % ("on" if cfg["tournament"] else "off"))
    if cfg["tournament"]:            # round 19: the tournament's own numbers, last ("tour <line>"; the runtime reads
        t = tour_of(cfg)             # them into its tournament set)
        L.extend("tour " + x for x in _number_lines(cfg, t, shot_masks, tour=True))
        L.append("tour card %d" % t["card"])
        L.append("tour end %d" % t["victory"])
        L.append("tour winwait %d" % t["win_wait"])
        L.append("roundwin %d" % cfg.get("round_win", ROUND_WIN_DEFAULT))    # PAD-2844: seconds a round's winner shows
        L.append("tour winspeed %d" % t["win_speed"])
        L.extend("tour " + x for x in _round_lines(t, shot_masks))
        for k, side in enumerate(cfg["fighters"]):
            for i, f in enumerate(side):
                L.extend("tour " + x for x in _tour_fighter_lines(k, i, f))
    snd = dict(((int(a[0]), int(a[1])), a[2] if len(a) > 2 else ally_cue(int(a[0]), int(a[1]))) for a in ally_sounds)
    for k, side in enumerate(cfg["allies"]):
        for i, a in enumerate(side):        # "ally <side> <n> <rgb> <kind> <value> <trigger> <tvalue> <uses> <pic|->
            L.append("ally %d %d %s %s %d %s %d %d %s %s %s|%s|%s" % (     # <sound|-> name|does|when"
                k + 1, i + 1, _rgb(a["color"]), a["kind"], a["value"], a["trigger"], a["tvalue"], a["uses"],
                ally_picture_name(k, i) if a["picture"] else "-", snd.get((k, i), "-"),
                _words(a["name"]), _words(ally_does_text(a["kind"], a["value"])),
                _words(when_text(a["trigger"], a["tvalue"]))))
    for a in ally_anims if cfg["allies_on"] else ():     # round 22: as ``anim``, an ally's (side, index, state, ...)
        L.append("aanim %d %d %s %s %d %d %d %d %d %d" % (a[0] + 1, a[1] + 1, a[2], a[3], a[4], a[5], a[6], a[7],
                                                         int(round(a[8])), int(bool(a[9]))))
    for i, p in enumerate(cfg["locations"]):
        L.append("place %s %s" % (place_picture_name(i), _words(p["name"])))
    for key in MUSIC_KEYS:                        # "music round1 <bed>", "music round1@2 <bed>" (music mode 2's)
        if music and music.get(key):
            L.append("music %s %s" % (key, music[key]))
    return "\n".join(L) + "\n"


def _number_lines(cfg, n, shot_masks, tour=False):
    """Round 23: the lines of a set of fight numbers *n* (*cfg* itself, or its tournament's): health, harm and the power
    bar in tenths, how many rounds, each round's health and the shots with a harm of their own. The runtime starts the
    tournament's set (*tour*) as the normal one's, so that one says it has none of these too."""
    L = ["numbers %d %d %d" % tuple(int(round(n[k] * 10)) for k in ("health", "damage", "power_fill")),
         "rounds %d %d" % (n["n_rounds"], n["min_rounds"])]
    if n["health_var"]:
        L.append("healths " + " ".join("%d" % (v * 10) for v in n["round_health"][:n["n_rounds"]]))
    elif tour:
        L.append("healths 0")
    if tour:
        L.append("harm 0 0")
    if n["harm_var"]:
        L.extend("harm 0x%x %d" % (int(shot_masks[s]), int(round(n["shot_harm"][s] * 10)))
                 for s, _who in harm_shots(cfg, n) if s in n["shot_harm"] and s in shot_masks)
    return L


def _tour_fighter_lines(k, i, f):
    """Round 28: the lines of what fighter *i* of side *k* has of its own in the tournament (none: it has nothing)."""
    own, t, at, L = f.get("tour") or {}, fighter_of(f, True), "%d %d" % (k + 1, i + 1), []
    a = t["ability"]
    if "ability" in own or "ability_name" in own:     # "fkind <side> <fighter> <kind> <value> <its name>|<what it does>"
        L.append("fkind %s %s %d %s|%s" % (at, a["kind"], a["value"], _words(a["name"]),
                                           _words(does_text(a["kind"], a["value"]))))
    if "size" in own:
        L.append("fsize %s %d" % (at, t["size"]))
    if "power" in own:                                # 0: the tournament's own number for every fighter
        L.append("fpower %s %d" % (at, int(round(t["power_fill"] * 10)) if t["power_own"] else 0))
    if "hold" in own or "shake" in own or "front" in own:
        L.append("special %s %d %d" % (at, t["sprite"]["hold"] * 1000, int(t["sprite"]["shake"]))
                 + (" %d" % t["sprite"]["front"] if t["sprite"]["front"] or f["sprite"]["front"] else ""))
    return L


def _round_lines(cfg, shot_masks):
    """The ``round``, ``swap`` and ``combo`` lines of a set of fight numbers (the normal battle's, or round 19 the
    tournament's)."""
    L = []
    for k, r in enumerate(cfg["rounds"][:cfg["n_rounds"]]):
        L.append("round %d %d %s %d %d %d %d %d %d 2 %s %s %d %d %s %s %d" % (     # round 7: the 2x group, the 3x
            k + 1, r["seconds"], r["lit"], r["count"], r["every"], r["bonus"], r["balls"], r["add_balls"], r["add_at"],
            r["bonus_look"], r["bonus_move"], r["bonus_every"],
            r["bonus3"], r["bonus3_look"], r["bonus3_move"], r["bonus3_every"])
            + " %d %s %s %d" % (r["bonus4"], r["bonus4_look"], r["bonus4_move"], r["bonus4_every"]))   # round 14: 4x
        if r.get("swap"):                         # round 9: "swap <round> <mask> <seconds> <first player>"
            mask = 0
            for n in r["swap"]:
                mask |= int(shot_masks[n])
            L.append("swap %d 0x%x %d %d" % (k + 1, mask, r["swap_every"], r["swap_first"]))
    L.append(_combo_line(cfg["combo"]))
    return L


def _combo_line(c):
    return "combo %d %d %d %d %d %d %d %d %d" % (int(c["on"]), c["count"], c["first"], c["grow"], c["seconds"],
                                                  c["show"], c["heal"], c["intro"], c["pause"])

# ---- edits from the Play options page -----------------------------------------------------------------------------

#: the picture files the owner may pick (portraits, places) and the music files
PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")
MUSIC_EXTS = (".wav",)           # the sounds pipeline reads WAV
#: a fighter's animation: a picture, an animated picture or a video clip (the video modes' importer reads them all)
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".mpg", ".mpeg")
SPRITE_EXTS = PICTURE_EXTS + (".apng",) + VIDEO_EXTS
#: a fighter's intro video plays at most this long (its sound is a call, cut to this; film_cut.MAX_SECONDS)
INTRO_MAX_S = 30


def set_path(cfg, path, value):
    """*cfg* with one field set: *path* is dotted (``title``, ``rounds.1.seconds``, ``fighters.0.3.ability.kind``,
    ``combo.on``); the result is cleaned. A fighter or place added past the end is a new one (``fighters.1.10``)."""
    out = copy.deepcopy(cfg)
    if str(path).startswith(("shot_harm.", "tour.shot_harm.")):     # round 23: a shot's name may have a dot in it
        pre, _x, shot = str(path).partition("shot_harm.")
        now = dict((tour_of(out) if pre else out)["shot_harm"])
        now.pop(shot, None)
        if value is not None:
            now[shot] = value
        return set_path(cfg, pre + "shot_harm", now)
    keys = [int(k) if k.lstrip("-").isdigit() else k for k in str(path).split(".") if k != ""]
    if not keys:
        raise BattleError("Nothing to set.")
    if keys[0] == "tour":                # round 19: the tournament's own numbers ("tour.health", "tour.rounds.0.seconds")
        if len(keys) == 1:               # "tour" = None: back to the normal battle's numbers
            if value is not None:
                raise BattleError("No such field: %s" % path)
            out["tour_set"] = {}
            return clean(out)
        if keys[1] == "fighters":        # round 28: a fighter's own value in the tournament
            return _set_tour_fighter(out, keys[2:], value)
        if keys[1] not in TOUR_KEYS:
            raise BattleError("No such field: %s" % path)
        if not out.get("tour_set"):      # the first edit starts it as a copy of the normal battle's
            out["tour_set"] = tour_of(out)
        keys[0] = "tour_set"
    if keys[-1] == "health_var" and value:     # round 23: the first tick starts from the one health there was: all of it
        s = out["tour_set"] if keys[0] == "tour_set" else out           # each round of a tournament, a share a round of
        if not s.get("round_health"):                                   # the normal battle, whose rounds add up
            n = s["n_rounds"]
            s["round_health"] = [s["health"]] * n if keys[0] == "tour_set" else [
                max(1, s["health"] // n + (1 if k < s["health"] % n else 0)) for k in range(n)]
    node = out
    for i, k in enumerate(keys[:-1]):
        nxt = keys[i + 1]
        if isinstance(node, list):
            if not isinstance(k, int) or k < 0 or k > len(node):
                raise BattleError("No such field: %s" % path)
            if k == len(node):
                node.append([] if isinstance(nxt, int) else {})
            node = node[k]
        else:
            if k not in node or not isinstance(node[k], (dict, list)):
                node[k] = [] if isinstance(nxt, int) else {}
            node = node[k]
    last = keys[-1]
    if isinstance(node, list):
        if not isinstance(last, int) or last < 0 or last > len(node):
            raise BattleError("No such field: %s" % path)
        if value is None:
            if last < len(node):
                node.pop(last)
        elif last == len(node):
            node.append(value)
        else:
            node[last] = value
    else:
        node[last] = value
    # a fighter whose ability kind changed takes that kind's default value
    if len(keys) == 5 and keys[0] == "fighters" and keys[3:] == ["ability", "kind"] and value in ABILITIES:
        node["value"] = ABILITIES[value][2][2]
    # round 18: an ally's new kind or trigger takes its default number
    if len(keys) == 4 and keys[0] == "allies" and keys[3] == "kind" and value in ALLY_KINDS:
        node["value"] = ALLY_KINDS[value][2][2]
    if len(keys) == 4 and keys[0] == "allies" and keys[3] == "trigger" and value in TRIGGERS:
        node["tvalue"] = (TRIGGERS[value][2] or (0, 0, 0))[2]
    return clean(out)


def move_shot(cfg, name, side):
    """*cfg* with the shot *name* given to player *side* + 1 (0 / 1), or to no one (-1)."""
    out = copy.deepcopy(cfg)
    for k in range(2):
        out["sides"][k]["shots"] = [s for s in out["sides"][k]["shots"] if s != name]
    if side in (0, 1):
        out["sides"][side]["shots"].append(name)
    return clean(out)


def store_file(project, src, stem):
    """Copy the owner's file into the project's ``battle`` folder as *stem* + its extension (any older one with that
    stem goes) and return the name kept in the settings (``battle/<stem><ext>``)."""
    import shutil
    ext = os.path.splitext(src)[1].lower()
    if ext not in SPRITE_EXTS + MUSIC_EXTS + FONT_EXTS:
        raise BattleError("%s is not a picture, a sound or a font file." % os.path.basename(src))
    folder = os.path.join(project, ASSET_DIR)
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        if os.path.splitext(old)[0] == stem:
            os.remove(os.path.join(folder, old))
    shutil.copyfile(src, os.path.join(folder, stem + ext))
    return ASSET_DIR + "/" + stem + ext


# ---- PAD-2078 round 8: the settings in a file, to take to another project ----------------------------------------

#: the file the page saves: a zip of ``battle.json`` and the ``battle/`` files the settings use
FILE_EXT = ".padbattle"
FILE_FORMAT = 1
_FILE_JSON = "battle.json"
_FILE_MAX = 2 * 1024 ** 3                           # all the kept files unpacked; more is not a battle file


def file_refs(cfg):
    """Every kept file the settings name (``battle/f1_1.png``), once each, in order."""
    refs = []
    for side in cfg.get("fighters") or []:
        for f in side:
            refs += [f.get("picture"), f.get("intro"), f.get("sound_special"), f.get("sound_win"), f.get("sound_pick")]
            refs += [(f.get("sprite") or {}).get(k) for k in SPRITE_STATES]
    refs += [x.get("picture") for x in cfg.get("locations") or []]
    for side in cfg.get("allies") or []:                          # round 18
        refs += [a.get(k) for a in side if isinstance(a, dict) for k in ("picture", "stand", "special", "sound")]
    refs += list((cfg.get("music") or {}).values())
    refs.append(cfg.get("loading"))                               # PAD-2200
    refs.append(cfg.get("building"))                              # round 17
    tie = cfg.get("tie") or {}                                    # round 26
    refs += [(cfg.get("tick") or {}).get("file"), (cfg.get("timeup") or {}).get("file"), tie.get("picture")]
    refs += [(cfg.get(k) or {}).get("file") for k in ("tieready", "tieattack")]
    refs += [f for f in ((tie.get(k) or {}).get("font") for k in TIE_TEXTS) if str(f or "").startswith(ASSET_DIR + "/")]
    refs += [v for v in (cfg.get("fonts") or {}).values() if isinstance(v, str) and v.startswith(ASSET_DIR + "/")]
    return list(dict.fromkeys(r for r in refs if isinstance(r, str) and r))


def export_file(project, cfg, dst):
    """Write the battle settings and the files they use to *dst*. Returns (files written, names whose file is gone)."""
    import zipfile
    cfg = clean(cfg)
    body = {"format": FILE_FORMAT, "settings": {k: v for k, v in cfg.items() if k != "on"}}
    done, gone = 0, []
    tmp = dst + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(_FILE_JSON, json.dumps(body, indent=1))
        for rel in file_refs(cfg):
            src = asset_path(project, rel)
            if src:
                z.write(src, rel)
                done += 1
            else:
                gone.append(rel)
    os.replace(tmp, dst)
    return done, gone


def _member_name(name):
    """The kept-file name a zip entry may land on (``battle/<file>`` with a picture, video or sound extension), or ""."""
    parts = name.replace("\\", "/").split("/")
    if len(parts) != 2 or parts[0] != ASSET_DIR or not parts[1] or parts[1].startswith("."):
        return ""
    if os.path.splitext(parts[1])[1].lower() not in SPRITE_EXTS + MUSIC_EXTS + FONT_EXTS:
        return ""
    return ASSET_DIR + "/" + parts[1]


def import_file(project, game, port_text, src):
    """Load a battle file into the project: its settings replace the project's (whether the battle is on stays as it
    is), its files go into the project's ``battle`` folder. Shots the project's game doesn't have are dropped (a player
    left with none gets the game's own). Returns {"files", "shots_dropped", "gone"}."""
    import zipfile
    base = load(project, game, port_text)
    if base is None:
        raise BattleError("This game has no Split Flipper Battle.")
    try:
        z = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError):
        raise BattleError("%s is not a battle settings file." % os.path.basename(src))
    with z:
        try:
            body = json.loads(z.read(_FILE_JSON).decode("utf-8"))
        except (KeyError, ValueError, UnicodeDecodeError):
            raise BattleError("%s is not a battle settings file." % os.path.basename(src))
        got = body.get("settings") if isinstance(body, dict) else None
        if not isinstance(got, dict) or not isinstance(body.get("format"), int) or body["format"] > FILE_FORMAT:
            raise BattleError("%s is not a battle settings file this version can read." % os.path.basename(src))
        members = {}
        for info in z.infolist():
            rel = _member_name(info.filename)
            if rel and not info.is_dir():
                members[rel] = info
        if sum(i.file_size for i in members.values()) > _FILE_MAX:
            raise BattleError("%s is too big to be a battle settings file." % os.path.basename(src))
        cfg = clean(dict(got, on=base["on"]))
        wanted = [r for r in file_refs(cfg) if r in members]
        if wanted:
            folder = os.path.join(project, ASSET_DIR)
            os.makedirs(folder, exist_ok=True)
            for rel in wanted:
                out = os.path.join(folder, rel.split("/", 1)[1])
                with z.open(members[rel]) as fi, open(out + ".part", "wb") as fo:
                    while True:
                        chunk = fi.read(1 << 20)
                        if not chunk:
                            break
                        fo.write(chunk)
                os.replace(out + ".part", out)
    gone = [r for r in file_refs(cfg) if not asset_path(project, r)]
    if gone:                                        # a file neither in the battle file nor in this project: unset it
        cfg = _unset_files(cfg, set(gone))
    have = [n for n, _x in port_shot_places(port_text)] if port_text else None
    dropped = []
    if have is not None:
        dflt = default_sides(port_text)
        for k in range(2):
            keep = [x for x in cfg["sides"][k]["shots"] if x in have]
            dropped += [x for x in cfg["sides"][k]["shots"] if x not in have]
            cfg["sides"][k]["shots"] = keep or [x for x in dflt[k] if x not in cfg["sides"][1 - k]["shots"]]
        sets = [s for s in (cfg, cfg.get("tour_set")) if s]
        for s in sets:                              # round 23: a shot's own harm goes with it
            s["shot_harm"] = {x: v for x, v in s["shot_harm"].items() if x in have}
        for r in [x for s in sets for x in s["rounds"]]:                    # round 9: a round's swap shots this game lacks are left out
            dropped += [x for x in r["swap"] if x not in have and x not in dropped]
            r["swap"] = [x for x in r["swap"] if x in have]
    save(project, cfg)
    return {"files": len(wanted), "shots_dropped": dropped, "gone": gone}


def _unset_files(cfg, gone):
    def fix(v):
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fix(x) for x in v]
        return "" if isinstance(v, str) and v in gone else v
    out = fix(cfg)
    out["music"] = {k: v for k, v in out["music"].items() if v}
    return out


def asset_path(project, rel):
    """The full path of a kept file (``battle/f1_1.png``), or "" when it is gone."""
    if not rel:
        return ""
    p = os.path.join(project, *rel.split("/"))
    return p if os.path.isfile(p) else ""


def page_state(project, game, port_text):
    """What the Play options page shows: whether the battle is offered, its settings, what is wrong with them, and the
    lists its pickers offer."""
    cfg = load(project, game, port_text)
    if cfg is None:
        return {"offered": False}
    names = [n for n, _x in port_shot_places(port_text)] if port_text else []
    return {
        "offered": True, "on": cfg["on"], "cfg": cfg,
        "tour": tour_of(cfg), "tour_own": bool(cfg.get("tour_set")),       # round 19: the tournament's numbers
        "tour_fighters": [[fighter_of(f, True) for f in side] for side in cfg["fighters"]],     # round 28
        "problems": problems(cfg, names or None), "warnings": warnings(cfg),
        "rounds_max": ROUNDS_MAX, "harm_shots": harm_shots(cfg), "tour_harm_shots": harm_shots(cfg, tour_of(cfg)),
        "health_min": HEALTH[0], "health_max": HEALTH[1], "harm_min": HARM[0], "harm_max": HARM[1],     # round 23
        "fill_min": POWER_FILL[0], "fill_max": POWER_FILL[1],
        "text_colors": [{"value": k, "label": n} for k, n in TEXT_COLORS],
        "text_smalls": [{"value": k, "label": n} for k, n, _v in TEXT_SMALL],
        "shots": [n for n in names if not _NOT_PICKED.search(n)],
        "one_colour": [n for n in one_colour_shots(port_text) if not _NOT_PICKED.search(n)] if port_text else [],
        "abilities": [{"key": k, "label": v[0], "unit": v[1], "lo": v[2][0], "hi": v[2][1], "does": v[3]}
                      for k, v in ABILITIES.items()],
        "ally_kinds": [{"key": k, "label": v[0], "unit": v[1], "lo": v[2][0], "hi": v[2][1], "does": v[3]}
                       for k, v in ALLY_KINDS.items()],                         # round 18
        "triggers": [{"key": k, "label": v[0], "unit": v[1], "lo": (v[2] or (0, 0))[0], "hi": (v[2] or (0, 0))[1],
                      "when": v[3]} for k, v in TRIGGERS.items()],
        "max_allies": MAX_ALLIES, "uses_min": ALLY_USES[0], "uses_max": ALLY_USES[1],
        "lit_kinds": [{"value": "all", "label": "All lit"}, {"value": "rotate", "label": "A few, moving on"},
                      {"value": "random", "label": "A few at random"}],
        "music_slots": [{"key": k, "label": MUSIC_LABELS[k], "tip": MUSIC_TIPS.get(k, ""), "file": cfg["music"].get(k, ""),
                         "files": {str(m): cfg["music"].get(music_key(k, m), "") for m in range(1, MUSIC_MODES_MAX + 1)}}
                        for k in music_slots_of(cfg)],
        "music_modes": _music_mode_names(project),
        "bonus_looks": [{"value": k, "label": LOOK_LABELS[k]} for k in BONUS_LOOKS],
        "bonus_moves": [{"value": "stay", "label": "Stay put"}, {"value": "hit", "label": "Move when hit"},
                        {"value": "time", "label": "Move in time"}, {"value": "both", "label": "Both"}],
        "idle_max": IDLE_MAX, "idle_step": IDLE_STEP,
        "size_min": SIZE[0], "size_max": SIZE[1],
        "card_min": CARD[0], "card_max": CARD[1],
        "victory_min": VICTORY[0], "victory_max": VICTORY[1],
        "win_wait_min": WIN_WAIT[0], "win_wait_max": WIN_WAIT[1],
        "round_win_min": ROUND_WIN[0], "round_win_max": ROUND_WIN[1], "boost_max": END_BOOST[1],
        "win_speed_min": WIN_SPEED[0], "win_speed_max": WIN_SPEED[1],
        "loading_min": LOADING[0], "loading_max": LOADING[1],
        "colour_presets": [{"value": c, "label": n} for c, n in PRESET_COLOURS],
        "outlines": [{"value": k, "label": n} for k, n, _h in OUTLINES],
        "helper_max": HELPER_MAX,                                              # round 20
        "color_token": COLOR_TOKEN, "color_word_max": COLOR_WORD_MAX,          # PAD-2257: and each blank word's name
        "color_names": [[colour_name(f["color"]) for f in side] for side in cfg["fighters"]],
        "simple_names": [colour_name(c) for c in cfg["simple_colors"]],
        "tick_sounds": [{"value": k, "label": n} for k, n in TICK_SOUNDS],     # round 26
        "timeup_sounds": [{"value": k, "label": n} for k, n in TIMEUP_SOUNDS],
        "tieready_sounds": [{"value": k, "label": n} for k, n in TIE_READY_SOUNDS],
        "tieattack_sounds": [{"value": k, "label": n} for k, n in TIE_ATTACK_SOUNDS],
        "tick_min": TICK_SECS[0], "tick_max": TICK_SECS[1], "timer_min": TIMER_SECS[0], "timer_max": TIMER_SECS[1],
        "tie_texts": [{"key": k, "label": v[0], "max": TIE_WORDS_MAX[k]} for k, v in TIE_TEXTS.items()],
        "tie_wait_min": TIE_WAIT[0], "tie_wait_max": TIE_WAIT[1], "tie_secs_min": TIE_SECS[0], "tie_secs_max": TIE_SECS[1],
        "font_parts": [{"key": k, "label": n} for k, n in FONT_PARTS],
        "font_faces": [{"value": k, "label": n} for k, n, _p in FONT_FACES if k == "standard" or face_file(k)]
                      + [{"value": v, "label": "%s (not on this computer: Standard is used)" % dict(
                          (k, n) for k, n, _p in FONT_FACES)[v]}
                         for v in dict.fromkeys(list(cfg["fonts"].values()) + [cfg["tie"][k]["font"] for k in TIE_TEXTS])
                         if v in _FACE_KEYS and v != "standard"
                         and not face_file(v)],
        "fsize_min": FIGHTER_SIZE[0], "fsize_max": FIGHTER_SIZE[1],
        "hold_min": SPECIAL_HOLD[0], "hold_max": SPECIAL_HOLD[1],
        "zoom_min": FRAME_ZOOM[0], "zoom_max": FRAME_ZOOM[1],
        "max_fighters": MAX_FIGHTERS, "max_places": MAX_LOCATIONS, "bonus_max": BONUS_MAX,
        "swap_min": SWAP_EVERY[0], "swap_max": SWAP_EVERY[1],
    }


def _music_mode_names(project):
    """Round 6: the music modes the Music section offers (1..MUSIC_MODES_MAX), named as the card's music modes are."""
    names = []
    try:
        from . import sound_modes as _SM
        names = list(_SM.load(project).names or [])
    except Exception:                                   # noqa: BLE001 - unreadable: numbers only
        names = []
    out = []
    for m in range(1, MUSIC_MODES_MAX + 1):
        n = names[m - 1] if m - 1 < len(names) and names[m - 1] else ""
        out.append({"value": str(m), "label": "%d: %s" % (m, n) if n else "Music mode %d" % m})
    return out
