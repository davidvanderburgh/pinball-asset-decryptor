"""The window the user watches while Restart to update swaps versions
(PAD-1036, redrawn in PAD-2751).

David: "We should have a splash screen with a cool pinball animation on it
for the user to watch while they wait for the app to restart.  Otherwise,
they may think it's broken.  We need to show this after they press
'restart' and until the new app instance comes up.  Just like what discord
does."  And, PAD-2751: "It should be more like the app loading screen
(pixel art) animation style and should ideally blend from one state to the
other. like a cool zoom in effect to the app window".

Between the click and the new version's window there was nothing on
screen: the app closes (its emulators and WSL shut down first, tens of
seconds on a slow PC), the swap helper renames the folders, launcher.vbs
raises the UAC prompt and the new app starts - or, on the installer route,
the setup exe copies a few hundred MB first.  So the click opens this
window FIRST, before the app closes down, and the new version closes it the
moment its loading screen is drawn (webui/splash_handover.py).

IT IS NOT A PYTHON WINDOW.  Anything running from ``<app>\\python`` holds
the folder open, and the swap's rename of that folder would fail on our own
splash ("a file in the app folder is still in use" - the same reason the
swap helper runs from the temp folder); the installer route's
/FORCECLOSEAPPLICATIONS would end it outright.  So, like the swap helper,
it is a PowerShell script written to the temp folder: a WPF window run by
PowerShell itself.  Started the way the swap helper is (CREATE_NO_WINDOW,
never DETACHED_PROCESS: PAD-1029).

THE PICTURE is the loading screen's (webui/static/js/arcade/bounce.js): a
steel ball bouncing with no gravity around a small room of pinball parts
put down at random - bumpers, corner slings, posts, lamps in the floor -
all in pixel art, in one of the loading screen's looks.  PowerShell is far
too slow to paint pixels, so Python paints them here, once, when the script
is written: the sprites are the loading screen's own recipes (the functions
below say which), the room is laid out here too, and the script only shows
the pictures and moves the ball.  A row of dot-matrix dots chasing under
the room says the wait is alive.

IT BLENDS IN AND OUT.  With the app window's rectangle (*from_rect*) the
room starts over the whole app window and shrinks to the small card in the
middle of the primary monitor; when the new version closes it, the room
grows onto the new window.  The room
keeps its shape all the way (one scale both ways, big enough to cover the
app window, the overhang cut off), and the card is topmost, so it is
always above the app's windows, old and new.  Both travel
in a second, see-through window the size of the trip, which hands over to
the small one while the two show the same picture: a window that is moved
and redrawn in one go jumps for a frame.  Without a rectangle, with less
motion asked for in Windows, without a graphics card to draw with, or when
the trip would be too big (more than a 4K screen) to draw
smoothly, it fades in and out where it is.

THE LOADING SCREEN CARRIES ON FROM IT (PAD-2753).  There is one animation,
never two side by side.  The splash leaves its room in a temp file
(:func:`room_path`); the new version's loading screen opens on the bare
floor of that room and asks for the hand-over (:func:`hand_over`).  The
splash grows until its room covers it, says where the ball is and how it
moves (:func:`ball_path`), and plays on until the loading screen has the
same room under it with the ball running in the same place; then it is
told to go, with nothing to see.  A new version that knows nothing of this asks
with a plain :func:`dismiss`, and the room clears in a ring from the ball.
The files are the agreement between two versions of the app: the splash is
always the OLD version's.

IT NEVER TRAPS THE USER.  Escape closes it at any time; after HINT_AFTER
seconds it says the new version opens by itself; after GIVE_UP_AFTER it
says how to start the app by hand and shows a Close button; after
CLOSE_AFTER it closes itself.  From the new version's ask to gone is never
more than LEAVE_WITHIN seconds, and a second ask closes it at once.
"""

import base64
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import zlib

#: the window's title, which is how the new version finds it (FindWindow)
SPLASH_TITLE = "Pinball Asset Decryptor - updating"

#: seconds before the window says the new version opens by itself (the
#: installer route takes a minute or two: a normal wait, so a quiet word)
HINT_AFTER = 60
#: seconds before it says how to start the app by hand, with a Close button
GIVE_UP_AFTER = 300
#: seconds before it closes itself, whatever happened
CLOSE_AFTER = 900
#: seconds from the new version's ask to the window being gone, at most
LEAVE_WITHIN = 1.2
#: of that, how long it plays on over the loading screen at most, waiting to
#: hear that the ball runs there
CARRY_WITHIN = 0.6
#: the biggest trip that is drawn as a zoom, in screen pixels of the
#: travel window (a see-through window is copied to the screen whole on
#: every frame): past it the window fades where it is
#: Measured on a 3840 x 2160 screen: 19-23 ms a frame over the whole screen,
#: so a maximised window on a 4K monitor still zooms.
TRAVEL_MAX_PIXELS = 9000000

WM_CLOSE = 0x0010

#: the room, in art pixels; the card shows each as 2 x 2 of its own units
ROOM_W, ROOM_H = 200, 105
#: the ball, in art pixels (bounce.js: R)
BALL_R = 7

# ------------------------------------------------------------ the looks
#: The looks the window can wear: the lamps, metal and line colours of
#: webui/static/js/arcade/themes.js, copied (the script cannot read the
#: app's files).  tests/test_pad1036_update_splash.py fails when they drift.
_THEMES = {
    "city": {"line": "#2fe0ee", "metal": "#8d92b8",
             "lamps": ["#ff3a8c", "#26d8ff", "#ffd23a", "#a45cff", "#ff7a2a"]},
    "space": {"line": "#ff6a86", "metal": "#93a6c4",
              "lamps": ["#4aa8ff", "#ffffff", "#ff4a5e", "#ffc83a", "#5affc8"]},
    "sea": {"line": "#ff8a5a", "metal": "#8fb2b4",
            "lamps": ["#2affd0", "#ff8a3a", "#3a9cff", "#fff0a0", "#ff4a6a"]},
    "desert": {"line": "#46dcc8", "metal": "#b29a86",
               "lamps": ["#ff5a1e", "#ffd040", "#2ee6c4", "#ff2f4e", "#ffffff"]},
    "peaks": {"line": "#ff9a40", "metal": "#9aaeb0",
              "lamps": ["#ffb02a", "#5adcff", "#7cff6a", "#ff5a3a", "#fff4d0"]},
    "circuit": {"line": "#ff58b0", "metal": "#8fb09c",
                "lamps": ["#7cff3a", "#ff3aa4", "#30e0ff", "#ffe23a", "#ff6a2a"]},
}


def look_for(version):
    """The look an update to *version* wears: the same all through one
    update, another one most updates.  (The look the user picked for the
    loading screen lives in the web view's own storage, out of reach.)"""
    names = list(_THEMES)
    return names[zlib.crc32(str(version).encode("utf-8")) % len(names)]


# ------------------------------------------------------------ the sprites
# bounce.js's pictures, made the same way: a function is asked for every
# pixel's colour.  Kept close to the JS so the two screens stay one family.
_BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)
_INK = (8, 8, 14)
_WHITE = (255, 255, 255)
#: bounce.js SHAPES: the three lamps in the floor, a row of pixels a string
_SHAPES = (
    ("..xxx..", ".xxxxx.", "xxxxxxx", "xxxxxxx", "xxxxxxx", ".xxxxx.",
     "..xxx.."),
    ("...x...", "..xxx..", ".xxxxx.", "xxxxxxx", "..xxx..", "..xxx..",
     "..xxx.."),
    ("...x...", "..xxx..", ".xxxxx.", "xxxxxxx", ".xxxxx.", "..xxx..",
     "...x..."))


def _parse(color):
    n = int(color[1:], 16)
    return (n >> 16, (n >> 8) & 255, n & 255)


def _mix(a, b, f):
    return tuple(v + (w - v) * f for v, w in zip(a, b))


def _mul(c, f):
    return tuple(v * f for v in c)


def _byte(v):
    return max(0, min(255, int(v + 0.5)))


def _picture(w, h, ox, oy, pixels):
    """A sprite: BGRA bytes, a row at a time, with where its top left sits
    from the point it is put at.  *pixels* maps (x, y) to (r, g, b[, a])."""
    data = bytearray(w * h * 4)
    for (x, y), col in pixels.items():
        i = (y * w + x) * 4
        data[i] = _byte(col[2])
        data[i + 1] = _byte(col[1])
        data[i + 2] = _byte(col[0])
        data[i + 3] = _byte(col[3] * 255) if len(col) > 3 else 255
    return {"w": w, "h": h, "ox": ox, "oy": oy, "data": bytes(data)}


def _sprite(size, fn, crop=None):
    """bounce.js sprite(): fn(x, y, distance, dither) gives (r, g, b[, a])
    or None, the middle is 0, 0.  *crop* (sx, sy) keeps only the quarter a
    corner sling lies in."""
    q = int(math.ceil(size)) + 1
    xs = ys = range(2 * q)
    if crop:
        xs = range(q, 2 * q) if crop[0] > 0 else range(0, q)
        ys = range(q, 2 * q) if crop[1] > 0 else range(0, q)
    pixels = {}
    for y in ys:
        for x in xs:
            a, b = x + 0.5 - q, y + 0.5 - q
            col = fn(a, b, math.hypot(a, b), _BAYER[(y & 3) * 4 + (x & 3)] / 16)
            if col:
                pixels[(x - xs[0], y - ys[0])] = col
    return _picture(len(xs), len(ys), xs[0] - q, ys[0] - q, pixels)


def _steel():
    """bounce.js Art.steel: the ball."""
    r = BALL_R

    def fn(x, y, d, n):
        if d > r:
            return None
        l = math.hypot(x + 2.4, y + 2.6)
        if l < 1.7:
            return _WHITE
        if l < 3.9:
            return (222, 228, 236)
        if l < 6.2:
            return (156, 164, 178)
        return (46, 50, 62) if d > r - 1 else (96, 102, 120)
    return _sprite(r, fn)


def _shade(r):
    """bounce.js Art.shade: the shadow under the ball or a bumper."""
    return _sprite(r + 1, lambda x, y, d, n: (
        (0, 0, 0, 0.42) if d < r and (d < r - 3 or n < 0.5) else None))


def _pool(c, size=28):
    """bounce.js Art.pool: light on the floor, in dithered steps."""
    def fn(x, y, d, n):
        if d >= size:
            return None
        f = (1 - d / size) ** 1.6 * 5
        k = math.floor(f) + (1 if f % 1 > n else 0)
        return c + (k * 0.13,) if k > 0 else None
    return _sprite(size, fn)


def _ghost(c, i):
    """bounce.js Art.ghosts: the i-th dot of the trail behind the ball."""
    r = BALL_R - 0.6 - i * 0.75
    return _sprite(r, lambda x, y, d, n: (
        c + (0.6 - i * 0.06,) if d < r and n > 0.12 + i * 0.09 else None))


def _bumper(r, on, c, metal):
    """bounce.js Art.bumper: a skirt, a ring of light, the cap and its
    star."""
    cap = r * 0.74

    def fn(x, y, d, n):
        if d > r:
            return None
        lit = (x + y) / r + n * 0.5          # the light is from the top left
        if d > r - 1.1:
            return _mix(c, _WHITE, 0.6) if on else _INK
        if d > cap + 1:
            if on:
                return _mix(c, _WHITE, 0.55 if lit < 0 else 0.2)
            return _mul(metal, 1.05 if lit < -0.5 else 0.72 if lit < 0.45
                        else 0.45)
        if d > cap:
            return _WHITE if on else _INK
        star = cap * (0.5 + 0.24 * math.cos(math.atan2(x, -y) * 5))
        face = (250, 248, 240) if d < star else c
        if math.hypot(x + cap * 0.45, y + cap * 0.5) < 1.6:
            return _WHITE
        if on:
            return _mix(face, _WHITE, 0.35)
        return _mul(face, 0.96 if lit < -0.35 else 0.76 if lit < 0.55
                    else 0.54)
    return _sprite(r, fn)


def _post(r, on, c):
    """bounce.js Art.post."""
    def fn(x, y, d, n):
        if d > r:
            return None
        if d > r - 1:
            return _INK
        if d > r - 2.3:
            return _WHITE if on else (214, 210, 204)
        return _mix(c, _WHITE, 0.4) if on else _mul(c, 0.9 if x + y < 0
                                                    else 0.6)
    return _sprite(r, fn)


def _sling(leg, sx, sy, on, c, metal):
    """bounce.js Art.sling: the plastic in its corner, a lamp under it,
    the rubber across."""
    def fn(x, y, d, n):
        u, v = x * sx, y * sy
        e = (leg - u - v) / math.sqrt(2)
        if u < 0 or v < 0 or e < -2.4:
            return None
        if e < 1.8:
            if e < -1.6 or e > 1:
                return _INK
            return _WHITE if on else (206, 202, 196)
        if e < 3:
            return _mul(metal, 0.5)
        m = leg * 0.24
        k = math.hypot(u - m, v - m)
        if k < 5.4:
            if k > 4.4:
                return _INK
            return _WHITE if on else _mix(c, _WHITE, 0.7 if k < 2 else 0.25)
        band = int((e - 3) // 5) % 2
        f = ((0.62 if band else 0.3) + (0.38 if on else 0)
             + (n - 0.5) * 0.1 * (0 if on else 1))
        return _mix(c, _WHITE, 0.6 if on else 0.2) if e < 4.2 else _mul(c, f)
    return _sprite(leg, fn, crop=(sx, sy))


def _lamp(shape, turn, c, lit):
    """A lamp in the floor, dark or lit (bounce.js draw(), the SHAPES
    loop): 7 x 7, turned a quarter at a time."""
    rows = _SHAPES[shape]

    def at(u, v):
        return 0 <= v < 7 and 0 <= u < 7 and rows[v][u] == "x"
    pixels = {}
    for j in range(7):
        for i in range(7):
            u, v = ((i, j), (j, 6 - i), (6 - i, 6 - j), (6 - j, i))[turn]
            if not at(u, v):
                continue
            rim = not (at(u - 1, v) and at(u + 1, v) and at(u, v - 1)
                       and at(u, v + 1))
            if lit:
                pixels[(i, j)] = c if rim else _mix(c, _WHITE, 0.65)
            else:
                pixels[(i, j)] = _mul(c, 0.3 if rim else 0.45)
    return _picture(7, 7, -3, -3, pixels)


def _dots(n, colors):
    """A row of dot-matrix dots, one pixel each with a gap between:
    *colors* gives each dot's (r, g, b, a)."""
    return _picture(2 * n - 1, 1, 0, 0,
                    {(2 * i, 0): colors[i] for i in range(n)})


# ------------------------------------------------------------ the room
#: seconds until every part is in, and seconds one part takes (bounce.js)
_COMING, _RISE = 3.0, 1.2


def room_layout(seed=None, w=ROOM_W, h=ROOM_H):
    """Where the parts stand in one opening of the window: bounce.js's
    Room constructor, cut down to what fits a small room (no drop targets,
    no spinning disc).  A dict with the parts, the lamps in the floor and
    the ball's start; never the same twice unless *seed* is given."""
    rnd = random.Random(seed)
    r = rnd.random

    def pick(a, b):
        return a + int(r() * (b - a + 1))
    parts, lamps = [], []

    def off(p, x, y):
        if p["kind"] == "sling":
            return ((x - p["x"]) * p["sx"] + (y - p["y"]) * p["sy"]
                    - p["leg"]) / math.sqrt(2)
        return math.hypot(x - p["x"], y - p["y"]) - p["r"]

    def gap(x, y):
        return min([min(x, y, w - x, h - y)] + [off(p, x, y) for p in parts])

    def add(p):
        p["tone"] = len(parts) % 5
        parts.append(p)
        return p
    # slings across one or two of the corners
    corners = [(0, 0), (1, 0), (0, 1), (1, 1)]
    rnd.shuffle(corners)
    for cx, cy in corners[:pick(1, 2)]:
        add({"kind": "sling", "x": float(cx * w), "y": float(cy * h),
             "sx": -1 if cx else 1, "sy": -1 if cy else 1,
             "leg": float(pick(26, 32))})

    # the rest stands free, spread out, always with room for the ball
    def free(kind, size):
        best, far = None, -1.0
        for _ in range(60):
            x, y = r() * w, r() * h
            d = gap(x, y) - size
            reach = min(d, 26 + 16 * r())
            if d > BALL_R * 2.4 and reach > far:
                far, best = reach, (x, y)
        if best:
            add({"kind": kind, "x": best[0], "y": best[1], "r": float(size)})
    for _ in range(3):
        free("bumper", pick(11, 13))
    for _ in range(pick(1, 2)):
        free("post", 4)
    # lamps in the floor: the ball rolls over them
    for _ in range(7):
        for _go in range(20):
            x, y = 8 + r() * (w - 16), 8 + r() * (h - 16)
            if gap(x, y) < 9 or any(math.hypot(l["x"] - x, l["y"] - y) < 24
                                    for l in lamps):
                continue
            lamps.append({"x": x, "y": y, "shape": pick(0, 2),
                          "turn": pick(0, 3), "tone": pick(0, 4)})
            break
    a, q = 0.65 + 0.3 * r(), pick(0, 3)
    ball = {"x": w / 2.0, "y": h / 2.0,
            "vx": math.cos(a) * (1 if q & 1 else -1),
            "vy": math.sin(a) * (1 if q & 2 else -1)}
    for _ in range(200):
        if gap(ball["x"], ball["y"]) >= BALL_R + 2:
            break
        ball["x"], ball["y"] = w * (0.2 + 0.6 * r()), h * (0.2 + 0.6 * r())

    # they come in one after another, in no order, all there at _COMING
    def come(items):
        order = list(items)
        rnd.shuffle(order)
        for i, p in enumerate(order):
            p["from"] = 0.3 + (_COMING - _RISE - 0.3) * i / max(
                1, len(order) - 1)
    come(parts)
    come(lamps)
    return {"w": w, "h": h, "parts": parts, "lamps": lamps, "ball": ball,
            "speed": math.hypot(w / 1.4, h / 1.0)}


def room_art(look, layout):
    """Every picture one opening needs, by name, and which of them each
    part and lamp of *layout* wears (written into the layout's own
    dicts as ``off``/``on``/``shade`` and ``dim``/``lit``)."""
    theme = _THEMES[look]
    tones = [_parse(c) for c in theme["lamps"]]
    metal, line = _parse(theme["metal"]), _parse(theme["line"])
    art = {"steel": _steel(), "under": _shade(BALL_R)}
    for t, c in enumerate(tones):
        art["pool%d" % t] = _pool(c)
        for i in range(7):
            art["ghost%d_%d" % (t, i)] = _ghost(c, i)
    for n, p in enumerate(layout["parts"]):
        c = tones[p["tone"]]
        for on in (False, True):
            name = "part%d%s" % (n, "on" if on else "off")
            if p["kind"] == "bumper":
                art[name] = _bumper(p["r"], on, c, metal)
            elif p["kind"] == "post":
                art[name] = _post(p["r"], on, c)
            else:
                art[name] = _sling(p["leg"], p["sx"], p["sy"], on, c, metal)
            p["on" if on else "off"] = name
        p["shade"] = ""
        if p["kind"] == "bumper":
            p["shade"] = "shade%d" % int(p["r"])
            art.setdefault(p["shade"], _shade(p["r"]))
    for n, l in enumerate(layout["lamps"]):
        c = tones[l["tone"]]
        l["dim"], l["lit"] = "lamp%ddim" % n, "lamp%dlit" % n
        art[l["dim"]] = _lamp(l["shape"], l["turn"], c, False)
        art[l["lit"]] = _lamp(l["shape"], l["turn"], c, True)
    # the row of dots under the room, and the few bright ones that chase
    art["dots"] = _dots(50, [(46, 51, 60, 1.0)] * 50)
    art["chase"] = _dots(5, [line + (a,) for a in (0.2, 0.4, 0.65, 1.0, 0.5)])
    return art


def _psq(text):
    """A PowerShell single-quoted string literal."""
    return "'" + str(text).replace("'", "''") + "'"


def _psn(value):
    """A PowerShell number that is always a double."""
    return repr(round(float(value), 4))


def _ps_room(look, layout, art):
    """The PowerShell lines that carry one opening's pictures and room."""
    theme = _THEMES[look]
    out = []
    for name in sorted(art):
        s = art[name]
        out.append("Bmp %s %d %d (%d) (%d) %s" % (
            _psq(name), s["w"], s["h"], s["ox"], s["oy"],
            _psq(base64.b64encode(s["data"]).decode("ascii"))))
    out.append("$S.tones = @(%s)" % ", ".join(
        "(Brush %s)" % _psq(c) for c in theme["lamps"]))
    rows = []
    for p in layout["parts"]:
        sling = p["kind"] == "sling"
        # where its light lies on the floor (bounce.js middle())
        mx = p["x"] + (p["sx"] * p["leg"] * 0.3 if sling else 0)
        my = p["y"] + (p["sy"] * p["leg"] * 0.3 if sling else 0)
        rows.append(
            "@{ kind = %s; x = %s; y = %s; r = %s; sx = %s; sy = %s; "
            "leg = %s; tone = %d; at0 = %s; mx = %s; my = %s; off = %s; "
            "on = %s; shade = %s; t = -9.0; solid = $false }" % (
                _psq(p["kind"]), _psn(p["x"]), _psn(p["y"]),
                _psn(p.get("r", 0)), _psn(p.get("sx", 0)),
                _psn(p.get("sy", 0)), _psn(p.get("leg", 0)), p["tone"],
                _psn(p["from"]), _psn(mx), _psn(my), _psq(p["off"]),
                _psq(p["on"]), _psq(p["shade"])))
    out.append("$S.parts = @(%s)" % ",\n  ".join(rows))
    rows = ["@{ x = %s; y = %s; tone = %d; at0 = %s; dim = %s; lit = %s; "
            "t = -9.0 }" % (_psn(l["x"]), _psn(l["y"]), l["tone"],
                            _psn(l["from"]), _psq(l["dim"]), _psq(l["lit"]))
            for l in layout["lamps"]]
    out.append("$S.lamps = @(%s)" % ",\n  ".join(rows))
    b = layout["ball"]
    out.append("$S.x = %s; $S.y = %s; $S.vx = %s; $S.vy = %s; $S.speed = %s"
               % (_psn(b["x"]), _psn(b["y"]), _psn(b["vx"]), _psn(b["vy"]),
                  _psn(layout["speed"])))
    return "\n".join(out)


def _texts(version, tr):
    """The window's words, through the app's translator *tr* (English when
    None).  The product name is never translated."""
    tr = tr or (lambda t: t)
    return {
        "heading": "Pinball Asset Decryptor",
        "status": tr("Updating to v%s…" % version),
        "hint": tr("Still updating… the new version opens by itself "
                   "when it is ready."),
        "give_up": tr("This is taking longer than usual. If the app has not "
                      "opened, start it from its shortcut."),
        "close": tr("Close"),
    }


#: The window.  WPF from PowerShell: the XAML is the layout, the script
#: shows the pictures Python made and runs the ball.  Values are
#: substituted by :func:`splash_script`.  State lives in one hashtable ($S)
#: because a frame's handler runs in its own scope, where a plain assignment
#: would make a local.  PowerShell names are case-blind: no local may be
#: called $s (it would be $S).  The room is ROOM_W x ROOM_H art pixels, each shown
#: as 2 x 2 of the window's units.  There are two windows with the same
#: card in them: $win, the small one that rests in the middle of the
#: screen and carries the title, and $S.wt, the see-through one a zoom
#: travels in; $S.v is the view (the card's elements) being drawn.
_SPLASH_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try { Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase } catch { exit 2 }
$S = @{}
$S.title = %(title_q)s
$S.heading = %(heading_q)s; $S.status = %(status_q)s
$S.hint = %(hint_q)s; $S.giveUp = %(give_up_q)s; $S.closeLabel = %(close_q)s
$S.offscreen = %(offscreen)s
$S.hintAfter = %(hint_after)d; $S.giveUpAfter = %(give_up_after)d; $S.closeAfter = %(close_after)d
$S.hinted = $false; $S.gaveUp = $false
# the app window this one grows out of, in screen pixels (x, y, w, h), or nothing
$S.from = %(from_rect)s
# where the new version says which window to grow onto (dismiss() writes it)
$S.targetFile = Join-Path ([System.IO.Path]::GetTempPath()) %(target_q)s
# PAD-2753: the room, for the new version's loading screen, and where this one says how the ball was moving
$S.roomFile = Join-Path ([System.IO.Path]::GetTempPath()) %(room_q)s
$S.ballFile = Join-Path ([System.IO.Path]::GetTempPath()) %(ball_q)s
$S.carry = $false; $S.carryWithin = %(carry_within)s
$S.leaveWithin = %(leave_within)s; $S.travelMax = %(travel_max)d
$S.tickLog = $env:PAD_SPLASH_TICKLOG; $S.ticks = New-Object System.Text.StringBuilder

$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Width="464" Height="354" WindowStyle="None" ResizeMode="NoResize"
        AllowsTransparency="True" Background="Transparent" ShowInTaskbar="True"
        WindowStartupLocation="Manual" FontFamily="Segoe UI" UseLayoutRounding="True"
        TextOptions.TextFormattingMode="Display" TextOptions.TextRenderingMode="ClearType"
        RenderOptions.BitmapScalingMode="NearestNeighbor">
  <Grid Name="Root">
    <Grid Name="Card" Width="464" Height="354" HorizontalAlignment="Left" VerticalAlignment="Top">
      <Grid.RenderTransform>
        <TransformGroup><ScaleTransform/><TranslateTransform/></TransformGroup>
      </Grid.RenderTransform>
      <Border Name="Back" Background="#15171A" BorderBrush="%(line_dim)s" BorderThickness="2"/>
      <Grid Margin="2">
        <Grid.RowDefinitions>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="*"/>
        </Grid.RowDefinitions>
        <StackPanel Name="Head" Grid.Row="0" Margin="28,15,28,0">
          <TextBlock Name="Heading" Foreground="#F4F5F7" FontSize="18" FontWeight="SemiBold"/>
          <TextBlock Name="Status" Foreground="#A3ABB6" FontSize="13" Margin="0,2,0,0"/>
        </StackPanel>
        <Border Grid.Row="1" Name="Frame" Width="404" Height="214" Margin="0,10,0,0" HorizontalAlignment="Center"
                Background="#0D0F12" BorderBrush="%(line_dim)s" BorderThickness="2">
          <Canvas Name="Room" Width="%(room_w)d" Height="%(room_h)d" ClipToBounds="True">
            <Canvas.LayoutTransform><ScaleTransform ScaleX="2" ScaleY="2"/></Canvas.LayoutTransform>
          </Canvas>
        </Border>
        <Canvas Grid.Row="2" Name="Track" Width="400" Height="4" Margin="0,10,0,0" HorizontalAlignment="Center" ClipToBounds="True"/>
        <Grid Grid.Row="3" Name="Foot" Margin="28,4,28,8" MinHeight="34">
          <TextBlock Name="Hint" Foreground="#A3ABB6" FontSize="12" TextWrapping="Wrap"
                     VerticalAlignment="Center" Margin="0,0,84,0"/>
          <Button Name="CloseBtn" HorizontalAlignment="Right" VerticalAlignment="Center"
                  Padding="14,4" Visibility="Collapsed" Background="#2A2F36"
                  Foreground="#F4F5F7" BorderBrush="#3A3F47" Cursor="Hand"/>
        </Grid>
      </Grid>
    </Grid>
  </Grid>
</Window>
'@
$win = [Windows.Markup.XamlReader]::Parse($xaml)
$win.Title = $S.title
# PAD-2751: always above the app's windows, the old one and the new one that opens under it
$win.Topmost = $true
$win.Opacity = 0
# the travel window: only where a zoom can be shown (never in a proof shot,
# never with less motion asked for)
$S.wt = $null
$S.calm = $true
try { $S.calm = -not [System.Windows.SystemParameters]::ClientAreaAnimation } catch {}
# drawn without the graphics card (a remote desktop, a bare driver): a big see-through window would crawl
try { if (([System.Windows.Media.RenderCapability]::Tier -shr 16) -eq 0) { $S.calm = $true } } catch {}
if (-not $S.offscreen -and -not $S.calm) {
  try {
    $S.wt = [Windows.Markup.XamlReader]::Parse($xaml)
    $S.wt.Title = ''; $S.wt.ShowInTaskbar = $false; $S.wt.ShowActivated = $false
    $S.wt.Topmost = $true; $S.wt.Opacity = 0
    $S.wt.FindName('Root').IsHitTestVisible = $false
  } catch { $S.wt = $null }
}
function Finish {
  # really close, whatever is playing
  $S.force = $true
  if ($S.wt) { try { $S.wt.Close() } catch {} }
  try { $win.Close() } catch {}
}
$win.Add_KeyDown({ if ($_.Key -eq 'Escape') { Finish } })
$win.Add_MouseLeftButtonDown({ try { $win.DragMove() } catch {} })
if ($S.offscreen) {
  # the proof shots: off every screen, read back with PrintWindow
  $win.Left = -5000; $win.Top = 100
} else {
  # the middle of the primary monitor, exactly (PAD-1039: it used to sit
  # over the app's window, wherever that was; CenterScreen picks the screen
  # under the mouse and its work area, a little high of the taskbar).  The
  # primary monitor's top left is the desktop's 0,0, and these sizes are in
  # the window's own units
  $win.Left = ([System.Windows.SystemParameters]::PrimaryScreenWidth - $win.Width) / 2
  $win.Top = ([System.Windows.SystemParameters]::PrimaryScreenHeight - $win.Height) / 2
}

# ---------------------------------------------------------------- the pictures
$Cv = [System.Windows.Controls.Canvas]
$Art = @{}
function Brush($hex) { $b = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString($hex)); $b.Freeze(); return $b }
function Bmp($name, $w, $h, $ox, $oy, $data) {
  $bytes = [Convert]::FromBase64String($data)
  $src = [System.Windows.Media.Imaging.BitmapSource]::Create($w, $h, 96, 96, [System.Windows.Media.PixelFormats]::Bgra32, $null, $bytes, $w * 4)
  $src.Freeze()
  $Art[$name] = @{ b = $src; w = [double]$w; h = [double]$h; ox = [double]$ox; oy = [double]$oy }
}
%(room)s
$S.white = Brush '#FFFFFF'
$S.R = %(ball_r)s; $S.W = %(room_w)d.0; $S.H = %(room_h)d.0
$S.time = 0.0; $S.kick = 0.0; $S.tone = 0; $S.frame = 0
$S.hx = @($S.x) * 8; $S.hy = @($S.y) * 8; $S.hn = 0
$S.sparks = @(); for ($i = 0; $i -lt 14; $i++) { $S.sparks += @{ x = 0.0; y = 0.0; vx = 0.0; vy = 0.0; end = -1.0; tone = 0 } }
$S.spark = 0
# how ragged each row of the dots that clear the picture is, in dots
$S.rag = @(0.0, 1.2, -0.6, 0.8, -1.0, 0.4, 1.5, -0.3)
$S.rnd = New-Object System.Random

function Pic($host_, $name, $z) {
  # one picture on a canvas, pixel for pixel
  $i = New-Object System.Windows.Controls.Image
  $i.Stretch = 'Fill'
  [System.Windows.Media.RenderOptions]::SetBitmapScalingMode($i, 'NearestNeighbor')
  if ($name) { $it = $Art[$name]; $i.Source = $it.b; $i.Width = $it.w; $i.Height = $it.h }
  $null = $host_.Children.Add($i); [System.Windows.Controls.Panel]::SetZIndex($i, $z)
  return $i
}
function New-View($w) {
  # the card's elements in one of the two windows
  $v = @{ win = $w; tone = -1 }
  $v.root = $w.FindName('Root'); $v.card = $w.FindName('Card'); $v.room = $w.FindName('Room')
  $v.back = $w.FindName('Back'); $v.head = $w.FindName('Head'); $v.track = $w.FindName('Track'); $v.foot = $w.FindName('Foot')
  $v.frame = $w.FindName('Frame'); $v.cut = New-Object System.Windows.Media.RectangleGeometry
  $v.scale = $v.card.RenderTransform.Children[0]; $v.move = $v.card.RenderTransform.Children[1]
  $w.FindName('Heading').Text = $S.heading; $w.FindName('Status').Text = $S.status
  $v.hint = $w.FindName('Hint'); $v.closeBtn = $w.FindName('CloseBtn'); $v.closeBtn.Content = $S.closeLabel
  $v.closeBtn.Add_Click({ Finish })
  $room = $v.room
  # the light on the floor first, then what lies flat, the ball, what stands up
  $v.parts = @()
  foreach ($p in $S.parts) {
    $e = @{}
    $e.pool = Pic $room ('pool' + $p.tone) 1; $e.pool.Opacity = 0
    $e.grp = New-Object System.Windows.Controls.Canvas; $e.grp.Opacity = 0
    $null = $room.Children.Add($e.grp); [System.Windows.Controls.Panel]::SetZIndex($e.grp, 6)
    $it = $Art[$p.off]; $px = [Math]::Floor($p.x + 0.5); $py = [Math]::Floor($p.y + 0.5)
    if ($p.shade) { $sh = Pic $e.grp $p.shade 0; $q = $Art[$p.shade]; $Cv::SetLeft($sh, $px + 3 + $q.ox); $Cv::SetTop($sh, $py + 4 + $q.oy) }
    $off = Pic $e.grp $p.off 1; $Cv::SetLeft($off, $px + $it.ox); $Cv::SetTop($off, $py + $it.oy)
    $e.on = Pic $e.grp $p.on 2; $Cv::SetLeft($e.on, $px + $it.ox); $Cv::SetTop($e.on, $py + $it.oy); $e.on.Visibility = 'Hidden'
    $v.parts += $e
  }
  $v.lamps = @()
  foreach ($l in $S.lamps) {
    $e = @{}
    $lx = [Math]::Floor($l.x + 0.5); $ly = [Math]::Floor($l.y + 0.5)
    $e.pool = Pic $room ('pool' + $l.tone) 1; $e.pool.Opacity = 0; $e.pool.Width = 24; $e.pool.Height = 24
    $Cv::SetLeft($e.pool, $lx - 12); $Cv::SetTop($e.pool, $ly - 12)
    $e.dim = Pic $room $l.dim 2; $Cv::SetLeft($e.dim, $lx - 3); $Cv::SetTop($e.dim, $ly - 3); $e.dim.Opacity = 0
    $e.lit = Pic $room $l.lit 2; $Cv::SetLeft($e.lit, $lx - 3); $Cv::SetTop($e.lit, $ly - 3); $e.lit.Opacity = 0
    $v.lamps += $e
  }
  $v.glow = Pic $room 'pool0' 1; $v.glow.Width = 40; $v.glow.Height = 40; $v.glow.Opacity = 0.55
  $v.ghosts = @(); for ($i = 0; $i -lt 7; $i++) { $v.ghosts += (Pic $room $null 3) }
  $v.under = Pic $room 'under' 4
  $v.ball = Pic $room 'steel' 5
  $v.sparks = @()
  for ($i = 0; $i -lt $S.sparks.Count; $i++) {
    $r = New-Object System.Windows.Shapes.Rectangle; $r.Width = 1; $r.Height = 1; $r.Visibility = 'Hidden'
    $null = $room.Children.Add($r); [System.Windows.Controls.Panel]::SetZIndex($r, 7)
    $v.sparks += $r
  }
  # the dots under the room: a dim row, and a few bright ones that chase along it
  $d = Pic $v.track 'dots' 0; $d.Width = 396; $d.Height = 4
  $v.chase = Pic $v.track 'chase' 1; $v.chase.Width = 36; $v.chase.Height = 4
  return $v
}
$S.vr = New-View $win
$S.vt = $null
if ($S.wt) { try { $S.vt = New-View $S.wt } catch { $S.wt = $null } }
$S.v = $S.vr

# ---------------------------------------------------------------- the ball
function Level {
  # never nearly straight up and down or side to side: that would go on for ever
  $n = [Math]::Sqrt($S.vx * $S.vx + $S.vy * $S.vy); if ($n -le 0) { $n = 1 }
  $S.vx = $S.vx / $n; $S.vy = $S.vy / $n
  if ([Math]::Abs($S.vx) -lt 0.24) { if ($S.vx -lt 0) { $S.vx = -0.24 } else { $S.vx = 0.24 } }
  if ([Math]::Abs($S.vy) -lt 0.24) { if ($S.vy -lt 0) { $S.vy = -0.24 } else { $S.vy = 0.24 } }
  $n = [Math]::Sqrt($S.vx * $S.vx + $S.vy * $S.vy)
  $S.vx = $S.vx / $n; $S.vy = $S.vy / $n
}
function Glance($nx, $ny) {
  # off a surface that faces (nx, ny); true when the ball was on its way in
  $d = $S.vx * $nx + $S.vy * $ny
  if ($d -ge 0) { return $false }
  $S.vx = $S.vx - 2 * $d * $nx; $S.vy = $S.vy - 2 * $d * $ny
  Level
  return $true
}
function Hit($p, $x, $y, $kick, $n) {
  # a part was hit: it lights, the ball speeds up for a moment, sparks fly
  $p.t = $S.time; $S.tone = $p.tone
  if ($kick -gt $S.kick) { $S.kick = $kick }
  for ($i = 0; $i -lt $n; $i++) {
    $it = $S.sparks[$S.spark]; $S.spark = ($S.spark + 1) %% $S.sparks.Count
    $a = $S.rnd.NextDouble() * 6.283; $sp = 30 + 80 * $S.rnd.NextDouble()
    $it.x = $x; $it.y = $y; $it.vx = [Math]::Cos($a) * $sp; $it.vy = [Math]::Sin($a) * $sp
    $it.end = $S.time + 0.15 + 0.3 * $S.rnd.NextDouble(); $it.tone = $p.tone
  }
}
function Step($dt) {
  # the ball for one frame, in steps of two art pixels at most
  if ($dt -gt 0.05) { $dt = 0.05 }
  if ($dt -le 0) { return }
  $BR = $S.R; $RW = $S.W; $RH = $S.H
  $n = [int][Math]::Ceiling($S.speed * (1 + $S.kick) * $dt / 2.0); if ($n -lt 1) { $n = 1 }
  $h = $dt / $n
  for ($k = 0; $k -lt $n; $k++) {
    $go = $S.speed * (1 + $S.kick) * $h
    $S.time = $S.time + $h
    $S.x = $S.x + $S.vx * $go; $S.y = $S.y + $S.vy * $go
    if ($S.x -lt $BR) { $S.x = $BR; $null = Glance 1 0 } elseif ($S.x -gt $RW - $BR) { $S.x = $RW - $BR; $null = Glance -1 0 }
    if ($S.y -lt $BR) { $S.y = $BR; $null = Glance 0 1 } elseif ($S.y -gt $RH - $BR) { $S.y = $RH - $BR; $null = Glance 0 -1 }
    foreach ($p in $S.parts) {
      if ($p.kind -eq 'sling') {
        $d = (($S.x - $p.x) * $p.sx + ($S.y - $p.y) * $p.sy - $p.leg) / 1.41421356
      } else {
        $dx = $S.x - $p.x; $dy = $S.y - $p.y; $len = [Math]::Sqrt($dx * $dx + $dy * $dy); if ($len -le 0) { $len = 1 }
        $d = $len - $p.r
      }
      # solid once it can be seen, and never around the ball
      if (-not $p.solid) { if ($S.time -lt $p.at0 + 0.62 -or $d -lt $BR + 3) { continue }; $p.solid = $true }
      if ($p.kind -eq 'sling') {
        $d = $d - $BR - 2
        if ($d -ge 0) { continue }
        $nx = $p.sx / 1.41421356; $ny = $p.sy / 1.41421356
        $S.x = $S.x - $nx * $d; $S.y = $S.y - $ny * $d
        if (Glance $nx $ny) { Hit $p ($S.x - $nx * $BR) ($S.y - $ny * $BR) 0.45 5 }
      } elseif ($d -lt $BR) {
        $nx = $dx / $len; $ny = $dy / $len
        $S.x = $p.x + $nx * ($p.r + $BR); $S.y = $p.y + $ny * ($p.r + $BR)
        if (Glance $nx $ny) { if ($p.kind -eq 'bumper') { Hit $p ($p.x + $nx * $p.r) ($p.y + $ny * $p.r) 0.6 7 } else { Hit $p ($p.x + $nx * $p.r) ($p.y + $ny * $p.r) 0 2 } }
      }
    }
    # pushed out of a part and into an edge, or the other way about: back inside
    if ($S.x -lt $BR) { $S.x = $BR } elseif ($S.x -gt $RW - $BR) { $S.x = $RW - $BR }
    if ($S.y -lt $BR) { $S.y = $BR } elseif ($S.y -gt $RH - $BR) { $S.y = $RH - $BR }
  }
  $S.kick = $S.kick * [Math]::Exp(-$dt / 0.3)
  foreach ($l in $S.lamps) {
    $dx = $S.x - $l.x; $dy = $S.y - $l.y
    if ($dx * $dx + $dy * $dy -lt 144 -and $S.time -gt $l.at0 + 0.62) { $l.t = $S.time }
  }
  foreach ($it in $S.sparks) { if ($it.end -gt $S.time) { $it.x = $it.x + $it.vx * $dt; $it.y = $it.y + $it.vy * $dt } }
  $S.hn = ($S.hn + 1) %% 8; $S.hx[$S.hn] = $S.x; $S.hy[$S.hn] = $S.y
}
function Seen($at0) {
  # how far in a part or a floor lamp is: 0 not there yet, 1 all there
  $f = ($S.time - $at0) / 1.2
  if ($f -le 0) { return 0.0 }; if ($f -ge 1) { return 1.0 }
  return $f * $f * (3 - 2 * $f)
}
function Draw($v, $all) {
  # the room as it is now, into one view; $all: everything, not only what changed
  $t = $S.time
  $bx = [Math]::Floor($S.x + 0.5); $by = [Math]::Floor($S.y + 0.5)
  $coming = $all -or $t -lt 3.4
  if ($v.tone -ne $S.tone) {
    $v.tone = $S.tone; $v.glow.Source = $Art['pool' + $S.tone].b
    for ($i = 0; $i -lt 7; $i++) { $it = $Art['ghost' + $S.tone + '_' + $i]; $g = $v.ghosts[$i]; $g.Source = $it.b; $g.Width = $it.w; $g.Height = $it.h }
  }
  $Cv::SetLeft($v.glow, $bx - 20); $Cv::SetTop($v.glow, $by - 20)
  for ($i = 0; $i -lt 7; $i++) {
    $j = ($S.hn - 1 - $i + 16) %% 8; $g = $v.ghosts[$i]; $q = $g.Width / 2
    $Cv::SetLeft($g, [Math]::Floor($S.hx[$j] + 0.5) - $q); $Cv::SetTop($g, [Math]::Floor($S.hy[$j] + 0.5) - $q)
  }
  $Cv::SetLeft($v.under, $bx - 7); $Cv::SetTop($v.under, $by - 6)
  $Cv::SetLeft($v.ball, $bx - 8); $Cv::SetTop($v.ball, $by - 8)
  for ($i = 0; $i -lt $S.parts.Count; $i++) {
    $p = $S.parts[$i]; $age = $t - $p.t
    if (-not $coming -and $age -gt 0.6) { continue }
    $e = $v.parts[$i]; $there = Seen $p.at0
    $e.grp.Opacity = $there
    if ($age -lt 0.112) { $e.on.Visibility = 'Visible' } else { $e.on.Visibility = 'Hidden' }
    $f = 1 - $age / 0.45; if ($f -lt 0) { $f = 0 }
    $r = [Math]::Floor(24 + 20 * $f + 0.5)
    $e.pool.Width = 2 * $r; $e.pool.Height = 2 * $r
    $Cv::SetLeft($e.pool, [Math]::Floor($p.mx + 0.5) - $r); $Cv::SetTop($e.pool, [Math]::Floor($p.my + 0.5) - $r)
    $base = 0.42; if ($p.kind -eq 'post') { $base = 0.0 }
    $o = $there * ($base + 0.58 * $f); if ($o -gt 1) { $o = 1 }
    $e.pool.Opacity = $o
  }
  if ($all -or ($S.frame %% 2) -eq 0) {
    for ($i = 0; $i -lt $S.lamps.Count; $i++) {
      $l = $S.lamps[$i]; $e = $v.lamps[$i]; $there = Seen $l.at0
      $f = 1 - ($t - $l.t) / 1.1; if ($f -lt 0) { $f = 0 }
      $wave = [Math]::Sin($t * 3.2 - ($l.x + $l.y) / 55)
      if ($wave -gt 0) { $wave = [Math]::Pow($wave, 6) * 0.8; if ($wave -gt $f) { $f = $wave } }
      $e.dim.Opacity = $there; $e.lit.Opacity = $there * $f
      if ($f -gt 0.1) { $e.pool.Opacity = $f * 0.9 * $there } else { $e.pool.Opacity = 0 }
    }
  }
  for ($i = 0; $i -lt $S.sparks.Count; $i++) {
    $it = $S.sparks[$i]; $r = $v.sparks[$i]
    if ($it.end -gt $t) {
      if ($it.end - $t -gt 0.2) { $r.Fill = $S.white } else { $r.Fill = $S.tones[$it.tone] }
      $Cv::SetLeft($r, [Math]::Floor($it.x + 0.5)); $Cv::SetTop($r, [Math]::Floor($it.y + 0.5)); $r.Visibility = 'Visible'
    } elseif ($all -or $it.end -gt $t - 0.2) { $r.Visibility = 'Hidden' }
  }
}

# ---------------------------------------------------------------- the two blends
function Place-Card($v, $e) {
  # the card in the travel window, $e of the way from the big rectangle
  # ($S.big, where the room covers a whole app window) to the card at rest
  $big = $S.big; $ox = $S.org[0] + $S.rx; $oy = $S.org[1] + $S.ry
  # what is seen of the room: a rectangle sliding from the one to the other
  $x = $big[0] + ($ox - $big[0]) * $e; $y = $big[1] + ($oy - $big[1]) * $e
  $cw = $big[2] + (400.0 - $big[2]) * $e; $ch = $big[3] + (210.0 - $big[3]) * $e
  # the room itself keeps its shape (PAD-2751: never stretched or squeezed): one scale both ways, big enough
  # to cover the app window, and what does not fit that window's shape is cut off at the sides or top and bottom
  $k1 = [Math]::Max($big[2] / 400.0, $big[3] / 210.0); $k = $k1 + (1.0 - $k1) * $e
  $v.scale.ScaleX = $k; $v.scale.ScaleY = $k
  $v.move.X = $x + $cw / 2 - ($S.rx + 200.0) * $k; $v.move.Y = $y + $ch / 2 - ($S.ry + 105.0) * $k
  if ($e -ge 1) { $v.frame.Clip = $null }
  else {
    # in the frame's own measure (404 x 214, its 2-wide line included when at rest)
    $fw = [Math]::Min(404.0, $cw / $k + 4 * $e); $fh = [Math]::Min(214.0, $ch / $k + 4 * $e)
    $v.cut.Rect = New-Object System.Windows.Rect (202.0 - $fw / 2), (107.0 - $fh / 2), $fw, $fh
    $v.frame.Clip = $v.cut
  }
  # the words and the card around the room are only there near the card's own size
  $c = ($e - 0.5) / 0.4; if ($c -lt 0) { $c = 0 } elseif ($c -gt 1) { $c = 1 }
  $v.back.Opacity = $c; $v.head.Opacity = $c; $v.track.Opacity = $c; $v.foot.Opacity = $c
}
function Set-Trip($r) {
  # the travel window over both the app window $r (x, y, w, h in the
  # window's units) and the card where it rests; false when that is too
  # big a picture to move smoothly
  $cx = $win.Left; $cy = $win.Top
  $x0 = [Math]::Floor([Math]::Min($r[0], $cx)); $y0 = [Math]::Floor([Math]::Min($r[1], $cy))
  $x1 = [Math]::Ceiling([Math]::Max($r[0] + $r[2], $cx + 464)); $y1 = [Math]::Ceiling([Math]::Max($r[1] + $r[3], $cy + 354))
  if (($x1 - $x0) * ($y1 - $y0) / ($S.k * $S.k) -gt $S.travelMax) { return $false }
  $S.wt.Left = $x0; $S.wt.Top = $y0; $S.wt.Width = $x1 - $x0; $S.wt.Height = $y1 - $y0
  $S.big = @(($r[0] - $x0), ($r[1] - $y0), $r[2], $r[3]); $S.org = @(($cx - $x0), ($cy - $y0))
  return $true
}
function To-Units($r) {
  # screen pixels to the window's units; nothing for a rectangle that is no window
  if ($null -eq $r -or $r.Count -ne 4 -or $r[2] -lt 300 -or $r[3] -lt 200) { return $null }
  return ,@(($r[0] * $S.k), ($r[1] * $S.k), ($r[2] * $S.k), ($r[3] * $S.k))
}
function Read-Target {
  # the window the new version asked us to grow onto, if it said so just now
  try {
    $f = Get-Item -LiteralPath $S.targetFile -ErrorAction Stop
    if (([DateTime]::UtcNow - $f.LastWriteTimeUtc).TotalSeconds -gt 15) { return $null }
    $n = @((Get-Content -LiteralPath $S.targetFile -Raw).Trim() -split '\s+' | ForEach-Object { [double]$_ })
    # a fifth number: its loading screen has this room on the screen and takes the ball over
    if ($n.Count -eq 5) { $S.carry = $n[4] -eq 1; $n = $n[0..3] }
    return To-Units $n
  } catch { return $null }
}
function Say-Ball {
  # PAD-2753: everything the loading screen needs to go on from this very frame.  A number inside a
  # string is always written with a point; the name is only there once the file is whole
  $t = $S.time; $utc = [Math]::Floor(([DateTime]::UtcNow - (New-Object DateTime 1970, 1, 1)).TotalMilliseconds)
  $parts = ($S.parts | ForEach-Object { "$($_.t)" }) -join ','
  $lamps = ($S.lamps | ForEach-Object { "$($_.t)" }) -join ','
  # where the ball was on the last frames, oldest first
  $trail = (1..8 | ForEach-Object { $j = ($S.hn + $_) %% 8; "[$($S.hx[$j]),$($S.hy[$j])]" }) -join ','
  $sparks = ($S.sparks | Where-Object { $_.end -gt $t } | ForEach-Object { "[$($_.x),$($_.y),$($_.vx),$($_.vy),$($_.end),$($_.tone)]" }) -join ','
  $text = "{`"utc`":$utc,`"time`":$t,`"x`":$($S.x),`"y`":$($S.y),`"vx`":$($S.vx),`"vy`":$($S.vy),`"kick`":$($S.kick),`"tone`":$($S.tone),`"parts`":[$parts],`"lamps`":[$lamps],`"trail`":[$trail],`"sparks`":[$sparks]}"
  $new = $S.ballFile + '.new'
  [System.IO.File]::WriteAllText($new, $text)
  [System.IO.File]::Delete($S.ballFile); [System.IO.File]::Move($new, $S.ballFile)
}
function Start-Leave {
  # the new version is up: grow onto its window, or fade where we are
  $S.leaveAt = $S.clock.Elapsed.TotalSeconds; $S.p0 = $S.leaveAt
  # 'hold' while this is set up: showing a window lets a frame in
  $S.phase = 'hold'
  $r = $null
  if ($S.vt) { $r = Read-Target }
  if ($null -eq $r) { $S.phase = 'fadeout'; return }
  try {
    if (-not (Set-Trip $r)) { $S.phase = 'fadeout'; return }
    $S.vt.root.Clip = $null
    Place-Card $S.vt 1.0
    $S.v = $S.vt; Draw $S.vt $true
    $S.wt.Opacity = 1; $S.wt.Show()
    $S.phase = 'swapout'; $S.n = 0
  } catch { $S.phase = 'fadeout'; $S.v = $S.vr; $S.p0 = $S.clock.Elapsed.TotalSeconds }
}
function Blend($now) {
  # one frame of whichever blend is playing
  $a = $now - $S.p0
  switch ($S.phase) {
    'fadein' { $o = $a / 0.25; if ($o -ge 1) { $o = 1; $S.phase = 'rest' }; $win.Opacity = $o }
    'in' {
      # out of the app window: the room is over all of it, then shrinks to the card
      $o = $a / 0.2; if ($o -gt 1) { $o = 1 }; $S.wt.Opacity = $o
      $e = ($a - 0.1) / 0.6; if ($e -lt 0) { $e = 0 } elseif ($e -gt 1) { $e = 1 }
      Place-Card $S.vt ($e * $e * (3 - 2 * $e))
      if ($a -ge 0.7) { $S.v = $S.vr; Draw $S.vr $true; $win.Opacity = 1; $S.phase = 'swapin'; $S.n = 0 }
    }
    'swapin' { $S.n++; if ($S.n -ge 3) { $S.wt.Hide(); $S.phase = 'rest' } }
    'swapout' { $S.n++; if ($S.n -ge 3) { $win.Opacity = 0; $S.phase = 'out'; $S.p0 = $now } }
    'out' {
      # onto the new window: the card grows until the room covers it
      $e = $a / 0.5; if ($e -gt 1) { $e = 1 }
      Place-Card $S.vt (1 - $e * $e * (3 - 2 * $e))
      if ($e -ge 1 -and $S.carry) {
        # the loading screen under it draws the same picture: it gets the ball, and this one plays on over it
        # until it is told to go (a second close), which is when the ball runs down there
        $S.phase = 'carry'; $S.p0 = $now
        Say-Ball
      } elseif ($e -ge 1) {
        # then it clears from the ball outwards, in dot-matrix dots (the loading screen's own hand-over, arcade/wipe.js)
        $S.mx = $S.vt.move.X + ($S.rx + 2 * $S.x) * $S.vt.scale.ScaleX; $S.my = $S.vt.move.Y + ($S.ry + 2 * $S.y) * $S.vt.scale.ScaleY
        # never from a ball in the part of the room that is cut off
        $S.mx = [Math]::Max($S.big[0], [Math]::Min($S.big[0] + $S.big[2], $S.mx)); $S.my = [Math]::Max($S.big[1], [Math]::Min($S.big[1] + $S.big[3], $S.my))
        $S.dot = [int][Math]::Max(4, [Math]::Floor($S.wt.Height / 70))
        $fx = [Math]::Max($S.mx, $S.wt.Width - $S.mx); $fy = [Math]::Max($S.my, $S.wt.Height - $S.my)
        $S.far = [Math]::Sqrt($fx * $fx + $fy * $fy) / $S.dot + 3
        $S.phase = 'clear'; $S.p0 = $now
      }
    }
    'carry' { if ($a -ge $S.carryWithin) { Finish; return } }
    'clear' {
      $e = $a / 0.35
      if ($e -ge 1) { Finish; return }
      # the hole, a row of dots at a time with a ragged edge, and a thin ring of dots running ahead of it.
      # Whole numbers only: the text of a shape has no room for another country's decimal comma
      $d = $S.dot; $r = -5 + ($S.far + 5) * [Math]::Pow($e, 1.6); $r2 = $r + 5.5; $r1 = $r2 - 1.3
      $ww = [int][Math]::Ceiling($S.wt.Width); $hh = [int][Math]::Ceiling($S.wt.Height)
      $ci = $S.mx / $d; $cj = $S.my / $d
      $sb = New-Object System.Text.StringBuilder
      $null = $sb.Append("F0 M0,0 H$ww V$hh H0 Z")
      $j0 = [int][Math]::Max(0, [Math]::Floor($cj - $r2 - 1)); $j1 = [int][Math]::Min([Math]::Ceiling($hh / $d), [Math]::Ceiling($cj + $r2 + 1))
      for ($j = $j0; $j -le $j1; $j++) {
        $dy = $j + 0.5 - $cj; $y0 = $j * $d; $y1 = $y0 + $d
        $q = $r * $r - $dy * $dy
        if ($r -gt 0 -and $q -gt 0) {
          $half = [Math]::Sqrt($q) + $S.rag[$j %% 8]
          $x0 = [int][Math]::Floor($ci - $half) * $d; $x1 = [int][Math]::Ceiling($ci + $half) * $d
          $null = $sb.Append(" M$x0,$y0 H$x1 V$y1 H$x0 Z")
        }
        $q = $r2 * $r2 - $dy * $dy
        if ($q -gt 0) {
          $out = [Math]::Sqrt($q); $q = $r1 * $r1 - $dy * $dy
          $x0 = [int][Math]::Floor($ci - $out) * $d; $x3 = [int][Math]::Ceiling($ci + $out) * $d
          if ($q -gt 0) {
            $in = [Math]::Sqrt($q); $x1 = [int][Math]::Ceiling($ci - $in) * $d; $x2 = [int][Math]::Floor($ci + $in) * $d
            if ($x1 -gt $x0) { $null = $sb.Append(" M$x0,$y0 H$x1 V$y1 H$x0 Z") }
            if ($x3 -gt $x2) { $null = $sb.Append(" M$x2,$y0 H$x3 V$y1 H$x2 Z") }
          } else { $null = $sb.Append(" M$x0,$y0 H$x3 V$y1 H$x0 Z") }
        }
      }
      $S.vt.root.Clip = [System.Windows.Media.Geometry]::Parse($sb.ToString())
    }
    'fadeout' { $o = 1 - $a / 0.25; if ($o -le 0) { Finish; return }; $win.Opacity = $o }
  }
}

$S.clock = [System.Diagnostics.Stopwatch]::StartNew()
$S.phase = 'fadein'; $S.force = $false; $S.leave = $false; $S.leaveAt = -1.0; $S.ticking = $false
# one frame.  On WPF's own frame clock, not a DispatcherTimer: a 16 ms timer
# really fires every 16 or 32 ms, which showed as a stutter
function Frame {
  $now = $S.clock.Elapsed.TotalSeconds; $dt = $now - $S.last
  # never more than 120 or so a second, and about 60 while it only waits
  if ($dt -lt 0.0075 -or ($S.phase -eq 'rest' -and $dt -lt 0.0125)) { return }
  $S.last = $now; $S.frame++
  try { Step $dt; Draw $S.v $false } catch {}
  # the dots under the room: the bright ones move on a dot at a time
  $Cv::SetLeft($S.v.chase, ([Math]::Floor($now * 24) %% 56) * 8 - 40)
  if ($S.tickLog) { $null = $S.ticks.AppendLine(('{0} {1:0.0} {2:0.0}' -f $S.phase, ($dt * 1000), (($S.clock.Elapsed.TotalSeconds - $now) * 1000))) }
  if ($S.leave -and $S.phase -eq 'rest') { $S.leave = $false; Start-Leave }
  try { Blend $now } catch { if ($S.leaveAt -ge 0) { Finish; return }; $win.Opacity = 1; $S.v = $S.vr; if ($S.wt) { try { $S.wt.Hide() } catch {} }; $S.phase = 'rest' }
  # never longer than this from the new version's ask to gone
  if ($S.leaveAt -ge 0 -and $now - $S.leaveAt -gt $S.leaveWithin) { Finish; return }
  if (-not $S.hinted -and $now -ge $S.hintAfter) { $S.hinted = $true; $S.vr.hint.Text = $S.hint; if ($S.vt) { $S.vt.hint.Text = $S.hint } }
  if (-not $S.gaveUp -and $now -ge $S.giveUpAfter) { $S.gaveUp = $true; $S.vr.hint.Text = $S.giveUp; if ($S.vt) { $S.vt.hint.Text = $S.giveUp }; $S.vr.closeBtn.Visibility = 'Visible' }
  if ($now -ge $S.closeAfter) { Finish }
}
$S.onFrame = [EventHandler]{ try { Frame } catch {} }
$win.Add_Loaded({
  $S.k = 1.0
  try { $S.k = [System.Windows.PresentationSource]::FromVisual($win).CompositionTarget.TransformFromDevice.M11 } catch {}
  # where the room is in the card
  $S.rx = 32.0; $S.ry = 78.0
  try { $p = $S.vr.room.TranslatePoint((New-Object System.Windows.Point(0, 0)), $S.vr.card); $S.rx = $p.X; $S.ry = $p.Y } catch {}
  try { Draw $S.vr $true } catch {}
  if ($S.vt) {
    try {
      $r = To-Units $S.from
      if ($null -ne $r -and (Set-Trip $r)) {
        Place-Card $S.vt 0.0
        $S.v = $S.vt; Draw $S.vt $true
        $S.wt.Show(); $S.phase = 'in'
      }
    } catch { $S.phase = 'fadein'; $S.v = $S.vr }
  }
  $S.last = $S.clock.Elapsed.TotalSeconds; $S.p0 = $S.last
  $S.ticking = $true; [System.Windows.Media.CompositionTarget]::add_Rendering($S.onFrame)
})
$win.Add_Closing({
  # the new version asks with a plain close: play the leave first.  The
  # user's own close (Escape, the button), the time limit and a second ask
  # while it plays all close at once
  if ($S.force -or -not $S.ticking) { return }
  if ($S.leaveAt -ge 0 -or $S.leave) { $S.force = $true; if ($S.wt) { try { $S.wt.Close() } catch {} }; return }
  $_.Cancel = $true; $S.leave = $true
})
if ($S.wt) { $S.wt.Add_Closing({ if (-not $S.force) { $_.Cancel = $true } }) }
$win.Add_Closed({ try { [System.Windows.Media.CompositionTarget]::remove_Rendering($S.onFrame) } catch {}; $S.force = $true; if ($S.wt) { try { $S.wt.Close() } catch {} } })
$win.ShowDialog() | Out-Null
if ($S.tickLog) { try { [System.IO.File]::WriteAllText($S.tickLog, $S.ticks.ToString()) } catch {} }
foreach ($f in @($S.targetFile, $S.roomFile)) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
exit 0
"""


def _rect(rect):
    """*rect* as four whole numbers (x, y, w, h), or None."""
    try:
        x, y, w, h = (int(round(float(v))) for v in rect)
    except (TypeError, ValueError):
        return None
    return (x, y, w, h) if w > 0 and h > 0 else None


def target_name(title=SPLASH_TITLE):
    """The name of the temp file :func:`dismiss` leaves for the splash
    titled *title*: the rectangle of the window to grow onto."""
    return _file_name("target", title, "txt")


def _file_name(what, title, ext="json"):
    return "pad-splash-%s-%08x.%s" % (
        what, zlib.crc32(str(title).encode("utf-8")), ext)


def target_path(title=SPLASH_TITLE):
    return os.path.join(tempfile.gettempdir(), target_name(title))


def room_path(title=SPLASH_TITLE):
    """The temp file the splash titled *title* leaves its room in, for the
    new version's loading screen (:func:`carry_room`)."""
    return os.path.join(tempfile.gettempdir(), _file_name("room", title))


def ball_path(title=SPLASH_TITLE):
    """The temp file in which a splash that hands over says where its ball
    is and how it moves (:func:`hand_over`)."""
    return os.path.join(tempfile.gettempdir(), _file_name("ball", title))


def room_data(look, layout):
    """The room as the loading screen reads it (bounce.js, Room)."""
    part = ("kind", "x", "y", "r", "sx", "sy", "leg", "tone", "from")
    return {"look": look, "w": layout["w"], "h": layout["h"], "r": BALL_R,
            "speed": layout["speed"], "ball": dict(layout["ball"]),
            "parts": [{k: p[k] for k in part if k in p}
                      for p in layout["parts"]],
            "lamps": [{k: l[k] for k in ("x", "y", "shape", "turn", "tone",
                                         "from")} for l in layout["lamps"]]}


def splash_script(version, tr=None, title=SPLASH_TITLE,
                  hint_after=HINT_AFTER, give_up_after=GIVE_UP_AFTER,
                  close_after=CLOSE_AFTER, offscreen=False, from_rect=None,
                  look=None, seed=None):
    """The PowerShell text of the splash window (see module docstring),
    resting in the middle of the primary monitor.  *from_rect* is the app
    window it grows out of, (x, y, w, h) in screen pixels; without one it
    fades in where it rests.  *look* and *seed* pin the colours and the
    room, which are otherwise picked from the version and at random."""
    words = _texts(version, tr)
    look = look if look in _THEMES else look_for(version)
    layout = room_layout(seed)
    art = room_art(look, layout)
    line = _THEMES[look]["line"]
    rect = _rect(from_rect)
    return _SPLASH_SCRIPT % {
        "title_q": _psq(title), "heading_q": _psq(words["heading"]),
        "status_q": _psq(words["status"]), "hint_q": _psq(words["hint"]),
        "give_up_q": _psq(words["give_up"]), "close_q": _psq(words["close"]),
        "offscreen": "$true" if offscreen else "$false",
        "hint_after": int(hint_after), "give_up_after": int(give_up_after),
        "close_after": int(close_after),
        "from_rect": "@(%d, %d, %d, %d)" % rect if rect else "$null",
        "target_q": _psq(target_name(title)),
        "room_q": _psq(_file_name("room", title)),
        "ball_q": _psq(_file_name("ball", title)),
        "carry_within": _psn(CARRY_WITHIN),
        "leave_within": _psn(LEAVE_WITHIN), "travel_max": TRAVEL_MAX_PIXELS,
        "line_dim": "#66" + line[1:], "room_w": layout["w"],
        "room_h": layout["h"], "ball_r": _psn(BALL_R),
        "room": _ps_room(look, layout, art)}


def start_splash(version, tr=None, title=SPLASH_TITLE,
                 popen=None, platform=None, **options):
    """Open the splash for an update to *version*.  Returns ``(True,
    process)`` or ``(False, reason)``; never raises.  *options* go to
    :func:`splash_script` (the timings, ``from_rect``, ``offscreen``).

    Windows only (the swap and the installer are), and never a second one
    while one is up (a second Restart click, PAD-1034).  Written to and
    started from the temp folder, like the swap helper and for the same
    reason: nothing of it may be in the app's folder, which is about to be
    renamed.  CREATE_NO_WINDOW, not DETACHED_PROCESS (PAD-1029: Windows
    PowerShell with no console at all runs nothing); -STA for WPF.
    """
    if (platform or sys.platform) != "win32":
        return False, "only on Windows"
    if find_window(title):
        return False, "already showing"
    popen = popen or subprocess.Popen
    tmp = tempfile.gettempdir()
    # pinned here, so that the room left for the loading screen is this one
    look = options.get("look")
    options["look"] = look if look in _THEMES else look_for(version)
    if options.get("seed") is None:
        options["seed"] = random.randrange(1 << 30)
    fd, script = tempfile.mkstemp(prefix="pad-splash-", suffix=".ps1",
                                  dir=tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(splash_script(version, tr=tr, title=title,
                                  **options))
        _leave_room(title, options["look"], options["seed"])
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        proc = popen(["powershell.exe", "-NoProfile", "-NonInteractive",
                      "-STA", "-ExecutionPolicy", "Bypass", "-WindowStyle",
                      "Hidden", "-File", script], cwd=tmp,
                     creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    except Exception as e:                                  # noqa: BLE001
        for path in (script, room_path(title)):
            try:
                os.unlink(path)
            except OSError:
                pass
        return False, str(e)
    return True, proc


def _leave_room(title, look, seed):
    """Leave the room for the new version's loading screen.  Without the
    file that opens on a room of its own, so a failure costs nothing."""
    path = room_path(title)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(room_data(look, room_layout(seed)), f)
    except OSError:
        try:
            os.unlink(path)
        except OSError:
            pass


def carry_room(title=SPLASH_TITLE):
    """The room of the splash that is up now (:func:`room_data`), for the
    loading screen to open on, or None: no splash, or one of a version
    before PAD-2753, which leaves none."""
    if not find_window(title):
        return None
    path = room_path(title)
    try:
        if not 0 <= time.time() - os.path.getmtime(path) + 5 < CLOSE_AFTER + 60:
            return None                         # left by one that was killed
        with open(path, encoding="utf-8") as f:
            room = json.load(f)
        ok = (room["look"] in _THEMES and room["w"] > 0 and room["h"] > 0
              and room["r"] == BALL_R and room["speed"] > 0
              and {"x", "y", "vx", "vy"} <= set(room["ball"])
              and all(p["kind"] in ("sling", "bumper", "post")
                      for p in room["parts"])
              and isinstance(room["lamps"], list))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return room if ok else None


def find_window(title=SPLASH_TITLE):
    """The splash window's handle, or 0 when none is up (always 0 off
    Windows)."""
    if sys.platform != "win32":
        return 0
    import ctypes
    try:
        return ctypes.windll.user32.FindWindowW(None, title) or 0
    except Exception:                                       # noqa: BLE001
        return 0


def window_rect(pid=None, inside=False):
    """Where this app's window is: (x, y, w, h) of the biggest visible
    window of process *pid* (this one), in screen pixels whatever the
    process's own scaling mode, or None (minimised, no window, not
    Windows).  *inside*: only the part the page fills, without the title
    bar and the frame.  Never raises."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
        pid = pid or os.getpid()
        best, win = [None, 0], [None]

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            hwnd = wintypes.HWND(hwnd)
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if (owner.value != pid or not user32.IsWindowVisible(hwnd)
                    or user32.IsIconic(hwnd)):
                return True
            r = wintypes.RECT()
            # the frame as drawn, in real pixels (DWMWA_EXTENDED_FRAME_BOUNDS)
            if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r),
                                         ctypes.sizeof(r)) != 0:
                if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
                    return True
            w, h = r.right - r.left, r.bottom - r.top
            if w >= 300 and h >= 200 and w * h > best[1]:
                best[:] = [(r.left, r.top, w, h), w * h]
                win[0] = hwnd
            return True
        user32.EnumWindows(each, 0)
        if best[0] and inside:
            return _inside(win[0])
        return best[0]
    except Exception:                                       # noqa: BLE001
        return None


def _inside(hwnd):
    """The client area of window *hwnd* in real screen pixels, or None."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    # the answer is in the calling thread's own scaling mode: ask as one
    # that sees every monitor's real pixels (Windows 10 1607 on)
    mode = getattr(user32, "SetThreadDpiAwarenessContext", None)
    before = None
    if mode:
        mode.restype, mode.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        before = mode(ctypes.c_void_p(-4))
    try:
        r, p = wintypes.RECT(), wintypes.POINT(0, 0)
        if not (user32.GetClientRect(hwnd, ctypes.byref(r))
                and user32.ClientToScreen(hwnd, ctypes.byref(p))):
            return None
        return _rect((p.x, p.y, r.right, r.bottom))
    finally:
        if before:
            mode(before)


def _post_close(hwnd):
    import ctypes
    from ctypes import wintypes
    try:
        ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
    except Exception:                                       # noqa: BLE001
        return False
    return True


def _leave_target(title, rect, carry=False):
    """Say which window the splash grows onto (*rect*), or that there is
    none (a stale file from an earlier update goes).  *carry* adds the
    fifth number, which a splash from before PAD-2753 does not read: only
    ever for one that left a room (:func:`carry_room`)."""
    path = target_path(title)
    rect = _rect(rect)
    try:
        if rect:
            with open(path, "w", encoding="ascii") as f:
                f.write("%d %d %d %d" % rect + (" 1" if carry else ""))
        elif os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


def dismiss(title=SPLASH_TITLE, rect=None, wait=0.6):
    """Close the splash: the new version is up.  True when one was there.
    Called on every start (webui/splash_handover.py) - a FindWindow when
    there is none, so it costs nothing.

    The splash grows onto this app's window before it goes: *rect* (x, y,
    w, h in screen pixels), or the window found by :func:`window_rect`.
    When the window is not on screen yet, a short thread waits up to
    *wait* seconds for it, so the caller is never held up; with none the
    splash fades where it is.  The close itself is a plain WM_CLOSE, which
    every version's splash understands."""
    hwnd = find_window(title)
    if not hwnd:
        return False
    rect = _rect(rect) or window_rect()
    if rect or wait <= 0:
        _leave_target(title, rect)
        return _post_close(hwnd)

    def later():
        end = time.time() + wait
        found = None
        while found is None and time.time() < end:
            time.sleep(0.05)
            found = window_rect()
        _leave_target(title, found)
        _post_close(hwnd)
    try:
        threading.Thread(target=later, name="update-splash-dismiss",
                         daemon=True).start()
    except Exception:                                       # noqa: BLE001
        _leave_target(title, None)
        return _post_close(hwnd)
    return True


def hand_over(title=SPLASH_TITLE, rect=None, wait=LEAVE_WITHIN):
    """Close the splash onto a loading screen that has its room
    (:func:`carry_room`).  Waits until the splash lies over it and returns
    where its ball is and how it moves; the splash then plays on until
    :func:`let_go`, or CARRY_WITHIN seconds.  None when there is nothing to
    take over: no splash, no window to grow onto, or a splash that fades
    where it is (less motion asked for in Windows).

    ``utc`` in the answer is the wall clock of the ball's place, in
    milliseconds: both sides run on the same PC."""
    hwnd = find_window(title)
    if not hwnd:
        return None
    rect = _rect(rect) or window_rect(inside=True)
    if not rect:
        dismiss(title)
        return None
    path = ball_path(title)
    try:
        if os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass
    _leave_target(title, rect, carry=True)
    if not _post_close(hwnd):
        return None
    end = time.time() + wait
    while time.time() < end:
        try:
            with open(path, encoding="utf-8-sig") as f:
                ball = json.load(f)
            os.unlink(path)
            return ball
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            return None
        if not find_window(title):
            return None
        time.sleep(0.008)
    return None


def let_go(title=SPLASH_TITLE):
    """The ball runs in the loading screen: the splash over it goes at
    once (a second close does that in every version)."""
    hwnd = find_window(title)
    return bool(hwnd) and _post_close(hwnd)
