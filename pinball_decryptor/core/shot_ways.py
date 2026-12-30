"""PAD-2679: the bot's games on the playfield of a game whose emulator rolls no ball.

Spike 2's helper sends the way its ball really rolled with each shot. The other rigs only make the shot's switch, so
their games are drawn with a line from the flipper to the shot: the line the Playfield page draws for a picked shot
(static/js/core/shotpath.js, whose twin :func:`way` is), or the title's own ball route where PAD has one (a places
file's ``ways``, tools/mode_ties/mkplaces.py). A field here is what :func:`core.shot_places.field` answers.
"""
import math
import re

from . import mode_bot, shot_places
from .shot_places import route_name

_NOT_AIMED = re.compile(r"return lane|outlane|sling|drain", re.I)
STEPS = 8                       # a line's points, for a curve as slight as it is
SHORT = 0.7                     # how far along its line a missed shot gets
FIT_MIN, FIT_OFF = 4, 0.03      # shots a picture has to share with the field, and the part of its width they may be off
ART_RE = re.compile(r"data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+=*\Z")
ART_MAX = 600000                # characters; a rig keeps its picture well under half of that


def offered(mfr):
    """Are the games a bot plays drawn on the playfield, for at least one of this maker's games?"""
    return mode_bot.offered(mfr) and shot_places.offered(mfr)


def _flipper(aim, shot, x):
    bats = aim.get("flippers") or {}
    named = (aim.get("from") or {}).get(route_name(shot))
    if named == "":
        return None
    if named and bats.get(named):
        return bats[named]
    if not bats.get("left") or not bats.get("right"):
        return None
    return bats["right"] if x < (bats["left"][0] + bats["right"][0]) / 2 else bats["left"]


def _aim(field, shot):
    """``(the flipper's tip, the light or switch the ball goes to)``, or None: shotpath.js's aimFor."""
    aim = (field or {}).get("aim") or {}
    if not aim.get("flippers") or _NOT_AIMED.search(shot):
        return None
    up = [i for i in field["inserts"] if shot in i["shots"] and i["y"] < aim["low"]]
    tip = _flipper(aim, shot, sum(i["x"] for i in up) / len(up)) if up else None
    if not tip:
        return None
    near = sorted(up, key=lambda i: math.hypot(tip[0] - i["x"], tip[1] - i["y"]))

    def turn(i):
        return math.atan2(i["y"] - tip[1], i["x"] - tip[0])
    to = near[0]
    for i in near[1:]:
        if abs(turn(i) - turn(near[0])) > 0.1:
            break
        to = i
    return tip, to


def _points(pts):
    return [[round(float(x), 1), round(float(y), 1)] for x, y in pts]


def way(field, shot):
    """The line of a made shot, from the flipper to it; [] for one with no place, or that no flipper shoots."""
    own = ((field or {}).get("ways") or {}).get(shot)
    if own:
        return _points(own)
    got = _aim(field, shot)
    if got is None:
        return []
    (x0, y0), to = got
    cx, cy = x0 + (to["x"] - x0) * 0.4, y0 + (to["y"] - y0) * 0.5       # shotpath.js's pathTo
    out = []
    for n in range(STEPS + 1):
        t = n / STEPS
        a, b, c = (1 - t) ** 2, 2 * t * (1 - t), t * t
        out.append((a * x0 + b * cx + c * to["x"], a * y0 + b * cy + c * to["y"]))
    return _points(out)


def place(field, shot):
    """Where a shot is marked: the end of its line, else its light or switch; None when nothing says."""
    line = way(field, shot)
    if line:
        return line[-1]
    here = next((i for i in (field or {}).get("inserts") or () if shot in i["shots"]), None)
    return _points([(here["x"], here["y"])])[0] if here else None


def miss(field, shot):
    """The line of a shot that hit nothing: its own, stopping short of it."""
    line = way(field, shot)
    left = SHORT * sum(math.dist(a, b) for a, b in zip(line, line[1:]))
    out = line[:1]
    for a, b in zip(line, line[1:]):
        d = math.dist(a, b)
        if d >= left:
            k = left / d if d else 0
            return _points(out + [(a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)])
        left -= d
        out.append(b)
    return out


def lost(field):
    """The ball between the flippers and off the end; [] where they are not known."""
    bats = ((field or {}).get("aim") or {}).get("flippers") or {}
    if not bats.get("left") or not bats.get("right"):
        return []
    (ax, ay), (bx, by) = bats["left"], bats["right"]
    x, y = (ax + bx) / 2, (ay + by) / 2
    return _points([(x, y - 0.08 * field["h"]), (x, field["h"])])


def drawn(field, shots):
    """Is there a line for at least one of these shots?"""
    return any(way(field, s) for s in shots)


def steps(field, played):
    """*played* (:meth:`core.mode_bot.Report.game`) with a line for each shot that came without one. A copy."""
    if not played:
        return played
    out = dict(played, steps=[dict(s) for s in played["steps"]])
    for s in out["steps"]:
        if s["path"] or s["how"] == "press":
            continue
        s["path"] = lost(field) if s["how"] == "drain" else way(field, s["made"]) if s["made"] else miss(field, s["aim"])
    return out


def _line_fit(pairs):
    """``(scale, offset)`` that takes the first of each pair to the second, by least squares; None for no spread."""
    n = len(pairs)
    mx, my = sum(a for a, _b in pairs) / n, sum(b for _a, b in pairs) / n
    var = sum((a - mx) ** 2 for a, _b in pairs)
    if var < 1e-6:
        return None
    k = sum((a - mx) * (b - my) for a, b in pairs) / var
    return (k, my - k * mx) if k > 0 else None


def on_picture(field, pic):
    """*field* laid on a rig's own picture ``{"size", "at", "art"}`` by the switches both have, or None when they do not
    line up: a wrong place on a photo is worse than none. A field without switches (Stern's) has its places on the game's
    own drawing, which is the picture its rig sends: the same shape is enough."""
    if not field or not pic or not pic.get("art"):
        return None
    here, (w, h) = field.get("switches") or {}, pic["size"]
    both = [(here[n], p) for n, p in pic["at"].items() if n in here]
    if "switches" not in field:
        kx, ky = w / float(field["w"]), h / float(field["h"])
        if abs(kx / ky - 1) > 0.01:
            return None
        fit = [(kx, 0.0), (ky, 0.0)]
    elif len(both) < FIT_MIN:
        return None
    else:
        fit = [_line_fit([(a[i], b[i]) for a, b in both]) for i in (0, 1)]
    if None in fit:
        return None

    def at(p):
        return [round(p[i] * fit[i][0] + fit[i][1], 1) for i in (0, 1)]
    if max((math.dist(at(a), b) for a, b in both), default=0) > FIT_OFF * w:
        return None
    aim = field.get("aim") or {}
    if aim:
        aim = dict(aim, low=at((0, aim["low"]))[1], flippers={s: at(p) for s, p in aim["flippers"].items()})
    inserts = []
    for i in field["inserts"]:
        x, y = at((i["x"], i["y"]))
        inserts.append(dict(i, x=x, y=y))
    return dict(field, w=w, h=h, art=pic["art"], aim=aim, inserts=inserts,
                switches={n: at(p) for n, p in here.items()},
                ways={n: [at(p) for p in line] for n, line in (field.get("ways") or {}).items()})
