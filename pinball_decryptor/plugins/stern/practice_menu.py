"""The PRACTICE folders on the start menu (Simon, 2026-12-13).

Simon: "Practice Mode should be a seperate "root" item as it is with the selection method as it is. I want (mainly
placeholders for now): Basic Training > Target Practice, Scoops and Loops / Flipper Training > FLIPPER SKILLS 1,
FLIPPER SKILLS 2, FLIPPER .....N / Function Training > BATTLE SELECT, Multiball 1, Multiball 2, Multiball ...N".
His answers: FLIPPER SKILLS 1 is the folder of Flipper Techniques' lengths, BATTLE SELECT and the MULTIBALL entries
are placeholders, and GAME MODES stays. Simon (2026-12-13): "Start always starts a normal game": Start on a folder or a
placeholder begins the game's plain game.

The menu has three styles (:data:`STYLES`; Simon, 2026-12-14: "we will offer three systems: The current flicking text
list and the only option is hold both flippers to go back / The current flicking text list with hold both flippers to
go back and a "back" selection / The new list mode which will always have both methods automatically"): ``step``, one
entry at a time on the game's own start menu screen; ``back``, the same with a BACK step at the end of every level;
and ``list``, an open folder drawn by PAD as a scrolling list with a BACK row. In every style the steps go round at
either end ("Sub menu items should always cycle ... no option for changing that") and holding both flipper buttons
for a second goes back a level - at the top, back to the start menu's own entries. The List's own setting: ``top``
(the folders as steps beside STANDARD, or ``one`` PRACTICE step that opens a list of them).

The project keeps its layout in the sidecar under :data:`STAGED_KEY` as ``{"tree": [node, ...], "style", "top"}``
(no entry: the
plain menu, GAME MODES and FLIPPER TECHNIQUES as before). A node is ``{"name", "kind", "items"}``:

- ``folder``: a folder of its ``items``;
- ``hold``: an entry that is shown and does nothing yet (a placeholder);
- ``flipper``: the folder Flipper Techniques' lengths go in (10 / 5 / 1 MINUTES), when it is on the card;
- ``modes``: the folder the game's own modes go in (Practice Mode's GAME MODES).

The Write turns it into ``modeselect.cfg`` lines (:func:`arrange`): ``start`` (the Start button), ``hold
PATH|NAME``, ``ftq_folder PATH`` before the ``ftq_time`` lines and ``modes_folder PATH`` before the ``mode`` lines,
in the tree's order (pad_mode_runtime.c ``msel_arm``: the menu lists entries in the order the file names them). A
folder path is its folders' names joined by ``/``; the start menu shows PRACTICE before the top folder's name.

Simon (2026-12-17: "I think we have to create this lot from scratch and replace the Stern system"): PAD draws the WHOLE
start menu (``takeover`` on the card). The tree is the start menu itself: its top level is the menu's top level, and
the game's own STANDARD, COMPETITION and CHALLENGE are entries of the tree that play those games (kind ``coop``, game
``own`` / ``comp`` / ``chal<n>``), placed anywhere like any other entry. A layout kept before this (no ``"v": 2``) is
read as it showed on the machine - the game's own entries where ``own_order`` / ``ours_pos`` had them, the hidden ones
in Not used, PAD's folders as one block - and kept that way from its first change (:func:`takeover_tree`).
"""

STAGED_KEY = "practice_menu"
#: the runtime's room: a folder path (FRAME_PATH_MAX 64) and an entry's name (own_challenge name[40])
PATH_MAX = 63
NAME_MAX = 32
#: Simon (2026-12-14: "User MAY want help text on each item. This needs to be displayed in a nice way - perhaps under
#: the menu list in it's own box"): a folder's or entry's help line, shown under the List's rows (two lines on the
#: machine, pad_mode_runtime.c flist_show)
HELP_MAX = 90
#: the start menu's own entries the runtime can hold (N_OWN_CHALLENGE)
ENTRIES_MAX = 96
KINDS = ("folder", "hold", "flipper", "modes", "coop", "pmode", "mode", "time", "timed")   # timed: PAD-2778's TIMED GAME
#: Simon (2026-12-20: "no folder is "special" ... We MUST be able to recreate all this from scratch in ANY way we want
#: ... Any "final outcome" must be movable to just about any location"): each of the game's own modes (``mode``, its
#: game name in ``orig``) and each Flipper Techniques length (``time``, its ``minutes``) is an entry of its own, placed
#: anywhere like any other. The folders PAD filled whole before (``modes`` GAME MODES, ``flipper`` FLIPPER TECHNIQUES)
#: are read once as ordinary folders of those entries (:func:`expand`); a mode or length the map has no place for yet
#: lands in a GAME MODES / FLIPPER TECHNIQUES folder at the end of the top level, as the card always put them
ENTRY_KINDS = ("hold", "coop", "pmode", "mode", "time", "timed")
#: the room for a mode's, a length's and a mode's own challenge's name (pad_mode_runtime.c own_challenge name[40])
ENTRY_NAME_MAX = 39
#: Simon (2026-12-18: "make sure that any future play types that would need a start menu item - get one"): ``pmode``
#: is a mode of the project that adds a challenge of its own to the start menu (Modes tab, PAD-615 / PAD-1715) - the
#: card adds it itself; the map shows it and places it (card line ``place <folder path>|<name>``)
#: Simon (2026-12-15: "expose "coop play" fully for editing - please check that we can duplicate its current functions
#: and then edit them as needed"): a co-op entry plays one of co-op's games at a style - the runtime's kind numbers
#: (pad_mode_runtime.c team_kind_name) and styles (0: the version the service menu has as its default)
COOP_GAMES = (("coop", 1, "Co-op"), ("standard", 2, "Enhanced Standard"), ("2v2", 4, "Teams 2 vs 2"),
              ("2v1", 3, "Teams 2 vs 1"), ("3v1", 5, "Teams 3 vs 1"))
COOP_STYLES = (("default", 0, "Default version"), ("normal", 1, "Normal"), ("characters", 2, "Characters"),
               ("enhanced", 3, "Enhanced"))
#: ... and an entry of co-op or a team game that opens its versions as soon as the card has some to pick (``ask``, "Ask at
#: ball 1" before 2026-12-24): :func:`versions_for_asked` makes it a folder of them; until then it is the default version
ASK = "ask"
STYLE_NO = dict([(st, n) for st, n, _l in COOP_STYLES] + [(ASK, 0)])
#: co-op's own entries on the start menu: shown, or hidden (the practice menu's co-op entries stand in for them)
COOP_OWN = ("shown", "off")
#: Simon (2026-12-15: "COOP was implemented before Practice"): a top-level folder's own big word over its name on the
#: start menu (none: the menu's group word, PRACTICE) - pad_mode_runtime.c fcaption
CAPTION_MAX = 16
#: Simon (2026-12-15: "it is important that we can add helper text to any of the different styles we have where there
#: currently is none"): the hint line's room - a Step screen shows an entry's or folder's help line there, cut to it
#: (pad_mode_runtime.c FRAME_HELP_HINT), and co-op's own entries' hints (``coophint``) are as long at most
HINT_ROOM = 42
#: Simon (2026-12-15: "Now do stage 2, the machine menus"): the game's own start menu entries, as the card names them
#: (pad_mode_runtime.c own_menu_index reads each one's game-mode index from the game's port)
OWN_ENTRIES = ("STANDARD", "COMPETITION", "CHALLENGE")


def own_shown(opts=None):
    """The game's own entries the start menu shows, in the owner's order (``own_order``, the rest where they were),
    without the hidden ones (``own_hide``)."""
    o = clean_options(opts)
    order = [e for e in o["own_order"] if e not in o["own_hide"]]
    return order + [e for e in OWN_ENTRIES if e not in order and e not in o["own_hide"]]


def has_coop_games(tree):
    """Whether *tree* (the map) holds a co-op game anywhere (one of co-op's own games, not the game's own STANDARD or a
    challenge of its own - :data:`OWN_GAMES`)."""
    keys = [g for g, _n, _l in COOP_GAMES]
    return any(n.get("kind") == "coop" and n.get("game", "coop") in keys for _p, n in _walk(clean(tree or [])))


#: Simon (2026-12-16: "Yes, do them" - STANDARD and CHALLENGE as ordinary folders): an entry that plays one of the game's
#: own games - its STANDARD (``own``) or its challenge n (``chal<n>``, the port's comp_menu_challenge_<n>) - at a style;
#: on the card ``coopgame`` kind 7 / 8 + n (pad_mode_runtime.c FRAME_GAME_KIND)
OWN_GAMES = ("own",) + tuple("chal%d" % n for n in range(8)) + ("comp",)
#: Simon (2026-12-17): an entry that plays the game's own COMPETITION (``comp``) - the card's coopgame kind 16
#: (pad_mode_runtime.c FRAME_COMP_KIND)
COMP_KIND = 16
#: the layout's version once PAD draws the whole start menu (:func:`takeover_tree`)
LAYOUT_V = 2
#: how many of the game's own entries may come before our folders on the start menu (``ours_pos``)
OURS_POS_MAX = 8


def game_kind_no(game):
    """The card's kind number of an entry's game (pad_mode_runtime.c coopgame): co-op's 1-5, the game's STANDARD 7, its
    challenge n 8 + n."""
    if game == "own":
        return 7
    if game == "comp":
        return COMP_KIND
    if game in OWN_GAMES:
        return 8 + int(game[4:])
    return dict((g, n) for g, n, _l in COOP_GAMES)[game]
FILLED_KINDS = ("flipper", "modes")                 # the folders PAD fills
#: Simon (2026-12-13): the menu's style and the List's setting, each with its default first. Simon (2026-12-14): Step
#: through with BACK (``back``) beside them; no setting for the ends any more (they always go round)
STYLES = ("step", "back", "list")
TOPS = ("steps", "one")
#: Simon (2026-12-14: "let the modder choose the controls. Expose start and action buttons, return methods, how long to
#: hold the flippers for to go back, both flipper held, one held - make sure they can't conflict"): which hold goes
#: back (both flippers, one of them, or none), how long, and whether Action on an entry plays it (Start always plays:
#: the game hears Start in a way PAD can't keep from it - emulator, 2026-12-14). A menu always keeps a way back: Step
#: through has no BACK step, so it can't drop the hold (:func:`clean_options` puts both flippers back)
HOLDS = ("both", "left", "right", "action", "none")   # (Action held: Simon, 2026-12-19)
#: Simon (2026-12-14: "expose this in PAD - max being full width (100%) x and y. Minimum - something appropriate. Also
#: let user choose list length with mins and max"): the List's width in percent of the screen and its rows (11 rows and
#: the help box fill the screen's height - pad_mode_runtime.c FLIST_ROWS_MAX)
WIDTHS = tuple(range(50, 101, 5))
WIDTH_DEFAULT = 75
ROWS_MIN, ROWS_MAX = 3, 16
#: Simon (2026-12-14: "Do you think we should let fonts scale? (within min/max amounts)" - "Yes, add text size"): the
#: List's text size in percent; its rows grow with it, so fewer fit the screen (:func:`rows_fit`)
TEXTS = (80, 90, 100, 110, 120, 130)
#: Simon (2026-12-19: "The list menu is fab but it dims the background too much so we can't see the timers anymore ...
#: Potentially we could allow all three with a check box and sliders"): how dark the start menu goes behind the List
#: (percent, 0 = not at all), how solid the List's panel is (percent, 100 = as solid as it was), and the start menu's
#: countdown shown in the List's heading (pad_mode_runtime.c list_dim / list_see / list_timer)
DIMS = tuple(range(0, 101, 10))
DIM_DEFAULT = 60
SEES = tuple(range(30, 101, 10))
SEE_DEFAULT = 100
#: Simon (2026-12-19): how solid the hold bar's background is, percent (0: none)
TRACKS = tuple(range(0, 101, 10))


def rows_fit(text=100):
    """The most rows the List can show at text size *text* with its help box, as pad_mode_runtime.c flist_rows_fit
    works it out: the screen's 768 less the heading, the arrows' room, the help box and the footer, in rows."""
    t = text / 100.0
    room = 768 - 60 * t - 54 * t - (76 * t + 8 * t) - 50 * t
    return max(ROWS_MIN, min(ROWS_MAX, int(room / (44 * t))))
HOLD_MS = (500, 1000, 1500, 2000, 2500, 3000)
#: Simon (2026-12-24, with Nathan Hestley: "the start button should be reserved for starting games and adding players"):
#: what Action does on an entry - ``pick`` chooses it (inside a folder; Start then begins it), ``start`` begins it as
#: Start does. A layout kept before has "play" or "none" here, whether or not its owner ever set it: the default now
ACTION_ENTRY = ("pick", "start")
#: Simon (2026-12-14: "enable the modder to be able to choose colours for this in PAD"): the List's colours, the
#: runtime's names (pad_mode_runtime.c flist_color_names) and defaults, with the page's words
COLORS = (("panel", "#10141e", "Panel"), ("strip", "#1c2233", "Heading and footer"),
          ("accent", "#ffc828", "Heading, folders and arrows"), ("text", "#d8dce8", "Row text"),
          ("pick", "#1c46c8", "Picked row"), ("back", "#ff9a3c", "BACK row"), ("backpick", "#b4321e", "BACK row picked"),
          ("hold", "#6c7284", "Not set up yet"), ("helpbox", "#182030", "Help box"),
          # Simon (2026-12-19: "allow the user to change colours - as it stands it is perfect for Godzilla but may not
          # be for other games"): the bar while the hold to go back is down, and once it went back
          ("bar", "#ffc828", "Hold bar"), ("bardone", "#3cd250", "Hold bar, gone back"),
          # Simon (2026-12-19: "change the hold bar progress back from nothing to any colour and transparency level"):
          # its background, a shade lighter than the strip (how solid: options "track")
          ("bartrack", "#444a5b", "Hold bar background"))
COLOR_KEYS = tuple(k for k, _d, _w in COLORS)
#: Simon (2026-12-18: "Allow the user to select from a pallete of colours for the whole menu - grey, red, green, yellow
#: and so on"): ready-made sets of the List's colours, in COLORS' order (panel, strip, accent, text, pick, back,
#: backpick, hold, helpbox, bar, bardone, bartrack). Picking one sets every colour; each can still be changed after. Simon
#: (2026-12-19: "the progress bar by default ... should be as you did it - yellow, the confirmation is a green flash"):
#: every scheme keeps the bar yellow and its gone back green.
SCHEMES = (
    ("blue", "Blue and yellow (PAD's own)", tuple(d for _k, d, _w in COLORS)),
    ("grey", "Gray scale", ("#141414", "#262626", "#d0d0d0", "#e0e0e0", "#5a5a5a", "#ffffff", "#404040", "#707070", "#1e1e1e", "#ffc828", "#3cd250", "#4e4e4e")),
    ("red", "Red", ("#1a0c0c", "#2e1414", "#ff5a4a", "#f0dcdc", "#b4231e", "#ffb03c", "#8c5a14", "#806464", "#261212", "#ffc828", "#3cd250", "#563c3c")),
    ("orange", "Orange", ("#1a1008", "#2e1c0e", "#ffa03c", "#f0e4d8", "#c8601c", "#ffd23c", "#8c3c14", "#80705e", "#261808", "#ffc828", "#3cd250", "#564436")),
    ("yellow", "Yellow", ("#1a1808", "#2e2a10", "#ffd83c", "#f0ecd8", "#a08414", "#ff9a3c", "#b4321e", "#7a7660", "#262210", "#ffc828", "#3cd250", "#565238")),
    ("green", "Green", ("#0c1a10", "#142e1c", "#5ae67a", "#dcf0e0", "#1e8c3c", "#ff9a3c", "#b4321e", "#647a6a", "#12261a", "#ffc828", "#3cd250", "#3c5644")),
    # Simon (2026-12-18): "Godzilla would probably be Green red or Grey scale for the 70th edition"
    ("greenred", "Green and red", ("#0c1a10", "#142e1c", "#5ae67a", "#dcf0e0", "#b4231e", "#ff5a4a", "#8c1414", "#647a6a", "#12261a", "#ffc828", "#3cd250", "#3c5644")),
    ("teal", "Teal", ("#08181a", "#0e2a2e", "#3cdcd2", "#d8eef0", "#1c8c8c", "#ff9a3c", "#b4321e", "#5e7a7c", "#0e2226", "#ffc828", "#3cd250", "#365256")),
    ("purple", "Purple", ("#140c1e", "#241634", "#c08cff", "#e6dcf0", "#6a2ec8", "#ff9a3c", "#b4321e", "#746a84", "#1e1430", "#ffc828", "#3cd250", "#4c3e5c")),
)


import json  # noqa: E402 - the own schemes' store (below)
import os  # noqa: E402
import re  # noqa: E402

#: Simon (2026-12-18: "Let the player add their own colour schemes with save and load options"): schemes the user named
#: and kept, beside PAD's settings so every project offers them (PAD_START_MENU_SCHEMES for the tests), and the kind
#: of a scheme saved to a file to share
SCHEME_FILE_KIND = "pad-start-menu-colors"
SCHEME_NAME_MAX = 30
OWN_SCHEME = "own:"


def schemes_path():
    forced = os.environ.get("PAD_START_MENU_SCHEMES")
    if forced:
        return forced
    from ...core import config
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "start_menu_schemes.json")


def _scheme_name(name):
    return " ".join(str(name or "").split())[:SCHEME_NAME_MAX]


def _full_colors(colors):
    """Every List colour of *colors* (PAD's own where it has none, or a bad value), or None if it is not a dict."""
    if not isinstance(colors, dict):
        return None
    out = {}
    for k, d, _w in COLORS:
        v = str(colors.get(k, "")).lower()
        out[k] = v if re.fullmatch(r"#[0-9a-f]{6}", v) else d
    return out


def own_schemes():
    """The user's own schemes: [[key, name, {colour: value}]] (key "own:<name>"), in the order they were made."""
    try:
        with open(schemes_path(), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return []
    out, seen = [], set()
    for x in raw if isinstance(raw, list) else []:
        name = _scheme_name(x.get("name")) if isinstance(x, dict) else ""
        cols = _full_colors(x.get("colors")) if isinstance(x, dict) else None
        if name and cols and name.lower() not in seen:
            seen.add(name.lower())
            out.append([OWN_SCHEME + name, name, cols])
    return out


def _write_own(rows):
    path = schemes_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump([{"name": n, "colors": c} for _k, n, c in rows], f, indent=1)
    os.replace(tmp, path)


def save_own_scheme(name, colors):
    """Keep *colors* as the user's scheme *name* (one of that name already: replaced). Returns its key, or None."""
    name, cols = _scheme_name(name), _full_colors(colors)
    if not name or cols is None or name.lower() in {label.lower() for _k, label, _c in SCHEMES}:
        return None
    rows = [r for r in own_schemes() if r[1].lower() != name.lower()] + [[OWN_SCHEME + name, name, cols]]
    _write_own(rows)
    return OWN_SCHEME + name


def remove_own_scheme(key):
    rows = own_schemes()
    keep = [r for r in rows if r[0] != key]
    if len(keep) == len(rows):
        return False
    _write_own(keep)
    return True


def scheme_file(name, colors):
    """A scheme as saved to a file."""
    return {"kind": SCHEME_FILE_KIND, "version": 1, "name": _scheme_name(name) or "My colors",
            "colors": _full_colors(colors or {})}


def read_scheme_file(data):
    """(name, colors) from a scheme file's contents, or None when it is not one."""
    if not isinstance(data, dict) or data.get("kind") != SCHEME_FILE_KIND:
        return None
    cols = _full_colors(data.get("colors"))
    name = _scheme_name(data.get("name")) or "My colors"
    return (name, cols) if cols else None


def all_schemes():
    """PAD's schemes then the user's own, as the page lists them: [[key, name, {colour: value}, own]]."""
    return ([[k, label, dict(zip(COLOR_KEYS, cols)), False] for k, label, cols in SCHEMES]
            + [[k, n, c, True] for k, n, c in own_schemes()])


def scheme_colors(key):
    """The List's colours of scheme *key*, as options ``colors`` holds them (PAD's own left out), or None."""
    for k, _label, cols in SCHEMES:
        if k == key:
            return {c: v for (c, d, _w), v in zip(COLORS, cols) if v != d}
    return None
#: the List's rows and the folder ``top`` ``one`` puts every folder in (its name is never shown on the list)
LIST_ROWS = 10

#: Simon (2026-12-14: "this is all editable in the service menu preview"): the start menu's words PAD writes, each
#: ``(key, PAD's words, most characters)``, the owner's kept in the options' ``words`` and written as ``word
#: <key>|<text>`` lines (pad_mode_runtime.c pw_words). A help line of the owner's is the whole line (PAD's adds the
#: hold's words to its own).
WORDS = (("group", "PRACTICE", 16), ("back", "BACK", 16),
         ("hint_open", "USE FLIPPERS TO CHANGE / ACTION TO OPEN", 40),
         ("hint_back", "USE FLIPPERS TO CHANGE / ACTION TO GO BACK", 42),
         ("hint_hold", "USE FLIPPERS TO CHANGE / NOT SET UP YET", 40),
         ("help_entry", "FLIPPERS: UP / DOWN   START: PLAY", 60),
         ("help_folder", "FLIPPERS: UP / DOWN   ACTION: OPEN   START: PLAY", 60),
         ("help_hold", "FLIPPERS: UP / DOWN   NOT SET UP YET", 60),
         ("help_back", "FLIPPERS: UP / DOWN   ACTION: BACK", 60),
         # Simon (2026-12-15: helper text per folder): the hint on an entry that plays - none = the game's own line
         ("hint_play", "", 42),
         # Simon (2026-12-23): what a closed folder's line takes turns with, where the folder's text swaps (``alt``)
         ("alt_open", "PRESS ACTION", 32),
         # Simon (2026-12-24): a folder whose entry Action chose, back on the start menu
         ("hint_picked", "START TO PLAY / ACTION TO CHANGE", 42))
WORD_KEYS = tuple(k for k, _w, _n in WORDS)
#: Simon (2026-12-15: "We also need the helper text ... This also needs to be editable and per folder"): the words a
#: folder may have of its own (``fword <folder path>|<key>|<text>``); a folder with none uses its parent's, the top the
#: menu's own (``word``)
FOLDER_WORD_KEYS = ("hint_open", "hint_play", "hint_hold", "hint_back", "help_entry", "help_folder", "help_hold",
                    "help_back", "alt_open", "hint_picked")
#: Simon (2026-12-15: "how would we implement a cycle on any menu - max three phrases", "set a cycle time 1-5
#: seconds"): an entry's or folder's name line swaps between its name and up to two more phrases, each shown SWAP seconds
PHRASES_MAX = 2                                     # more phrases after the name
SWAPS = tuple(range(2, 11))                   # Simon (2026-12-15): "a min of 2 secs, max 10 ... PER PHRASE"
SWAP_DEFAULT = 2
#: Simon (2026-12-15: "The gap of "nothing" between phrases when they change should be the same - say 0.5 secs. The
#: only timer we need is one for each phrase which tells it how long to display for"): each phrase its own seconds
#: (:data:`SWAPS`), the name line blank for PHRASE_GAP_MS between them (pad_mode_runtime.c phrase_now)
PHRASE_GAP_MS = 500


def word_of(text, most):
    """The owner's words for the screen: capitals, printable, one space between words kept as typed (the help lines
    space their parts), no |, at most *most* characters."""
    text = "".join(c if 32 <= ord(c) < 127 and c != "|" else " " for c in str(text or "")).upper()
    return text.strip()[:most]
ROOT_NAME = "PRACTICE MENU"


def _n(name, kind, items=None, help_text=""):
    node = {"name": name, "kind": kind, "items": list(items or [])}
    if help_text:
        node["help"] = help_text
    return node


#: the plain menu, as before any layout: the runtime's own folders (for the page's drawing)
PLAIN = [_n("GAME MODES", "modes"), _n("FLIPPER TECHNIQUES", "flipper")]


def name_of(text):
    """A folder's or entry's name as the screen shows it: capitals, one space between words, no / or |, at most
    :data:`NAME_MAX` characters."""
    text = str(text or "").replace("/", " ").replace("|", " ")
    return " ".join(text.split()).upper()[:NAME_MAX]


def long_name_of(text):
    """A game mode's or a length's name as the machine keeps it: as :func:`name_of`, at most :data:`ENTRY_NAME_MAX`."""
    text = str(text or "").replace("/", " ").replace("|", " ")
    return " ".join(text.split()).upper()[:ENTRY_NAME_MAX]


def pmode_name(text):
    """A mode's own challenge's name as the card matches it (pad_mode_runtime.c challenge_words: capitals, at most 39
    characters, its spacing kept). Simon (2026-12-20): cut to 32 with its spaces closed up, a longer name never matched
    the mode's and the map's place for it stood empty."""
    text = "".join(c if 32 <= ord(c) < 127 else " " for c in str(text or "")).strip()
    return text.upper()[:ENTRY_NAME_MAX]


def _minutes_words(m):
    """A length's own name: 10 MINUTES, 1 MINUTE (pad_mode_runtime.c ftq_time)."""
    return "%d MINUTE%s" % (m, "" if m == 1 else "S")


def help_of(text):
    """A help line as the machine shows it: printable letters only, one space between words, at most :data:`HELP_MAX`
    characters (no | - it ends the card file's line)."""
    text = "".join(c if 32 <= ord(c) < 127 and c != "|" else " " for c in str(text or ""))
    return " ".join(text.split())[:HELP_MAX]


#: Simon (2026-12-18: "the first option IS the actual name of the item ... The remaining items ARE help text"): an
#: entry's or folder's help is its two help lines - on a Step screen its name line swaps with them, in a List they fill
#: the help box (a folder's the list's heading box). Each as long as the machine keeps one (pad_mode_runtime.c
#: phrases[].p, 39)
LINE_MAX = 39


def line_of(text):
    """A help line as the machine keeps it: capitals, one space between words, no / or |, at most :data:`LINE_MAX`."""
    text = str(text or "").replace("/", " ").replace("|", " ")
    text = "".join(c if 32 <= ord(c) < 127 else " " for c in text)
    return " ".join(text.split()).upper()[:LINE_MAX]


def phrases_of(raw):
    """Up to :data:`PHRASES_MAX` help lines (the phrases a name line swaps with), each :func:`line_of`; empty ones
    dropped."""
    out = [line_of(p) for p in (raw if isinstance(raw, (list, tuple)) else ())]
    return [p for p in out if p][:PHRASES_MAX]


def split_help(text):
    """An older single help line (up to :data:`HELP_MAX`) as help lines of :data:`LINE_MAX`, cut between words."""
    words, lines = " ".join(str(text or "").split()).split(), [""]
    for w in words:
        if lines[-1] and len(lines[-1]) + 1 + len(w) > LINE_MAX:
            lines.append("")
        lines[-1] = (lines[-1] + " " + w).strip()
    return [line_of(x) for x in lines if line_of(x)]


def fold_help(phrases, help_text):
    """Simon (2026-12-18): one help text of two lines - the lines kept, then an older help line folded in after them."""
    return (phrases_of(phrases) + split_help(help_of(help_text)))[:PHRASES_MAX]


def secs_of(raw, n):
    """*n* display times in seconds (the name's first), each one of :data:`SWAPS`, else :data:`SWAP_DEFAULT`."""
    raw = list(raw) if isinstance(raw, (list, tuple)) else []
    return [raw[k] if k < len(raw) and raw[k] in SWAPS else SWAP_DEFAULT for k in range(n)]


def _phrase_line(path, phrases, secs):
    """``phrase <path>|<ms>|<phrase 2>|<ms>[|<phrase 3>|<ms>]`` - the name's time, then each phrase and its own."""
    secs = secs_of(secs, 1 + len(phrases))
    return "phrase %s|%d|%s" % (path, secs[0] * 1000, "|".join("%s|%d" % (p, t * 1000) for p, t in zip(phrases, secs[1:])))


def folder_words(raw):
    """A folder's own words (:data:`FOLDER_WORD_KEYS`), each :func:`word_of` at its word's length."""
    most = {k: n for k, _w, n in WORDS}
    raw = raw if isinstance(raw, dict) else {}
    return {k: word_of(raw.get(k), most[k]) for k in FOLDER_WORD_KEYS if word_of(raw.get(k), most[k])}


def clean(tree):
    """*tree* with every node checked: known kinds, names made screen-ready, nameless nodes dropped, items only on
    folders."""
    out = []
    for node in tree or ():
        if not isinstance(node, dict):
            continue
        kind = node.get("kind") if node.get("kind") in KINDS else "folder"
        # Simon (2026-12-20: "we need to be able to rename challenges here like everything else"): a mode's own
        # challenge keeps the mode's name in ``orig`` (the card finds it by that) and shows the map's
        name = ((long_name_of(node.get("name")) if node.get("orig") else pmode_name(node.get("name"))) if kind == "pmode"
                else long_name_of(node.get("name")) if kind in ("mode", "time") else name_of(node.get("name")))
        minutes = times_of([node.get("minutes")]) if kind == "time" else []
        if kind == "time" and not minutes:
            continue
        if kind == "time" and not name:
            name = _minutes_words(minutes[0])
        if not name:
            continue
        made = _n(name, kind, clean(node.get("items")) if kind == "folder" else ())
        lines = fold_help(node.get("phrases"), node.get("help"))   # Simon (2026-12-18): its two help lines
        if lines:                                       # Simon (2026-12-15): the phrases its name line swaps with
            made["phrases"] = lines
            made["phrase_secs"] = secs_of(node.get("phrase_secs"), 1 + len(lines))
        # Simon (2026-12-17: "I don't know where we got the "big word" idea from"): no big word of its own any more -
        # on the machine the large line is the item's name and the small line its help (pad_mode_runtime.c
        # frame_small_line); an old "caption" is dropped
        if kind == "coop":                              # Simon (2026-12-15): the co-op game it plays, at what style
            made["game"] = (node.get("game") if node.get("game") in [g for g, _n, _l in COOP_GAMES] + list(OWN_GAMES)
                            else "coop")
            made["coop_style"] = (node.get("coop_style") if node.get("coop_style") in STYLE_NO
                                  else "normal" if made["game"] in OWN_GAMES else ASK)
            if made["game"] == "comp":                  # Simon (2026-12-17): COMPETITION has no style to pick
                made["coop_style"] = "normal"
        if kind == "mode":                              # Simon (2026-12-20): one of the game's modes, anywhere
            made["orig"] = entry_key(node.get("orig") or name)
            if times_of(node.get("times")):
                made["times"] = times_of(node.get("times"))
        if kind == "time":                              # ... and one Flipper Techniques length
            made["minutes"] = minutes[0]
        if kind == "pmode":
            made["orig"] = pmode_name(node.get("orig") or node.get("name")) or name
        if node.get("auto") is True:                    # Simon (2026-12-22): PAD's own in Not used (_docked)
            made["auto"] = True
        if kind == "folder" and node.get("from") in OWN_ENTRIES:   # Simon (2026-12-16): made from the game's own entry
            made["from"] = node["from"]
        if kind in ("folder", "flipper", "modes") and folder_words(node.get("words")):   # ... and its own helper text
            made["words"] = folder_words(node.get("words"))
        # Simon (2026-12-14: "Every folder must be individually settable to have a list or a step system"): a folder's
        # own menu style (none: the menu's style)
        if kind in ("folder", "flipper", "modes") and node.get("style") in STYLES:
            made["style"] = node["style"]
        # Simon (2026-12-23: "Add a button on any folder (that can have the step function) to take the global switch for
        # alt text"): off unless the owner switched it on, kept through a change to List and back
        if kind == "folder" and node.get("alt") is True:
            made["alt"] = True
        # Simon (2026-12-24): what Start plays on the folder while it is closed - ``normal`` or an entry's play_key (none:
        # the default version of the game it begins with, else a normal game)
        if kind == "folder" and isinstance(node.get("start"), str) and 0 < len(node["start"]) <= 80:
            made["start"] = node["start"]
        # Simon (2026-12-14: "the user yes needs to be able to edit these timers"): an entry's lengths in minutes - a
        # placeholder's (a timed free practice), Flipper Techniques' own (in place of PAD's 10, 5, 1), and per game mode
        # Simon (2026-12-20: "we must always have the option to add a timer if possible"): an entry that plays a game
        # or a mode's own challenge may have them too (card ``etime``)
        if kind in ("hold", "flipper", "coop", "pmode") and times_of(node.get("times")):
            made["times"] = times_of(node.get("times"))
        if kind == "modes" and isinstance(node.get("times"), dict):
            mt = {entry_key(k): times_of(v) for k, v in node["times"].items() if entry_key(k) and times_of(v)}
            if mt:
                made["times"] = mt
        # Simon (2026-12-14: "We need to have a way of displaying ALL of those items because the user needs to be able
        # to edit"): a folder PAD fills keeps the owner's names for the game's modes (the machine's line carries the
        # name; Flipper Techniques' lengths are named by the runtime) and a help line for any of its entries, both by
        # the entry's own name
        if kind in FILLED_KINDS:
            names = {entry_key(k): name_of(v) for k, v in (node.get("names") or {}).items()
                     if kind == "modes" and entry_key(k) and name_of(v) and name_of(v) != entry_key(k)}
            helps = {entry_key(k): v for k, v in (node.get("helps") or {}).items() if entry_key(k) and help_of(v)}
            got = {entry_key(k): v for k, v in (node.get("entry_phrases") or {}).items() if entry_key(k)}
            phr = {k: fold_help(got.get(k), helps.get(k)) for k in set(got) | set(helps)}   # (2026-12-18: folded)
            phr = {k: v for k, v in phr.items() if v}
            if names:
                made["names"] = names
            if phr:
                made["entry_phrases"] = phr
                ps = node.get("entry_phrase_secs") if isinstance(node.get("entry_phrase_secs"), dict) else {}
                ps = {entry_key(k): v for k, v in ps.items() if entry_key(k)}
                made["entry_phrase_secs"] = {k: secs_of(ps.get(k), 1 + len(v)) for k, v in phr.items()}
            # Simon (2026-12-14: "removing to make it dormant - invisible to the user"): entries of the folder moved to
            # Not used - left off the card, kept to put back
            off = sorted({entry_key(k) for k in (node.get("off") or ()) if entry_key(k)})
            if off:
                made["off"] = off
        out.append(made)
    return out


def load(project):
    """The project's start menu: the tree (:func:`clean`) PAD draws as the whole start menu (:func:`takeover_tree`);
    None with no project."""
    if not project:
        return None
    return takeover_tree(project, _raw(project))[0]


def has_layout(project):
    """Whether the owner has kept a layout: without one the map shows the start menu the card has."""
    return bool(project) and isinstance(_raw(project).get("tree"), list)


def shown_tree(project, challenges=None):
    """The layout the map shows: the start menu as :func:`load` reads it, with each of the project's modes that add a
    challenge of their own (*challenges*, ``[{name, folder}]`` as the Modes tab finds them) that the map has not placed
    yet where the card puts it: in the top-level folder of its folder's name, else at the end of the start menu."""
    tree = load(project) or []
    placed = set()
    unused = load_unused(project) if project else []

    def walk(lst):
        for n in lst:
            if n.get("kind") == "pmode":
                placed.add(n.get("orig") or n["name"])
            walk(n.get("items") or [])
    walk(tree)
    walk(unused)
    for c in list(challenges or []) + battle_challenges(project):
        name = pmode_name(c.get("name"))
        if not name or name in placed:
            continue
        placed.add(name)
        node = {"name": name, "kind": "pmode", "orig": name, "items": []}
        # Simon (2026-12-20: "no folder is special"): the folder of its blocks' folder name wherever it is on the map
        home = [n for _p, n in _walk(tree) if n.get("kind") == "folder" and n["name"] == name_of(c.get("folder"))]
        (home[0]["items"] if c.get("folder") and home else tree).append(node)
    return tree


#: The battle's tournament (PAD-2078) in a kept layout. Simon (2026-12-23: 'make tournament - "Split Flipper Tournament"
#: ... and normal, "Split Flipper Normal" ... Then make a folder called Split flipper and put them as choices within
#: it'): the battle and its tournament are two ordinary entries, in an ordinary folder until the owner moves them
BATTLE_TOURNEY = "BATTLE TOURNAMENT"
SPLIT_FOLDER, SPLIT_NORMAL, SPLIT_TOURNEY = "SPLIT FLIPPER", "SPLIT FLIPPER NORMAL", "SPLIT FLIPPER TOURNAMENT"
#: a kept layout's mark: :data:`TOUR_SEEN` once the tournament has been on its map or in its Not used as an entry (it
#: then stays where the owner left it); True from a PAD where a tournament in Not used was a step of the battle's entry
TOUR_KEY, TOUR_SEEN = "tour", 2


def is_challenge(node, name):
    """Whether *node* is the map's box of the own challenge *name* (whatever the owner calls it)."""
    return node.get("kind") == "pmode" and (node.get("orig") or node.get("name")) == name


def without_off_battle(project, tree):
    """Simon (2026-12-22: a box may stand on the map ready, and the card leaves it out until what it needs is on):
    *tree* without the battle's box while the battle is off, and without its tournament's while the battle has none, nor
    a folder that held only those."""
    battle = battle_entry(project)
    if not battle:
        return tree
    off = ([] if battle["on"] else [battle["name"]]) + ([] if battle["on"] and battle["tournament"] else [BATTLE_TOURNEY])

    def walk(nodes):
        out = []
        for n in nodes:
            if any(is_challenge(n, name) for name in off):
                continue
            if n.get("items"):
                kept = walk(n["items"])
                if not kept:
                    continue
                n = dict(n, items=kept)
            out.append(n)
        return out
    return walk(tree) if off else tree


def with_tournament(project, tree, unused, seen):
    """``(tree, unused)`` with the battle's tournament where the card puts it. Not *seen* by this layout yet, it goes
    beside the battle when that is in a folder, else the two go in a folder of their own where the battle was (at the
    end of the start menu when it was nowhere)."""
    if not seen:                                        # there it was the battle's step, not an entry left off
        unused = [n for n in unused if not is_challenge(n, BATTLE_TOURNEY)]
    battle = battle_entry(project)
    if not battle or not battle["on"] or not battle["tournament"]:
        return tree, unused
    tree = clean(tree)

    def find(nodes, name):
        for k, n in enumerate(nodes):
            if is_challenge(n, name):
                return nodes, k
            got = find(n.get("items") or [], name)
            if got:
                return got
        return None
    off = find(unused, battle["name"])
    normal = {"name": SPLIT_NORMAL, "kind": "pmode", "orig": battle["name"], "items": []}
    tour = {"name": SPLIT_TOURNEY, "kind": "pmode", "orig": BATTLE_TOURNEY, "items": []}
    at, there = find(tree, battle["name"]), find(tree, BATTLE_TOURNEY)
    if there:
        if not at and not off:                          # the battle goes on the map with it
            there[0].insert(there[1], normal)
        return tree, unused
    if seen or off or find(unused, BATTLE_TOURNEY):
        return tree, unused
    if at:
        nodes, k = at
        if nodes[k]["name"] == battle["name"]:          # the owner gave it no name of its own
            nodes[k]["name"] = SPLIT_NORMAL
        normal = nodes[k]
        if nodes is not tree:
            nodes.insert(k + 1, tour)
            return tree, unused
    folder = {"name": SPLIT_FOLDER, "kind": "folder", "items": [normal, tour]}
    if at:
        tree[at[1]] = folder
    else:
        tree.append(folder)
    return tree, unused


def card_keys(project):
    """``{a layout's name: the name battle_mode.c adds it under}`` for the battle and its tournament, for
    :func:`arrange`; {} while the battle has no tournament (its entry is then its title)."""
    battle = battle_entry(project)
    return {battle["name"]: SPLIT_NORMAL, BATTLE_TOURNEY: SPLIT_TOURNEY} if battle and battle["tournament"] else {}


def battle_challenges(project):
    """Simon (2026-12-21: Split Flipper Battle "must be movable" on the map, as every outcome): the entry the
    project's Split Flipper Battle (PAD-2169) adds to the start menu while it is switched on (``[{name, folder}]`` as
    :func:`shown_tree` takes them); none when it is off. With a tournament the two are there already
    (:func:`with_tournament`)."""
    got = battle_entry(project)
    return [{"name": got["name"], "folder": ""}] if got and got["on"] else []


def battle_entry(project):
    """``{name, on, tournament, tourney}`` - the Split Flipper Battle's entry, whether the project has it switched on,
    whether it has a tournament and that one's own name; None for a game that has none (and it is not on)."""
    if not project:
        return None
    try:
        from . import split_battle as SB
        from . import coop_play as CP
        on = SB.is_on(project)
        game = getattr(CP.project_title(project), "game_dir", "") or ""
        if not on and not SB.offered(game):
            return None
        title = ((SB.load(project, game) or {}).get("title") if SB.offered(game) else "") or "SPLIT FLIPPER BATTLE"
    except Exception:                                   # noqa: BLE001 - an unreadable battle: none
        return None
    return {"name": pmode_name(title[:31]), "on": bool(on), "tournament": SB.tourney_on_of(project),
            "tourney": BATTLE_TOURNEY}


def _raw(project):
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return {}
    return raw if isinstance(raw, dict) else {}


#: Simon (2026-12-20: "For modders using different games warn them clearly that they will be to request on Discord
#: that this feature is enabled for the game"): a hold under the game's own 1 s opens the start menu from attract only
#: where the game's port names the start menu signal (pad_mode_runtime.c fatt_need); elsewhere the game's own ~1.2 s
ATTRACT_OWN_MS = 1000
DISCORD = "https://discord.gg/343hTHykka"


def attract_hold(project, hold_ms):
    """``{}`` when a hold of *hold_ms* opens the start menu from attract as set, else what the Start menu tab's warning
    names: the game, its version, the port file PAD has for it and the request to paste on Discord."""
    if not project or int(hold_ms or 0) >= ATTRACT_OWN_MS:
        return {}
    try:
        from . import coop_play as CP
        from . import mode_project as MP
        prof = CP.project_title(project)
        if prof is None:
            return {}
        port = MP.port_path(prof)
        names = MP.read_port(port)
        if "start_menu_signal" in (names.get("site") or {}) and str(
                (names.get("value") or {}).get("start_menu_signal_id", "")).split("#")[0].strip():
            return {}
    except Exception:                                   # noqa: BLE001 - no port: nothing PAD can name
        return {}
    from ... import __version__
    game = prof.label
    version = getattr(prof, "version", "") or ""
    port_name = os.path.basename(port) if port else ""
    request = ("Start menu hold time request\n"
               "Please add the start menu signal for this game, so a hold under 1 second opens the start menu "
               "from attract.\n\n"
               "Game: %s\nGame folder: %s\nVersion: %s\nPort file: %s\nPAD: v%s"
               % (game, prof.game_dir, version or "unknown", port_name or "none", __version__))
    return {"game": game, "version": version, "game_dir": prof.game_dir, "port": port_name, "pad": __version__,
            "discord": DISCORD, "request": request}


def game_has_comp(project):
    """Whether the project's game has a COMPETITION entry PAD can play (the port's comp_menu_index)."""
    try:
        from . import coop_play as CP
        from . import mode_project as MP
        prof = CP.project_title(project) if project else None
        if prof is None:
            return False
        v = str(MP.read_port(MP.port_path(prof))["value"].get("comp_menu_index", "")).split("#")[0].strip()
        return v.isdigit() and int(v) > 0
    except Exception:                                   # noqa: BLE001 - no port: none
        return False


def game_entries(project, opts=None):
    """Simon (2026-12-17: "create this lot from scratch and replace the Stern system"): ``{entry: node}`` - the game's
    own STANDARD, COMPETITION and CHALLENGE as the map's own boxes, made the way the machine shows them now: an entry
    that plays the game (its big word the entry's, its name the line under it) or, where co-op's style step or the
    game's challenges give it more than one, a folder of them (:func:`own_folders`). The owner's help and phrases for
    the game's entries go with them. Nothing for an entry the game does not have."""
    o = clean_options(opts)
    fold = own_folders(project, dict(o, chal_hide=[])) if project else {}
    words = own_words_now(project) if project else {}
    sub = SPIKE2_SCREEN["own_sub"]

    def entry(e, game):
        # Simon (2026-12-17): named as the game names it, the game's line under it as its help
        node = _n(name_of(words.get(e, e)), "coop", help_text=help_of(sub.get(e, "")))
        node["game"], node["coop_style"] = game, "normal"
        t = o["own_text"].get(e) or {}
        if t.get("help"):
            node["help"] = t["help"]
        if t.get("phrases"):
            node["phrases"], node["phrase_secs"] = list(t["phrases"]), list(t["phrase_secs"])
        return node

    out = {}
    std = fold.get("STANDARD")
    if std and len(std["items"]) > 1:
        std.pop("from", None)
        out["STANDARD"] = std
    else:
        out["STANDARD"] = entry("STANDARD", "own")
    if game_has_comp(project):
        out["COMPETITION"] = entry("COMPETITION", "comp")
    if fold.get("CHALLENGE"):
        fold["CHALLENGE"].pop("from", None)
        out["CHALLENGE"] = fold["CHALLENGE"]
    return out


def takeover_tree(project, raw):
    """:func:`_takeover_tree`, with the battle's tournament (:func:`with_tournament`) and all that is nowhere yet in Not
    used (:func:`_docked`)."""
    tree, unused = _takeover_tree(project, raw)
    tree, unused = with_tournament(project, tree, unused, raw.get(TOUR_KEY) == TOUR_SEEN)
    if _timed_on(project) and not _has_timed(tree) and not _has_timed(unused):   # PAD-2778: ticked, it is on the card
        tree = tree + clean([timed_node()])
    return tree, _loose(unused + _docked(project, tree, unused, raw))


def _takeover_tree(project, raw):
    """Simon (2026-12-17): ``(tree, unused)`` - the start menu as PAD draws it whole, from the sidecar's record *raw*.
    Simon (2026-12-22: "start menu should reflect the start menu on the game not something just made up - unused settings
    should be docked or not there at all"): with no layout kept it is what the game lists and nothing more
    (:func:`_listed_challenges`), with PAD's practice folders only while they go on the card.
    A record kept since (``"v": 2``) is the tree itself (co-op's games added once, :func:`coop_due`). One kept before
    (or none: the plain menu) is read as the machine showed it: the game's own entries in the owner's order with PAD's
    folders as one block where ``ours_pos`` put it (after them all: as always), co-op's own entries before PAD's
    folders, the game's entries the owner hid in Not used. A List whose folders were all in one PRACTICE step keeps
    that step, a folder of them."""
    raw = raw if isinstance(raw, dict) else {}
    raw = dict(raw, **{k: versions_for_asked(project, raw[k]) for k in ("tree",) if isinstance(raw.get(k), list)})
    o = clean_options(raw)
    kept = isinstance(raw.get("tree"), list)
    practice = _practice_on(project)
    on = {"modes": practice, "flipper": practice and _flipper_on(project)}
    tree = clean(raw["tree"]) if kept else clean([n for n in PLAIN if on[n["kind"]]])
    unused = clean(raw.get("unused")) if isinstance(raw.get("unused"), list) else []
    coop = coop_today(project, raw) if coop_due(project, raw) else []
    if raw.get("v") == LAYOUT_V:
        t, u = expand(project, clean(_named(coop + list(raw["tree"]) if isinstance(raw.get("tree"), list)
                                            else coop + tree)), unused)
        return _styled(t, o["style"]), _styled(u, o["style"])
    if tree and o["style"] == "list" and o["top"] == "one":      # the folders were all in one step: that step, as a folder
        tree = [_n(ROOT_NAME, "folder", tree)]
    made = {n.get("from") for _p, n in _walk(tree) if n.get("from")}
    games = game_entries(project, o)
    shown = [e for e in own_shown(o) if e not in made and e in games]
    pos = len(shown) if o["ours_pos"] is None else min(o["ours_pos"], len(shown))
    chals = {}
    if not kept or raw.get("new"):
        chals, docked = _listed_challenges(project, games.get("CHALLENGE"), o)
        unused = unused + docked
    own = lambda e: chals if e == "CHALLENGE" and isinstance(chals, list) else [games[e]]   # noqa: E731
    out = [n for e in shown[:pos] for n in own(e)] + coop + tree + [n for e in shown[pos:] for n in own(e)]
    unused = unused + [games[e] for e in OWN_ENTRIES if e in o["own_hide"] and e not in made and e in games]
    hid = set(o["chal_hide"])
    if hid and "CHALLENGE" in games and not isinstance(chals, list):                    # the challenges the owner left off: in Not used
        idx = [str(i) for i in game_challenge_indexes(project)]
        f = games["CHALLENGE"]
        keep = [(k, n) for k, n in enumerate(f["items"])]
        f["items"] = [n for k, n in keep if not (k < len(idx) and idx[k] in hid)]
        unused += [n for k, n in keep if k < len(idx) and idx[k] in hid]
    for _p, n in _walk(out):                            # a folder of PAD's made from the game's entry: now just ours
        n.pop("from", None)
    t, u = expand(project, clean(out), clean(unused))
    return _styled(t, o["style"]), _styled(u, o["style"])


def topper_challenge(project):
    """The game's challenge (its name on the start menu) that it lists only with a topper fitted, "" when there is none
    or the project has the topper treated as installed (topper.py, the Defaults tab)."""
    try:
        from ...core import staged_changes
        from . import coop_play as CP
        from . import topper
        prof = CP.project_title(project) if project else None
        if prof is None or (staged_changes.load(project).get("topper") or {}).get("unlocked"):
            return ""
        return " ".join(topper.challenge_of(prof.game_dir).split()).upper()
    except Exception:                                   # noqa: BLE001 - no port: none
        return ""


def _challenge_line(project, name):
    """What the game's start menu writes under CHALLENGE for its challenge *name* (Godzilla: KING OF THE MONSTERS
    CHALLENGE), with the Text tab's change to it; *name* itself where the game has no such line."""
    try:
        from ...core import text_manifest
        for r in text_manifest.load(project) or []:
            if " ".join(str(r.get("original") or "").split()).upper() == name + " CHALLENGE":
                return r.get("replacement") or r["original"]
    except Exception:                                   # noqa: BLE001 - no text list: the name
        pass
    return name


def _listed_challenges(project, folder, opts):
    """Simon (2026-12-22): ``(entries, docked)`` - the game's CHALLENGE (*folder*, :func:`own_folders`) as its own start
    menu lists it: one step a challenge, no folder. The only one is named CHALLENGE with the challenge under it, as the
    game letters it; of several each has its own name. The ones the owner left off are docked, as is the
    one the game lists only with a topper (:func:`_docked`). ``(None, [])`` where co-op gives a challenge a style step: the folder stays."""
    if not folder or any(n["kind"] == "folder" for n in folder["items"]):
        return None, []
    hidden = set(opts["chal_hide"])
    names, idx = game_challenges(project), [str(i) for i in game_challenge_indexes(project)]
    gated = topper_challenge(project)
    listed, docked = [], []
    for node in folder["items"]:
        k = int(node["game"][4:])
        if gated and k < len(names) and names[k] == gated:
            continue                                    # (_docked has it in Not used)
        (docked if k < len(idx) and idx[k] in hidden else listed).append(node)
    word = folder["name"]
    if len(listed) == 1:
        node = listed[0]
        if not node.get("phrases") and not node.get("help"):
            for key in ("help", "phrases", "phrase_secs"):
                if folder.get(key):
                    node[key] = folder[key]
            if not node.get("phrases") and not node.get("help"):
                node["help"] = help_of(_challenge_line(project, node["name"]))
        node["name"] = word
    else:
        for node in listed:
            if not node.get("phrases") and not node.get("help"):
                node["help"] = help_of(word)
    return listed, docked


MODES_HOME = "GAME MODES"                           # where a mode the map has no place for yet lands
FLIPPER_HOME = "FLIPPER TECHNIQUES"                 # ... and Flipper Techniques' lengths


#: the folders PAD's own entries come in: in Not used only what is in them is listed (the page groups it by itself)
DOCK_FOLDERS = (MODES_HOME, FLIPPER_HOME, SPLIT_FOLDER, "CO-OP PLAY", "TEAM PLAY")


def _loose(nodes, auto=False):
    """Simon (2026-12-23: "All settings even when off must be available ... rather than show the settings themselves we
    have a group of settings"): *nodes* of Not used with every entry on its own, none inside a folder (practice_map.js
    ``loose`` does the same as a box is dropped there). A folder of the owner's stays, empty, with its own words; one of
    PAD's (:data:`DOCK_FOLDERS`) only when the owner gave it words of its own."""
    out = []
    for n in nodes:
        mine = auto or n.get("auto") is True
        if n["kind"] != "folder":
            out.append(dict(n, auto=True) if mine else n)
            continue
        own = any(n.get(k) for k in ("phrases", "help", "words", "alt"))
        if not mine and (own or n["name"] not in DOCK_FOLDERS):
            out.append(dict(n, items=[]))
        out += _loose(n["items"], mine)
    return out


def _game_modes_safe(project):
    try:
        return game_modes(project) if project else []
    except Exception:                                   # noqa: BLE001 - no port: none
        return []


def _practice_on(project):
    """Whether Practice Mode is ticked (the Service menu tab): the game's modes are on the start menu only then."""
    try:
        from . import service_menu as SM
        return bool(project) and SM.MSEL_KEY in SM.on_keys(project)
    except Exception:                                   # noqa: BLE001 - unreadable: off
        return False


def timed_node():
    """PAD-2778: the map's box of a timed game (timed_game.py), which starts one."""
    from . import timed_game as TG
    return _n(TG.TITLE, "timed", help_text=TG.LINE)


def _has_timed(tree):
    return any(n["kind"] == "timed" for _p, n in _walk(tree))


def _timed_on(project):
    from . import timed_game as TG
    return bool(project) and TG.on_card(project)


def _timed_fits(project):
    """Whether this game can have a timed game at all: its box is then in Not used while it is off."""
    from . import timed_game as TG
    try:
        return bool(project) and not TG.title_refusal(TG.project_title(project))
    except Exception:                                   # noqa: BLE001 - no port: none
        return False


def without_timed(tree):
    """*tree* for a card with no timed game: without its box, nor a folder that held only that."""
    out = []
    for n in tree:
        if n["kind"] == "timed":
            continue
        if n.get("items"):
            kept = without_timed(n["items"])
            if not kept:
                continue
            n = dict(n, items=kept)
        out.append(n)
    return out


def _docked(project, tree, unused, raw=None):
    """Simon (2026-12-22: "we must be consistent with behaviour ... We need to match the service menu system - this has
    every possible setting listed so that the user can setup the service menu ready for implementation"): what this
    game's start menu could show that is nowhere on the map (*tree*) nor in Not used, for Not used, each marked ``auto``
    - the game's own entries, its modes, Flipper Techniques' lengths, co-op and team games and the Split Flipper Battle.
    They are worked out at each read and never kept (:func:`_store`): one goes from here once it is on the map."""
    if not project:
        return []
    everything = [n for _p, n in _walk(tree)] + [n for _p, n in _walk(unused)]
    # Simon (2026-12-23: "All settings even when off must be available"): by game and style; one that asks for the style
    # is there when its game is, at any style
    games = {(n.get("game", "coop"), st) for n in everything if n["kind"] == "coop"
             for st in (style_of(n), "default")}
    opts = clean_options(raw)
    out = []

    def missing(nodes):
        """*nodes* without the entries whose game is somewhere already, and the folders that leaves empty."""
        kept = []
        for n in nodes:
            if n["kind"] == "folder":
                n = dict(n, items=missing(n["items"]))
                if n["items"]:
                    kept.append(n)
            elif n["kind"] != "coop" or (n.get("game", "coop"), style_of(n)) not in games:
                kept.append(n)
        return kept

    own = game_entries(project, opts)
    out += missing([own[e] for e in OWN_ENTRIES if e in own and e != "CHALLENGE"])
    out += missing(own["CHALLENGE"]["items"] if "CHALLENGE" in own else [])
    modes = _game_modes_safe(project)
    have = {n.get("orig") for n in everything if n["kind"] == "mode"}
    left = [o for o in modes if o not in have]
    if left:
        out.append(_n(MODES_HOME, "folder", [{"name": o, "kind": "mode", "orig": o, "items": []} for o in left]))
    timed = {n.get("minutes") for n in everything if n["kind"] == "time"}
    if modes:                                           # it is a practice of its own: where the modes are
        out += [{"name": _minutes_words(m), "kind": "time", "minutes": m, "items": []} for m in (10, 5, 1) if m not in timed]
    coop = coop_today(project, opts, every=True)
    if coop:                                            # Simon (2026-12-23): Enhanced Standard was only in a box's drop-down
        coop.append(_coop_entry("ENHANCED STANDARD", "standard", "default"))
    out += missing(coop)
    if _timed_fits(project) and not any(n["kind"] == "timed" for n in everything):   # PAD-2778 (ticked, it goes on the map)
        out += [] if _timed_on(project) else [timed_node()]
    battle = battle_entry(project)
    if battle:                                          # (switched on, the battle goes on the map: shown_tree)
        out += [{"name": name, "kind": "pmode", "orig": orig, "items": []}
                for orig, name in ([] if battle["on"] else [(battle["name"], battle["name"])])
                + [(BATTLE_TOURNEY, SPLIT_TOURNEY)]
                if not any(is_challenge(n, orig) for n in everything)]
    out = _styled(clean(out), opts["style"])
    for n in out:
        n.pop("from", None)
        n["auto"] = True
    return out


def modes_home(tree):
    """PAD-2420 (DoomWalrus666: "Why is there a start menu setting for practice mode AND game modes? They have the same
    selections"): ``(path, node)`` of the folder a game mode with no place yet joins - the top level's :data:`MODES_HOME`,
    else the folder of the owner's that holds the most of the game's modes (the first of equals) - or None when no
    folder holds any, so a map whose modes live in PRACTICE MODE never grows a second folder of them."""
    for n in tree or ():
        if n.get("kind") == "folder" and n.get("name") == MODES_HOME:
            return "", n
    best, most = None, 0
    for path, n in _walk(tree or []):
        held = sum(1 for k in n.get("items") or () if k.get("kind") == "mode") if n.get("kind") == "folder" else 0
        if held > most:
            best, most = (path, n), held
    return best


def _flipper_on(project):
    try:
        from . import flipper_techniques as FT
        return bool(project) and bool(FT.load(project)["on"])
    except Exception:                                   # noqa: BLE001 - unreadable: off
        return False


def expand(project, tree, unused, modes=None, flipper=None, practice=None):
    """Simon (2026-12-20: "no folder is special"): ``(tree, unused)`` with every folder PAD used to fill whole (kind
    ``modes`` / ``flipper``) turned into an ordinary folder of ``mode`` / ``time`` entries - the owner's names, help,
    times and Not used for them carried over - and each of the game's modes (*modes*: :func:`game_modes`) that is
    nowhere yet in the folder that holds the others (:func:`modes_home`), else in a GAME MODES folder at the end of the
    top level; Flipper Techniques' lengths, when it is on (*flipper*) and none is anywhere, in a folder of their own
    there (the folder of that name, when there is one). Simon (2026-12-22: "unused
    settings should be docked"): while Practice Mode is off (*practice*) neither is on the card, so what is nowhere stays
    off the map (:func:`_docked` lists it in Not used) and goes on it by itself once Practice Mode is on."""
    practice = _practice_on(project) if practice is None else bool(practice)
    unused = [n for n in unused if not n.get("auto")]
    for _p, n in _walk(tree):                           # put on the map by the owner: theirs now
        n.pop("auto", None)
    modes = _game_modes_safe(project) if modes is None else list(modes)
    flipper = _flipper_on(project) if flipper is None else bool(flipper)
    extra_unused = []

    def mode_node(orig, f):
        shown = (f.get("names") or {}).get(orig, orig)
        n = {"name": long_name_of(shown) or orig, "kind": "mode", "orig": orig, "items": []}
        if (f.get("times") or {}).get(orig):
            n["times"] = list(f["times"][orig])
        if (f.get("entry_phrases") or {}).get(orig):
            n["phrases"] = list(f["entry_phrases"][orig])
            n["phrase_secs"] = list((f.get("entry_phrase_secs") or {}).get(orig) or [])
        return n

    def time_node(m, f):
        n = {"name": _minutes_words(m), "kind": "time", "minutes": m, "items": []}
        shown = n["name"]
        if (f.get("entry_phrases") or {}).get(shown):
            n["phrases"] = list(f["entry_phrases"][shown])
            n["phrase_secs"] = list((f.get("entry_phrase_secs") or {}).get(shown) or [])
        return n

    def folder_of(f, items):
        out = {"name": f["name"], "kind": "folder", "items": items}
        for k in ("words", "style", "phrases", "phrase_secs", "alt", "start"):
            if f.get(k):
                out[k] = f[k]
        return out

    def conv(lst, into_unused):
        out = []
        for n in lst:
            if n["kind"] == "modes":
                off = set(n.get("off") or ())
                names = modes or sorted(set((n.get("names") or {})) | off)
                out.append(folder_of(n, [mode_node(o, n) for o in names if o not in off]))
                extra_unused.extend(mode_node(o, n) for o in names if o in off)
            elif n["kind"] == "flipper":
                off = set(n.get("off") or ())
                mins = n.get("times") or [m for m in (10, 5, 1)]
                kids = [time_node(m, n) for m in mins]
                out.append(folder_of(n, [k for k in kids if k["name"] not in off]))
                extra_unused.extend(k for k in kids if k["name"] in off)
            else:
                if n["kind"] == "folder":
                    n = dict(n, items=conv(n["items"], into_unused))
                out.append(n)
        return out

    tree = conv(tree, False)
    unused = conv(unused, True) + extra_unused
    everything = list(_walk(tree)) + list(_walk(unused))
    have = {n.get("orig") for _p, n in everything if n["kind"] == "mode"}
    missing = [o for o in modes if o not in have]
    if missing and practice:
        home = modes_home(tree)
        if not home:
            home = ("", {"name": MODES_HOME, "kind": "folder", "items": []})
            tree.append(home[1])
        home[1]["items"].extend({"name": o, "kind": "mode", "orig": o, "items": []} for o in missing)
    if flipper and practice and not any(n["kind"] == "time" for _p, n in everything):
        home = [n for n in tree if n["kind"] == "folder" and n["name"] == FLIPPER_HOME]
        if not home:
            home = [{"name": FLIPPER_HOME, "kind": "folder", "items": []}]
            tree.append(home[0])
        home[0]["items"].extend(time_node(m, {}) for m in (10, 5, 1))
    return clean(tree), clean(unused)


def shape(tree):
    """*tree*'s folders and entries as ``(name, kind, items)`` - co-op's and the game's own games left out - to tell
    PAD's example layout on sight (playopts ``example``)."""
    return [(n["name"], n["kind"], shape(n.get("items") or [])) for n in tree or ()
            if n["kind"] not in ("coop", "timed") and n.get("kind") in KINDS]


#: the example's empty folder: what a new user may do with one
EXAMPLE_INVITE = "YOU CAN ADD ANY SETTING TO ME!"


def example_tree(project):
    """Simon (2026-12-23: "use this layout as the example layout"): his layout, of what *project*'s game has - its own
    entries, an empty folder to fill, SPLIT FLIPPER and GAME MODES with their text swapping, Flipper Techniques and
    co-op. It switches nothing on: a box whose feature is off stands on the map dimmed, and stays off the card."""
    o = clean_options(None)
    games = game_entries(project, o)
    chals, _docked_too = _listed_challenges(project, games.get("CHALLENGE"), o)
    out = []
    for e in OWN_ENTRIES:
        if e in games:
            out += chals if e == "CHALLENGE" and isinstance(chals, list) else [games[e]]
    out.append(_n(EXAMPLE_INVITE, "folder"))
    battle = battle_entry(project)
    if battle:
        out.append(dict(_n(SPLIT_FOLDER, "folder", [
            {"name": SPLIT_NORMAL, "kind": "pmode", "orig": battle["name"], "items": []},
            {"name": SPLIT_TOURNEY, "kind": "pmode", "orig": BATTLE_TOURNEY, "items": []}]), alt=True))
    modes = _game_modes_safe(project)
    if modes:
        out.append(dict(_n(MODES_HOME, "folder", [{"name": o_, "kind": "mode", "orig": o_, "items": []} for o_ in modes]),
                        alt=True))
        out.append(_n(FLIPPER_HOME, "folder", [{"name": _minutes_words(m), "kind": "time", "minutes": m, "items": []}
                                               for m in (10, 5, 1)]))
    if coop_today(project, o, every=True):              # Simon (2026-12-24): Start plays its default, Action its versions
        out += versions_for_asked(project, [_coop_entry("CO-OP PLAY", "coop", ASK)], every=True)
    for _p, n in _walk(out):
        n.pop("from", None)
    return _styled(clean(out), o["style"])


def _same_entry(node):
    """What an entry plays, to find it in Not used (:func:`save_example`); None for a folder or a blank entry."""
    kind = node["kind"]
    if kind == "coop":
        return kind, node.get("game", "coop"), style_of(node)
    if kind == "time":
        return kind, node.get("minutes")
    if kind == "timed":                                 # PAD-2778: there is one timed game
        return (kind,)
    return (kind, node.get("orig") or node["name"]) if kind in ("mode", "pmode") else None


def save_example(project):
    """Keep :func:`example_tree` as the project's start menu. What the owner had in Not used stays there, but for what
    the example has on the map."""
    tree = example_tree(project)
    there = {_same_entry(n) for _p, n in _walk(tree)} - {None}
    unused = [n for n in _raw(project).get("unused") or [] if isinstance(n, dict)]
    return save(project, tree, [n for n in clean(unused) if _same_entry(n) not in there], from_map=True)


def is_example(project, tree):
    """Whether *tree* (the map's) is PAD's example layout, as it shows for *project*."""
    return shape(tree) == shape(example_tree(project))


def _styled(tree, style):
    """Simon (2026-12-17: "Menu style is close to meaningless so remove those options. remove "menu" as a choice full
    stop"): every folder has a style of its own - one that had none (it followed the menu's) takes *style*, the one it
    showed, so nothing changes on the machine."""
    for node in tree:
        if node["kind"] in ("folder", "flipper", "modes") and node.get("style") not in STYLES:   # (old kinds too)
            node["style"] = style
        if node["kind"] == "folder":
            _styled(node["items"], style)
    return tree


def _named(tree):
    """Simon (2026-12-17): a layout kept while the game's entries were named by their second line (NORMAL PLAY under a
    big STANDARD) is named by the entry itself, that line its help."""
    sub = {v: k for k, v in SPIKE2_SCREEN["own_sub"].items()}
    out = []
    for node in tree or ():
        if not isinstance(node, dict):
            continue
        node = dict(node)
        cap = name_of(node.get("caption"))
        if node.get("kind") == "coop" and node.get("game") in ("own", "comp") and cap and sub.get(name_of(node.get("name"))):
            if not node.get("help"):
                node["help"] = help_of(node["name"])
            node["name"] = cap
        if isinstance(node.get("items"), list):
            node["items"] = _named(node["items"])
        out.append(node)
    return out


def takeover_saved(project):
    """Whether the project keeps a start menu laid out since PAD draws it whole (the card then carries it)."""
    return _raw(project).get("v") == LAYOUT_V


def clean_options(raw):
    """``{"style", "top", "hold", "hold_ms", "action", "colors"}`` from *raw*, each a known value (else its default). A
    Step through menu with no hold would have no way back: its hold goes back to both flippers."""
    import re
    raw = raw if isinstance(raw, dict) else {}
    out = {"style": raw.get("style") if raw.get("style") in STYLES else STYLES[0],
           # Simon (2026-12-17): the start menu's top level's own style (None: the menu's style, as every folder)
           "top_style": raw.get("top_style") if raw.get("top_style") in STYLES else None,
           "top": raw.get("top") if raw.get("top") in TOPS else TOPS[0],
           "hold": raw.get("hold") if raw.get("hold") in HOLDS else HOLDS[0],
           "hold_ms": raw.get("hold_ms") if raw.get("hold_ms") in HOLD_MS else 1000,
           "action": raw.get("action") if raw.get("action") in ACTION_ENTRY else ACTION_ENTRY[0],
           "width": raw.get("width") if raw.get("width") in WIDTHS else WIDTH_DEFAULT,
           "rows": raw.get("rows") if isinstance(raw.get("rows"), int) and ROWS_MIN <= raw["rows"] <= ROWS_MAX
           else LIST_ROWS,
           "text": raw.get("text") if raw.get("text") in TEXTS else 100,
           "dim": raw.get("dim") if raw.get("dim") in DIMS else DIM_DEFAULT,
           "see": raw.get("see") if raw.get("see") in SEES else SEE_DEFAULT,
           "timer": raw.get("timer") is not False,
           # Simon (2026-12-19: "We don't tell people ... that they can back out with both flippers"): inside a folder
           # on a Step screen the hint line takes turns with how to go back (pad_mode_runtime.c frame_remind_now).
           # Simon (2026-12-23): the switch over every folder's swapping text; each folder takes it with its ``alt``
           "remind": raw.get("remind") is not False,
           # Simon (2026-12-19: "Make the progress bar work by default but allow user to turn it off")
           "holdbar": raw.get("holdbar") is not False,
           # Simon (2026-12-19: "disable the progress bar only in attract mode, only in start menu")
           "bar_attract": raw.get("bar_attract") is not False,
           "bar_menu": raw.get("bar_menu") is not False,
           "track": raw.get("track") if raw.get("track") in TRACKS else 100,
           "coop_own": raw.get("coop_own") if raw.get("coop_own") in COOP_OWN else COOP_OWN[0],
           # Simon (2026-12-16): how many of the game's own entries come before our folders (None: after them all)
           "ours_pos": raw.get("ours_pos") if isinstance(raw.get("ours_pos"), int) and not isinstance(raw.get("ours_pos"), bool)
           and 0 <= raw["ours_pos"] <= OURS_POS_MAX else None,
           # Simon (2026-12-15): the game's own entries' order and the hidden ones (one always shows)
           "own_order": list(dict.fromkeys(e for e in (raw.get("own_order") or ()) if e in OWN_ENTRIES)),
           "own_hide": list(dict.fromkeys(e for e in (raw.get("own_hide") or ()) if e in OWN_ENTRIES)),
           # Simon (2026-12-15: "ALL of the original boxes that were grey are not draggable"): the game's challenges a
           # start menu lists after CHALLENGE (Godzilla: King of the Monsters Time Attack), left off by their game-mode
           # index - pad_mode_runtime.c own_menu_hidden takes an index as it takes a name
           "chal_hide": list(dict.fromkeys(str(e) for e in (raw.get("chal_hide") or ()) if str(e).isdigit() and 0 < int(e) < 100)),
           # Simon (2026-12-15: "I cannot re-order characters in teams above normal in teams by dragging"): co-op's
           # styles in the owner's order for each grid group, and TEAMS' team games (a full order each, else none)
           "style_order": {g: list(v) for g, v in (raw.get("style_order") or {}).items()
                           if g in ORDER_GROUPS and isinstance(v, (list, tuple)) and sorted(v) == sorted(ORDER_STYLES)}
           if isinstance(raw.get("style_order"), dict) else {},
           "shape_order": list(raw.get("shape_order")) if isinstance(raw.get("shape_order"), (list, tuple))
           and sorted(raw.get("shape_order")) == sorted(ORDER_SHAPES) else [],
           "colors": {}, "words": {}, "coop_names": {}, "coop_hints": {}, "own_text": {}, "step_text": {}, "pos": {}}
    # Simon (2026-12-15: "All timers wherever possible should be editable"): co-op's own start menu words - its entries'
    # name lines, TEAMS' team games and each style's step - the owner's name, phrases (each its own seconds) and help
    stt = raw.get("step_text") if isinstance(raw.get("step_text"), dict) else {}
    for key in STEP_KEYS:
        v = stt.get(key) if isinstance(stt.get(key), dict) else {}
        made = {}
        if name_of(v.get("name")) and not key.startswith("coop/"):
            made["name"] = name_of(v.get("name"))
        if word_of(v.get("help"), HINT_ROOM) and not key.startswith("coop/"):   # an entry's help is its coop_hints
            made["help"] = help_of(v.get("help"))[:HINT_ROOM].strip()
        if phrases_of(v.get("phrases")):
            made["phrases"] = phrases_of(v.get("phrases"))
            made["phrase_secs"] = secs_of(v.get("phrase_secs"), 1 + len(made["phrases"]))
        if made:
            out["step_text"][key] = made
    # Simon (2026-12-15: "expose ALL aspects of all menu items including challenge, standard and so on"): the game's own
    # entries' help text and the phrases their big line takes turns with, each phrase its own seconds
    ot = raw.get("own_text") if isinstance(raw.get("own_text"), dict) else {}
    for e in OWN_ENTRIES:
        v = ot.get(e) if isinstance(ot.get(e), dict) else {}
        made = {}
        if help_of(v.get("help")):
            made["help"] = help_of(v.get("help"))
        if phrases_of(v.get("phrases")):
            made["phrases"] = phrases_of(v.get("phrases"))
            made["phrase_secs"] = secs_of(v.get("phrase_secs"), 1 + len(made["phrases"]))
        if made:
            out["own_text"][e] = made
    if len(out["own_hide"]) >= len(OWN_ENTRIES):        # never all of them
        out["own_hide"] = out["own_hide"][:len(OWN_ENTRIES) - 1]
    ch = raw.get("coop_hints") if isinstance(raw.get("coop_hints"), dict) else {}
    for k, _pad, _g in COOP_KINDS:                      # Simon (2026-12-15): the owner's hint for each of co-op's own
        w = word_of(ch.get(k), HINT_ROOM)
        if w:
            out["coop_hints"][k] = w
    cn = raw.get("coop_names") if isinstance(raw.get("coop_names"), dict) else {}
    for k, pad, _g in COOP_KINDS:                       # Simon (2026-12-14): the owner's names for co-op's entries
        w = word_of(cn.get(k), COOP_NAME_MAX)
        if w and w != pad:
            out["coop_names"][k] = w
    words = raw.get("words") if isinstance(raw.get("words"), dict) else {}
    for k, pad, most in WORDS:
        w = word_of(words.get(k), most)
        if w and w != pad:
            out["words"][k] = w
    out["rows"] = min(out["rows"], rows_fit(out["text"]))  # larger text: fewer rows fit
    pos = raw.get("pos") if isinstance(raw.get("pos"), dict) else {}
    for k in POS_KEYS:                                  # Simon (2026-12-18): PAD's own lines, where the owner put them
        v = pos.get(k)
        if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v):
            dx, dy = (max(-POS_MAX, min(POS_MAX, int(round(x)))) for x in v)
            if dx or dy:
                out["pos"][k] = [dx, dy]
    cols = raw.get("colors") if isinstance(raw.get("colors"), dict) else {}
    for k, default, _w in COLORS:
        v = str(cols.get(k, "")).lower()
        if re.fullmatch(r"#[0-9a-f]{6}", v) and v != default:
            out["colors"][k] = v
    if not out["top_style"]:                            # Simon (2026-12-17): the top's own style, always set
        out["top_style"] = out["style"]
    if out["top_style"] == "step" and out["hold"] == "none":
        out["hold"] = "both"                            # no BACK step and no hold: no way back
    if out["hold"] == "action":                         # Simon (2026-12-19): Action held goes back, so a quick press
        out["action"] = "pick"                          # can't play an entry - only Start plays then
    return out


def why_not(opts, key, value, tree=None):
    """The page's reason a choice would leave the menu with no way back, or "" when it is fine. *tree*: the layout,
    whose folders' own styles count too (a folder set to Step through needs the hold)."""
    o = dict(clean_options(opts))
    o[key] = value
    if o["top_style"] == "step" and o["hold"] == "none":
        return ("The start menu is shown as Step with no BACK step, so it needs a flipper hold to go back. Drag the BACK "
                "item onto the Start menu box, or pick List, to turn the hold off.")
    if o["hold"] == "none" and tree and any(n.get("style") == "step" for _p, n in _walk(clean(tree))):
        return ("A folder is shown as Step with no BACK step, so it needs a flipper hold to go back. Drag the BACK item "
                "onto that folder, or pick List for it, first.")
    return ""


def folder_styles(tree, opts=None):
    """``[(card path, style)]`` for the folders with a style of their own, as the card names them
    (:func:`card_tree`)."""
    return [(_path(p, n), n["style"]) for p, n in _walk(card_tree(clean(tree), opts)) if n.get("style")]


def options(project):
    """The project's menu style and List settings (:func:`clean_options`; Step through when none are kept)."""
    return clean_options(_raw(project)) if project else clean_options(None)


def load_unused(project):
    """Simon (2026-12-14: "we don't have any way to remove or add an item - removing to make it dormant - invisible to
    the user. As with the service menu"): the folders and entries the owner moved to Not used - off the card, kept with
    their contents and help lines to put back (:func:`clean`); [] when none. Simon (2026-12-17): the game's own entries
    the owner hid before PAD drew the whole menu are here too (:func:`takeover_tree`)."""
    if not project:
        return []
    return takeover_tree(project, _raw(project))[1]


#: the options a layout kept before PAD drew the whole start menu used for the game's own entries and co-op's own -
#: read once by :func:`takeover_tree`, then gone (the tree holds those entries itself)
OLD_KEYS = ("own_order", "own_hide", "ours_pos", "chal_hide", "own_text", "coop_own", "top")


def _store(data, project, opts, tree, unused):
    """The sidecar's record for *tree* / *unused* (:func:`clean`) and *opts*, as PAD draws the whole start menu: the
    version, and whether co-op's games went in (so they are added once only)."""
    rec = {k: v for k, v in clean_options(opts).items() if k not in OLD_KEYS}
    rec.update(tree=clean(tree), v=LAYOUT_V)
    old = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    had = [n for _p, n in list(_walk(tree)) + list(_walk([u for u in unused or [] if not u.get("auto")]))]
    rec[TOUR_KEY] = TOUR_SEEN if old.get(TOUR_KEY) == TOUR_SEEN or any(is_challenge(n, BATTLE_TOURNEY) for n in had) \
        else True
    unused = [n for n in unused or [] if not n.get("auto")]     # PAD's own there is worked out at each read (_docked)
    if has_coop_games(tree) or has_coop_games(unused or []) or (opts or {}).get("coop_added"):
        rec["coop_added"] = True
    if unused:
        rec["unused"] = clean(unused)
    data[STAGED_KEY] = rec


def has_own_entries(tree):
    """PR #101 review: whether *tree* holds one of the game's own entries - it is then the whole start menu, not PAD's
    folders alone."""
    def walk(nodes):
        return any(isinstance(n, dict) and (n.get("game") in ("own", "comp") or walk(n.get("items") or []))
                   for n in nodes if n)
    return walk(tree or [])


def save(project, tree, unused=None, from_map=False):
    """Keep *tree* as the project's start menu and, when given, *unused* as its Not used list. *from_map*: *tree* is
    the map's - the whole start menu as it showed it. Otherwise (PAD's example or plain menu, a layout file kept
    before PAD drew the whole menu) *tree* is PAD's folders alone: the game's own entries and co-op's games go round
    them as :func:`takeover_tree` reads an old layout. None: back to the plain menu (the style and settings with it)."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    old = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    if tree is None:
        data.pop(STAGED_KEY, None)
        tree, unused = takeover_tree(project, {})
        _store(data, project, None, tree, unused)
        staged_changes.save(project, data)
        return tree
    keep = unused if unused is not None else (old.get("unused") if isinstance(old.get("unused"), list) else [])
    if from_map:
        tree = clean(tree)
        opts = old
    else:
        base = {k: v for k, v in old.items() if k not in ("v", "tree", "unused", "coop_added") + OLD_KEYS}
        tree, made_unused = takeover_tree(project, dict(base, tree=list(tree), unused=list(keep or []), new=True))
        keep, opts = made_unused, old
    _store(data, project, opts, tree, clean(keep or []))
    staged_changes.save(project, data)
    return tree


def save_options(project, **changes):
    """Change the project's menu style / List setting (``style``, ``top_style`` ...); returns them all. Kept beside the
    layout (the plain menu's when there is none yet)."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    old = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    opts = clean_options(dict(clean_options(old), **{k: v for k, v in changes.items() if k in OPTION_KEYS}))
    tree, unused = takeover_tree(project, old)
    _store(data, project, dict(opts, coop_added=old.get("coop_added")), tree, unused)
    staged_changes.save(project, data)
    return opts


#: the options :func:`save_options` takes
#: Simon (2026-12-18: "allow the user to move and reposition all items on the preview screen"): PAD's own lines - a
#: Step screen's help line and a List's panel - moved by (dx, dy) on the 1360 x 768 screen (card ``helppos`` /
#: ``listpos``); the game's own lines move as scene parts (start_screen.move_part)
POS_KEYS = ("help", "list", "bar")   # (2026-12-19: the Step screens' hold bar too)
POS_MAX = 700
OPTION_KEYS = ("pos", "style", "top_style", "hold", "hold_ms", "action", "colors", "width", "rows", "text", "words",
               "dim", "see", "timer", "remind", "holdbar", "track", "bar_attract", "bar_menu",
               "coop_names", "coop_hints", "step_text", "style_order", "shape_order")


def _walk(tree, path=""):
    """``(path, node)`` for every node, depth first, in the menu's order."""
    for node in tree:
        yield path, node
        if node["kind"] == "folder":
            yield from _walk(node["items"], (path + "/" if path else "") + node["name"])


def _path(path, node):
    return (path + "/" if path else "") + node["name"]


def without_coop(tree):
    """PR #103 review: *tree* for a card with co-op switched off: no co-op entry, and no folder that held only those.
    A card with no coop.cfg reads as co-op always on (pad_mode_runtime.c coop_switched_on), so the entries must not
    reach ``modeselect.cfg``. The game's own entries (OWN_GAMES) stay."""
    out = []
    for n in tree:
        if n["kind"] == "coop" and n.get("game", "coop") not in OWN_GAMES:
            continue
        if n.get("items"):
            kept = without_coop(n["items"])
            if not kept:
                continue
            n = dict(n, items=kept)
        out.append(n)
    return out


def card_tree(tree, opts=None):
    """*tree* as the card lists it. Simon (2026-12-17): the tree is the whole start menu - a List's one PRACTICE step
    is a folder of the tree itself now (:func:`takeover_tree`)."""
    return tree


def arrange(text, tree, start=None, log=None, opts=None, unused=None, own_words=None, comp_flag=None, keys=None):
    """``modeselect.cfg`` *text* (:func:`.mode_select.cfg_text` and Flipper Techniques' lines) laid out as *tree*:
    its other lines first, then ``start``, the menu style's lines (*opts*, :func:`clean_options`: ``style back``,
    ``style list``, ``list_top one``) and the tree's entries in order, with the ``ftq_time`` lines under the
    ``flipper`` folder and the ``mode`` lines under the ``modes`` folder. What the tree has no place for keeps the
    runtime's own folders (FLIPPER TECHNIQUES, GAME MODES) at the end. *log*: ``(text, level)``. *own_words*: the
    game's own entries' big lines as the card has them (:func:`own_words_now`; none: the game's words). *keys*: the
    names the battle's entries have on the machine (:func:`card_keys`).

    Simon (2026-12-17: "create this lot from scratch and replace the Stern system"): ``takeover`` - PAD draws the whole
    start menu, *tree* is all of it (its top level the menu's; an entry may stand there too), the game's own entries
    are entries of it; ``compflag`` - *comp_flag*, the game's FG_PLAYER_COMPETITION_MODE_ACTIVE (:func:`comp_flag_of`),
    for an entry that plays COMPETITION; ``fstyle |<style>`` - the top level's own style."""
    say = log or (lambda *_a: None)
    opts = clean_options(opts)
    tree = card_tree(tree, opts)
    lines = text.splitlines()
    tree_words = ("ftq_time ", "mode ", "mode\t", "start ", "hold ", "modes_folder ", "ftq_folder ", "style ",
                  "list_ends ", "list_top ", "help ", "back_hold ", "back_ms ", "action_entry ", "color ",
                  "list_width ", "list_rows ", "list_text ", "list_dim ", "list_see ", "list_timer ", "remind ", "holdbar ", "holdbar_attract ", "holdbar_menu ", "barpos ", "bar_track ", "helppos ", "listpos ", "phrase ", "fword ", "swap_ms ", "coopgame ",
                  "coop_own ", "fcaption ", "coophint ", "own_order ", "own_hide ", "ownword ", "sname ", "sorder ", "shorder ",
                  "ours_pos ", "takeover", "compflag ", "coopname ", "fstyle ", "falt ", "fstart ", "word ", "unplace ", "etime ", "timed ")
    head = [ln for ln in lines if not ln.startswith(tree_words)]
    modes = [ln for ln in lines if ln.startswith(("mode ", "mode\t"))]
    times = [ln for ln in lines if ln.startswith("ftq_time ")]
    tree, unused = expand(None, clean(tree), clean(unused or []), modes=[_mode_name(ln) for ln in modes],
                          flipper=bool(times), practice=True)
    out = list(head)
    if start:
        out.append("start %d" % int(start))
    # Simon (2026-12-17): PAD draws the whole start menu - the game's own entries and co-op's own off it (the tree's
    # entries play their games), the top level a level of ours
    out.append("takeover")
    if comp_flag and any(n["kind"] == "coop" and n.get("game") == "comp" for _p, n in _walk(tree)):
        out.append("compflag %d" % int(comp_flag))
    if opts["top_style"]:
        out.append("fstyle |%s" % opts["top_style"])
    for g, v in opts["style_order"].items():            # ... co-op's styles in the owner's order (pad_mode_runtime.c sorder)
        if v != list(ORDER_STYLES):
            out.append("sorder %d|%s" % (ORDER_GROUPS.index(g), ",".join(str(ORDER_STYLES.index(st)) for st in v)))
    if opts["shape_order"] and opts["shape_order"] != list(ORDER_SHAPES):   # ... and TEAMS' team games (shorder)
        out.append("shorder %s" % ",".join(str(ORDER_SHAPES.index(x)) for x in opts["shape_order"]))
    for key, v in opts["step_text"].items():            # ... and co-op's own words where the owner changed them
        if v.get("name"):
            out.append("sname @%s|%s" % (key, v["name"]))
        if v.get("phrases"):
            out.append(_phrase_line("@" + key, v["phrases"], v.get("phrase_secs")))
        if v.get("help"):
            out.append("help @%s|%s" % (key, v["help"]))
    if opts["hold"] != "both":                          # Simon (2026-12-14): the modder's controls
        out.append("back_hold %s" % opts["hold"])
    if opts["hold_ms"] != 1000:
        out.append("back_ms %d" % opts["hold_ms"])
    if opts["action"] == "pick":
        out.append("action_entry pick")
    if opts["width"] != WIDTH_DEFAULT:
        out.append("list_width %d" % opts["width"])
    if opts["rows"] != LIST_ROWS:
        out.append("list_rows %d" % opts["rows"])
    if opts["text"] != 100:
        out.append("list_text %d" % opts["text"])
    if opts["dim"] != DIM_DEFAULT:
        out.append("list_dim %d" % opts["dim"])
    if opts["see"] != SEE_DEFAULT:
        out.append("list_see %d" % opts["see"])
    if not opts["timer"]:
        out.append("list_timer off")
    if not opts["remind"]:
        out.append("remind off")
    if not opts["holdbar"]:
        out.append("holdbar off")
    if not opts["bar_attract"]:
        out.append("holdbar_attract off")
    if not opts["bar_menu"]:
        out.append("holdbar_menu off")
    if opts["track"] != 100:
        out.append("bar_track %d" % opts["track"])
    for k in POS_KEYS:                                  # Simon (2026-12-18): PAD's own lines moved on the preview
        if k in opts.get("pos", {}):
            out.append("%spos %d %d" % (k, opts["pos"][k][0], opts["pos"][k][1]))
    for k in WORD_KEYS:                                 # Simon (2026-12-14): the owner's words for the menu
        if k in opts["words"]:
            out.append("word %s|%s" % (k, opts["words"][k]))
    for k in COLOR_KEYS:                                # ... and colours
        if k in opts["colors"]:
            out.append("color %s %s" % (k, opts["colors"][k][1:]))
    for full, st in [(_path(p, n), n["style"]) for p, n in _walk(tree) if n.get("style")]:   # each folder's own style
        if len(full) <= PATH_MAX:
            out.append("fstyle %s|%s" % (full, st))
    for p, n in _walk(tree):                            # Simon (2026-12-23): the Step folders whose text swaps
        if n.get("alt") and n.get("style") != "list" and len(_path(p, n)) <= PATH_MAX:
            out.append("falt %s" % _path(p, n))
    for p, n in _walk(tree):                            # Simon (2026-12-24): what Start plays on a closed folder
        if n.get("start") and len(_path(p, n)) <= PATH_MAX:
            to = "" if n["start"] == "normal" else start_path(p, n)
            if to is not None:
                out.append("fstart %s|%s" % (_path(p, n), to))
    for path, node in _walk(tree):                      # Simon (2026-12-15): each folder's own helper text
        for k, w in (node.get("words") or {}).items():
            if len(_path(path, node)) <= PATH_MAX:
                out.append("fword %s|%s|%s" % (_path(path, node), k, w))
    for path, node in _walk(tree):                      # ... and the phrases a name line swaps with
        if node.get("phrases") and len(_path(path, node)) <= PATH_MAX:
            out.append(_phrase_line(_path(path, node), node["phrases"], node.get("phrase_secs")))
    if opts["style"] == "back":
        out.append("style back")
    if opts["style"] == "list":
        out.append("style list")
    # Simon (2026-12-20: "no folder is special"): each game mode and Flipper Techniques length is an entry where the map
    # put it - its folder named before its line (pad_mode_runtime.c msel_arm and ftq_line read the folder line by line);
    # what is in Not used is left off the card; a mode or length the map has no place for keeps the card's old place
    by_mode = {_mode_name(ln): ln for ln in modes}
    flipper_on = bool(times)
    entries = 0
    mode_at = ftq_at = None                            # the folder the last mode / length line was named under
    for path, node in _walk(tree):                     # Simon (2026-12-14): each help line, by its node's path
        if node.get("help") and len(_path(path, node)) <= PATH_MAX:
            out.append("help %s|%s" % (_path(path, node), node["help"]))
    for path, node in _walk(tree):
        full = _path(path, node)
        kind = node["kind"]
        timed = len(node.get("times") or []) > 1       # its lengths open as a folder of the entry's own name
        if (len(path) > PATH_MAX if kind in ENTRY_KINDS + ("mode", "time") and not timed else len(full) > PATH_MAX):
            say("Practice menu: %s is too deep a folder for the machine (%d characters at most), so it is left off."
                % (full.replace("/", " > "), PATH_MAX), "warning")
            continue
        if kind == "coop":                              # Simon (2026-12-15): a co-op entry (2026-12-17: the top too)
            out.append("coopgame %s|%s|%d|%d" % (path, node["name"], game_kind_no(node["game"]),
                                                  STYLE_NO[node["coop_style"]]))
            entries += max(1, len(node.get("times") or []))
        elif kind == "pmode":                           # Simon (2026-12-18): a mode's own challenge, where the map put it
            key = (keys or {}).get(node["orig"], node["orig"])
            out.append("place %s|%s%s" % (path, key, "|" + node["name"] if node["name"] != key else ""))
            entries += max(1, len(node.get("times") or []))
        elif kind == "timed":                           # PAD-2778: a timed game, wherever the map put it
            out.append("timed %s|%s" % (path, node["name"]))
            entries += 1
        if kind in ("coop", "pmode") and node.get("times"):   # Simon (2026-12-20): ... timed (pad_mode_runtime.c tim_entry)
            out.append("etime %s|%s|%s" % (path, node["name"], ",".join(str(m) for m in node["times"])))
        if kind == "hold":
            if node.get("times"):                       # Simon (2026-12-14): a timed free practice
                out.append("ttime %s|%s|%s" % (path, node["name"], ",".join(str(m) for m in node["times"])))
                entries += len(node["times"])
            else:
                out.append("hold %s|%s" % (path, node["name"]))
                entries += 1
        elif kind == "mode" and node.get("orig") in by_mode:
            if mode_at != path:
                out.append("modes_folder %s" % path)
                mode_at = path
            ln = by_mode.pop(node["orig"])
            out.append(_mode_renamed(ln, node["name"]) if node["name"] != node["orig"] else ln)
            if node.get("times"):                       # Simon (2026-12-14): a game mode's lengths, after its line
                out.append("mtime %s|%s" % (node["name"], ",".join(str(m) for m in node["times"])))
                entries += len(node["times"]) - 1
            entries += 1
        elif kind == "time" and flipper_on:
            if ftq_at != path:
                out.append("ftq_folder %s" % path)
                ftq_at = path
            named = node["name"] != _minutes_words(node["minutes"])
            out.append("ftq_time %d%s" % (node["minutes"], " " + node["name"] if named else ""))
            entries += 1
    gone = {n.get("orig") for _p, n in _walk(clean(unused or [])) if n["kind"] == "mode"}
    rest = [ln for o, ln in by_mode.items() if o not in gone]
    if rest:                                            # the game's modes the map has no place for: beside the others
        home = modes_home(tree)                         # (PAD-2420), else in GAME MODES, last
        home = _path(*home) if home else MODES_HOME
        out.append("modes_folder %s" % (home if len(home) <= PATH_MAX else MODES_HOME))
        out += rest
        entries += len(rest)
    for path, node in _walk(clean(unused or [])):      # Simon (2026-12-20): a mode's own challenge in Not used
        if node["kind"] == "pmode":
            out.append("unplace %s" % (keys or {}).get(node["orig"], node["orig"]))
    if entries > ENTRIES_MAX:
        say("Practice menu: %d entries, but the machine shows only the first %d." % (entries, ENTRIES_MAX), "warning")
    return "\n".join(out) + "\n"


TIMES_MAX = 12                                      # lengths a timed entry offers at most
TIME_MAX = 120                                      # minutes (the runtime's limit)


def times_of(raw):
    """An entry's lengths in minutes as the card takes them: whole minutes 1 to :data:`TIME_MAX`, each once, in the
    owner's order, at most :data:`TIMES_MAX`; [] when none."""
    out = []
    for v in raw if isinstance(raw, (list, tuple)) else ():
        try:
            m = int(v)
        except (TypeError, ValueError):
            continue
        if 1 <= m <= TIME_MAX and m not in out:
            out.append(m)
    return out[:TIMES_MAX]


def entry_key(text):
    """An entry of a folder PAD fills, as the page and the card name it before the owner's name for it: capitals, one
    space between words, at most 39 characters (:func:`game_modes`)."""
    return " ".join(str(text or "").split()).upper()[:39]


def _mode_name(line):
    """A ``mode`` line's name as the page lists it (``mode<TAB>route n<TAB>name``, :func:`entry_key`)."""
    return entry_key(line.split("\t")[-1]) if "\t" in line else ""


def _mode_renamed(line, name):
    """*line* with the owner's *name* for its mode."""
    return line.rsplit("\t", 1)[0] + "\t" + name


def _time_words(line):
    """An ``ftq_time`` line's entry as the machine names it: 10 MINUTES, 1 MINUTE."""
    try:
        from . import flipper_techniques as FT
        return FT.entry_words(int(line.split()[1]))
    except (IndexError, ValueError):
        return ""


def summary(tree, opts=None):
    """The layout in words for the log: each top folder and how many entries are in it, then the menu style."""
    opts = clean_options(opts)
    parts = []
    for node in tree:
        if node["kind"] == "folder":
            n = sum(1 for _p, x in _walk(node["items"]) if x["kind"] != "folder")
            parts.append("%s (%d)" % (node["name"], n))
        else:
            parts.append(node["name"])
    if opts["style"] == "step":
        return ", ".join(parts) + " (stepped through one at a time; both flipper buttons held go back)"
    if opts["style"] == "back":
        return ", ".join(parts) + " (stepped through one at a time, with a BACK step; both flipper buttons held go back)"
    return ", ".join(parts) + " (as a list)"


#: what PAD draws for the game's start menu on the Practice menu page (Simon, 2026-12-13: "a mockup of the game screen -
#: note that we would need to cater for different machines ... This would require some logic in PAD to pull the menu
#: system in from that machine ... just allow for it"). Spike 2's start menu as Godzilla 1.16 shows it; ``source`` says
#: where the picture came from, so a later reading of the machine's own menu can stand in for PAD's.
#: the start menu's co-op entries (pad_mode_runtime.c team_menu_kinds): ``(key, the runtime's name, co-op grid group)``.
#: With the style chooser (co-op's characters) the menu has CO-OP PLAY and one TEAM PLAY (its step asks which team
#: game); without it CO-OP PLAY and the three team games
COOP_KINDS = (("coop", "CO-OP PLAY", "coop"), ("teams", "TEAM PLAY", "teams"), ("2v2", "TEAM PLAY 2 VS 2", "teams"),
              ("2v1", "TEAM PLAY 2 VS 1", "teams"), ("3v1", "TEAM PLAY 3 VS 1", "teams"))
COOP_ENTRIES = tuple(n for _k, n, _g in COOP_KINDS)
COOP_NAME_MAX = 24


def _picks(CP, project):
    """Simon (2026-12-17, the emulator showed STANDARD with one entry where the map had three): whether the card's co-op
    lets players pick characters - the pick ticked and characters to pick (coop_play.character_lines writes ``pick
    on`` only then). load_characters always gives a record, so its truth was always yes."""
    got = CP.load_characters(project) or {}
    return bool(got.get("pick") and got.get("list"))


def coop_entries(project, opts=None):
    """Simon (2026-12-14: "don't hard code any changes to them, maintain current functionality but wherever possible
    expose the ability to do whatever the user wants"): the co-op entries this card's start menu gets, each ``{key,
    pad, name, group, hidden}`` - hidden when co-op's own grid offers that group no style (Not used on the map); []
    without co-op"""
    try:
        from . import coop_play as CP
        if not project or not CP.load(project):
            return []
        chooser = _picks(CP, project)
        mask = CP.load_grid(project)
    except Exception:                                   # noqa: BLE001 - co-op unreadable: none shown
        return []
    names = clean_options(opts)["coop_names"]
    keys = ("coop", "teams") if chooser else ("coop", "2v2", "2v1", "3v1")
    out = []
    for key, pad, group in COOP_KINDS:
        if key in keys:
            on = any(mask & CP.grid_bit(group, st) for st in CP.STYLES_DEFAULT)
            out.append({"key": key, "pad": pad, "name": names.get(key, pad), "group": group, "hidden": not on})
    return out

def style_of(node):
    """The version an entry plays (``default`` for :data:`ASK`)."""
    st = node.get("coop_style") or ASK
    return "default" if st == ASK else st


def play_key(node):
    """What the entry *node* plays, as a folder's ``start`` names it ("" for a folder, a blank entry, or one whose timer
    opens lengths of its own). It stays the same when the entry is renamed or moved inside the folder."""
    if node.get("times"):
        return ""
    if node["kind"] == "coop":
        return "coop:%s:%s" % (node.get("game", "coop"), style_of(node))
    if node["kind"] == "time":
        return "time:%d" % node.get("minutes", 0)
    if node["kind"] == "timed":
        return "timed:game"
    return "%s:%s" % (node["kind"], node.get("orig") or node["name"]) if node["kind"] in ("mode", "pmode") else ""


def start_path(path, folder):
    """The full path of the entry the *folder* at *path* starts (its ``start``), as the machine names it; None when it
    is not in the folder any more (the folder's own default then)."""
    for p, n in _walk(folder["items"], _path(path, folder)):
        if play_key(n) == folder.get("start"):
            return _path(p, n)
    return None


def versions_for_asked(project, tree, every=False):
    """Simon (2026-12-24: "What should NEVER happen is that this appears"): *tree* with each co-op or team entry that let
    co-op ask for the version at ball 1 (``ask``) as a folder of its versions, under the same name - Start plays the
    default one, Action opens them. With no versions to pick (yet), or a timer on it, it stays an entry that plays the
    default version."""
    try:
        from . import coop_play as CP
        chooser = bool(project) and _picks(CP, project)
        mask = CP.load_grid(project) if chooser else 0
    except Exception:                                   # noqa: BLE001 - co-op unreadable: no versions
        chooser, mask = False, 0
    word = {"coop": "CO-OP", "2v2": "2 VS 2", "2v1": "2 VS 1", "3v1": "3 VS 1"}
    out = []
    for n in tree or ():
        if isinstance(n, dict) and isinstance(n.get("items"), list) and n["items"]:
            n = dict(n, items=versions_for_asked(project, n["items"], every))
        if isinstance(n, dict) and n.get("kind") == "coop" and (
                n.get("coop_style") == "ask" or not n.get("coop_style") and n.get("game", "coop") not in OWN_GAMES):
            game = n.get("game", "coop")
            n = dict(n, coop_style="normal" if game == "comp" else ASK)
            if chooser and game in word and not n.get("times"):
                group = "coop" if game == "coop" else "teams"
                sts = [st for st in CP.STYLES_DEFAULT if every or mask & CP.grid_bit(group, st)]
                if len(sts) > 1:
                    f = _n(n.get("name"), "folder", [_coop_entry("%s %s" % (word[game], st.upper()), game, st,
                                                                 [COOP_STYLE_WORDS[st]]) for st in sts])
                    f.update({k: n[k] for k in ("help", "phrases", "phrase_secs") if n.get(k)})
                    n = f
        out.append(n)
    return out


def default_version(project):
    """The version the service menu has as co-op's default on a new card (its DEFAULT STYLE row's starting value, else
    the Co-op page's), for the page's preview: ``normal`` / ``characters`` / ``enhanced``."""
    names = [st for st, n, _l in COOP_STYLES if n]
    try:
        from . import coop_play as CP
        from . import menu_settings as MS
        from . import service_menu as SM
        if not project or not _picks(CP, project):
            return "normal"
        if MS.ALT_STYLE in SM.on_keys(project):
            v = (SM.load(project).get("values") or {}).get(MS.ALT_STYLE)
            if isinstance(v, int) and 1 <= v <= len(names):
                return names[v - 1]
        st = CP.load_style(project)
        return st if st in names else "normal"
    except Exception:                                   # noqa: BLE001 - unreadable: as the game is
        return "normal"


def _coop_entry(name, game, style, phrases=()):
    node = _n(name, "coop")
    node["game"], node["coop_style"] = game, style
    if phrases:
        node["phrases"] = list(phrases)
        node["phrase_secs"] = [2] * (1 + len(phrases))
    return node


#: co-op's own words on its start menu steps (pad_mode_runtime.c sty_menu_words / TEAM_SHAPE_DOES)
COOP_STYLE_WORDS = {"normal": "THE GAME AS IT IS", "characters": "NO SPECIAL ABILITIES", "enhanced": "POWERS UP YOUR TEAM"}
COOP_SHAPE_WORDS = {"2v2": "4 PLAYERS, 2 PER TEAM", "2v1": "3 PLAYERS, 2 AGAINST 1", "3v1": "4 PLAYERS, 3 AGAINST 1"}
#: Simon (2026-12-15): the keys of co-op's own start menu steps the owner may word (pad_mode_runtime.c sty_owner_key):
#: each style of each game (the runtime's sty_label), TEAMS' team games, and co-op's own entries by the runtime's kind
STY_LABELS = ("CO-OP", "STANDARD", "CHALLENGE", "2 VS 2", "2 VS 1", "3 VS 1")
#: the grid's groups as the runtime numbers them (sty_group), co-op's styles and TEAMS' team games in co-op's own order
ORDER_GROUPS = ("standard", "coop", "teams", "challenge")
ORDER_STYLES = ("normal", "characters", "enhanced")
ORDER_SHAPES = ("2v2", "2v1", "3v1")
STEP_STYLES = ("NORMAL", "CHARACTERS", "ENHANCED")
COOP_ENTRY_KIND = {"coop": 1, "teams": 9, "2v2": 4, "2v1": 3, "3v1": 5}
STEP_KEYS = tuple("style/%s/%s" % (g, st) for g in STY_LABELS for st in STEP_STYLES) \
    + tuple("shape/%s" % w for w in ("2 VS 2", "2 VS 1", "3 VS 1")) + tuple("coop/%d" % k for k in sorted(set(COOP_ENTRY_KIND.values()))) \
    + tuple("chal/%d" % n for n in range(8))     # Simon (2026-12-15: "Do the challenges"): the game's own challenges
#: co-op's own words for a step, as its code letters them today, 1.5 s each (sty_menu_words / sty_menu_shape_words /
#: sty_menu_rest_words): the map shows them until the owner changes them
COOP_STEP_SECS = 1.5


def coop_step_words(key, team="YOUR TEAM"):
    """Co-op's own words for step *key* (:data:`STEP_KEYS`), the line's first words first."""
    kind, _s, rest = key.partition("/")
    if kind == "style":
        game, _s, st = rest.rpartition("/")
        does = {"NORMAL": "THE GAME AS IT IS", "CHARACTERS": "NO SPECIAL ABILITIES", "ENHANCED": "POWERS UP " + team}[st]
        return ["%s %s" % (game, st), does, "ACTION SELECTS"]
    if kind == "shape":
        g = {"2 VS 2": "2v2", "2 VS 1": "2v1", "3 VS 1": "3v1"}[rest]
        return ["TEAMS " + rest, COOP_SHAPE_WORDS[g], "ACTION SELECTS"]
    return ["", "ACTION TO CHOOSE"]                      # co-op's entry: its own name, then this


def coop_today(project, opts=None, every=False):
    """Simon (2026-12-15: "please check that we can duplicate its current functions and then edit them as needed"):
    co-op's start menu entries as this card has them, made of practice menu folders and co-op entries - each game and
    style the grid gives on its own entry, with co-op's own words as its phrases ([] without co-op). Simon (2026-12-15:
    "DO NOT treat coop entries any differently at all"): *opts* - the names, help, phrases and order the owner gave
    co-op's own screens carry onto the folders and entries. *every* (Simon, 2026-12-22): every game and style this title
    could have, co-op on or not ([] for a title that takes no co-op)."""
    try:
        from . import coop_play as CP
        if not project or not (every or CP.load(project)):
            return []
        if every and CP.title_refusal(CP.project_title(project)):
            return []
        chooser = _picks(CP, project)
        mask = CP.load_grid(project)
    except Exception:                                   # noqa: BLE001 - co-op unreadable: nothing to copy
        return []
    o = clean_options(opts)
    order = o["style_order"]
    styles = lambda group: [st for st in (order.get(group) or CP.STYLES_DEFAULT)   # noqa: E731
                            if every or mask & CP.grid_bit(group, st)]
    word = {"2v2": "2 VS 2", "2v1": "2 VS 1", "3v1": "3 VS 1"}
    shapes = [(g, word[g]) for g in (o["shape_order"] or ORDER_SHAPES)]
    named = lambda key, pad: o["coop_names"].get(key, pad)   # noqa: E731

    def worded(node, key, help_key=None):
        """*node* with the owner's words for co-op's step *key* (its name, help and phrases), else co-op's own."""
        t = o["step_text"].get(key) or {}
        if t.get("name"):
            node["name"] = t["name"]
        if t.get("phrases"):
            node["phrases"], node["phrase_secs"] = list(t["phrases"]), list(t["phrase_secs"])
        hl = t.get("help") or (o["coop_hints"].get(help_key) if help_key else "")
        if hl:
            node["help"] = hl
        return node

    def lone(folder):
        """2026-12-24 (emulator: Action had to be pressed twice): a folder of one game asks nothing - it opened on its own
        name again, and Start on it began a plain game. It is the game itself, under the folder's name."""
        if every or len(folder["items"]) != 1 or folder["items"][0]["kind"] != "coop":
            return folder
        node = dict(folder["items"][0], name=folder["name"])
        node.update({k: folder[k] for k in ("help", "phrases", "phrase_secs") if folder.get(k)})
        return node

    out = []
    if not chooser:                                     # no characters: one entry a game, no style step
        if styles("coop"):
            out.append(_n(named("coop", "CO-OP PLAY"), "folder",
                          [worded(_coop_entry(named("coop", "CO-OP PLAY"), "coop", ASK), "coop/1", "coop")]))
        if styles("teams"):
            out.append(_n(named("teams", "TEAM PLAY"), "folder",
                          [worded(_coop_entry(named(g, "TEAM PLAY " + w), g, ASK, [COOP_SHAPE_WORDS[g]]),
                                  "coop/%d" % COOP_ENTRY_KIND[g], g) for g, w in shapes]))
        return _captioned([lone(f) for f in out])
    if styles("coop"):
        out.append(worded(_n(named("coop", "CO-OP PLAY"), "folder",
                             [worded(_coop_entry("CO-OP " + st.upper(), "coop", st, [COOP_STYLE_WORDS[st]]),
                                     "style/CO-OP/" + st.upper()) for st in styles("coop")]), "coop/1", "coop"))
    if styles("teams"):
        teams = []
        for g, w in shapes:
            folder = _n("TEAMS " + w, "folder", [worded(_coop_entry(w + " " + st.upper(), g, st, [COOP_STYLE_WORDS[st]]),
                                                        "style/%s/%s" % (w, st.upper())) for st in styles("teams")])
            folder["phrases"], folder["phrase_secs"] = [COOP_SHAPE_WORDS[g]], [2, 2]
            teams.append(lone(worded(folder, "shape/" + w)))
        out.append(worded(_n(named("teams", "TEAM PLAY"), "folder", teams), "coop/%d" % COOP_ENTRY_KIND["teams"],
                          "teams"))
    return _captioned([lone(f) for f in out])


def own_folders(project, opts=None):
    """Simon (2026-12-16: "Yes, do them"): the game's own STANDARD and CHALLENGE as folders of the map's own, made the way
    the machine offers them now - ``{entry: folder}``, each marked ``from`` the entry. STANDARD: one entry per style co-op's
    own step offers on it (NORMAL plays the game's own game), else one STANDARD entry. CHALLENGE: an entry per challenge
    the start menu lists (a folder of its styles where co-op's step offers more than one). The owner's words for the
    game's entries and co-op's steps go with them. Nothing for an entry the game does not have."""
    o = clean_options(opts)
    names, chooser, mask, order = {}, False, 0, o["style_order"]
    try:
        from . import coop_play as CP
        if project and CP.load(project):
            chooser = _picks(CP, project)
            mask = CP.load_grid(project)
            names = dict(zip(CP.STYLES_DEFAULT, [x[0] for x in CP.STYLES]))
    except Exception:                                   # noqa: BLE001 - co-op unreadable: no style steps
        chooser = False
    words = own_words_now(project) if project else {}

    def styles(group):
        if not chooser:
            return []
        from . import coop_play as CP
        got = [st for st in (order.get(group) or CP.STYLES_DEFAULT) if mask & CP.grid_bit(group, st)]
        return got if len(got) > 1 else []

    def worded(node, key):
        t = o["step_text"].get(key) or {}
        if t.get("name"):
            node["name"] = t["name"]
        if t.get("phrases"):
            node["phrases"], node["phrase_secs"] = list(t["phrases"]), list(t["phrase_secs"])
        if t.get("help"):
            node["help"] = t["help"]
        return node

    def own_entry(name, game, style):
        node = _n(name, "coop")
        node["game"], node["coop_style"] = game, style
        return node

    def dressed(folder, entry):
        folder["from"], folder["caption"] = entry, entry
        t = o["own_text"].get(entry) or {}
        if t.get("help"):
            folder["help"] = t["help"]
        if t.get("phrases"):
            folder["phrases"], folder["phrase_secs"] = list(t["phrases"]), list(t["phrase_secs"])
        return folder

    out = {}
    std = words.get("STANDARD", "STANDARD")
    sts = styles("standard")
    out["STANDARD"] = dressed(_n(std, "folder", [worded(own_entry("%s %s" % (std, names.get(st, st).upper()), "own", st),
                                                        "style/STANDARD/%s" % names.get(st, st).upper()) for st in sts]
                                 or [own_entry(std, "own", "normal")]), "STANDARD")
    chals, hidden = game_challenges(project) if project else [], set(o["chal_hide"])
    idx = game_challenge_indexes(project) if project else []
    items = []
    for n, name in enumerate(chals):
        if n < len(idx) and str(idx[n]) in hidden:
            continue
        name = (o["step_text"].get("chal/%d" % n) or {}).get("name") or name
        cs = styles("challenge")
        if cs:
            items.append(_n(name, "folder", [own_entry("%s %s" % (name, names.get(st, st).upper()), "chal%d" % n, st)
                                             for st in cs]))
        else:
            items.append(worded(own_entry(name, "chal%d" % n, "normal"), "chal/%d" % n))
    if items:
        out["CHALLENGE"] = dressed(_n(words.get("CHALLENGE", "CHALLENGE"), "folder", items), "CHALLENGE")
    return out


def coop_due(project, raw):
    """Simon (2026-12-15: "DO NOT treat coop entries any differently at all ... ANYTHING that can be changed in the menu
    must be exposed and be adjustable with our new system"): whether co-op's own start menu entries still stand and
    become the map's own folders now - co-op is on the card, its own entries are not switched off (``coop_own``) and
    the layout *raw* (the sidecar's record) holds no co-op game yet. Once the layout is kept they are the map's, with
    co-op's own entries off; co-op itself (its games, styles and the operator's rows) runs as before."""
    raw = raw if isinstance(raw, dict) else {}
    if raw.get("v") == LAYOUT_V:                        # Simon (2026-12-17): added once, then the owner's
        return (not raw.get("coop_added") and not has_coop_games(raw.get("tree") if isinstance(raw.get("tree"), list)
                                                                 else []) and bool(coop_today(project, raw)))
    if raw.get("coop_own") == "off":
        return False
    if isinstance(raw.get("tree"), list) and has_coop_games(raw["tree"]):
        return False
    return bool(coop_today(project, raw))


def game_challenge_indexes(project):
    """The game-mode index of each of the game's challenges on the start menu (the port's comp_menu_challenge_<n>, in
    the order of :func:`game_challenges`), [] when PAD has no port for the game."""
    try:
        from . import coop_play as CP
        from . import mode_project as MP
        prof = CP.project_title(project) if project else None
        if prof is None:
            return []
        port = MP.read_port(MP.port_path(prof))
        out = []
        for n in range(8):
            v = str(port["value"].get("comp_menu_challenge_%d" % n, "")).split("#")[0].strip()
            if not v.isdigit():
                break
            out.append(int(v))
        return out
    except Exception:                                   # noqa: BLE001 - no port: none
        return []


def game_challenges(project):
    """The names of the game's own challenges (CHALLENGE's list on the start menu), from the project's port, in the
    machine's capitals ([] when PAD has no port for the game)."""
    try:
        from . import coop_play as CP
        from . import mode_project as MP
        prof = CP.project_title(project) if project else None
        if prof is None:
            return []
        return [" ".join(str(n).split()).upper() for n in MP._challenges(MP.read_port(MP.port_path(prof)))]
    except Exception:                                   # noqa: BLE001 - no port: no list
        return []


#: the tooltips of the read-only branches (plain words, CLAUDE.md "Words the user reads")
BRANCH_TIPS = {
    "style": "One of co-op's styles: the player picks how to play. Which styles there are is set on Play options > "
             "Co-op & Teams.",
    "challenge": "One of the game's own challenges.",
    "shape": "One of co-op's team games.",
}


def own_branches(project, opts=None, entries=None):
    """Simon (2026-12-15, the greyed entries on the Attract menu map: "expose all the menu even if it can't be edited"):
    ``{entry name: [node]}`` - what each of the start menu's fixed entries opens on the machine, each node ``{name, tip,
    caption, items?}``, read only. STANDARD: co-op's styles when its style step covers Standard; CHALLENGE: the game's
    own challenges (with co-op's styles when its step covers challenges); CO-OP PLAY: its styles; TEAM PLAY: the three
    team games, each with its styles. An entry that opens nothing is left out."""
    styles, chooser, team = (lambda _g: []), False, "YOUR TEAM"
    try:
        from . import coop_play as CP
        if project and CP.load(project):
            chooser = _picks(CP, project)
            mask = CP.load_grid(project)
            try:
                team = " ".join(str(CP.team_words(project) or "YOUR TEAM").split()).upper() or "YOUR TEAM"
            except Exception:                           # noqa: BLE001 - co-op's own default
                team = "YOUR TEAM"
            names = dict(zip(CP.STYLES_DEFAULT, [s[0] for s in CP.STYLES]))
            order = clean_options(opts)["style_order"]
            styles = lambda g: [names[st] for st in (order.get(g) or CP.STYLES_DEFAULT) if mask & CP.grid_bit(g, st)]   # noqa: E731
    except Exception:                                   # noqa: BLE001 - co-op unreadable: no style steps
        pass
    leaf = lambda name, kind, cap: {"name": name, "tip": BRANCH_TIPS[kind], "caption": cap}   # noqa: E731
    # Simon (2026-12-15): each step's key (STEP_KEYS) and co-op's own words for it, for the map to change
    keyed = lambda node, key: dict(node, key=key, words=coop_step_words(key, team), secs=COOP_STEP_SECS)   # noqa: E731
    # a style step only where the player has more than one style to pick (co-op's characters on the card)
    step = lambda g, cap: ([keyed(leaf(s, "style", cap), "style/%s/%s" % ("CHALLENGE" if g == "challenge" else cap, s))   # noqa: E731
                            for s in styles(g)] if chooser and len(styles(g)) > 1 else [])
    out = {}
    if step("standard", "STANDARD"):
        out["STANDARD"] = step("standard", "STANDARD")
    ch = []
    idx = game_challenge_indexes(project)
    for i, name in enumerate(game_challenges(project)):
        node = dict(leaf(name, "challenge", "CHALLENGE"), key="chal/%d" % i)   # its own words (no co-op words)
        if i < len(idx):
            node["index"] = idx[i]
        if step("challenge", "CHALLENGE"):
            node["items"] = step("challenge", name)
        ch.append(node)
    if ch:
        out["CHALLENGE"] = ch
    for e in entries if entries is not None else coop_entries(project, opts):
        if e["hidden"] or not chooser:
            continue
        if e["key"] == "coop" and step("coop", "CO-OP"):
            out[e["name"]] = step("coop", "CO-OP")
        elif e["key"] == "teams" and styles("teams"):
            shapes = []
            shape_word = {"2v2": "2 VS 2", "2v1": "2 VS 1", "3v1": "3 VS 1"}
            for w in [shape_word[x] for x in (clean_options(opts)["shape_order"] or ORDER_SHAPES)]:
                node = keyed(leaf("TEAMS " + w, "shape", "TEAMS"), "shape/" + w)
                if step("teams", "TEAMS"):
                    node["items"] = step("teams", w)
                shapes.append(node)
            out[e["name"]] = shapes
    return out


def styles_off(project):
    """Simon (2026-12-15): co-op's styles switched off in its grid (Play options > Co-op & Teams), as ``[group, style]``,
    for the map's Not used list - only with co-op's characters on the card (no style step without them), never a style
    co-op always offers (CP.GRID_ALWAYS)."""
    try:
        from . import coop_play as CP
        if not project or not CP.load(project) or not _picks(CP, project):
            return []
        mask = CP.load_grid(project)
        return [[g, st] for g in CP.GRID_GROUPS for st in CP.STYLES_DEFAULT
                if not mask & CP.grid_bit(g, st) and (g, st) not in CP.GRID_ALWAYS]
    except Exception:                                   # noqa: BLE001 - co-op unreadable: none
        return []


def _captioned(folders):
    """Co-op's folders lettered as co-op's own entries are: CO-OP or TEAMS big over the name."""
    for f in folders:
        if f["kind"] != "folder":                       # (an entry: its name is the big line)
            continue
        f["caption"] = "CO-OP" if f["name"] == "CO-OP PLAY" else "TEAMS"
    return folders


SPIKE2_SCREEN = {
    "source": "pad",
    "title": "CHOOSE YOUR MODE OF PLAY",
    "own": ["STANDARD", "COMPETITION", "CHALLENGE"],
    # the line under each of the game's own entries (Godzilla 1.16, emulator)
    "own_sub": {"STANDARD": "NORMAL PLAY", "COMPETITION": "ALL RANDOMNESS REMOVED"},
    "group": "PRACTICE",
    "change": "USE FLIPPERS TO CHANGE",
    "open": "ACTION TO OPEN",
    "pick": "START TO SELECT",
    "hold": "NOT SET UP YET",
    "goback": "ACTION TO GO BACK",                      # Simon (2026-12-14): a BACK step
    # Simon (2026-12-13): the List (pad_mode_runtime.c flist_show / flist_help)
    "rows": LIST_ROWS,
    "back": "BACK",
    "help": {"entry": "FLIPPERS: UP / DOWN   START: PLAY   HOLD BOTH FLIPPERS: BACK",
             "folder": "FLIPPERS: UP / DOWN   ACTION: OPEN   START: PLAY   HOLD BOTH FLIPPERS: BACK",
             "hold": "FLIPPERS: UP / DOWN   NOT SET UP YET   HOLD BOTH FLIPPERS: BACK",
             "back": "FLIPPERS: UP / DOWN   ACTION: BACK   HOLD BOTH FLIPPERS: BACK"},
}


def own_words_now(project):
    """``{entry: its big line's words on the card}`` for the game's own entries the Text tab renamed ({} none)."""
    try:
        from ...core import text_manifest
        rows = text_manifest.load(project) or []
    except Exception:                                   # noqa: BLE001 - no text list: the game's words
        return {}
    out = {}
    for e in OWN_ENTRIES:
        rep = next((r.get("replacement") for r in rows if r.get("original") == e and r.get("replacement")), "")
        if rep:
            out[e] = " ".join(str(rep).split()).upper()
    return out


def list_help(opts=None):
    """The List's button help for each kind of row, as pad_mode_runtime.c flist_help writes it for *opts*' hold."""
    o = clean_options(opts)
    hold = {"both": "   HOLD BOTH FLIPPERS: BACK", "left": "   HOLD LEFT FLIPPER: BACK",
            "right": "   HOLD RIGHT FLIPPER: BACK", "action": "   HOLD ACTION: BACK", "none": ""}[o["hold"]]
    pad = {k: w for k, w, _n in WORDS}
    out = {kind: o["words"].get("help_" + kind) or pad["help_" + kind] + hold
           for kind in ("entry", "folder", "hold", "back")}
    # an entry inside a folder, where Action chooses it (the owner's own words still win)
    out["choose"] = o["words"].get("help_entry") or "FLIPPERS: UP / DOWN   ACTION: SELECT   START: PLAY" + hold
    return out


def svc_rows():
    """Simon (2026-12-18): the service menu rows that switch each kind of start menu box - {tag: [[key, name], ...]}
    from menu_settings.START_MENU, in the menu's own order - for the map's shortcut on every box."""
    from . import menu_settings as MS
    out = {}
    for key, (_ad, _cap, name, _w) in MS.SETTINGS.items():
        for tag in MS.START_MENU.get(key, ()):
            out.setdefault(tag, []).append([key, name])
    return out


def screen(project=None, opts=None):
    """The start menu the page draws for *project*'s game (:data:`SPIKE2_SCREEN` until PAD reads a machine's own), its
    List's help and colours as *opts* set them. Simon (2026-12-17: "create this lot from scratch and replace the Stern
    system"): PAD draws the whole start menu, so the game's own entries and co-op's own are not drawn beside the map's
    (they are entries of the map now): ``takeover``, and ``coop_on`` whether the card has co-op for an entry to play."""
    o = clean_options(opts)
    pad = {k: w for k, w, _n in WORDS}
    word = lambda k: o["words"].get(k) or pad[k]              # noqa: E731
    coop_on = bool(coop_entries(project, o))
    games = [[g, label] for g, _n, label in COOP_GAMES] + [["own", "Standard (the game's own)"]]
    if game_has_comp(project):                          # Simon (2026-12-17): the game's own COMPETITION
        games.append(["comp", "Competition (the game's own)"])
    games += [["chal%d" % n, name.title()] for n, name in enumerate(game_challenges(project) if project else [])]
    gated, names = topper_challenge(project), game_challenges(project) if project else []
    more = dict(takeover=True, timed_on=_timed_on(project), battle=battle_entry(project),   # Simon (2026-12-22): what Not used says of each
                topper_game="chal%d" % names.index(gated) if gated and gated in names else "", coop_on=coop_on, hint_room=HINT_ROOM, coop_games=games, coop_own="off",
                coop_styles=[[st, label] for st, _n, label in COOP_STYLES],
                default_version=default_version(project),
                coop_today=[], own_game=[], own_hidden=[], own_branches={}, own_folders={}, ours_pos=None, own_all=[],
                chal_hide=[], chal_names={}, styles_off=[], top_style=o["top_style"], svc_rows=svc_rows())
    return dict(SPIKE2_SCREEN, own=[], coop=[], coop_entries=[], **more, help=list_help(o), rows=o["rows"],
                width=o["width"], group=word("group"), back=word("back"),
                hints={"open": word("hint_open"), "back": word("hint_back"), "hold": word("hint_hold"),
                       "play": word("hint_play")},
                pad_words={k: w for k, w, _n in WORDS}, folder_keys=list(FOLDER_WORD_KEYS),
                swaps=list(SWAPS), swap_default=SWAP_DEFAULT, phrase_gap_ms=PHRASE_GAP_MS, phrases_max=PHRASES_MAX,
                words=dict(o["words"]), word_list=[[k, w, n] for k, w, n in WORDS],
                text=o["text"],
                colors={k: o["colors"].get(k, d) for k, d, _w in COLORS})


def game_modes(project):
    """The names of the game's own modes the card's GAME MODES folder lists, from the project's port ([] when PAD has
    no port for the game)."""
    try:
        from . import coop_play as CP
        from . import mode_project as MP
        from . import game_mode_start as GMS
        prof = CP.project_title(project) if project else None
        if prof is None:
            return []
        return [" ".join(str(m.get("label", "")).split()).upper()[:39]
                for m in GMS.modes_for_port(MP.port_path(prof), practice=True)]
    except Exception:                                   # noqa: BLE001 - no port: the page says so
        return []


def problems(tree, opts=None):
    """``{path: why}`` for the nodes the Write would leave off (too deep). Simon (2026-12-17): an entry may stand at the
    top of the menu now."""
    out = {}
    for path, node in _walk(tree):
        full = _path(path, node)
        timed = len(node.get("times") or []) > 1
        if (len(path) if node["kind"] in ENTRY_KINDS and not timed else len(full)) > PATH_MAX:
            out[full] = "Too deep for the machine: the folder names come to more than %d characters." % PATH_MAX
    # Simon (2026-12-20): the machine knows a folder by its name - two boxes of one name side by side become one there
    # (pad_mode_runtime.c frame_path_under), and a timed entry opens as a folder of its own name
    def same(items, path):
        seen = {}
        for n in items:
            key = n["name"]
            opens = n["kind"] == "folder" or len(n.get("times") or []) > 1
            if key in seen and (opens or seen[key]):
                out[_path(path, n)] = ("Another box beside it has the same name, so on the machine they become one. "
                                       "Rename one of them.")
            seen[key] = seen.get(key, False) or opens
            if n["kind"] == "folder":
                same(n["items"], _path(path, n))
    same(tree, "")
    folders = [_path(p, n) for p, n in _walk(tree) if n["kind"] == "folder"]
    for full in folders[FOLDERS_MAX:]:
        out[full] = ("The machine keeps the style of %d folders at most, so this one shows in the start menu's own "
                     "style." % FOLDERS_MAX)
    return out


#: the folders whose own style the machine keeps (pad_mode_runtime.c FSTYLES)
FOLDERS_MAX = 64


def comp_flag_of(game_elf):
    """The game's FG_PLAYER_COMPETITION_MODE_ACTIVE (its flag name table's index), read off the card's game program,
    for an entry that plays COMPETITION (None when it can't be read: the game-mode pick alone then)."""
    try:
        from . import portchallenge as PC
        from . import prolonged_comp as PCo
        names = PC.flag_names(PC.Elf(game_elf))
        return names.index(PCo.FLAG) if PCo.FLAG in names else None
    except Exception:                                   # noqa: BLE001 - unreadable: none
        return None
