#!/usr/bin/env python3
"""An auto-player for the balls on the playfield page (PAD-1978, stage 3 of the ball work).

ballpath.Table flies the shots it is told to; this picks them.  Every tick (`tick`) it looks at the
table and does what a player would:

* a ball the game served into the shooter lane is plunged after a moment (a game that launches it
  itself, as Godzilla does, gets there first and nothing is pressed);
* a ball that has come to rest on a flipper is looked at for a moment, then either shot up a route
  from that flipper or, now and then, missed: the flipper flips late and the ball goes down the
  middle into the trough (`miss`, the chance of that per shot), which is what ends a ball and, in
  the end, the game;
* a shot is picked by weight: one not played yet in this run first, one from the flipper the ball
  is on before a pass across, and never the same shot twice running when there is another.

It is not physics (ballpath's docstring): a shot it picks is always made.  The page draws it all;
the drivers (balldrive.py on Spike 2, jjpdrive.py on JJP) run it as their `auto` step:

    auto [game | <n> shots | <s>s]      play until the game is over (the default), n shots, s seconds

PAD_AUTO_SEED makes a run repeatable; PAD_AUTO_MISS sets the miss chance (0.12 by default).
"""
import os
import random
import time

#: The chance a shot is missed and the ball drains (about eight shots a ball).
MISS = float(os.environ.get("PAD_AUTO_MISS") or 0.12)
#: How long a ball rests on a flipper before it is shot (s, from - to): a player taking aim.
AIM_S = (0.5, 1.4)
#: How long a served ball sits in the shooter lane before it is plunged (s).
PLUNGE_S = (0.8, 1.6)
#: "game": the game is over once nothing is in play or in the lane for this long after a drain.
#: Long enough for a bonus count and a choice screen before the next ball (PAD_AUTO_OVER_S).
GAME_OVER_S = float(os.environ.get("PAD_AUTO_OVER_S") or 45)
#: With no ball in play or in the lane this long, wake() is pressed (then again every WAKE_S): a
#: player's Action button, which picks on the screen a game shows before a ball (Godzilla's Kaiju
#: Battle Select waits for it) and does nothing harmful while there is no ball.
WAKE_S = 6.0


class AutoPlayer:
    def __init__(self, table, rng=None, miss=None, now=time.time, log=None, wake=None):
        self.t = table
        self.rng = rng or random.Random(os.environ.get("PAD_AUTO_SEED") or None)
        self.miss = MISS if miss is None else float(miss)
        self.now = now
        self.log = log or (lambda _m: None)
        self.played = {}             # route -> times shot
        self.last = None
        self.shots = 0
        self.misses = 0
        self.plunges = 0
        self._due = {}               # ball id -> when it is played
        self._quiet_since = None     # nothing in play or in the lane since then
        self.wake = wake             # presses the Action button (None: there is none)
        self.wakes = 0
        self._woke = None

    # --------------------------------------------------------------- picking
    def choices(self, side):
        """The routes a ball resting on `side` can be shot up, with their weights."""
        out = []
        for name, r in sorted(self.t.r.routes.items()):
            frm = r.get("from") or "any"
            w = 3.0 if frm in (side, "any") else 1.0         # a pass across first: less often
            if frm not in self.t.r.spots and frm != "any":
                continue                                      # an upper flipper's shot: not from here
            n = self.played.get(name, 0)
            w *= 4.0 if n == 0 else 1.0 / (1 + n)
            if name == self.last:
                w *= 0.05
            out.append((name, w))
        return out

    def pick(self, side):
        c = self.choices(side)
        if not c:
            return None
        total = sum(w for _n, w in c)
        x = self.rng.random() * total
        for name, w in c:
            x -= w
            if x <= 0:
                return name
        return c[-1][0]

    # --------------------------------------------------------------- playing
    def tick(self, t=None):
        """One look at the table; returns what it did ("plunge", "shoot <route>", "miss") or ""."""
        t = self.now() if t is None else t
        tb = self.t
        did = ""
        live = [b for b in tb.balls if b.state != "gone"]
        ids = {b.id for b in live}
        self._due = {k: v for k, v in self._due.items() if k in ids}
        lane = next((b for b in live if b.state == "lane" and b.track is None), None)
        if lane is not None:
            due = self._due.setdefault(lane.id, t + self.rng.uniform(*PLUNGE_S))
            if t >= due:
                self._due.pop(lane.id, None)
                if tb.plunge() is not False:
                    self.plunges += 1
                    did = "plunge"
                    self.log("auto: plunge")
        for b in live:
            if b.state != "rest" or not b.rest:
                if b.state != "lane":
                    self._due.pop(b.id, None)
                continue
            due = self._due.setdefault(b.id, t + self.rng.uniform(*AIM_S))
            if t < due:
                continue
            self._due.pop(b.id, None)
            side = b.rest[0]
            if self.rng.random() < self.miss:
                tb.flip(side, t)
                tb.drain(b.id)
                self.misses += 1
                did = "miss"
                self.log("auto: ball %d missed on the %s flipper" % (b.id, side))
                continue
            name = self.pick(side)
            if name is None:
                continue
            try:
                tb.shoot(name, bid=b.id)
            except (KeyError, LookupError) as e:
                self.log("auto: %s: %s" % (name, e))
                continue
            self.played[name] = self.played.get(name, 0) + 1
            self.last = name
            self.shots += 1
            did = "shoot " + name
            self.log("auto: shot %d: %s" % (self.shots, name))
        busy = any(b.state != "gone" for b in tb.balls)
        if tb.feed is not None:
            try:
                busy = busy or tb.feed.in_play() > 0 or bool(tb.feed.lane_made())
            except Exception:
                pass
        if busy:
            self._quiet_since = self._woke = None
        elif self._quiet_since is None:
            self._quiet_since = t
        elif (self.wake is not None and t - self._quiet_since >= WAKE_S
              and (self._woke is None or t - self._woke >= WAKE_S)):
            self._woke = t
            if self.wake() is not False:
                self.wakes += 1
                self.log("auto: pressed Action (no ball yet)")
                did = did or "wake"
        return did

    def idle(self):
        """No ball anywhere: none on the table, none in play or in the lane by the feeder."""
        if any(b.state != "gone" for b in self.t.balls):
            return False
        f = self.t.feed
        if f is None:
            return True
        try:
            return f.in_play() == 0 and not f.lane_made()
        except Exception:
            return False

    def game_over(self, t=None):
        """Nothing in play or in the lane for GAME_OVER_S, after the run drained a ball."""
        t = self.now() if t is None else t
        return (self.misses > 0 and self._quiet_since is not None
                and t - self._quiet_since >= GAME_OVER_S)

    def summary(self):
        return "%d shots, %d missed, %d plunged, %d Action presses; %s" % (
            self.shots, self.misses, self.plunges, self.wakes,
            ", ".join("%s %d" % kv for kv in sorted(self.played.items())) or "no shots")


def parse_until(arg):
    """`auto`'s argument: ("game", None) | ("shots", n) | ("secs", s)."""
    a = (arg or "").strip().lower()
    if not a or a == "game":
        return "game", None
    w = a.split()
    if len(w) == 2 and w[1].startswith("shot"):
        return "shots", int(w[0])
    if a.endswith("s") and a[:-1].replace(".", "", 1).isdigit():
        return "secs", float(a[:-1])
    if a.replace(".", "", 1).isdigit():
        return "secs", float(a)
    raise ValueError("auto: say game, <n> shots or <s>s (not %r)" % arg)


def run(player, pump, until=("game", None), now=time.time, cap_s=1800.0, tick_s=0.05,
        stop=None, start=None):
    """Play until `until` (parse_until), stop() says so, or cap_s; pump(s) moves the table on.
    start(), when given, starts a game if no ball is anywhere.  True when it got there (False: the
    cap)."""
    kind, n = until
    t0 = now()
    end = t0 + (n if kind == "secs" else cap_s)
    if player.idle():
        if start is not None:
            player.log("auto: starting a game")
            start()
        else:
            player.log("auto: waiting for a ball (start a game)")
    while now() < end:
        if stop is not None and stop():
            player.log("auto: stopped")
            return True
        player.tick()
        if kind == "shots" and player.shots >= n:
            return True
        if kind == "game" and player.game_over():
            return True
        pump(tick_s)
    return kind == "secs"
