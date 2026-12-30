#!/usr/bin/env python3
"""ballpath.py - a ball you can watch on the playfield page, and the shots it flies (PAD-1975).

Shared by the JJP and Spike 2 rigs: the playfield page (pfpage/) draws what this works out.

WHAT IT IS
----------
The feeders (jjp_emu/jjpball.py, ballmodel.py + ballfeed.py) only COUNT balls: so many in the
trough, one in the shooter lane, the rest "in play" with no place on the picture.  This gives each
ball a place and moves it, so a film of a mode can be followed by eye:

  * a ball the feeder ejects rolls from the trough to the shooter lane; one it launches flies the
    plunge route onto the playfield and comes to rest on a flipper; one it drains rolls out
    between the flippers into the trough.  The feeder stays the judge of how many balls there are:
    this follows its counts (`follow`), it never counts on its own.
  * a SHOT is a named route: the switches it makes in order and the path between them.  `shoot`
    flips the flipper the ball rests on (its button pressed as a player would) and flies the
    route; THE BALL PRESSES EACH SWITCH WHEN IT GETS THERE, so the film, the lamps, the score and
    the ball agree, and the travel time is part of the timing the game sees.
  * a hold: a ball that reaches a scoop sits there with its switch made until the game fires the
    scoop's coil (or a time runs out), then goes on.  A ball the game holds in the shooter lane
    (a mode's held opening) simply waits there until it is launched.

It is a MOTION MODEL, NOT PHYSICS.  There are no walls, posts or collisions (PAD has no geometry
for them).  The speed along a route comes from energy: the playfield's slope speeds a ball going
down the table and slows one going up, a ramp's height (`lift`, inches) slows it on the way up and
gives the speed back coming down, rolling loses a little all the time.  So times match distances,
a ramp shot slows at the top, a habitrail return speeds up.  Paths are smooth curves through
their points (Catmull-Rom), so a hand-written route of six points looks like a ball, not a robot.

THE ROUTE FILE (one per title, JSON; see `draft` for how a first one is made)
----------------------------------------------------------------------------
    {"format": 1, "title": "Godfather", "picture": [334, 768], "px_per_inch": 16.7,
     "flippers": {"left": {"pivot": [x, y], "tip": [x, y], "up": [x, y], "button": "<switch>"}, ...},
     "places":   {"trough": [x, y], "lane": [x, y], "drain": [x, y], ...},
     "eject":    {"path": ["@trough", "@lane"]},
     "plunge":   {"path": ["@lane", [315, 90], ...], "to": "left"},
     "drain":    {"path": ["@drain", "@trough"]},
     "routes":   {"left_ramp": {"from": "right", "v": 88, "to": "left",
                                "path": ["switch_l_ramp_enter", {"at": "switch_l_ramp_made", "lift": 6}, ...]},
                  ...}}

A path is a list of points, each one of:
    "switch_x"             the switch's place; the ball MAKES it on the way past
    "~switch_x"            the switch's place, passed without making it (an orbit coming down the
                           far side, which the game would count as a second shot)
    "@place"               a named place from "places"
    [x, y]                 a point on the picture (its pixels)
    {"at": <one of the above>, "lift": <inches up a ramp>, "v": <in/s here>,
     "hold": {"until": "<coil>", "max_s": 8}}
"from" is the flipper that shoots it ("any": whichever the ball rests on), "v" its speed off the flipper (inches a second), "to" where the
ball ends: a flipper's name (it comes to rest there), "back" (the flipper that shot it), "hold" (it stays at the last point, held: a
lock) or "drain" (it goes on down the drain route into the trough).

Times are the wall clock's (time.time()): the plan crosses from the WSL driver to a page served
on Windows (Spike 2's playfield.py), and the two machines share the wall clock, not a monotonic one.
"""

import json
import math
import os
import re
import tempfile
import time

#: A pinball, 1 1/16 inch across.
BALL_IN = 1.0625
#: Gravity, inches a second squared.
G = 386.1
#: A ball ROLLS: a solid sphere keeps 2/7 of its energy in its spin, so slope and lift change its
#: speed by 5/7 of what a sliding ball's would be (PAD-1982: before, it ran downhill 40% too fast).
ROLL_K = 5.0 / 7.0
#: The slowing along a playfield tilted 6.5 degrees, of a rolling ball: about 31 in/s^2.
SLOPE_A = ROLL_K * G * math.sin(math.radians(6.5))
#: Rolling loss as a steady slowing (in/s^2): a ball let go at the top keeps going, a slow one stops.
ROLL_A = 6.0
#: A curve on the playfield (an orbit, a lane bend) pushes the ball into its wall, and the rub costs
#: speed: dv/v = -WALL_MU * the turn in radians.  An orbit's half turn keeps about 3/4 of the speed.
WALL_MU = 0.1
#: ...and on a ramp or a wireform (anywhere lifted off the playfield): plastic and wire slow a ball
#: far more, which is why a ramp shot comes back down its wire at a walking pace.
RAMP_A = 45.0
#: A ramp shot's speed at the top (in/s): it gets there barely rolling, as a made ramp does.
RAMP_TOP_V = 40.0
#: No ball crawls slower than this or flies faster: the model has no stalls or misses (stage 3's).
V_MIN, V_MAX = 9.0, 160.0
#: A shot's speed off the flipper when its route gives none.  Real shots up the table, timed from
#: video, run 2-5 mph (35-88 in/s) (PAD-1982: the rig's ran 110-125 in/s, twice a real game's).
SHOT_V = 80.0
#: The draft's speeds off the flipper by kind of shot (in/s), and a plunge's off the plunger.
RAMP_V, ORBIT_V, OTHER_V, PLUNGE_V = 88, 80, 70, 110
#: A switch the ball passes is made at least this long (s): long enough for every rig's switch
#: read to see it, short as a real rollover.  PAD_BALL_PRESS_S changes it.
PRESS_S = float(os.environ.get("PAD_BALL_PRESS_S") or 0.12)
#: A flip: the button down this long, the bat up for the same time.
FLIP_S = 0.16
#: The plan's time between two points of a track (s); finer than the page's 40 frames a second.
STEP_S = 1.0 / 90

PLACE_KEYS = ("trough", "lane", "drain")


# ---------------------------------------------------------------------------- geometry
def _catmull(p0, p1, p2, p3, t):
    t2, t3 = t * t, t * t * t
    return tuple(0.5 * ((2 * p1[i]) + (-p0[i] + p2[i]) * t + (2 * p0[i] - 5 * p1[i] + 4 * p2[i] - p3[i]) * t2
                        + (-p0[i] + 3 * p1[i] - 3 * p2[i] + p3[i]) * t3) for i in (0, 1))


def smooth(points, step_px=2.0):
    """A smooth curve through every point: [(x, y, k)], k = the index of the point it is at (None
    between points).  Each point is ON the curve, so a switch is passed exactly where it is."""
    pts = [tuple(p) for p in points]
    if len(pts) < 2:
        return [(pts[0][0], pts[0][1], 0)] if pts else []
    out = [(pts[0][0], pts[0][1], 0)]
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else pts[i + 1]
        n = max(1, int(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / step_px))
        for j in range(1, n + 1):
            x, y = _catmull(p0, p1, p2, p3, j / n)
            out.append((x, y, i + 1 if j == n else None))
    return out


#: A standard flipper bat with its rubber on, fitted to the outlines in all 32 Spike 2 drawings
#: (flipperfit.py): 2.25 inches from the pivot to the tip's centre, and these radii with the line
#: the page draws round it.  A short bat (Jaws, Iron Maiden) is as thick as a long one.
BAT_IN, BAT_BASE_R_IN, BAT_TIP_R_IN = 2.25, 0.35, 0.19
#: How a bat sits when nothing shows it, in degrees below level, and how far it swings: a lower
#: bat, then an upper or middle one, which mostly hangs well down.
LOWER_REST, LOWER_SWING, UPPER_REST, UPPER_SWING = 33, 56, 65, 55


def bat_radii(ppi):
    """A bat's (base, tip) radii in picture pixels."""
    return round(BAT_BASE_R_IN * ppi, 2), round(BAT_TIP_R_IN * ppi, 2)


def flipper_spots(f, ball_px):
    """Where balls rest on a flipper: on the bat, toward its tip first, then nearer the pivot."""
    (px, py), (tx, ty) = f["pivot"], f["tip"]
    dx, dy = tx - px, ty - py
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = dy / ln, -dx / ln                 # a normal; the one pointing up the table
    if ny > 0:
        nx, ny = -nx, -ny
    up = ball_px * 0.5 + ball_px * 0.3          # a ball's radius over the bat's half width
    return [(px + dx * k + nx * up, py + dy * k + ny * up) for k in (0.62, 0.3)]


# ---------------------------------------------------------------------------- motion
class Track:
    """A ball's way along a path from a time on: keyframes [t, x, y], the switches it makes
    [(t, symbol, seconds)], and how fast it ends.  Built once, when the ball sets off."""

    def __init__(self, t0, keys, events, v_end, hold=None, rest=None):
        self.t0, self.keys, self.events, self.v_end = t0, keys, events, v_end
        self.hold, self.rest = hold, rest
        self.t1 = keys[-1][0] if keys else t0

    def at(self, t):
        k = self.keys
        if not k:
            return None
        if t <= k[0][0]:
            return k[0][1], k[0][2]
        if t >= k[-1][0]:
            return k[-1][1], k[-1][2]
        lo, hi = 0, len(k) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if k[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        a, b = k[lo], k[hi]
        f = (t - a[0]) / ((b[0] - a[0]) or 1e-9)
        return a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f


def fly(t0, pts, attrs, ppi, v0):
    """The track along `pts` (pixels) leaving at speed v0 (in/s) at time t0.

    attrs[i] is the i-th point's {"lift", "v", "sym", "press"}: lift is inches above the playfield
    (a ramp), v a speed forced there, sym/press the switch made there.  Between points lift goes
    linearly with the distance, and the speed follows energy: down the slope it gains, up the slope
    or a ramp it loses, rolling it loses a little, a curve rubs it on its wall.  A ramp's shot is
    raised just enough to make the ramp (see below)."""
    curve = smooth(pts)
    lifts = [a.get("lift", 0.0) for a in attrs]
    # the lift at every sample, by distance along each piece
    dist = [0.0]
    for i in range(1, len(curve)):
        dist.append(dist[-1] + math.hypot(curve[i][0] - curve[i - 1][0], curve[i][1] - curve[i - 1][1]))
    at_pt = {}
    for i, c in enumerate(curve):
        if c[2] is not None:
            at_pt[c[2]] = i
    lift = [0.0] * len(curve)
    idx = sorted(at_pt.items())
    for (ka, ia), (kb, ib) in zip(idx, idx[1:]):
        span = (dist[ib] - dist[ia]) or 1.0
        for i in range(ia, ib + 1):
            lift[i] = lifts[ka] + (lifts[kb] - lifts[ka]) * (dist[i] - dist[ia]) / span
    def step(i, v, head):
        """The speed reached at sample i from v at i-1 (before any speed a point forces), the heading."""
        ds = (dist[i] - dist[i - 1]) / ppi
        dy = (curve[i][1] - curve[i - 1][1]) / ppi      # + is down the table, toward the player
        dl = lift[i] - lift[i - 1]
        lifted = (lift[i] + lift[i - 1]) > 0.6
        roll = RAMP_A if lifted else ROLL_A
        v2 = v * v + 2 * SLOPE_A * dy - 2 * ROLL_K * G * dl - 2 * roll * ds
        if ds:
            hn = math.atan2(curve[i][1] - curve[i - 1][1], curve[i][0] - curve[i - 1][0])
            if head is not None and not lifted:      # a ramp's own walls are in RAMP_A
                turn = abs((hn - head + math.pi) % (2 * math.pi) - math.pi)
                v2 -= 2 * WALL_MU * turn * v * v
            head = hn
        return max(V_MIN, min(V_MAX, math.sqrt(max(V_MIN * V_MIN, v2)))), head

    v = max(V_MIN, min(V_MAX, v0))
    # A ball that makes a ramp had the speed to: up to the first point that forces a speed (a ramp's
    # top), it never falls below 3/4 of that speed.  The launch is raised as little as that takes.
    top = next((i for i, c in enumerate(curve) if c[2] is not None and c[2] > 0 and attrs[c[2]].get("v")), None)
    if top is not None and lift[top] > 0.3:
        need = 0.75 * float(attrs[curve[top][2]]["v"])
        while v < V_MAX:
            w, h, low = v, None, v
            for i in range(1, top + 1):
                w, h = step(i, w, h)
                low = min(low, w)
            if low >= need:
                break
            v = min(V_MAX, v + 2.0)
    head = None
    t = t0
    keys = [[round(t, 4), round(curve[0][0], 2), round(curve[0][1], 2)]]
    events = []
    last_key = t
    if attrs[0].get("press"):
        events.append((t, attrs[0]["sym"], max(PRESS_S, BALL_IN / v)))
    for i in range(1, len(curve)):
        ds = (dist[i] - dist[i - 1]) / ppi
        vn, head = step(i, v, head)
        k = curve[i][2]
        if k is not None and attrs[k].get("v"):
            vn = max(V_MIN, min(V_MAX, float(attrs[k]["v"])))
        t += ds / ((v + vn) / 2.0) if ds else 0.0
        v = vn
        if k is not None or t - last_key >= STEP_S or i == len(curve) - 1:
            keys.append([round(t, 4), round(curve[i][0], 2), round(curve[i][1], 2)])
            last_key = t
        if k is not None and attrs[k].get("press"):
            events.append((t, attrs[k]["sym"], max(PRESS_S, min(0.3, BALL_IN / v))))
    return keys, events, v


# ---------------------------------------------------------------------------- routes
class Routes:
    """A title's route file, its names resolved against the switches' places on the picture."""

    def __init__(self, data, switches):
        self.data = data
        self.switches = {k.lower(): tuple(v) for k, v in switches.items()}
        self.ppi = float(data.get("px_per_inch") or 16.0)
        self.ball_px = BALL_IN * self.ppi
        self.places = {k: tuple(v) for k, v in (data.get("places") or {}).items()}
        self.flippers = data.get("flippers") or {}
        self.routes = data.get("routes") or {}
        self.spots = {n: flipper_spots(f, self.ball_px) for n, f in self.flippers.items()
                      if n in ("left", "right")}

    @classmethod
    def load(cls, path, switches):
        with open(path) as f:
            return cls(json.load(f), switches)

    def point(self, el):
        """(x, y), attrs for one path element (module docstring)."""
        attrs = {}
        if isinstance(el, dict):
            attrs = {k: v for k, v in el.items() if k != "at"}
            el = el["at"]
        if isinstance(el, (list, tuple)):
            return (float(el[0]), float(el[1])), attrs
        s = str(el)
        if s.startswith("@"):
            if s[1:] not in self.places:
                raise KeyError("no place %s in the route file" % s)
            return self.places[s[1:]], attrs
        quiet = s.startswith("~")
        sym = s[1:] if quiet else s
        pos = self.switches.get(sym.lower())
        if pos is None:
            raise KeyError("no switch %s on the picture" % sym)
        if not quiet and "hold" not in attrs:
            attrs.update(sym=sym, press=True)
        else:
            attrs["sym"] = sym
        return pos, attrs

    def path(self, els):
        pts, attrs = [], []
        for el in els:
            p, a = self.point(el)
            pts.append(p)
            attrs.append(a)
        return pts, attrs

    def route(self, name):
        """A route by name, or a made-up one for a bare switch: up from whichever flipper the
        ball rests on, the switch made, and back down to that flipper."""
        r = self.routes.get(name)
        if r is not None:
            return r
        sym = name.lstrip("~")
        for k in (sym, "switch_" + sym):           # "godzilla_target" is switch_godzilla_target
            if k.lower() in self.switches:
                return {"from": "any", "path": [k], "to": "back"}
        raise KeyError("no route %s (routes: %s)" % (name, ", ".join(sorted(self.routes)) or "none"))

    def side_for(self, x):
        """The flipper that would shoot a target at picture x: the far one (a cross-table shot)."""
        f = self.flippers
        if "left" not in f or "right" not in f:
            return next(iter(f), "left")
        mid = (f["left"]["pivot"][0] + f["right"]["pivot"][0]) / 2.0
        return "right" if x < mid else "left"

    def spec(self):
        """What the page draws besides the balls: their size and the flippers, each as
        [name, pivot, tip, up, width, base radius, tip radius] (the last two PAD-1983)."""
        return {"r": round(self.ball_px / 2.0, 2),
                "flippers": [[n, f["pivot"], f["tip"], f.get("up") or f["tip"],
                              round(max(2.0, 0.28 * self.ppi), 2)] + list(bat_radii(self.ppi))
                             for n, f in sorted(self.flippers.items())]}


# ---------------------------------------------------------------------------- the table
class Ball:
    _n = 0

    def __init__(self, x, y):
        Ball._n += 1
        self.id = Ball._n
        self.x, self.y = x, y
        self.state = "play"          # lane | play | rest | held | gone
        self.legs = []               # [(els, v, after)] still to fly
        self.track = None
        self.rest = None             # (flipper, slot) while resting
        self.hold = None             # {"sym", "until", "end"} while held
        self.route = None            # the route's "to", applied when the last leg ends
        self.then = None             # what happens when it arrives: "lane" | "drain" | None


class Table:
    """Every ball on the picture, and what it does next.  Poll it often (`poll`); it presses
    switches through `press(symbol, on)` and asks `coil_fired(symbol)` for a held ball's coil.

    feed, if given, is the rig's ball feeder (jjpball.Feeder or an adapter with the same five
    calls: in_trough, lane_made, in_play, plunge, drain): the balls follow its counts."""

    def __init__(self, routes, press=None, coil_fired=None, feed=None, now=time.time, log=None):
        self.r = routes
        self.press = press or (lambda _s, _on: None)
        self.coil_fired = coil_fired or (lambda _s: False)
        self.feed = feed
        self.now = now
        self.log = log or (lambda _m: None)
        self.balls = []
        self.pending = []            # [t, symbol, on]: switch edges still to make
        self.flips = {}              # flipper -> (t0, t1) it is up
        self.changed = True
        self._trough = None
        self._lane = None
        self._own_drains = 0
        self._own_plunge = False
        self._t_last = None

    # ------------------------------------------------------------- what the page shows
    def positions(self, t=None):
        t = self.now() if t is None else t
        out = []
        for b in self.balls:
            if b.state == "gone":
                continue
            if b.track is not None:
                b.x, b.y = b.track.at(t)
            out.append([b.id, round(b.x, 1), round(b.y, 1)])
        return out

    def flipped(self, t=None):
        t = self.now() if t is None else t
        return sorted(n for n, (a, z) in self.flips.items() if a <= t < z)

    def plan(self):
        """Everything a page needs to draw the balls from now on, for another process."""
        t = self.now()
        balls = []
        for b in self.balls:
            if b.state == "gone":
                continue
            if b.track is not None and b.track.t1 > t:
                keys = [k for k in b.track.keys if k[0] >= t - 0.25]
            else:
                keys = [[round(t, 4), round(b.x, 2), round(b.y, 2)]]
            balls.append({"id": b.id, "track": keys})
        return {"format": 1, "t": round(t, 4), "spec": self.r.spec(), "balls": balls,
                "flips": {n: [round(a, 4), round(z, 4)] for n, (a, z) in self.flips.items() if z > t}}

    def busy(self, bid=None):
        """Is a ball (or any ball) still on its way?"""
        t = self.now()
        for b in self.balls:
            if bid is not None and b.id != bid:
                continue
            if b.state not in ("gone", "rest", "lane") and not (b.state == "held" and not b.legs):
                if b.state == "held" or b.legs or (b.track is not None and b.track.t1 > t):
                    return True
        return False

    def holding(self):
        return any(b.state == "held" for b in self.balls)

    # ------------------------------------------------------------- moving
    def _set_off(self, b, els, v, t=None):
        """Fly b along els from where it is now (a leg ends at a hold)."""
        t = self.now() if t is None else t
        if b.track is not None:
            b.x, b.y = b.track.at(t)
        cut = len(els)
        for i, el in enumerate(els):
            if isinstance(el, dict) and el.get("hold"):
                cut = i + 1
                break
        here, rest = els[:cut], els[cut:]
        pts, attrs = self.r.path(here)
        pts = [(b.x, b.y)] + pts
        attrs = [{}] + attrs
        keys, events, v_end = fly(t, pts, attrs, self.r.ppi, v)
        hold = None
        last = here[-1] if here else None
        if isinstance(last, dict) and last.get("hold"):
            _p, a = self.r.point(last)
            hold = dict(last["hold"], sym=a.get("sym"))
        b.track = Track(t, keys, events, v_end, hold=hold)
        b.legs = [(rest, v_end)] if rest else []
        for te, sym, dur in events:
            self.pending.append([te, sym, True])
            self.pending.append([te + dur, sym, False])
        self.pending.sort(key=lambda e: e[0])
        self.changed = True

    def _free_spot(self, side):
        taken = {b.rest for b in self.balls if b.state == "rest" and b.rest}
        taken |= {b.route_spot for b in self.balls if getattr(b, "route_spot", None)}
        sides = [side] + [s for s in self.r.spots if s != side]
        for s in sides:
            for i in range(len(self.r.spots.get(s, []))):
                if (s, i) not in taken:
                    return (s, i)
        return (side if side in self.r.spots else next(iter(self.r.spots), None), 0)

    def _spot_xy(self, spot):
        if not spot or spot[0] not in self.r.spots:
            return self.r.places.get("drain", (0.0, 0.0))
        return self.r.spots[spot[0]][spot[1]]

    def _go(self, b, els, v, to=None, then=None, t=None):
        """Send b along els, ending at `to` (a flipper: rest there; "hold": held at the end;
        "drain": on down the drain) and then `then` ("lane": into the shooter lane)."""
        els = list(els)
        b.route_spot = None
        if to in self.r.spots:
            spot = self._free_spot(to)
            b.route_spot = spot
            els.append(list(self._spot_xy(spot)))
        elif to == "drain":
            els += list((self.r.data.get("drain") or {}).get("path") or ["@drain", "@trough"])
            then = "gone"
        b.state = "play"
        b.rest = None
        b.hold = None
        b.then = "hold" if to == "hold" else then
        self._set_off(b, els, v, t)

    def _arrive(self, b, t):
        """b's last leg is flown: rest, hold or leave."""
        then, spot = b.then, getattr(b, "route_spot", None)
        b.then, b.route_spot = None, None
        if then == "gone":
            b.state = "gone"
            if self.feed is not None:
                self._own_drains += 1
                self.feed.drain()
            self.log("ball %d drained" % b.id)
        elif then == "lane":
            b.state = "lane"
        elif then == "hold":
            b.state = "held"
            b.hold = {"sym": None, "until": None, "end": None}
        elif spot:
            b.state, b.rest = "rest", spot
            b.x, b.y = self._spot_xy(spot)
            b.track = None
        else:
            b.state = "play"
        self.changed = True

    # ------------------------------------------------------------- actions
    def _pick(self, side=None, bid=None):
        rest = [b for b in self.balls if b.state == "rest"]
        if bid is not None:
            rest = [b for b in rest if b.id == bid]
        if not rest:
            return None
        rest.sort(key=lambda b: (b.rest[0] != side, b.rest[1]))
        return rest[0]

    def flip(self, side, t=None):
        t = self.now() if t is None else t
        f = self.r.flippers.get(side)
        if not f:
            return
        self.flips[side] = (t, t + FLIP_S)
        btn = f.get("button")
        if btn:
            self.pending.append([t, btn, True])
            self.pending.append([t + FLIP_S, btn, False])
            self.pending.sort(key=lambda e: e[0])
        self.changed = True

    def shoot(self, name, bid=None):
        """Fly a shot.  Returns the ball's id; raises KeyError for no route, LookupError for no
        ball resting on a flipper."""
        r = self.r.route(name)
        side = r.get("from") or "any"
        b = self._pick(None if side == "any" else side, bid)
        if b is None:
            raise LookupError("no ball resting on a flipper to shoot %s" % name)
        if side == "any":            # a shot up the middle: from whichever flipper the ball is on
            side = b.rest[0]
        to = r.get("to") or "back"
        if to == "back":             # it comes back down to the flipper that shot it
            to = side
        t = self.now()
        if b.rest[0] != side and side in self.r.spots:
            # a pass across to the shooting flipper first, as a player does (no flip)
            b.state, b.rest = "play", None
            mid = [(self._spot_xy((side, 0))[0] + b.x) / 2.0, min(b.y, self._spot_xy((side, 0))[1]) - 1.2 * self.r.ball_px]
            self._set_off(b, [mid, list(self._spot_xy((side, 0)))], 25.0, t)
            t = b.track.t1
            b.x, b.y = self._spot_xy((side, 0))
            pre = b.track
        else:
            pre = None
        self.flip(side, t)
        self._go(b, r.get("path") or [], float(r.get("v") or SHOT_V), to=to, t=t + 0.02)
        if pre is not None:          # one track: the pass, then the shot
            b.track = Track(pre.t0, pre.keys + b.track.keys, b.track.events, b.track.v_end, hold=b.track.hold)
        self.log("ball %d: %s" % (b.id, name))
        return b.id

    def plunge(self):
        """Launch the ball in the shooter lane: the feeder's plunge, the ball up the plunge route."""
        b = next((b for b in self.balls if b.state == "lane"), None)
        ok = self.feed.plunge() if self.feed is not None else True
        if b is not None and ok is not False:
            self._own_plunge = True
            self._launch(b)
        return ok

    def drain(self, bid=None):
        """A ball in play rolls down between the flippers into the trough; the feeder is told when
        it gets there."""
        cands = [b for b in self.balls if b.state in ("rest", "play", "held") and (bid is None or b.id == bid)
                 and b.then != "gone"]
        if not cands:
            return False
        cands.sort(key=lambda b: (b.state != "rest", -(b.rest[1] if b.rest else 0)))
        b = cands[0]
        self._go(b, [], 20.0, to="drain")
        return True

    def _launch(self, b, t=None):
        p = self.r.data.get("plunge") or {}
        self._go(b, p.get("path") or [], float(p.get("v") or PLUNGE_V), to=p.get("to") or "left", t=t)
        self.log("ball %d launched" % b.id)

    def add(self, where="lane", t=None):
        """A ball the feeder put somewhere: rolling from the trough to the lane, or resting."""
        t = self.now() if t is None else t
        if where == "lane":
            x, y = self.r.places.get("trough") or self.r.places.get("lane")
            b = Ball(x, y)
            self.balls.append(b)
            e = self.r.data.get("eject") or {"path": ["@lane"]}
            self._go(b, e.get("path") or ["@lane"], float(e.get("v") or 40.0), then="lane", t=t)
        else:
            spot = self._free_spot(where)
            x, y = self._spot_xy(spot)
            b = Ball(x, y)
            b.state, b.rest = "rest", spot
            self.balls.append(b)
        self.changed = True
        return b

    # ------------------------------------------------------------- the loop
    def poll(self, t=None):
        t = self.now() if t is None else t
        while self.pending and self.pending[0][0] <= t:
            _te, sym, on = self.pending.pop(0)
            self.press(sym, on)
        for b in self.balls:
            if b.state in ("gone", "rest", "lane") or (b.track is None and b.state != "held"):
                if b.state == "lane" and b.track is not None and b.track.t1 <= t:
                    b.x, b.y = b.track.at(b.track.t1)
                    b.track = None
                continue
            if b.state == "held":
                h = b.hold or {}
                done = ((h.get("until") and self.coil_fired(h["until"]))
                        or (h.get("end") is not None and t >= h["end"]))
                if done and b.legs:
                    if h.get("sym"):
                        self.press(h["sym"], False)
                    els, v = b.legs.pop(0)
                    b.state, b.hold = "play", None
                    self.log("ball %d let go" % b.id)
                    self._set_off(b, els, max(v, 60.0), t)
                continue
            if b.track.t1 > t:
                continue
            if b.track.hold:
                h = b.track.hold
                b.x, b.y = b.track.at(b.track.t1)
                b.state = "held"
                b.hold = {"sym": h.get("sym"), "until": h.get("until"),
                          "end": t + float(h.get("max_s") or 8.0)}
                b.track = None
                if h.get("sym"):
                    self.press(h["sym"], True)
                self.coil_fired(h.get("until") or "")       # seed: only a fire from now on
                self.changed = True
                continue
            if b.legs:
                els, v = b.legs.pop(0)
                self._set_off(b, els, v, t)
                continue
            b.x, b.y = b.track.at(b.track.t1)
            b.track = None if b.then != "lane" else b.track
            self._arrive(b, t)
        self.balls = [b for b in self.balls if b.state != "gone"]
        self.flips = {n: v for n, v in self.flips.items() if v[1] > t}
        if self.feed is not None:
            self._follow(t)

    def _follow(self, t):
        """The feeder's counts, turned into balls moving (it is the judge of how many there are)."""
        f = self.feed
        tr, lane = f.in_trough(), bool(f.lane_made())
        if self._trough is None:
            self._trough, self._lane = tr, lane
            for _ in range(max(0, f.in_play() - sum(1 for b in self.balls if b.state != "lane"))):
                self.add("left", t)
            if lane and not any(b.state == "lane" or b.then == "lane" for b in self.balls):
                b = self.add("lane", t)
                b.track = None
                b.x, b.y = self.r.places.get("lane", (b.x, b.y))
                b.state = "lane"
            return
        if tr < self._trough:                        # ejected: to the shooter lane
            for _ in range(self._trough - tr):
                self.add("lane", t)
        elif tr > self._trough:                      # came home
            n = tr - self._trough
            own = min(n, self._own_drains)
            self._own_drains -= own
            for _ in range(n - own):                 # the feeder drained one on its own
                self.drain()
        if self._lane and not lane:                  # the lane let its ball go: launched
            if self._own_plunge:
                self._own_plunge = False
            else:
                b = next((b for b in self.balls if b.state == "lane" or b.then == "lane"), None)
                if b is not None:
                    self._launch(b, t)
        self._trough, self._lane = tr, lane


# ---------------------------------------------------------------------------- across processes
def write_plan(path, plan):
    """The plan, atomically (a reader never sees half a file)."""
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".balls", dir=d)
    with os.fdopen(fd, "w") as f:
        json.dump(plan, f, separators=(",", ":"))
    # mkstemp makes it 0600: a rig job writes it as root, and the page reads it as the user
    # (on Windows over \\wsl.localhost), which a 0600 file shuts out without a word
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    os.replace(tmp, path)


class PlanReader:
    """The page's side: the balls another process (a play-through driver) is moving, read from its
    plan file whenever that changes, and placed at the time asked."""

    #: How often the file is looked at: a page ticks 40 times a second, and on Windows the file
    #: is across \wsl.localhost, where each look costs a few milliseconds.
    LOOK_S = 0.12

    def __init__(self, path, now=time.time):
        self.path = path
        self.now = now
        self.mtime = None
        self.plan = None
        self._looked = None
        self._skews = []
        self.skew = 0.0              # the writer's clock minus ours (WSL's and Windows' drift apart)

    def look(self):
        t = self.now()
        if self._looked is not None and t - self._looked < self.LOOK_S:
            return self.plan
        self._looked = t
        try:
            m = os.stat(self.path).st_mtime_ns
        except OSError:
            self.mtime, self.plan = None, None
            return None
        if m != self.mtime:
            try:
                with open(self.path) as f:
                    plan = json.load(f)
            except (OSError, ValueError):
                return self.plan
            self.plan, self.mtime = plan, m
            # a plan is read a little after it is written: the largest (writer - reader) of the last
            # few is the clocks' difference with the least delay in it
            if isinstance(plan.get("t"), (int, float)):
                self._skews = (self._skews + [plan["t"] - t])[-12:]
                self.skew = max(self._skews)
        return self.plan

    def positions(self, t=None):
        p = self.look()
        if not p:
            return None
        t = (self.now() if t is None else t) + self.skew
        out = []
        for b in p.get("balls") or []:
            tr = Track(0, b.get("track") or [], [], 0)
            xy = tr.at(t)
            if xy:
                out.append([b["id"], round(xy[0], 1), round(xy[1], 1)])
        return out

    def flipped(self, t=None):
        p = self.plan or {}
        t = (self.now() if t is None else t) + self.skew
        return sorted(n for n, (a, z) in (p.get("flips") or {}).items() if a <= t < z)

    def spec(self):
        p = self.look()
        return (p or {}).get("spec")


def dyn(source, t=None):
    """{"b": [[id, x, y]], "f": [flippers up]} from a Table or a PlanReader, or None."""
    if source is None:
        return None
    pos = source.positions(t)
    if pos is None:
        return None
    return {"b": pos, "f": source.flipped(t)}


class PageBalls:
    """What a playfield page sends about the balls each frame: from a driver's plan file while one
    runs, else from the page's own table (if it has one). The spec (ball size, flippers) goes once
    and again when it changes; when the balls go away, one empty frame clears them off the page."""

    def __init__(self, reader, table=None):
        self.reader, self.table = reader, table
        self.spec_sent = None
        self.shown = False

    def source(self):
        if self.reader is not None and self.reader.look():
            return self.reader
        return self.table

    def spec(self):
        src = self.source()
        if src is None:
            return None
        return src.spec() if src is self.reader else src.r.spec()

    def frame(self):
        src = self.source()
        d = dyn(src)
        if d is None:
            if self.shown:
                self.shown = False
                return {"b": [], "f": []}
            return None
        self.shown = True
        spec = self.spec()
        if spec != self.spec_sent:
            self.spec_sent = spec
            d["spec"] = spec
        return d


# ---------------------------------------------------------------------------- a first draft
_SIDE = {"l": "left", "r": "right", "u": "upper", "c": "center", "m": "middle"}


def shot_name(stem):
    """switch_l_ramp -> left_ramp: the switch's words, the side spelt out."""
    w = stem.split("_")
    w = [_SIDE.get(x, x) for x in w]
    return "_".join(x for x in w if x)


def _stem(sym):
    s = re.sub(r"^d?switch_", "", sym.lower())
    while True:                       # l_ramp_made_opto -> l_ramp
        t = re.sub(r"_(made|enter|entry|exit|hi|lo|spinner|return|top|bottom|opto|rear|front)$", "", s)
        if t == s:
            return s
        s = t


def flipper_side(sym):
    """left, right, upper_left, middle_right, ... from a flipper coil's words, read whole:
    Jaws LE has RIGHT FLIPPER, MID R FLIP and UP P/F R FLIP, three bats, not one."""
    w = [t for t in re.split(r"[_/\s]+", sym.lower()) if t]
    side = ("left" if any(t in ("l", "left", "lt") for t in w) else
            "right" if any(t in ("r", "right", "rt") for t in w) else None)
    if side is None:
        return None
    if any(t in ("u", "up", "upper", "top") for t in w):
        return "upper_" + side
    if any(t in ("mid", "middle", "m") for t in w):
        return "middle_" + side
    return side


def find_flippers(coils, buttons):
    """Flippers from their coils' places (power and hold, the mean of the pair), the bat drawn
    from there toward the middle and down: a draft to correct by hand."""
    out = {}
    for c, pos in coils.items():
        cl = c.lower()
        if "flip" not in cl or pos is None:         # "UP LEFT FLIP" on Godzilla
            continue
        side = flipper_side(cl)
        if side:
            out.setdefault(side, []).append(pos)
    fl = {}
    for side, ps in out.items():
        x = sum(p[0] for p in ps) / len(ps)
        y = sum(p[1] for p in ps) / len(ps)
        fl[side] = [x, y]
    return fl, buttons


def turned(pivot, tip, deg):
    """The tip after the bat turns by deg about its pivot (positive: clockwise on the picture)."""
    a = math.radians(deg)
    dx, dy = tip[0] - pivot[0], tip[1] - pivot[1]
    return [round(pivot[0] + dx * math.cos(a) - dy * math.sin(a), 1),
            round(pivot[1] + dx * math.sin(a) + dy * math.cos(a), 1)]


def bat_at(side, pos, ppi, picture=None):
    """One flipper from its coil's place: ({"pivot", "tip", "up"}, measured).  The picture's own
    outline when it shows one there, else a usual bat hung on the coil, to correct by eye."""
    sx = 1 if side.endswith("left") else -1            # the tip points toward the middle
    lower = side in ("left", "right")
    got = None
    if picture is not None:
        import flipperfit
        got = flipperfit.measure(picture, ppi, pos)
    if got:
        pivot, tip = got["pivot"], got["tip"]
    else:
        pivot = [round(pos[0], 1), round(pos[1], 1)]
        tip = turned(pivot, [pivot[0] + sx * BAT_IN * ppi, pivot[1]], sx * (LOWER_REST if lower else UPPER_REST))
    return {"pivot": pivot, "tip": tip,
            "up": turned(pivot, tip, -sx * (LOWER_SWING if lower else UPPER_SWING))}, bool(got)


def remeasure(data, coils, buttons, picture):
    """Put a route file's flippers where its picture shows them (in place): each one it has, and
    any flipper coil it has no bat for.  Keeps each bat's own swing and button.  One the picture
    does not show clearly keeps its angle and moves to its coil.  Returns {side: measured}."""
    ppi, fl, done = data["px_per_inch"], data["flippers"], {}
    pos, buttons = find_flippers(coils, buttons or {})
    for side in sorted(set(fl) | set(pos)):
        old = fl.get(side)
        new, done[side] = bat_at(side, pos.get(side) or old["pivot"], ppi, picture)
        if old:
            def angle(k):
                return math.degrees(math.atan2(old[k][1] - old["pivot"][1], old[k][0] - old["pivot"][0]))
            if not done[side]:
                dx, dy = (new["pivot"][i] - old["pivot"][i] for i in (0, 1))
                new["tip"] = [round(old["tip"][0] + dx, 1), round(old["tip"][1] + dy, 1)]
            swing = (angle("up") - angle("tip") + 180) % 360 - 180
            new["up"] = turned(new["pivot"], new["tip"], swing)
            new = dict(old, **new)
        else:
            btn = buttons.get(side) or buttons.get(side.split("_")[-1])
            if btn:
                new["button"] = btn
        fl[side] = new
    return done


def draft(switches, coils, size, ppi, shots=(), title="", buttons=None, lane=None, trough=None, picture=None):
    """A first route file from what the tables know: the switches' and coils' places on the
    picture, the flipper coils, the mode's own shot switches, and the switches' names.

    switches: {symbol: (x, y)}; coils: {symbol: (x, y)}; size: the picture (w, h); ppi: its pixels
    an inch; shots: switch symbols the mode lists; buttons: {"left": <switch>, "right": <switch>};
    picture: the playfield picture, for the flippers it shows (flipperfit.py).
    The rest is not measured: correct it by eye on the preview (`show`)."""
    W, H = size
    sw = {k: (float(v[0]), float(v[1])) for k, v in switches.items() if v is not None}
    low = {k.lower(): k for k in sw}
    fl_pos, buttons = find_flippers(coils, buttons or {})
    flippers = {}
    for side, pos in fl_pos.items():
        f, _measured = bat_at(side, pos, ppi, picture)
        # an upper or middle bat with no button of its own fires with the main one on its side
        btn = buttons.get(side) or buttons.get(side.split("_")[-1])
        if btn:
            f["button"] = btn
        flippers[side] = f
    if "left" not in flippers or "right" not in flippers:   # no flipper coils placed: the bottom middle
        y = H * 0.79
        for side, x in (("left", W * 0.3), ("right", W * 0.7)):
            if side not in flippers:
                flippers[side], _measured = bat_at(side, (x, y), ppi)
                if buttons.get(side):
                    flippers[side]["button"] = buttons[side]
    lp, rp = flippers["left"], flippers["right"]
    mid_x = (lp["pivot"][0] + rp["pivot"][0]) / 2.0
    tip_y = max(lp["tip"][1], rp["tip"][1])
    places = {"drain": [round(mid_x, 1), round(tip_y + 1.6 * ppi, 1)]}
    if trough and trough in sw:
        places["trough"] = list(sw[trough])
    else:
        places["trough"] = [round(mid_x, 1), round(min(H - 4, tip_y + 4 * ppi), 1)]
    if lane and lane in sw:
        places["lane"] = list(sw[lane])
    else:
        places["lane"] = [round(W - 0.8 * ppi, 1), round(tip_y, 1)]
    lx = places["lane"][0]
    places["lane_top"] = [lx, round(H * 0.1, 1)]
    # the inlanes: where a ball coming home on each side rolls down onto its flipper
    def inlane(side):
        f = flippers[side]
        cands = [k for k in sw if "inlane" in k.lower() and ((side == "left") == (sw[k][0] < mid_x))]
        if cands:
            k = min(cands, key=lambda k: abs(sw[k][1] - f["pivot"][1]))
            return "~" + k
        return [round(f["pivot"][0] + (-1.2 if side == "left" else 1.2) * ppi, 1), round(f["pivot"][1] - 2.5 * ppi, 1)]
    places_inlane = {s: inlane(s) for s in ("left", "right")}
    routes = {}
    groups = {}
    for k in sw:
        groups.setdefault(_stem(k), []).append(k)

    def by(stem, *ends):
        for e in ends:
            base = ("switch_%s_%s" % (stem, e)) if e else "switch_%s" % stem
            k = low.get(base) or low.get(base + "_opto")
            if k:
                return k
        return None

    def side_of(x):
        return "left" if x < mid_x else "right"

    def far(x):
        return "right" if x < mid_x else "left"

    want = set()
    for s in shots:
        if s in sw:
            want.add(_stem(s))
    for stem in groups:
        if re.search(r"(ramp|orbit|loop|scoop|saucer|vuk|kickout|drop_target|captive)", stem) \
                and not re.search(r"(trough|lockup|uturn|lift|return)", stem):
            want.add(stem)
    for stem in sorted(want):
        made = by(stem, "made", "hi", "", "top", "exit")
        if made is None:
            continue
        enter = by(stem, "enter", "entry", "spinner", "lo")
        if enter == made:
            enter = None
        ret = by(stem, "return")
        mx, my = sw[made]
        name = shot_name(stem)
        path = []
        if "orbit" in stem:
            # up one orbit, round the top, down the other side (not made: the game would count a
            # second orbit), onto the far side's inlane
            shooter = far(mx)
            if enter:
                path.append(enter)
            path.append(made)
            other = "r" if stem.startswith("l") else "l"
            o_made = by(other + stem[1:], "hi", "made")
            o_spin = by(other + stem[1:], "spinner", "lo")
            if o_made:
                path.append("~" + o_made)
            else:
                path.append([round(W - mx, 1), round(my, 1)])
            if o_spin:
                path.append("~" + o_spin)
            end = "left" if other == "l" else "right"
            path.append(places_inlane[end])
            routes[name] = {"from": shooter, "v": ORBIT_V, "path": path, "to": end}
        elif "ramp" in stem or "loop" in stem:
            shooter = far(sw[enter][0] if enter else mx)
            if enter:
                path.append({"at": enter, "lift": 1.0})
            path.append({"at": made, "lift": 6.0, "v": RAMP_TOP_V})   # a ramp eats the shot's speed
            if ret:
                path.append({"at": "~" + ret, "lift": 3.0})
            end = side_of(sw[ret][0]) if ret else side_of(mx)
            path.append(places_inlane[end])
            routes[name] = {"from": shooter, "v": RAMP_V, "path": path, "to": end}
        elif re.search(r"scoop|saucer|vuk|kickout", stem):
            coil = _nearest_coil(coils, sw[made], ("scoop", "saucer", "vuk", "kick", "eject"))
            shooter = far(mx)
            hold = {"until": coil, "max_s": 12} if coil else {"max_s": 3}
            path.append({"at": made, "hold": hold})
            end = side_of(mx)
            path.append(places_inlane[end])
            routes[name] = {"from": shooter, "v": OTHER_V, "path": path, "to": end}
        else:                                       # a target: hit it, back down to the shooter
            shooter = "any" if abs(mx - mid_x) < 0.15 * W else far(mx)
            path.append(made)
            routes[name] = {"from": shooter, "v": OTHER_V, "path": path, "to": "back"}
    plunge = ["@lane", "@lane_top", [round(W * 0.62, 1), round(H * 0.03, 1)], [round(W * 0.38, 1), round(H * 0.04, 1)],
              [round(mid_x - 0.5 * ppi, 1), round(H * 0.45, 1)], places_inlane["left"]]
    return {"format": 1, "title": title, "picture": [W, H], "px_per_inch": round(ppi, 3),
            "flippers": flippers, "places": places,
            "eject": {"path": ["@trough", "@lane"], "v": 40},
            "plunge": {"path": plunge, "v": PLUNGE_V, "to": "left"},
            "drain": {"path": ["@drain", "@trough"]},
            "routes": routes}


def _nearest_coil(coils, pos, words):
    best = None
    for c, p in coils.items():
        if p is None or not any(w in c.lower() for w in words):
            continue
        d = math.hypot(p[0] - pos[0], p[1] - pos[1])
        if best is None or d < best[0]:
            best = (d, c)
    return best[1] if best else None


def dump(data):
    """The route file as text a person edits: one route a line or so, not one number a line."""
    def enc(v, ind):
        if isinstance(v, dict) and ind < 2:
            items = ['%s"%s": %s' % ("  " * (ind + 1), k, enc(x, ind + 1)) for k, x in v.items()]
            return "{\n" + ",\n".join(items) + "\n" + "  " * ind + "}"
        return json.dumps(v)
    return enc(data, 0) + "\n"


def show(data, switches, picture, out, scale=2):
    """The routes drawn over the picture, for correcting a draft by eye (PIL)."""
    from PIL import Image, ImageDraw
    im = Image.open(picture).convert("RGB")
    im = im.resize((im.width * scale, im.height * scale))
    d = ImageDraw.Draw(im)
    r = Routes(data, switches)
    cols = [(255, 64, 64), (64, 200, 255), (255, 210, 0), (120, 255, 120), (255, 120, 255), (255, 160, 60),
            (180, 180, 255), (255, 255, 255)]
    for name, f in r.flippers.items():
        d.line([tuple(c * scale for c in f["pivot"]), tuple(c * scale for c in f["tip"])], fill=(255, 255, 255), width=5)
        d.line([tuple(c * scale for c in f["pivot"]), tuple(c * scale for c in (f.get("up") or f["tip"]))],
               fill=(160, 160, 160), width=2)
    allr = [("plunge", data.get("plunge") or {})] + sorted((r.routes or {}).items())
    for i, (name, rt) in enumerate(allr):
        c = cols[i % len(cols)]
        els = list(rt.get("path") or [])
        to = rt.get("to")
        if to in r.spots:
            els.append(list(r.spots[to][0]))
        start = r.spots.get(rt.get("from"), [None])[0]
        pts, attrs = r.path(els)
        if start:
            pts = [start] + pts
        curve = smooth(pts)
        d.line([(x * scale, y * scale) for x, y, _k in curve], fill=c, width=3)
        for (x, y), a in zip(pts[1:] if start else pts, attrs):
            rr = 5 if a.get("press") else 3
            d.ellipse([x * scale - rr, y * scale - rr, x * scale + rr, y * scale + rr], outline=c, width=2)
        x, y = pts[min(len(pts) - 1, 2)]
        d.text((x * scale + 6, y * scale - 6), name, fill=c)
    for side, spots in r.spots.items():
        for x, y in spots:
            rr = r.ball_px / 2 * scale
            d.ellipse([x * scale - rr, y * scale - rr, x * scale + rr, y * scale + rr], outline=(230, 230, 230), width=2)
    im.save(out)
    return out


def timings(r):
    """How each route of a title flies (PAD-1982): [{name, v0, s, inches, mean, peak, slowest}], in/s.
    A shot from its flipper up to where it is held (a scoop) or its end; the plunge from the lane."""
    def one(name, els, v0, start):
        pts, attrs = r.path(els)
        keys, _ev, _ve = fly(0.0, [start] + pts, [{}] + attrs, r.ppi, v0)
        segs = [(math.hypot(b[1] - a[1], b[2] - a[2]) / r.ppi, b[0] - a[0]) for a, b in zip(keys, keys[1:])]
        speeds = [d / dt for d, dt in segs if dt > 1e-6 and d > 0.05]
        total, inches = keys[-1][0], sum(d for d, _dt in segs)
        return {"name": name, "v0": v0, "s": round(total, 2), "inches": round(inches, 1),
                "mean": round(inches / total, 1) if total else 0.0,
                "peak": round(max(speeds or [0.0]), 1), "slowest": round(min(speeds or [0.0]), 1)}
    out = []
    for name, rt in r.routes.items():
        side = rt.get("from", "left")
        side = "left" if side not in r.spots else side
        els = rt.get("path") or []
        cut = next((i + 1 for i, e in enumerate(els) if isinstance(e, dict) and e.get("hold")), len(els))
        out.append(one(name, els[:cut], float(rt.get("v") or SHOT_V), r.spots[side][0]))
    p = r.data.get("plunge") or {}
    if p.get("path") and "lane" in r.places:
        out.append(one("plunge", p["path"][1:], float(p.get("v") or PLUNGE_V), r.places["lane"]))
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Ball routes for the playfield page (PAD-1975)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("draft", help="a first route file for a title, from its tables")
    a.add_argument("--devices", help="a JJP title's jjp_devices.json")
    a.add_argument("--tables", help="a Spike 2 title's tables folder (switch_xy.txt, device_xy.txt)")
    a.add_argument("--pf", help="the playfield picture (JJP: pf_image.png; Spike 2: the tables' playfield.png)")
    a.add_argument("--title", default="")
    a.add_argument("--shots", nargs="*", default=[], help="the mode's shot switches")
    a.add_argument("--out", required=True)
    s = sub.add_parser("show", help="draw a route file over the picture")
    s.add_argument("routes")
    s.add_argument("--devices")
    s.add_argument("--tables")
    s.add_argument("--pf")
    s.add_argument("--out", required=True)
    fp = sub.add_parser("flippers", help="move a route file's flippers to where its picture shows them")
    fp.add_argument("routes")
    fp.add_argument("--devices")
    fp.add_argument("--tables")
    fp.add_argument("--pf")
    tm = sub.add_parser("times", help="how long each route takes, and how fast (in/s)")
    tm.add_argument("routes")
    tm.add_argument("--devices")
    tm.add_argument("--tables")
    args = ap.parse_args(argv)
    if bool(args.devices) == bool(args.tables):
        ap.error("give --devices (JJP) or --tables (Spike 2)")
    if args.cmd == "times":
        if args.tables:
            sws = spike2_tables(args.tables)["switches"]
        else:
            with open(args.devices) as f:
                sws = jjp_switch_places(json.load(f))
        for t in timings(Routes.load(args.routes, sws)):
            print("%(name)-24s off at %(v0)4.0f in/s  %(s)5.2f s  %(inches)5.1f in  mean %(mean)5.1f  "
                  "peak %(peak)5.1f  slowest %(slowest)5.1f in/s" % t)
        return 0
    if args.cmd == "flippers":
        if args.tables:
            tb = spike2_tables(args.tables)
            coils, buttons = tb["coils"], tb["buttons"]
            pf = args.pf or os.path.join(args.tables, "playfield.png")
        else:
            if not args.pf:
                ap.error("--pf is needed with --devices")
            pf = args.pf
            with open(args.devices) as f:
                dev = json.load(f)
            coils, buttons = jjp_coil_places(dev), jjp_buttons({}, dev)
        with open(args.routes) as f:
            data = json.load(f)
        done = remeasure(data, coils, buttons, pf)
        with open(args.routes, "w") as f:
            f.write(dump(data))
        for side, ok in done.items():
            print("%s: %s" % (side, "measured" if ok else "not clear in the picture, check it by eye"))
        return 0
    if args.tables:
        tb = spike2_tables(args.tables)
        pf = args.pf or os.path.join(args.tables, "playfield.png")
        if args.cmd == "draft":
            data = draft(tb["switches"], tb["coils"], tb["size"], tb["ppi"], shots=args.shots,
                         title=args.title, buttons=tb["buttons"], lane=tb["lane"], trough=tb["trough"], picture=pf)
            with open(args.out, "w") as f:
                f.write(dump(data))
            print("%s: %d routes: %s" % (args.out, len(data["routes"]), ", ".join(sorted(data["routes"]))))
        else:
            with open(args.routes) as f:
                data = json.load(f)
            print(show(data, tb["switches"], pf, args.out))
        return 0
    if not args.pf:
        ap.error("--pf is needed with --devices")
    with open(args.devices) as f:
        dev = json.load(f)
    sws = jjp_switch_places(dev)
    if args.cmd == "draft":
        from PIL import Image
        size = Image.open(args.pf).size
        cal = (dev.get("calibration") or {}).get("x") or {}
        ppi = float(cal.get("scale") or size[0] / float((dev.get("playfield_inches") or {}).get("width") or 20.25))
        data = draft(sws, jjp_coil_places(dev), size, ppi, shots=args.shots, title=args.title,
                     buttons=jjp_buttons(sws, dev), lane=jjp_lane(sws), trough=jjp_trough_exit(sws),
                     picture=args.pf)
        with open(args.out, "w") as f:
            f.write(dump(data))
        print("%s: %d routes: %s" % (args.out, len(data["routes"]), ", ".join(sorted(data["routes"]))))
    else:
        with open(args.routes) as f:
            data = json.load(f)
        print(show(data, sws, args.pf, args.out))
    return 0


# ---------------------------------------------------------------------------- Spike 2's tables
#: A Stern playfield is 20.25 inches wide; the tables' picture is scaled to fit the page.
STERN_WIDTH_IN = 20.25


def spike2_sym(name, kind="switch"):
    """A Spike 2 table name as a route symbol: "L RAMP MADE OPTO" -> "switch_l_ramp_made_opto"."""
    return kind + "_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def spike2_tables(tdir):
    """What a route file needs from a Spike 2 title's tables folder: switch and coil places by
    symbol, switch ids by symbol, the picture's size and pixels an inch, the flipper buttons, the
    shooter lane and the trough's first switch."""
    switches, ids, coils = {}, {}, {}

    def rows(name):
        try:
            with open(os.path.join(tdir, name)) as f:
                return [ln.split() for ln in f if ln.strip() and not ln.startswith("#")]
        except OSError:
            return []
    for p in rows("switch_xy.txt"):            # id node bit NAME... x y
        if len(p) >= 6 and p[0].isdigit():
            k = spike2_sym(" ".join(p[3:-2]))
            switches[k] = (float(p[-2]), float(p[-1]))
            ids[k] = int(p[0])
    for p in rows("device_xy.txt"):            # kind NAME... x y w h node idx flag image
        # the picture's name differs by title: "playfield", "Test/batman_playfield",
        # "TestMode/Rope_PRO-X7_TOP_rotated_cropped"; "-" is a coil with no place on one
        if len(p) >= 10 and p[0] == "coil" and p[-1] not in ("-", "backpanel"):
            coils[spike2_sym(" ".join(p[1:-8]), "coil")] = (float(p[-8]), float(p[-7]))
    for p in rows("switch_list.txt"):          # id num node bit NAME: ids for switches with no place (the trough)
        if len(p) >= 2 and p[0].isdigit():
            boarded = len(p) >= 5 and all(re.fullmatch(r"-?\d+", x) for x in p[2:4])
            ids.setdefault(spike2_sym(" ".join(p[4 if boarded else 1:])), int(p[0]))
    size = (0, 0)
    try:
        from PIL import Image
        size = Image.open(os.path.join(tdir, "playfield.png")).size
    except Exception:
        if switches:
            size = (int(max(x for x, _ in switches.values())) + 12,
                    int(max(y for _, y in switches.values())) + 40)

    def find(*pats):
        for pat in pats:
            for k in sorted(switches):
                if re.search(pat, k):
                    return k
        return None
    return {"switches": switches, "ids": ids, "coils": coils, "size": size,
            "ppi": size[0] / STERN_WIDTH_IN if size[0] else 15.5,
            "buttons": {s: b for s, b in (("left", find(r"^switch_l(eft)?_flipper_button")),
                                          ("right", find(r"^switch_r(ight)?_flipper_button")),
                                          ("upper_left", find(r"^switch_up(per)?_l(eft)?_flip(per)?_button")),
                                          ("upper_right", find(r"^switch_up(per)?_r(ight)?_flip(per)?_button")))
                        if b},
            "lane": find(r"^switch_shooter_lane$", r"shooter"),
            "trough": find(r"^switch_trough_1$", r"trough_1")}


# ---------------------------------------------------------------------------- JJP's tables
def _dsym(d):
    """A JJP device's symbol: the live dump (swdump.py) says "symbol", a title's saved
    devices.json (jjpdevices.py) says "name"."""
    return d.get("symbol") or d.get("name") or ""


def jjp_switch_places(devices):
    """{symbol: (x, y)} for every switch the JJP device tables place on the picture."""
    out = {}
    for s in devices.get("switches") or []:
        if _dsym(s) and s.get("x") is not None and s.get("y") is not None:
            out.setdefault(_dsym(s), (s["x"], s["y"]))
    return out


def jjp_coil_places(devices):
    """{symbol: (x, y)} for every coil the JJP device tables place on the picture."""
    return {_dsym(c): (c["x"], c["y"]) for c in devices.get("coils") or []
            if _dsym(c) and c.get("x") is not None}


def jjp_buttons(places, devices):
    out = {}
    names = [_dsym(s) for s in devices.get("switches") or []]
    for side, pats in (("left", (r"^dswitch_l(eft)?_flipper(_lo)?$", r"^dswitch_l(eft)?_flipper")),
                       ("right", (r"^dswitch_r(ight)?_flipper(_lo)?$", r"^dswitch_r(ight)?_flipper"))):
        for p in pats:
            hit = [n for n in names if re.search(p, n, re.I)]
            if hit:
                out[side] = sorted(hit, key=len)[0]
                break
    # the buttons are on the cabinet board, the same two on every JJP title, and a title's saved
    # devices.json (jjpdevices.py) holds the playfield's switches only
    for side, sym in (("left", "dswitch_l_flipper_lo"), ("right", "dswitch_r_flipper_lo")):
        out.setdefault(side, sym)
    return out


def jjp_lane(places):
    for pat in ("shooter", "plunger", "autolaunch"):
        for k in places:
            if pat in k.lower():
                return k
    return None


def jjp_trough_exit(places):
    """The trough's eject end: trough #1 (jjpball's rule)."""
    for k in places:
        if re.search(r"switch_trough_1$", k):
            return k
    return None


def jjp_title(devices=None, iso=None):
    """Godfather from JJP_ISO (.../Godfather-v02.03.iso) or the tables' game path (gen1/Godfather/game)."""
    iso = iso if iso is not None else os.environ.get("JJP_ISO", "")
    if iso:
        return re.split(r"-v\d", os.path.basename(iso))[0]
    elf = (devices or {}).get("elf") or ""
    parts = [p for p in elf.split("/") if p]
    return parts[-2] if len(parts) >= 2 else ""


def jjp_routes_path(devices=None):
    """JJP_ROUTES, else tools/jjp_emu/routes/<title>.json."""
    p = os.environ.get("JJP_ROUTES")
    if p:
        return p
    t = jjp_title(devices)
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "jjp_emu", "routes", "%s.json" % t) if t else None


#: The plan's file name in a Spike 2 rig's dump folder (padpath.dump()), for its playfield page.
SPIKE2_PLAN = "padballs.json"

#: Where a JJP play-through driver leaves its balls' plan for the page (PlanReader).
JJP_PLAN = os.environ.get("PAD_BALL_PLAN") or "/var/tmp/jjp_balls.json"


def plunge_presses(routes):
    """Does the plunge route make a switch?  Then that switch is the ball's arrival on the
    playfield, and the feeder's own validate pulse (jjpball._on_launch) is not wanted too."""
    try:
        _p, attrs = routes.path((routes.data.get("plunge") or {}).get("path") or [])
    except KeyError:
        return False
    return any(a.get("press") for a in attrs)


def jjp_table(devices, shm, feeder, board, log=None, watch_only=False, path=None):
    """A Table on a JJP rig's shared switch block, following its feeder; None when the title
    has no route file.  watch_only: it presses nothing (a page that only watches)."""
    path = path or jjp_routes_path(devices)
    if not path or not os.path.isfile(path):
        return None
    routes = Routes.load(path, jjp_switch_places(devices))
    keys, coils, seen = {}, {}, {}
    for s in devices.get("switches") or []:
        if _dsym(s) and s.get("frame_byte") is not None and s.get("frame_bit"):
            keys.setdefault(_dsym(s).lower(), (s["frame_byte"], s["frame_bit"]))
    for c in devices.get("coils") or []:
        if _dsym(c) and c.get("frame_byte") is not None and c.get("frame_bit"):
            coils[_dsym(c).lower()] = (c["frame_byte"], c["frame_bit"])

    def press(sym, on):
        k = keys.get((sym or "").lower())
        if k and not watch_only:
            shm.set_switch(k[0], k[1], on)

    def fired(sym):
        k = coils.get((sym or "").lower())
        if not k:
            return False
        c = shm.out_rise(board, k[0], k[1].bit_length() - 1)
        was = seen.get(k)
        seen[k] = c
        return was is not None and c != was

    table = Table(routes, press, fired, feed=feeder, log=log)
    table.path = path
    if feeder is not None and not watch_only and plunge_presses(routes):
        feeder.validate = None
    return table


if __name__ == "__main__":
    raise SystemExit(main())
