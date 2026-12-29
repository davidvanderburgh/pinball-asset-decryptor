"""A project's own lamp colours (PAD-2609): each colour the game lights its inserts in, shown as a colour of the user's.

The maker-free part: the game's colours in order (:data:`COLOURS`, accessibility.GAME_COLOURS), what a map may hold
(:func:`clean`) and the integer maths (:func:`remap`), which the card's runtime (pad_mode_runtime.c ``own_remap``) and
the app's playfield picture (webui lightfx.js ``ownRemap``) copy byte for byte: tests/test_pad2609_lamp_colours.py.

A colour-blind preset only turns the hue; here red may become white, pink or a dark green. So the map is kept as what
each colour changes by, and a colour between two of the game's changes by the blend of its two neighbours' changes. A
colour nobody changed comes back bit for bit, and a dimmer red shows as a dimmer version of what red became.
"""
import re

from .accessibility import GAME_COLOURS, _tdiv

#: the game's colours, in the order the card's file lists them: eight round the wheel, then white
COLOURS = tuple(GAME_COLOURS)
WHITE = "white"
NAMES = {k: k.capitalize() for k in COLOURS}
_HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def _hue(r, g, b, mx, d):
    """The hue in tenths of a degree, as accessibility.remap reckons it."""
    if mx == r:
        h = _tdiv(600 * (g - b), d)
    elif mx == g:
        h = _tdiv(600 * (b - r), d) + 1200
    else:
        h = _tdiv(600 * (r - g), d) + 2400
    return h % 3600


def _rgb(c):
    return (c >> 16) & 255, (c >> 8) & 255, c & 255


def _hue_of(c):
    r, g, b = _rgb(c)
    return _hue(r, g, b, max(r, g, b), max(r, g, b) - min(r, g, b))


#: the eight hues round the wheel, closed by red again
HUES = tuple(_hue_of(GAME_COLOURS[k]) for k in COLOURS if k != WHITE) + (3600,)


def clean(raw):
    """``{colour: "#rrggbb"}``: *raw*'s entries that name one of the game's colours and a colour other than its own."""
    out = {}
    for k in COLOURS:
        v = raw.get(k) if isinstance(raw, dict) else None
        if isinstance(v, str) and _HEX.match(v) and int(v[1:], 16) != GAME_COLOURS[k]:
            out[k] = v.lower()
    return out


def targets(picks):
    """The nine colours (0xRRGGBB) the game's are shown in, in :data:`COLOURS` order."""
    picks = clean(picks)
    return tuple(int(picks[k][1:], 16) if k in picks else GAME_COLOURS[k] for k in COLOURS)


def remap(rgb, picks):
    """``rgb`` (0xRRGGBB) as the map *picks* (:func:`clean`'s) shows it."""
    return remap_to(rgb, targets(picks))


def remap_to(rgb, to):
    """:func:`remap` with the nine colours themselves (:func:`targets`)."""
    r, g, b = _rgb(rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    h = _hue(r, g, b, mx, d) if d else 0
    i = 0
    while i < 7 and h >= HUES[i + 1]:
        i += 1
    j = (i + 1) % 8
    out = 0
    for sh, v in ((16, r), (8, g), (0, b)):
        def delta(k):
            return ((to[k] >> sh) & 255) - ((GAME_COLOURS[COLOURS[k]] >> sh) & 255)
        a = delta(i)
        dh = a + _tdiv((delta(j) - a) * (h - HUES[i]), HUES[i + 1] - HUES[i])
        v += _tdiv(d * dh + mn * delta(8), 255)
        out |= max(0, min(255, v)) << sh
    return out


# ---- the makers with a title.cfg (PAD-2635): ``lamp_colours = red ff8800, blue 00ff40`` ------------------------------

def title_text(on, picks):
    """title.cfg's ``lamp_colours`` value: the changed colours; ``on`` for a tick with none yet, ``off, ...`` keeps the
    picks of an unticked one, "" is none of it."""
    got = ", ".join("%s %s" % (k, v[1:]) for k, v in clean(picks).items())
    return got or "on" if on else "off, " + got if got else ""


def title_map(MJ, value):
    """``(on, picks)`` of title.cfg's ``lamp_colours`` *value*, read by the makers' own reader *MJ*."""
    bad, on, got = MJ.parse_lamp_colours(value)
    return (False, {}) if bad else (on, clean({k: "#%06x" % c for k, c in got.items()}))


def offered(mfr):
    """Whether *mfr*'s current platform can show the project's own lamp colours: where it recolours for color blind."""
    from . import accessibility
    return accessibility.offered(mfr)
