"""Accessibility on a Spike 2 card (PAD-1589; docs/plans/pad1589_accessibility.md): colour-blind insert colours and
spoken scores.

**Colour-blind insert colours.** The game tells its shots apart by the colours of its RGB inserts (red, orange,
yellow, green, cyan, blue, purple, magenta), and for a player with red-green colour blindness red, orange, yellow and
green collapse onto one colour; with blue-yellow, yellow/orange and blue/purple pairs do. A preset moves each hue to
another round the colour wheel - in the same order, red and white staying as they are, the brightness kept - chosen so
the game's colours stay apart as that player sees them (:data:`PRESETS`, tuned on the Machado 2009 simulation; the
worst pair of the game's colours goes from 7.8 to 26.0 CIE76 apart for red-green, 16.7 to 30.1 for blue-yellow:
tests/test_pad1589_accessibility.py). On the card the mode runtime repaints every RGB insert the game lights in the
preset's colour, on a light layer of its own over the game's (pad_mode_runtime.c "accessibility"); a one-colour insert
glows in its own lens's colour and cannot change. The same integer maths is here (:func:`remap`), in the runtime
(``acc_remap``), in the emulator's playfield window (tools/spike2_emu/playfield.py) and in the Modes tab's Light shows
preview (modes_lightshows.js ``cvdRemap``): the test holds the copies together.

**Spoken scores.** At the end of each ball the machine says the player's number and score ("player two, one million
two hundred thousand five hundred"), from number words the Write makes with the computer's own voice and adds to the
card's sounds (:data:`WORDS`, :func:`make_words`) on a request the game never plays; holding the left flipper button
for two seconds in attract says each player's last score again. Off to start with: SPOKEN SCORES in the service menu.

**Captions** (PAD-2337). Each callout's words on the game's screen while it plays (:mod:`.captions`).

The project sidecar keys: ``colour_blind: {"on": true, "preset": "red_green"}``, ``spoken_scores: {"on": true}``. The
runtime's file beside it on the card: ``access.cfg``."""

#: the project sidecar's keys
CVD_KEY = "colour_blind"
SPOKEN_KEY = "spoken_scores"
CAPTIONS_KEY = "captions"
#: PAD-2609: the project's own lamp colours, ``{"on": true, "map": {"red": "#00b4a0"}}`` (core.lamp_colours)
LAMP_COLOURS_KEY = "lamp_colours"
#: PAD-2410: how the captions look (core CAPTION_LOOK), only what differs from the defaults; kept with captions off
CAPTION_LOOK_KEY = "caption_look"
#: the runtime's file beside the mode runtime (/usr/local/padmode on a card, /dump in the rig)
CFG_NAME = "access.cfg"

# the maker-free parts live in core (PAD-2138)
from ...core.accessibility import (  # noqa: F401
    PRESETS,
    PRESET_ORDER,
    DEFAULT_PRESET,
    GAME_COLOURS,
    CVD_MENU_VALUES,
    CVD_MENU_HELP,
    SPOKEN_MENU_HELP,
    CAPTIONS_MENU_HELP,
    CAPTION_LOOK,
    CAPTION_LOOK_KEYS,
    CAPTION_LOOK_OF,
    caption_look_row,
    clean_caption_look,
    _tdiv,
    _anchors,
    remap,
    preset_value,
    WORDS,
    W,
    _below_thousand,
    number_words,
    say_score,
    spoken,
    NO_VOICE,
    voice,
    WORDS_REV,
    _SAPI,
    make_words,
    trim_silence,
)


# ---- the project's settings -----------------------------------------------------------------------------------------

def _raw(project, key):
    if not project:
        return {}
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(key)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: nothing asked
        return {}
    return raw if isinstance(raw, dict) else {}


def load_cvd(project):
    """The colour-blind preset the project puts on its card (``"red_green"``, ``"blue_yellow"``), or ``""``."""
    raw = _raw(project, CVD_KEY)
    if not raw.get("on"):
        return ""
    return raw.get("preset") if raw.get("preset") in PRESETS else DEFAULT_PRESET


def preset_of(project):
    """The preset the project's preview shows (picked even while the tick is off), default red-green."""
    p = _raw(project, CVD_KEY).get("preset")
    return p if p in PRESETS else DEFAULT_PRESET


def save_cvd(project, on, preset=None):
    """Tick (or untick) the colour-blind insert colours, *preset* the one the card starts on; returns what it was."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(CVD_KEY) if isinstance(data.get(CVD_KEY), dict) else {}
    was = {"on": bool(raw.get("on")), "preset": raw.get("preset") if raw.get("preset") in PRESETS else DEFAULT_PRESET}
    preset = preset if preset in PRESETS else was["preset"]
    if on or preset != DEFAULT_PRESET:
        data[CVD_KEY] = {"on": bool(on), "preset": preset}
    else:
        data.pop(CVD_KEY, None)
    staged_changes.save(project, data)
    return was


def lamp_colours(project):
    """PAD-2609: ``{"on": bool, "map": {colour: "#rrggbb"}}``, the project's own lamp colours; the map is kept while
    they are switched off."""
    from ...core import lamp_colours as LC
    raw = _raw(project, LAMP_COLOURS_KEY)
    return {"on": bool(raw.get("on")), "map": LC.clean(raw.get("map"))}


def load_lamp_colours(project):
    """The map the project puts on its card, ``{}`` for none (switched off, or no colour changed)."""
    mine = lamp_colours(project)
    return mine["map"] if mine["on"] else {}


def save_lamp_colours(project, on, picks):
    """Keep the project's own lamp colours; returns what they were."""
    from ...core import lamp_colours as LC
    from ...core import staged_changes
    was = lamp_colours(project)
    data = staged_changes.load(project)
    picks = LC.clean(picks)
    if on or picks:
        data[LAMP_COLOURS_KEY] = {"on": bool(on), "map": picks}
    else:
        data.pop(LAMP_COLOURS_KEY, None)
    staged_changes.save(project, data)
    return was


def load_spoken(project):
    """Whether the project's card says the scores."""
    return bool(_raw(project, SPOKEN_KEY).get("on"))


def save_spoken(project, on):
    """Tick (or untick) spoken scores; returns what it was."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    was = bool((data.get(SPOKEN_KEY) or {}).get("on")) if isinstance(data.get(SPOKEN_KEY), dict) else False
    if on:
        data[SPOKEN_KEY] = {"on": True}
    else:
        data.pop(SPOKEN_KEY, None)
    staged_changes.save(project, data)
    return was


def load_captions(project):
    """PAD-2337: whether the project's card shows the callouts' words."""
    return bool(_raw(project, CAPTIONS_KEY).get("on"))


def save_captions(project, on):
    """Tick (or untick) captions; returns what it was."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    was = bool((data.get(CAPTIONS_KEY) or {}).get("on")) if isinstance(data.get(CAPTIONS_KEY), dict) else False
    if on:
        data[CAPTIONS_KEY] = {"on": True}
    else:
        data.pop(CAPTIONS_KEY, None)
    staged_changes.save(project, data)
    return was


def caption_look(project):
    """PAD-2410: how the project's captions look, ``{"words": 1, "size": 1, "place": 0, "color": 0, "back": 1}``
    (choice numbers of CAPTION_LOOK). A start value picked for the row on the Service menu tab counts first: it is the one the row gets."""
    out = clean_caption_look(_raw(project, CAPTION_LOOK_KEY))
    if project:
        from . import service_menu
        rows = service_menu.load(project)["values"]          # counted from 1
        picked = {k: rows[v["key"]] - 1 for k, v in CAPTION_LOOK.items() if v["key"] in rows}
        out = clean_caption_look(dict(out, **{k: n for k, n in picked.items()
                                              if 0 <= n < len(CAPTION_LOOK[k]["choices"])}))
    return out


def save_caption_look(project, look):
    """Keep how the captions look (missing parts: as they are); returns what it was. A start value the Service menu tab
    had for one of the rows goes, so the two never disagree."""
    from ...core import staged_changes
    from . import service_menu
    was = caption_look(project)
    now = clean_caption_look(dict(was, **look))
    mine = service_menu.load(project)
    if any(k in mine["values"] for k in CAPTION_LOOK_KEYS):
        mine["values"] = {k: v for k, v in mine["values"].items() if k not in CAPTION_LOOK_KEYS}
        service_menu.save(project, mine)
    data = staged_changes.load(project)
    keep = {k: n for k, n in now.items() if n != CAPTION_LOOK[k]["default"]}
    if keep:
        data[CAPTION_LOOK_KEY] = keep
    else:
        data.pop(CAPTION_LOOK_KEY, None)
    staged_changes.save(project, data)
    return was


#: what each needs of the card's port (the runtime's lights and sounds)
LAMP_DATA = ("lamp_layers",)
SOUND_SITES = ("sound_lookup",)
#: PAD-2337: a caption follows the request to the recording it plays, then that recording's channel
CAPTION_SITES = ("sound_lookup", "sound_worker")
CAPTION_DATA = ("sound_channels",)
NO_TITLE = "The app cannot tell which game this project is for."
NO_LAMPS = "The app does not know where %s keeps its insert lights yet, so it cannot recolor them."
NO_CAPTIONS = "The app cannot follow which callout %s is playing yet, so it cannot show the words."
NO_SOUND = "The app cannot add sounds of its own to %s yet, so it cannot say the scores."
#: PAD-1607: a title whose inserts each have one fixed color (its port names no RGB insert: Star Wars ELG, James Bond
#: 60th LE, Jurassic Park): the runtime leaves those alone, so the colors would change nothing
NO_RGB = "%s's inserts each have one color of their own, so there is nothing for the color-blind colors to change."
#: PAD-2609
NO_COLORS_A64 = "%s runs on Spike 3, where the app cannot change the lamp colors yet."
#: PAD-1607: a Spike 3 card's words ride a carrier, a request of the game's it never plays, measured per build
#: (:data:`.mode_sounds.TITLES_A64`)
NO_CARRIER_A64 = ("The app does not know a sound of %s's that the game never plays yet, which the spoken numbers need "
                  "on a Spike 3 card, so it cannot say the scores.")


def is_spike3(prof):
    # parity: dispatch, each era has its own spoken-score path
    return prof is not None and getattr(prof, "arch", "arm") == "a64"


#: PAD-1607: the spoken words' carriers on the Spike 3 builds with no modes' carriers (mode_sounds.TITLES_A64; kept
#: apart so the modes' own sounds stay off these builds until proven): requests of ONE sound id whose recording is
#: mono, 1.5-2.6 s and named by no other request, none of them played in an emulator census (attract and a 3-ball game
#: with every playfield switch pressed, the sound log on), longest first. Request 24 (2.52 s on every title: the
#: framework's own, which Star Wars ELG's Spike 2 census heard played) is never one. The words only swap the carrier's
#: record while one of them is being said, so a carrier the game plays at another moment still plays its own sound.
#: PAD-2505: each title's newest build has its carriers in TITLES_A64 now, for the words and the modes' own sounds alike.
SPEAK_CARRIERS_A64 = {
    "fallout_le_0_82_spike3": (1296, 1290, 1288, 1293, 1294),
    "pokemon_le_0_82_spike3": (416, 442, 578, 471, 526),
    "pokemon_le_0_87_spike3": (469, 495, 633, 524, 581),     # PAD-1727: its census heard 468 and 466, as Pro's
    "pokemon_pro_0_87_spike3": (469, 495, 633, 524, 581),
    "star_wars_2025_le_0_96_spike3": (232, 281, 622, 701, 98),
    "star_wars_2025_pro_0_84_spike3": (224, 269, 557, 636, 93),
    "transformers_mtmte_le_0_96_spike3": (867, 865, 841, 874, 1058),
    "walking_dead_remastered_le_0_92_spike3": (596, 775, 83, 160, 221),
}


def carrier_calls(prof):
    """PAD-1607: the requests a Spike 3 build's spoken words may ride (its measured carriers' calls), or ``()``."""
    from . import mode_sounds as MSo
    if not is_spike3(prof):  # parity: dispatch, each era has its own carrier table
        return ()
    c = MSo.profile_carriers(prof.key)
    if c is not None:
        return tuple(int(r) for r in c.calls)
    return tuple(SPEAK_CARRIERS_A64.get(prof.key, ()))


def flipper_hold_ok(prof):
    """PAD-1607: whether the runtime can see the left flipper button held in attract on ``prof``'s title (the scores
    said on it): a Spike 3 port needs its switch edges (``site switch_edge``, as the handicaps' flippers), a Spike 2 one has its switch drain."""
    if not is_spike3(prof):  # parity: dispatch, each era has its own button check
        return True
    from . import mode_project as MP
    try:
        return "switch_edge" in MP.read_port(MP.port_path(prof)).get("site", {})
    except (OSError, MP.ModeProjectError):
        return False


def title_refusal(prof, what):
    """Why ``prof``'s title cannot take *what* (``"cvd"``, ``"colors"``, ``"spoken"``, ``"captions"``), or ``""``. PAD-1607: a Spike 3 title by its
    64-bit port as a Spike 2 one by its own, and its spoken words need a carrier (:func:`carrier_calls`)."""
    if prof is None:
        return NO_TITLE
    if what == "colors":
        if is_spike3(prof):  # parity: PAD-2609 ships the project's own lamp colours on Spike 2 first
            return NO_COLORS_A64 % prof.label
        what = "cvd"                                    # the same inserts, by the same layer
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return (NO_LAMPS if what == "cvd" else NO_CAPTIONS if what == "captions" else NO_SOUND) % prof.label
    if what == "captions":
        ok = all(s in port.get("site", {}) for s in CAPTION_SITES) and all(d in port.get("data", {})
                                                                           for d in CAPTION_DATA)
        return "" if ok else NO_CAPTIONS % prof.label
    if what == "cvd":
        if not all(d in port.get("data", {}) for d in LAMP_DATA) or not port.get("lamp"):
            return NO_LAMPS % prof.label
        if not any(len(ids) == 3 and all(ids) for _n, ids, _m in port["lamp"]):
            return NO_RGB % prof.label              # PAD-1607: nothing the colors could change
        return ""
    if not all(s in port.get("site", {}) for s in SOUND_SITES) or "scores" not in port.get("data", {}) \
            and "scores32" not in port.get("data", {}):
        return NO_SOUND % prof.label
    if is_spike3(prof) and not carrier_calls(prof):  # parity: dispatch, each era has its own carrier check
        return NO_CARRIER_A64 % prof.label
    return ""


def cfg_text(cvd_preset="", cvd_setting=0, spoken=False, spoken_setting=0, flippers=(0, 0), only=False,
             captions=False, captions_setting=0, look=None, look_settings=None, colors=None):
    """``access.cfg``: ``cvd <default value> <row address>`` (address 0: no row, the preset always on), ``colors <the nine
    colours shown>`` (PAD-2609: the project's own map, in the order of core.lamp_colours.COLOURS), ``spoken <row
    address> <left flipper switch>,<right>`` (address 0: always on), ``captions <row address> <font set>`` (address 0:
    always on; the words are in ``captions.cfg``), ``caplook <what> <value> <row address>`` for each part of how they
    look (PAD-2410; address 0: no row, always that value), ``only`` when the card carries no modes."""
    lines = ["# PAD-1589: color-blind insert colors and spoken scores (pad_mode_runtime.c \"accessibility\")"]
    if cvd_preset:
        lines.append("cvd\t%d\t0x%x" % (preset_value(cvd_preset), int(cvd_setting or 0)))
    if colors:
        from ...core import lamp_colours as LC
        lines.append("colors\t" + ",".join("0x%06x" % c for c in LC.targets(colors)))
    if spoken:
        lines.append("spoken\t0x%x\t%d,%d" % (int(spoken_setting or 0), int(flippers[0] or 0), int(flippers[1] or 0)))
    if captions:
        from .captions import FONT_NAME
        lines.append("captions\t0x%x\t%s" % (int(captions_setting or 0), FONT_NAME))
        for k, n in clean_caption_look(look).items():
            lines.append("caplook\t%s\t%d\t0x%x" % (k, n, int((look_settings or {}).get(k) or 0)))
    if only:
        lines.append("only")
    return "\n".join(lines) + "\n"
