# -*- coding: utf-8 -*-
"""PAD-2139: light shows on a game's cabinet lights, in Python (the Spooky P-ROC runtime, padmodes_proc.py).

The same arithmetic as tools/jjp_emu/lightshow.h (Stern's "CAB FX" slice), integer for integer, and the same
reading of ``lights.show``; tests/test_pad2139_maker_lights.py runs both over every pattern. Python 2.7 and 3 both
(the P-ROC games' Python is 2.7).
"""
from __future__ import division

import os
import re
import struct

CX_NAMES = ("solid", "fade_in", "fade_out", "crossfade", "pulse", "strobe", "sweep_up", "sweep_down", "fill_up",
            "fill_down", "chase_up", "chase_down", "bounce", "center_out", "center_in", "alternate", "rainbow",
            "sparkle", "fire", "meter")
(SOLID, FADE_IN, FADE_OUT, CROSSFADE, PULSE, STROBE, SWEEP_UP, SWEEP_DOWN, FILL_UP, FILL_DOWN, CHASE_UP, CHASE_DOWN,
 BOUNCE, CENTER_OUT, CENTER_IN, ALTERNATE, RAINBOW, SPARKLE, FIRE, METER) = range(20)
REC = 21                        # PAD-2688: a light by light pattern (lightshow.h's CX_REC); such a step has its Rec too
GAME = None                     # colour(): the game's own lights here
M32 = 0xffffffff


def _div(a, b):
    """C's int division (toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def mix(a, b, f):
    f = 0 if f < 0 else 256 if f > 256 else f
    out = 0
    for k in range(3):
        sh = 16 - 8 * k
        ca, cb = (a >> sh) & 255, (b >> sh) & 255
        out |= ((ca + _div((cb - ca) * f, 256)) & 255) << sh
    return out


def scale(c, f):
    return mix(0, c, f)


def hue(h):
    s = ((h % 1536) + 1536) % 1536
    i, f = s // 256, s % 256
    if i == 0:
        return (255 << 16) | (f << 8)
    if i == 1:
        return ((255 - f) << 16) | (255 << 8)
    if i == 2:
        return (255 << 8) | f
    if i == 3:
        return ((255 - f) << 8) | 255
    if i == 4:
        return (f << 16) | 255
    return (255 << 16) | (255 - f)


def chash(v):
    v &= M32
    v ^= v >> 16
    v = (v * 0x7feb352d) & M32
    v ^= v >> 15
    v = (v * 0x846ca68b) & M32
    v ^= v >> 16
    return v


def band(a, b, w, head, trail):
    if w < 0:
        return b
    if w < head:
        return a
    if w < head + trail:
        return mix(a, b, _div((w - head) * 256, trail))
    return b


class Rec(object):
    """PAD-2688: a light by light pattern: ``cab_rec/<name>`` beside lights.show, its frames once :meth:`take` has them."""

    def __init__(self, name):
        self.name, self.period, self.frames, self.lights, self.px, self.map = name, 0, 0, 0, None, None

    def take(self, raw):
        """The file's bytes, kept when they are a whole pattern."""
        if len(raw) < 20 or raw[:8] != b"PADCREC1":
            return
        per, n, li = struct.unpack("<III", raw[8:20])
        if per and n and li and li <= 1024 and len(raw) == 20 + n * li * 3:
            self.period, self.frames, self.lights, self.px = per, n, li, bytearray(raw[20:])

    def colour(self, k, at, again):
        """Light *k*'s colour *at* ms in: dark past the end (*again*: it starts over), for a light it has nothing for,
        and when its file did not load."""
        if self.px is None:
            return 0
        src = k if self.map is None else self.map.get(k, -1)
        if src < 0 or src >= self.lights:
            return 0
        f = at // self.period
        if again:
            f %= self.frames
        if f >= self.frames:
            return 0
        p = (f * self.lights + src) * 3
        return self.px[p] << 16 | self.px[p + 1] << 8 | self.px[p + 2]


def colour(st, side, u, k, t):
    """The colour of a light (*side*, its place *u* 0..999, its number *k*) for step *st* (fx, ms, a, b, rate,
    blend: a tuple or list) *t* ms into it."""
    fx, ms, a, b, rate = st[0], st[1], st[2], st[3], st[4]
    if fx == REC:
        return st[6].colour(k, rate + t, b) if st[6] else 0
    rate = rate or 100
    f = (256 if t >= ms else (t * 256) // ms) if ms else 256
    up, down = u, 999 - u
    if fx == SOLID:
        return a
    if fx == FADE_IN:
        return scale(a, f)
    if fx == FADE_OUT:
        return scale(a, 256 - f)
    if fx == CROSSFADE:
        return mix(a, b, f)
    if fx == PULSE:
        v = (t % (rate * 2)) * 512 // (rate * 2)
        return mix(b, a, v if v < 256 else 512 - v)
    if fx == STROBE:
        return b if (t // rate) % 2 else a
    if fx in (SWEEP_UP, SWEEP_DOWN):
        p = _div(f * 1500, 256) - 100
        return band(a, b, p - (up if fx == SWEEP_UP else down), 120, 300)
    if fx in (FILL_UP, FILL_DOWN):
        return a if (up if fx == FILL_UP else down) < _div(f * 1000, 256) else b
    if fx in (CHASE_UP, CHASE_DOWN):
        v = (((t * 125) & M32) // rate) % 125
        d = (up - v + 125) % 125 if fx == CHASE_UP else (up + v) % 125
        return a if d < 40 else b
    if fx == BOUNCE:
        p = _div((f * 2 if f < 128 else (256 - f) * 2) * 1000, 256)
        d = abs(up - p)
        if d < 100:
            return a
        if d < 300:
            return mix(a, b, _div((d - 100) * 256, 200))
        return b
    if fx in (CENTER_OUT, CENTER_IN):
        d = abs(up - 500)
        if fx == CENTER_OUT:
            return band(a, b, _div(f * 800, 256) - 60 - d, 60, 200)
        return band(a, b, d - (_div((256 - f) * 800, 256) - 60), 60, 200)
    if fx == ALTERNATE:
        v = (t // rate) % 2
        d = (1 if side < 0 else 0) if side else k % 2
        return a if d == v else b
    if fx == RAINBOW:
        return hue((u * 1536) // 1000 + ((t * 1536) & M32) // (rate * 10))
    if fx == SPARKLE:
        return a if chash(k * 7919 + (t // 60) * 104729) % 100 < 18 else b
    if fx == FIRE:
        v = chash(k * 7919 + (t // 50) * 104729) % 90
        return scale(mix(b, a, _div(down * 256, 1000) + v - 45), 150 + v)
    if fx == METER:
        p = 250 + chash(((t // rate) * 2654435761 + (side + 1)) & M32) % 750
        if up >= p:
            return 0
        return b if up > p - 90 else a
    return 0


def blend(st, prev, side, u, k, t):
    c = colour(st, side, u, k, t)
    if st[5] and t < st[5]:
        c = mix(colour(prev, side, u, k, prev[1]) if prev else 0, c, (t * 256) // st[5])
    return c


_EXT = re.compile(r"\.(ogg|wav|flac|opus|mp3|m4a|aiff?)$", re.I)


def key(name):
    """A sound's or file's name -> its song key: the stem, lower case, a JJP sound's ``se_`` taken off."""
    s = os.path.basename(str(name or "").replace("\\", "/")).strip()
    s = _EXT.sub("", s).lower()
    return s[3:] if s.startswith("se_") and len(s) > 3 else s


LANES = ("blades", "speakers", "blades_r", "speakers_r")


class Show(object):
    def __init__(self, loop, name):
        self.loop, self.name, self.song = loop, name, ""
        self.added, self.mode, self.file = False, 0, ""     # PAD-2639: for a file added to the song, not the song
        self.steps = ([], [], [], [])           # blades, speakers, then PAD-2675 the right sides of split ones
        self.split = [False, False]


def parse(text, recs=None):
    """``(lights, shows)`` of ``lights.show`` text: lights ``[(lane, side, u, name)]``, shows :class:`Show`. *recs*, a
    dict, gets its patterns (:class:`Rec`) by number."""
    lights, shows, cur = [], [], None
    recs = {} if recs is None else recs
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        w, _, rest = line.partition(" ")
        try:
            if w == "light":
                p = rest.split(" ", 3)
                if len(p) == 4:
                    lights.append((1 if int(p[0]) else 0, max(-1, min(1, int(p[1]))), max(0, min(999, int(p[2]))),
                                   p[3]))
            elif w == "rec":
                i, _, name = rest.partition(" ")
                recs[int(i)] = Rec(name.strip())
            elif w == "recmap":
                p = [int(x) for x in rest.split()]
                if len(p) > 1 and p[0] in recs:
                    r = recs[p[0]]
                    r.map = r.map or {}
                    r.map.update((p[1] + n, src) for n, src in enumerate(p[2:]))
            elif w == "show":
                loop, _, name = rest.partition(" ")
                cur = Show(loop == "1", name or "Show")
                shows.append(cur)
            elif w == "song" and cur is not None:
                cur.song = key(rest)
            elif w == "added" and cur is not None:
                cur.added = True
            elif w == "play" and cur is not None:
                m, _, name = rest.partition(" ")
                cur.mode, cur.file = int(m), name.strip()
            elif w == "split" and rest in LANES[:2] and cur is not None:
                cur.split[LANES.index(rest)] = True
            elif w in LANES and cur is not None:
                p = rest.split()
                if len(p) == 6 and (p[0] in CX_NAMES or p[0] == "rec"):
                    ms, a = int(p[1]) or 1, int(p[2], 16) & 0xffffff
                    fx = REC if p[0] == "rec" else CX_NAMES.index(p[0])
                    cur.steps[LANES.index(w)].append((fx, ms, a, int(p[3], 16) & 0xffffff, int(p[4]), min(int(p[5]), ms),
                                                      recs.get(a) if fx == REC else None))
        except ValueError:
            continue
    return lights, shows


def load(path, recs=None):
    recs = {} if recs is None else recs
    try:
        with open(path) as f:
            got = parse(f.read(), recs)
    except (IOError, OSError):
        return [], []
    for r in recs.values():
        try:
            with open(os.path.join(os.path.dirname(path), "cab_rec", os.path.basename(r.name)), "rb") as f:
                r.take(f.read())
        except (IOError, OSError):
            pass                                         # its steps are dark
    return got


def find(shows, name, mode=1, played=""):
    """The show that plays with the sound or file *name*, or -1. *played*: the added file that plays in its place (its
    name in sounds/), picked in music mode *mode*, "" the game's own recording: the file's own show, else the song's."""
    k = key(name)
    whole = song = -1
    for i, s in enumerate(shows):
        if not k or s.song != k:
            continue
        if not s.added:
            song = i if song < 0 else song
        elif played and s.file == played:
            if s.mode == mode:
                return i
            whole = i if whole < 0 and not s.mode else whole
    return whole if whole >= 0 else song


def lane_at(steps, loop, el):
    n = len(steps)
    if not n:
        return -1, 0, False
    total = sum(s[1] or 1 for s in steps)
    if el >= total:
        if not loop:
            return n, 0, True
        el %= total
    at = 0
    for i, s in enumerate(steps):
        ms = s[1] or 1
        if el < at + ms:
            return i, el - at, False
        at += ms
    return n, 0, True


def show_colour(lights, show, k, el):
    """Light *k*'s colour *el* ms into *show*, or GAME (None): the game's own lights there."""
    lane, side, u, _name = lights[k]
    if side > 0 and show.split[lane]:
        lane += 2
    steps = show.steps[lane]
    i, t, over = lane_at(steps, show.loop, el)
    if i < 0 or over:
        return GAME
    return blend(steps[i], steps[i - 1] if i else None, side, u, k, t)


def done(show, el):
    for lane in range(4):
        if lane > 1 and not show.split[lane - 2]:
            continue
        i, _t, over = lane_at(show.steps[lane], show.loop, el)
        if i >= 0 and not over:
            return False
    return True
