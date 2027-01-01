"""The playfield's lights while the players are asked for their initials after a game: the effects to pick from, the color
and the speed, for every maker whose machine can play them. Spike 1's are kept in the project
(:mod:`..plugins.stern.spike1_initials_lights`, PAD-2700), a Jersey Jack game's in its mode folder's ``scorefeed.cfg``
(:mod:`..plugins.mode_feed`, PAD-2816)."""
import re

LABEL = "Playfield lights"
TIP = "Plays on the playfield's lights from \"Send scores?\" until the last player is done. Flashers stay off."
COLOR_TIP = "The color of the lights. Lamps that have only one color change in brightness."
SPEED_TIP = "How fast the lights change."
NONE = "none"
#: the effects: (value, the tab's word, its number in s1_initials.h, whether it takes a color). jjp_initials.c reads the value
EFFECTS = (("fire", "Fire", 1, False), ("sparkle", "Sparkle", 2, True), ("pulse", "Pulse", 3, True),
           ("chase", "Chase", 4, True), ("rainbow", "Rainbow", 5, False), (NONE, "No lights", 0, False))
#: and how many eighths of a step each 1/15 second takes; under 8 the lamps fade from step to step
SPEEDS = (("slowest", "Slowest", 1), ("slower", "Slower", 2), ("slow", "Slow", 4), ("normal", "Normal", 8), ("fast", "Fast", 16))
DEFAULT = {"effect": "fire", "color": "#ff8000", "speed": "normal"}
FIELDS = {"effect": "lights", "color": "lights color", "speed": "lights speed"}


class LightsError(Exception):
    """In words for the person."""


def good(field, v):
    if field == "color":
        return isinstance(v, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", v))
    return v in [e[0] for e in (EFFECTS if field == "effect" else SPEEDS)]


def clean(got):
    """What of *got* is a pick of ours."""
    return {k: v for k, v in got.items() if k in DEFAULT and good(k, v)} if isinstance(got, dict) else {}


def picked(got, field, value):
    """The picks *got* with *value* for *field* (:data:`FIELDS`), without those that are as they come."""
    if field not in DEFAULT or not good(field, value):
        raise LightsError("There is no such setting for the lights.")
    if field == "color":
        value = value.lower()
    return {k: v for k, v in dict(clean(got), **{field: value}).items() if v != DEFAULT[k]}


def effect(choice):
    return next(e for e in EFFECTS if e[0] == choice["effect"])


def row(choice):
    """The Network tab's row for *choice*, ``{effect, color, speed}``."""
    return {"label": LABEL, "tip": TIP, "color_tip": COLOR_TIP, "speed_tip": SPEED_TIP, "effect": choice["effect"],
            "color": choice["color"], "speed": choice["speed"], "has_color": effect(choice)[3],
            "has_speed": choice["effect"] != NONE,
            "effects": [{"value": e[0], "label": e[1]} for e in EFFECTS],
            "speeds": [{"value": s[0], "label": s[1]} for s in SPEEDS]}


def shown(choice, field):
    """The pick of *field* in words, for the log and the history."""
    v = choice[field]
    return v if field == "color" else next(e[1] for e in (EFFECTS if field == "effect" else SPEEDS) if e[0] == v).lower()


def said(choice):
    """What a Write says of the lights: ``"fire on the playfield lights"``, or ``""`` for none."""
    e = effect(choice)
    return "" if e[0] == NONE else "%s on the playfield lights" % e[1].lower()


# ---- a mode folder's scorefeed.cfg -----------------------------------------------------------------------------------
def cfg_words(picks):
    """``["fire", "#ff8000", "slow"]`` for the ``lights`` line, or ``[]`` with everything as it comes."""
    got = dict(DEFAULT, **clean(picks))
    return [got["effect"], got["color"], got["speed"]] if got != DEFAULT else []


def cfg_read(words):
    """The picks that :func:`cfg_words` wrote."""
    got = clean(dict(zip(("effect", "color", "speed"), words)))
    return {k: v for k, v in got.items() if v != DEFAULT[k]}
