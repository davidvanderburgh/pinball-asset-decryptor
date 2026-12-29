"""The year recap as a video (PAD-2548): the numbers of :func:`.year_recap.recap`, played on a dot-matrix display.

The display is 160 by 90 dots in shades of amber, drawn with numpy; every dot is 8 pixels, so the video is 1280 x 720.
Each scene is a function that draws the display at a time, a pinball rolls the next one in, and the score ticks and
chimes are made here too: nothing in it is a maker's.
"""
from __future__ import annotations

import math
import os
import tempfile
import unicodedata
import wave

import numpy as np

from . import video_paint

W, H, DOT, FPS = 160, 90, 8, 30
SIZE = (W * DOT, H * DOT)
RATE = 48000
ROLL = 0.55                                               # seconds a ball takes to roll a scene in
DIM, MID, FULL = 0.3, 0.6, 1.0
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")

#: the letters of core/dots.js, which says how they are written; tests/test_pad2548_year_recap.py holds them together
GLYPHS = {
    "A": "0e11111f111111", "B": "1e11111e11111e", "C": "0e11101010110e", "D": "1e11111111111e",
    "E": "1f10101e10101f", "F": "1f10101e101010", "G": "0e11101711110f", "H": "1111111f111111",
    "I": "0e04040404040e", "J": "0702020202120c", "K": "11121418141211", "L": "1010101010101f",
    "M": "111b1515111111", "N": "11191915131311", "O": "0e11111111110e", "P": "1e11111e101010",
    "Q": "0e11111115120d", "R": "1e11111e141211", "S": "0f10100e01011e", "T": "1f040404040404",
    "U": "1111111111110e", "V": "11111111110a04", "W": "1111111515150a", "X": "11110a040a1111",
    "Y": "1111110a040404", "Z": "1f01020408101f",
    "0": "0e11131519110e", "1": "040c040404040e", "2": "0e11010204081f", "3": "1f02040201110e",
    "4": "02060a121f0202", "5": "1f101e0101110e", "6": "0608101e11110e", "7": "1f010204080808",
    "8": "0e11110e11110e", "9": "0e11110f01020c",
    " ": "00000000000000", ".": "00000000000c0c", ",": "000000000c0408", "!": "04040404040004",
    "-": "0000001f000000", ":": "000c0c000c0c00", "'": "0c040800000000", "?": "0e110102040004",
    "/": "00010204081000", "&": "0c12140815120d", "+": "0004041f040400", "#": "0a0a1f0a1f0a0a",
    "%": "18190204081303", "(": "02040808080402", ")": "08040202020408",
}
_NARROW = ",.:'!"                                         # drawn without the empty columns beside them
# the display has no percent sign of its own in the app; the video needs one
_MORE = {"%": "18190204081303"}


class Cancelled(Exception):
    """The owner pressed Cancel."""


# ---- letters -----------------------------------------------------------------------------------------------------------

def _plain(text):
    """*text* in capitals, without the accents of letters the display has."""
    out = ""
    for ch in str(text).upper():
        bare = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        out += bare if bare in GLYPHS else ch
    return out.replace("’", "'").replace("–", "-")


def _letter(ch):
    g = GLYPHS.get(ch) or _MORE[ch]
    a = np.array([[int(g[y * 2:y * 2 + 2], 16) >> (4 - x) & 1 for x in range(5)] for y in range(7)], bool)
    if ch in _NARROW:
        a = a[:, a.any(0)]
    return a[:, :3] if ch == " " else a


def word(text, scale=1):
    """*text* as an array of lit dots, *scale* dots to one of the letter's."""
    text = _plain(text)
    if all(c in GLYPHS or c in _MORE for c in text):
        gap = np.zeros((7, 1), bool)
        parts = [p for ch in text for p in (_letter(ch), gap)][:-1]
        a = np.hstack(parts) if parts else np.zeros((7, 0), bool)
        return a.repeat(scale, 0).repeat(scale, 1)
    from PIL import Image, ImageDraw                      # a name in letters the display hasn't got
    f = video_paint.font(10 * scale, text)
    box = f.getbbox(text)
    im = Image.new("L", (max(1, box[2] - box[0]), max(1, box[3] - box[1])))
    ImageDraw.Draw(im).text((-box[0], -box[1]), text, font=f, fill=255)
    return np.asarray(im) > 110


def fitting(text, most=3, width=W - 8):
    """:func:`word` as big as fits, at most *most* times; a text too long even at 1 is cut."""
    for scale in range(most, 0, -1):
        a = word(text, scale)
        if a.shape[1] <= width:
            return a
    while text and a.shape[1] > width:
        text = text[:-1].rstrip()
        a = word(text + "..")
    return a


def title_lines(text, width=W - 8):
    """A game's name big on one line, big on two, or small on one."""
    if word(text, 2).shape[1] <= width:
        return [word(text, 2)]
    words = text.split()
    halves = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    halves = [h for h in halves if max(word(s, 2).shape[1] for s in h) <= width]
    if halves:
        return [word(s, 2) for s in min(halves, key=lambda h: abs(len(h[0]) - len(h[1])))]
    return [fitting(text, 1, width)]


# ---- the display -------------------------------------------------------------------------------------------------------

def _tiles():
    """One dot's 8 x 8 pixels in each of 16 shades: ``[shade, y, x, rgb]``."""
    y, x = np.mgrid[0:DOT, 0:DOT] + 0.5 - DOT / 2
    disc = np.clip(DOT * 0.47 + 0.5 - np.hypot(x, y), 0, 1)[..., None]
    back, off, on = (np.array(c, float) for c in ((10, 7, 3), (38, 26, 10), (255, 178, 66)))
    return np.stack([back + (off + (on - off) * (s / 15) ** 1.15 - back) * disc for s in range(16)]).round().astype(np.uint8)


class Display:
    def __init__(self):
        self.dots = np.zeros((H, W), np.float32)
        self._tiles = _tiles()

    def put(self, a, x, y, shade=FULL):
        """The lit dots of *a* with its left top at (*x*, *y*); what is off the display is cut."""
        x, y = int(round(x)), int(round(y))
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + a.shape[1]), min(H, y + a.shape[0])
        if x1 > x0 and y1 > y0:
            part = a[y0 - y:y1 - y, x0 - x:x1 - x]
            self.dots[y0:y1, x0:x1][part] = shade if np.isscalar(shade) else shade[y0 - y:y1 - y, x0 - x:x1 - x][part]

    def mid(self, a, y, shade=FULL):
        self.put(a, (W - a.shape[1]) // 2, y, shade)

    def form(self, a, x, y, t, shade=FULL):
        """*a* forming from dots, as the app's finished messages do: *t* seconds in."""
        yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
        h = np.sin(xx * 127.1 + yy * 311.7) * 43758.5453
        self.put(a & (xx / max(1, a.shape[1]) * 0.55 + (h - np.floor(h)) * 0.35 <= t), x, y, shade)

    def bar(self, x, y, w, h, shade=FULL):
        x, y, w, h = (int(round(v)) for v in (x, y, w, h))
        self.dots[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = shade

    def ball(self, x, y, r, turn=0.0):
        yy, xx = np.mgrid[0:H, 0:W]
        d = np.hypot(xx - x, yy - y)
        self.dots[d <= r + 1] = 0
        self.dots[d <= r] = MID
        self.dots[(d <= r) & (d > r - 1.2)] = FULL
        a = turn - 2.2                                    # the light on it turns as it rolls
        self.dots[np.hypot(xx - x - math.cos(a) * r * .45, yy - y - math.sin(a) * r * .45) <= r * .28] = FULL

    def picture(self):
        """The display as rgb24 pixels."""
        t = self._tiles[(np.clip(self.dots, 0, 1) * 15).round().astype(np.intp)]
        return t.transpose(0, 2, 1, 3, 4).reshape(H * DOT, W * DOT, 3)


def _ease(t):
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _n(v, one, many=""):
    return "%s %s" % (format(v, ","), one if v == 1 else many or one + "s")


def _hours(seconds):
    return _n(round(seconds / 3600), "hour") if seconds >= 3600 else _n(max(1, round(seconds / 60)), "minute")


def _day(date):
    y, m, d = (int(x) for x in date.split("-"))
    return "%s %d" % (MONTHS[m - 1], d)


# ---- the scenes --------------------------------------------------------------------------------------------------------
# each: (seconds, draw(display, t), [(when, sound)])

def _title(r):
    top = fitting("%s's year" % r["player_name"] if r["player"] else "Your year", 2)
    under, year = word("in pinball"), word(str(r["year"]), 4)

    def draw(d, t):
        d.form(top, (W - top.shape[1]) // 2, 8, t - .4)
        d.form(under, (W - under.shape[1]) // 2, 28, t - 1.0, MID)
        d.form(year, (W - year.shape[1]) // 2, 44, t - 1.5)
        for i in range(W // 8):                           # lights chasing round the edge
            on = FULL if (i + int(t * 8)) % 4 == 0 else DIM
            d.bar(i * 8 + 3, 1, 2, 2, on)
            d.bar(W - i * 8 - 5, H - 3, 2, 2, on)
    return 3.6, draw, [(.5, "chime0"), (1.1, "chime1"), (1.7, "chime2"), (2.1, "chime3")]


def _count(r):
    small = [_hours(r["seconds"]) + " of play", "on " + _n(r["days"], "day")]

    def draw(d, t):
        k = _ease((t - .5) / 1.6)
        d.mid(fitting(format(int(round(r["games"] * k)), ","), 5), 10)
        d.mid(word("game played" if r["games"] == 1 else "games played"), 50, MID)
        for i, s in enumerate(small):
            if t > 2.2 + i * .35:
                d.mid(fitting(s, 1), 64 + i * 11)
    return 4.0, draw, [(.5 + 1.6 * (1 - (1 - i / 16) ** (1 / 2.2)), "tick") for i in range(16)] + [
        (2.2, "chime0"), (2.55, "chime2")]


def _months(r):
    most, base, tall = max(r["months"]), 72, 46
    big = r["busiest"]
    said = word("%s: %s" % (MONTHS[big], _n(r["months"][big], "game")))

    def draw(d, t):
        d.mid(word("Month by month"), 4, MID)
        for i, n in enumerate(r["months"]):
            k = _ease((t - .6 - i * .13) / .5)
            h = n / most * tall * k
            hot = i == big and t > 2.9
            d.bar(8 + i * 12, base - h, 9, h, FULL if hot and int(t * 5) % 2 == 0 or hot and t > 4 else MID if n else 0)
            d.bar(8 + i * 12, base, 9, 1, DIM)
            d.put(word(MONTHS[i][0]), 10 + i * 12, base + 3, FULL if hot else MID)
        if t > 2.9:
            d.bar(0, 13, W, 9, 0)
            d.mid(said, 14)
    return 4.6, draw, [(.6 + i * .13, "tick") for i in range(12) if r["months"][i]] + [(2.9, "chime3")]


def _cabinet(d, x, y, t):
    """A little pinball machine with its lights going."""
    d.bar(x, y, 22, 16, DIM)                              # the head
    d.bar(x + 2, y + 2, 18, 8, FULL if int(t * 3) % 2 else MID)
    d.bar(x + 3, y + 12, 16, 2, FULL)                     # its display
    for i in range(24):                                   # the playfield, wider toward the player
        w = 18 + i // 3
        d.bar(x + 11 - w // 2, y + 17 + i, w, 1, DIM)
    for i, (px, py) in enumerate(((5, 20), (15, 21), (10, 25), (4, 30), (17, 30), (11, 34))):
        d.bar(x + px, y + py, 2, 2, FULL if (i + int(t * 6)) % 3 == 0 else MID)
    d.bar(x + 5, y + 38, 5, 1, FULL)
    d.bar(x + 13, y + 38, 5, 1, FULL)
    d.bar(x - 1, y + 41, 24, 5, MID)                      # the cabinet's front and its legs
    d.bar(x, y + 46, 2, 7, DIM)
    d.bar(x + 20, y + 46, 2, 7, DIM)


def _machine(r):
    m = r["machine"]
    room = W - 44
    lines = title_lines(m["title"], room)

    def draw(d, t):
        d.mid(word("Most played"), 4, MID)
        _cabinet(d, 8, 22, t)
        y = 22
        for a in lines:
            d.form(a, 40 + (room - a.shape[1]) // 2, y, t - .6)
            y += a.shape[0] + 4
        y = max(y + 4, 56)
        if t > 1.7:
            a = word(_n(m["games"], "game"))
            d.put(a, 40 + (room - a.shape[1]) // 2, y)
        if t > 2.2:
            a = fitting(m["label"], 1, room) if m["label"] else word(
                "%d%% of all games" % m["share"] if m["machines"] > 1 else _hours(m["seconds"]))
            d.put(a, 40 + (room - a.shape[1]) // 2, y + 12, MID)
    return 4.0, draw, [(.7, "thump"), (1.7, "chime1"), (2.2, "chime2")]


def _score(s, first):
    lines, by = title_lines(s["title"]), " - ".join(x for x in (s["player"], _day(s["date"])) if x)

    def draw(d, t):
        d.mid(word("Best score"), 4, MID)
        y = 18 if len(lines) > 1 else 24
        for a in lines:
            d.mid(a, y)
            y += a.shape[0] + 2
        full = fitting(format(s["score"], ","), 2)
        now = fitting(format(int(s["score"] * _ease((t - .6) / 1.2)), ","), full.shape[0] // 7)
        if t < 1.9 or t > 2.5 or int(t * 10) % 2:         # it blinks once it is there
            d.mid(now, 55)
        if t > 1.9:
            d.mid(fitting(by, 1), 76, MID)
    return (3.4 if first else 3.0), draw, [(.6 + i * .075, "tick") for i in range(16)] + [(1.9, "chime3")]


def _shots(r):
    rows, most = r["shots"], r["shots"][0]["made"]

    def draw(d, t):
        d.mid(word("Favorite shots"), 3, MID)
        for i, s in enumerate(rows):
            k = _ease((t - .6 - i * .35) / .6)
            if k <= 0:
                continue
            y, n = 14 + (5 - len(rows)) * 6 + i * 15, word(format(int(s["made"] * k), ","))
            full = word(format(s["made"], ",")).shape[1]
            d.put(fitting(s["name"], 1, W - full - 10), 3, y)
            d.put(n, W - 3 - full, y)
            d.bar(3, y + 9, (W - 6) * s["made"] / most * k, 3, FULL if i == 0 else MID)
    return 3.4 + .4 * len(rows), draw, [(.6 + i * .35, "chime%d" % (i % 4)) for i in range(len(rows))]


def _night(r):
    n = r["night"]
    top = n["top"]

    def draw(d, t):
        yy, xx = np.mgrid[0:H, 0:W]                       # a moon with a bite out of it, and stars
        d.dots[(np.hypot(xx - 143, yy - 14) <= 9) & (np.hypot(xx - 138.5, yy - 11.5) > 8)] = FULL
        for i in range(16):
            x, y = (i * 53 + 11) % 150, (i * 29 + 3) % 40
            if y > 12 or not 38 < x < 122:
                d.bar(x, y, 1, 1, FULL if (i + int(t * 4)) % 5 == 0 else DIM)
        d.mid(word("Best night"), 4, MID)
        a = fitting(_day(n["date"]), 2, 122)
        d.form(a, (W - a.shape[1]) // 2 - 6, 19, t - .5)
        if t > 1.5:
            a = word(_n(n["games"], "game") + " - " + _hours(n["seconds"]))
            d.bar(0, 43, W, 9, 0)
            d.mid(a, 44)
        if top and t > 2.2:
            d.mid(fitting(top["title"], 1), 60, MID)
            d.mid(fitting(" ".join(x for x in (top["player"], format(top["score"], ",")) if x), 1), 72)
    return 4.6, draw, [(.5, "chime2"), (1.5, "chime1"), (2.2, "chime3")]


def _end(r):
    rows = [_n(r["games"], "game"), _hours(r["seconds"]), _n(r["balls"], "ball")]
    year = word(str(r["year"]), 3)

    def draw(d, t):
        d.mid(word("That was"), 6, MID)
        d.mid(year, 18)
        for i, s in enumerate(rows):
            if t > .8 + i * .35:
                d.mid(word(s), 46 + i * 11)
        d.bar(0, 82, W * _ease((t - 2) / 1), 1, DIM)
        k = (t - 2.2) / 1.6                               # one last ball goes down the drain line
        if 0 < k < 1:
            d.ball(-6 + (W + 12) * k, 79, 3, t * 9)
    return 5.0, draw, [(.8, "chime0"), (1.15, "chime1"), (1.5, "chime2"), (2.2, "roll"), (3.8, "chime3"), (3.8, "chime0")]


def scenes(r):
    """The scenes of a recap; one with nothing to say is left out."""
    if not r["games"]:
        return []
    out = [_title(r), _count(r)]
    if sum(1 for n in r["months"] if n) > 1:
        out.append(_months(r))
    out.append(_machine(r))
    out += [_score(s, i == 0) for i, s in enumerate(r["scores"][:3])]
    if r["shots"]:
        out.append(_shots(r))
    if r["games"] > 1:
        out.append(_night(r))
    return out + [_end(r)]


def frame_at(display, show, i, t):
    """Draw scene *i* of *show* at *t* seconds, the ball still rolling it in at the start."""
    display.dots[:] = 0
    show[i][1](display, t)
    if i and t < ROLL:
        x = -10 + (W + 20) * t / ROLL
        new = display.dots.copy()
        display.dots[:] = 0
        show[i - 1][1](display, show[i - 1][0])
        edge = min(W, max(0, int(x)))
        display.dots[:, :edge] = new[:, :edge]
        display.ball(x, 45 + 10 * math.sin(x / 26 + i), 8, x / 8)


def frames(show):
    display = Display()
    for i, (seconds, _, _) in enumerate(show):
        for n in range(round(seconds * FPS)):
            frame_at(display, show, i, n / FPS)
            yield display.picture()


# ---- the sound ---------------------------------------------------------------------------------------------------------

def _tone(hz, seconds, fade, kind="sine"):
    t = np.arange(int(RATE * seconds)) / RATE
    if kind == "bell":                                    # a chime bar: it rings on, and its overtones die first
        a = sum(v * np.sin(2 * np.pi * hz * k * t) * np.exp(-t * fade * d)
                for k, v, d in ((1, 1, 1), (2.76, .45, 2.2), (5.4, .22, 4)))
    else:
        a = np.sin(2 * np.pi * hz * t) * np.exp(-t * fade)
    return a * np.minimum(1, t / .002)


def _sounds():
    noise = np.random.default_rng(1).standard_normal(int(RATE * ROLL))
    t = np.arange(len(noise)) / RATE
    roll = np.convolve(noise, np.ones(90) / 90, "same") * np.sin(np.pi * t / ROLL) ** 2
    out = {"tick": .16 * _tone(1320, .05, 70), "thump": .7 * _tone(70, .3, 16), "roll": 1.3 * roll}
    for i, hz in enumerate((523.25, 659.25, 783.99, 1046.5)):
        out["chime%d" % i] = .26 * _tone(hz, 1.4, 3.6, "bell")
    return out


def soundtrack(show, path):
    """The show's ticks, chimes and rolling balls, as a .wav."""
    long = sum(round(s * FPS) for s, _, _ in show) / FPS
    mix, bank, at = np.zeros(int(RATE * long) + 1), _sounds(), 0.0
    for i, (seconds, _, cues) in enumerate(show):
        for when, what in list(cues) + ([(0, "roll")] if i else []):
            a = int((at + when) * RATE)
            part = bank[what][:max(0, len(mix) - a)]
            mix[a:a + len(part)] += part
        at += round(seconds * FPS) / FPS
    mix = np.tanh(mix * .9) * .8
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((mix * 32767).astype("<i2").tobytes())


def render(r, out, cancel=None, progress=None):
    """Write the recap *r* to the .mp4 *out*.  Raises :class:`Cancelled`, or ``PaintError`` with ffmpeg's words; a file
    that was there is only replaced by a finished one."""
    show = scenes(r)
    if not show:
        raise ValueError("There are no games in %s." % (r["year"] or "this year"))
    total = sum(round(s * FPS) for s, _, _ in show)

    def each(i):
        if cancel is not None and cancel():
            raise Cancelled
        if progress is not None and i >= 0 and i % 10 == 0:
            progress(i / total, "Drawing the video")
    fd, wav = tempfile.mkstemp(prefix="pad-year-", suffix=".wav")
    os.close(fd)
    try:
        soundtrack(show, wav)
        return video_paint.write_mp4(out, SIZE, FPS, frames(show), wav=wav, each=each)
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass
