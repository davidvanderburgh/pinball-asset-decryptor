#!/usr/bin/env python3
"""The hands of the bot that plays a Blocks mode (PAD-2554): it flies the ball where it is told and says what came of it.

The app decides what to shoot (pinball_decryptor/core/mode_bot.py); this runs beside the game for as long as the bot
plays, started by `tryit.sh bot`. It keeps a game going by itself: coins and Start when there is no ball anywhere, the
plunge, and the Action button while a ball is waited for. Everything is timed in the GAME's time (padsw.GameClock), so
a shot takes the game as long at 4x as at 1x.

One command a line on stdin:

    can ["Left ramp", ...]    which of these shots can be hit here: {"can": {"Left ramp": "Left ramp", ...}}, and with
                              the title's playfield picture measured also {"field": {"size": [w, h], "at": {shot: [x, y]}}}
    speed K                   the game at K times normal
    play 0|1                  keep a game going (1), or only fly what is asked
    shoot NAME                a shot of the mode, by its name in `can`
    soft                      a shot that hits nothing: up and back to the flipper
    drain                     the ball on a flipper is missed and rolls out
    start SLUG / stop SLUG    the mode's own triggers
    quit

One JSON object a line on stdout: {"ready": GAME, "t": S}; {"ball": "rest"|"play"|"none", "t": S} on a change;
{"done": "shoot", "shot": NAME, "ball": ..., "path": [[x, y], ...]} when a command's ball has come to rest (path: the way it
rolled, in the picture's pixels), or {"error": TEXT, "do": COMMAND};
{"log": [MS, TITLE, TEXT]} for each start, end and refusal in the mode log; {"game": N} each time Start is pressed;
{"now": S} twice a second, for what the app times itself.

A title with no ball paths is played by switchbot.py, over ../modebot_core.py, with the same commands (PAD-2738).

When stdin ends the speed is put back and every switch let go.
"""
import json
import os
import queue
import random
import signal
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import autoplay  # noqa: E402
import balldrive  # noqa: E402
import ballpath  # noqa: E402
import shotmap  # noqa: E402
import battlebot_core as battle_core  # noqa: E402
from modebot_core import BEAT_S, LOG_EVERY_S, SLUG_RE, LogTail, read_commands, serve  # noqa: E402,F401

LOST_S = 8.0                    # game s with a ball in play and nothing moving: it is lost
GHOST_S = 1.5                   # game s with more balls on the table than the game has out: the extra ones are not there
START_AGAIN_S = 20.0            # Start did nothing (the attract show still loading): pressed again
GAME_S = 1200.0                 # real seconds to wait for the game's own program: its card may be copied first
BALLS_S = 30.0                  # real seconds to wait for the trough to say it has every ball
STUCK_S = 20.0                  # game seconds a flight may take before it is called done anyway
FIRST_GAME_S = 2.0              # no ball anywhere for this long at the beginning: a game is started
THIN_PX = 1.0                   # a point of a path that is no further than this off a straight line is not sent


class Clock:
    """The game's seconds (as padsw.GameClock), which stand still while the game is paused."""

    def __init__(self, m, padsw):
        self.m, self.sw = m, padsw
        self.real, self.game = time.monotonic(), 0.0

    def paused(self):
        return bool(struct.unpack_from("<I", self.m, self.sw.OFF_PAUSED)[0])

    def now(self):
        r = time.monotonic()
        if not self.paused():
            self.game += (r - self.real) * self.sw.speed(self.m)
        self.real = r
        return self.game


def wall_plan(plan, game_now, speed, wall_now):
    """A table's plan, timed by the game, in the wall clock's time the playfield page draws it by."""
    at = lambda g: round(wall_now + (g - game_now) / (speed or 1.0), 4)     # noqa: E731
    out = dict(plan, t=at(plan["t"]))
    out["balls"] = [dict(b, track=[[at(k[0])] + list(k[1:]) for k in b["track"]]) for b in plan["balls"]]
    out["flips"] = {n: [at(a), at(z)] for n, (a, z) in plan["flips"].items()}
    return out


def thin(points, off=THIN_PX):
    """The path in fewer points, whole pixels, never further than ``off`` from it (Douglas-Peucker)."""
    if len(points) < 3:
        return [[int(round(x)), int(round(y))] for x, y in points]
    keep, todo = {0, len(points) - 1}, [(0, len(points) - 1)]
    while todo:
        a, z = todo.pop()
        (ax, ay), (zx, zy) = points[a], points[z]
        dx, dy = zx - ax, zy - ay
        far, worst = None, off * off
        for i in range(a + 1, z):
            x, y = points[i]
            f = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1e-9)))
            d = (x - ax - f * dx) ** 2 + (y - ay - f * dy) ** 2
            if d > worst:
                far, worst = i, d
        if far is not None:
            keep.add(far)
            todo += [(a, far), (far, z)]
    out = []
    for i in sorted(keep):
        p = [int(round(points[i][0])), int(round(points[i][1]))]
        if not out or out[-1] != p:
            out.append(p)
    return out


def shot_at(routes, to):
    """Where a shot is on the picture: the furthest point up that its ball passes, a switch before a bare point."""
    pts, attrs = routes.path(routes.route(to).get("path") or [])
    made = [p for p, a in zip(pts, attrs) if a.get("sym")]
    x, y = min(made or pts, key=lambda p: p[1])
    return [int(round(x)), int(round(y))]


class Bot:
    """``drv`` = a balldrive.Driver on the game's clock. ``speed(k)`` sets the game's speed; ``touch(name)`` writes a
    trigger; ``say(dict)`` tells the app."""

    def __init__(self, drv, own=None, tail=None, say=None, speed=None, touch=None, rng=None):
        self.d, self.t = drv, drv.table
        self.own, self.tail = own or {}, tail
        self.say = say or (lambda _d: None)
        self.set_speed = speed or (lambda _k: None)
        self.touch = touch or (lambda _n: None)
        self.rng = rng or random.Random()
        self.can = {}
        self.playing = False
        self.doing = None               # (the command, its shot, the ball's id, when)
        self.way, self.leg = [], None   # the points it has flown since then, and the track they were read off last
        self.ball = None
        self.quiet = None               # no ball anywhere since then
        self.woke = self.asked = None
        self.games = 0
        self.lane_due = None
        self.extra = None               # more balls on the table than the game has out since then
        self.still = None               # in play, and nothing has moved since then
        self._log_at = self._beat_at = 0.0
        self.battle = None              # PAD-2738: a battlebot_core.Battle while it plays the Split Flipper Battle
        self.hands = None               # ... with what it needs of the cabinet: (start's switch id, one coin, the log,
                                        # what leaves a setup page)

    # ---- what is there
    def _feed_has(self):
        try:
            return self.t.feed is not None and (self.t.feed.in_play() > 0 or bool(self.t.feed.lane_made()))
        except Exception:                       # noqa: BLE001 - as autoplay: the counts are not there yet
            return False

    def _on(self):
        """Is a game being played? None = the log does not say."""
        return self.tail.on if self.tail is not None else None

    def _where(self):
        if self._on() is False:                 # a ball the boot moved is nobody's
            return "none"
        if any(b.state == "rest" and b.rest for b in self.t.balls):
            return "rest"
        if any(b.state != "gone" for b in self.t.balls) or self._feed_has():
            return "play"
        return "none"

    # ---- a command
    def command(self, line):
        op, _, arg = line.strip().partition(" ")
        arg = arg.strip()
        if op == "can":
            self.can = shotmap.place(json.loads(arg), self.t.r.routes, set(self.d.ids), self.own)
            button = self.d.launch_button()
            for name in json.loads(arg):
                if name not in self.can and name.lower() in ("action button", "launch button") and button is not None:
                    self.can[name] = {"press": button}
            said = {"can": {n: str(list(w.values())[0]) for n, w in self.can.items()}}
            field = self._field()
            self.say(dict(said, field=field) if field else said)
        elif op == "speed":
            self.set_speed(max(0.25, min(8.0, float(arg))))
            self.t.changed = True
        elif op == "play":
            self.playing = arg == "1"
        elif op == "battle":
            self._battle(arg)
        elif op in ("start", "stop"):
            if not SLUG_RE.match(arg):
                raise ValueError("not a mode's name: %r" % arg)
            self.touch("%s.%s" % (arg, op))
        elif op in ("shoot", "soft", "drain"):
            self._fly(op, arg)
        elif op:
            raise ValueError("unknown command %r" % op)

    def _battle(self, arg):
        if arg.startswith("go ") and self.battle is not None:
            self.battle.go(arg[3:])
            return
        if self.battle is not None:
            self.battle.close()
            self.battle = None
        if arg == "stop":
            return
        want = json.loads(arg)
        self.playing = False
        self.command("can " + json.dumps(sorted(want.get("shots") or {})))
        fly = {n: w["fly"] for n, w in self.can.items() if "fly" in w}
        start, coin, log, past_setup = self.hands
        past_setup()
        self.battle = battle_core.Battle(FlightField(self, fly, start, coin, past_setup), battle_core.Lines(log), want, fly,
                                         self.say, self.rng)

    def _field(self):
        """The size of the picture the paths are measured on and where each shot is, or None with no picture."""
        size = self.t.r.data.get("picture")
        if not (isinstance(size, (list, tuple)) and len(size) == 2):
            return None
        at = {}
        for name, to in self.can.items():
            try:
                at[name] = shot_at(self.t.r, to["fly"])
            except (KeyError, ValueError, TypeError):   # a button, or a switch the picture does not have
                continue
        return {"size": list(size), "at": at}

    def _see_leg(self, bid):
        """A flight is one track, or several when something held the ball on the way."""
        track = next((b.track for b in self.t.balls if b.id == bid), None)
        if track is not None and track is not self.leg:
            self.leg = track
            self.way += [(k[1], k[2]) for k in track.keys]

    def _fly(self, op, shot):
        if self.doing is not None:
            raise ValueError("the last shot is still in the air")
        to = self.can.get(shot) if op == "shoot" else None
        if op == "shoot" and to is None:
            raise ValueError("%s cannot be hit here" % (shot or "nothing"))
        if to and "press" in to:
            self._press(to["press"])
            self.say({"done": op, "shot": shot, "ball": self._where(), "t": round(self.d.now(), 2)})
            return
        ball = next((b for b in self.t.balls if b.state == "rest" and b.rest), None)
        if ball is None:
            raise ValueError("no ball rests on a flipper")
        now = self.d.now()
        if op == "shoot":
            self.t.shoot(to["fly"], bid=ball.id)
        else:
            side = ball.rest[0]
            self.t.flip(side, now)
            if op == "drain":
                self.t.drain(ball.id)
            else:
                px = self.t.r.ball_px
                up = [ball.x + self.rng.uniform(-3, 3) * px, ball.y - self.rng.uniform(5, 9) * px]
                self.t._go(ball, [up], balldrive.ballpath.SHOT_V * 0.6, to=side, t=now + 0.02)
        self.doing = (op, shot, ball.id, now)
        self.way, self.leg = [], None
        self._see_leg(ball.id)

    def _press(self, switch):
        if isinstance(switch, int):
            self.d.wake()
        else:
            self.d.press(switch, True)
            self.d.pump(0.15)
            self.d.press(switch, False)

    # ---- one look
    def tick(self):
        now = self.d.now()
        if self.doing is not None:
            op, shot, bid, since = self.doing
            self._see_leg(bid)
            if not self.t.busy(bid) or now - since > STUCK_S:
                self.doing = None
                self.say({"done": op, "shot": shot, "ball": self._where(), "t": round(now, 2), "path": thin(self.way)})
        if time.monotonic() - self._beat_at >= BEAT_S:
            self._beat_at = time.monotonic()
            self.say({"now": round(now, 2)})
        self._tally(now)
        where = self._where()
        if where != self.ball:
            self.ball = where
            self.say({"ball": where, "t": round(now, 2)})
        if self.playing:
            self._find(now, where)
            self._keep_going(now, where)
        if self.battle is not None:
            self.battle.tick()
        if self.tail is not None and time.monotonic() - self._log_at >= LOG_EVERY_S:
            self._log_at = time.monotonic()
            for row in self.tail.lines():
                self.say({"log": row})
            if self.tail.loops is not None:
                self.say({"loops": self.tail.loops})
                self.tail.loops = None

    def _tally(self, now):
        """The game's count is the judge: the trough can read one less for a moment as a ball rolls home into it, and the
        table takes that for a ball served."""
        t = self.t
        there = [b for b in t.balls if b.state != "gone"]
        try:
            n = len(there) - t.feed.in_play() - int(bool(t.feed.lane_made())) if t.feed is not None else 0
        except Exception:                       # noqa: BLE001 - as _feed_has
            n = 0
        if n <= 0:
            self.extra = None
            return
        if self.extra is None:
            self.extra = now
        if now - self.extra < GHOST_S:
            return
        for b in sorted((b for b in there if not t.busy(b.id)), key=lambda b: b.id, reverse=True)[:n]:
            self.d.log("bot: %.1f s: ball %d is not there (%s)" % (now, b.id, b.state))
            b.state, b.rest, b.track = "gone", None, None
            t.changed, self.extra = True, None

    def _find(self, now, where):
        """The ball search: a ball that is in play, on no flipper and on its way nowhere is put back where it can be
        played from."""
        t = self.t
        if where != "play" or t.busy() or any(b.track is not None and b.track.t1 > now for b in t.balls):
            self.still = None
            return
        if self.still is None:
            self.still = now
        if now - self.still < LOST_S:
            return
        self.still = None
        there = [b for b in t.balls if b.state != "gone"]
        lane, out = False, len(there)
        if t.feed is not None:
            lane, out = bool(t.feed.lane_made()), t.feed.in_play()
        self.d.log("bot: %.1f s: lost a ball: the table has %s, the game %d in play%s" % (
            now, [(b.id, b.state, b.then) for b in there], out, " and one in the lane" if lane else ""))
        side = "left" if "left" in t.r.spots else next(iter(t.r.spots), None)
        for b in there:
            if out > 0 or (lane and b is there[0]):
                if lane:
                    b.state, b.track, b.legs = "lane", None, []
                else:
                    t._go(b, [], 20.0, to=side, t=now)
            else:                               # the game has it in the trough or a lock already
                b.state = "gone"
            out, lane = out - (not lane), False
        if lane or out > 0:
            if lane:
                b = t.add("lane", now)
                b.state, b.track, b.legs = "lane", None, []
            else:
                t.add(side, now)
        t.changed = True

    def _launch(self, now):
        lane = any(b.state == "lane" and b.track is None for b in self.t.balls)
        if not lane:
            self.lane_due = None
        elif self.lane_due is None:
            self.lane_due = now + self.rng.uniform(*autoplay.PLUNGE_S)
        elif now >= self.lane_due:
            self.lane_due = None
            self.t.plunge()

    def _keep_going(self, now, where):
        if self._on() is False:                 # every ball home, or the game waits for it before it serves one
            for b in self.t.balls if self._feed_has() else ():
                if b.state == "rest" and b.rest and not self.t.busy(b.id):
                    self.t.flip(b.rest[0], now)
                    self.t.drain(b.id)
        self._launch(now)
        if where != "none":
            self.quiet = self.woke = self.asked = None
            return
        if self.quiet is None:
            self.quiet = now
        # Start is a second player's while ball 1 is on: only pressed when the log says there is no game, or, where it
        # does not say, when no ball can be on its way any more
        off = self._on() is False
        wait = FIRST_GAME_S if off or not self.games else autoplay.GAME_OVER_S
        again = START_AGAIN_S if off else autoplay.GAME_OVER_S
        if not self._on() and now - self.quiet >= wait and (self.asked is None or now - self.asked >= again):
            self.asked = self.woke = now
            self.games += 1
            self.say({"game": self.games})
            if self.d.start is not None:
                self.d.start()
        elif not off and now - self.quiet >= autoplay.WAKE_S and (self.woke is None or now - self.woke >= autoplay.WAKE_S):
            self.woke = now
            self.d.wake()


class FlightField(battle_core.Field):
    """PAD-2738: the Split Flipper Battle's balls, each flown along the title's own paths, several at once."""

    def __init__(self, bot, fly, start, coin, stuck=lambda: None):
        self.stuck = stuck
        self.b, self.t, self.d, self.fly = bot, bot.t, bot.d, fly
        self.coin, self.rng = coin, bot.rng
        flip = self.t.r.flippers
        self.ids = {"left": self.d.ids.get((flip.get("left") or {}).get("button")),
                    "right": self.d.ids.get((flip.get("right") or {}).get("button")),
                    "action": self.d.launch_button(), "start": start}
        self.more = []                  # [(game time, real time, symbol, closures to go)] of a spinner or a pop bumper
        self.t.press = self._press

    def now(self):
        return self.d.now()

    def has(self, name):
        return self.ids.get(name) is not None

    def button(self, name, on):
        sid = self.ids.get(name)
        if sid is None:
            return
        if sid not in self.d._taken:
            self.d.sw.take(self.d.m, (sid,))
            self.d._taken.add(sid)
        self.d.sw.set_held(self.d.m, sid, 1 if on else 0)

    def _press(self, sym, on):
        """A flight closes a switch once; a spinner turns on, and a pop bumper throws the ball about."""
        self.d.press(sym, on)
        if on and not any(m[2] == sym for m in self.more):
            n = battle_core.closures(sym, self.rng)
            if n > 1:
                self.more.append((self.now() + battle_core.SPIN_S * 1.5,
                                  time.monotonic() + battle_core.SPIN_REAL_S * 1.5, sym, 2 * (n - 1)))

    def tick(self, now):
        real, keep = time.monotonic(), []
        for at, real_at, sym, n in self.more:
            if now < at or real < real_at:
                keep.append((at, real_at, sym, n))
                continue
            self.d.press(sym, n % 2 == 0)
            if n > 1:
                keep.append((now + battle_core.SPIN_S / 2, real + battle_core.SPIN_REAL_S / 2, sym, n - 1))
        self.more = keep
        self.t.r.data["plunge"] = dict(self.t.r.data.get("plunge") or {}, to=self.rng.choice(("left", "right")))
        self.b._launch(now)
        if self.b._on() is not False:
            there = [b for b in self.t.balls if b.state != "gone"]
            self.b._find(now, "rest" if self.resting() else "play" if there or self.b._feed_has() else "none")

    def resting(self):
        return [(b.id, int(b.rest[0] == "right")) for b in self.t.balls
                if b.state == "rest" and b.rest and not self.t.busy(b.id)]

    def out(self):
        return sum(b.state not in ("gone", "lane") for b in self.t.balls)

    def shoot(self, ball, side, name):
        """Off the flipper it lies on, whichever one the path was drawn from.  It comes back to either player: most
        paths are drawn to end on one flipper, which would give that player most of the balls."""
        side, to = "right" if side else "left", self.fly[name]
        r = dict(self.t.r.route(to), **{"from": side})
        if (r.get("to") or "back") in ("back", "left", "right"):
            r["to"] = self.rng.choice(("left", "right"))
        self.t.r.routes["battle: " + name] = r
        try:
            self.t.shoot("battle: " + name, bid=ball)
        except LookupError:                     # it went another way in this moment
            pass

    def soft(self, ball, side):
        b = next((b for b in self.t.balls if b.id == ball), None)
        if b is None:
            return
        side, px, now = "right" if side else "left", self.t.r.ball_px, self.now()
        self.t.flip(side, now)
        up = [b.x + self.rng.uniform(-3, 3) * px, b.y - self.rng.uniform(5, 9) * px]
        self.t._go(b, [up], ballpath.SHOT_V * 0.6, to=self.rng.choice(("left", "right")), t=now + 0.02)

    def lose(self, ball, side):
        self.t.flip("right" if side else "left", self.now())
        self.t.drain(ball)


def game_up():
    """Is this rig's game running? This helper is not root and the game is: its environment, which names the rig, cannot be
    read, but the command of the shell that holds it can (watch.sh's ``bash -s ROOT``, as killgame.sh finds it)."""
    import padpath
    import pausekeep
    mark = b"bash\0-s\0" + os.fsencode(padpath.root() or "-") + b"\0"
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open("/proc/%s/cmdline" % d, "rb") as f:
                    if mark in f.read():
                        return True
            except OSError:
                pass
    return bool(pausekeep.game_pids())


def main():
    import gameinfo
    import padpath
    import padsw
    import plunge
    import setupwalk

    def say(d):
        sys.stdout.write(json.dumps(d) + "\n")
        sys.stdout.flush()

    game = gameinfo.active(None)
    tdir = gameinfo.table_dir(game)
    rp = balldrive.routes_path(game, tdir)
    tb = ballpath.spike2_tables(tdir) if tdir else {"ids": {}, "switches": {}}
    if not rp and not tb["ids"]:
        say({"fatal": "PAD does not know this game's switches, so the bot cannot play it."})
        return 2
    routes = ballpath.Routes.load(rp, tb["switches"]) if rp else None
    # PAD-2664: what the last run left on this rig looks like a game that is up, for as long as the card is copied
    end = time.monotonic() + GAME_S
    while not game_up() and time.monotonic() < end:
        say({"wait": "game"})
        time.sleep(0.5)
    m = padsw.open_block()
    dump = padpath.dump()
    if m is None or not dump:
        say({"fatal": "The game is not running."})
        return 2
    padsw.set_source("modebot")
    clock = Clock(m, padsw)
    nap = lambda s: time.sleep(s / max(0.25, padsw.speed(m)))               # noqa: E731
    plan = os.path.join(dump, ballpath.SPIKE2_PLAN)

    def past_setup():
        def tap(sid):
            padsw.take(m, (sid,))
            padsw.set_held(m, sid, 1)
            padsw.game_sleep(m, 0.3)
            padsw.set_held(m, sid, 0)
        setupwalk.leave(tb["ids"], tap, lambda s: padsw.game_sleep(m, s), lambda n: setupwalk.row(dump, n))

    def start_game():
        past_setup()
        plunge.do_coin(m, plunge.GAME_COINS)
        padsw.game_sleep(m, 1.5)
        plunge.do_start(m)

    # the helpers print to stdout, where only this file's lines belong
    out, sys.stdout = sys.stdout, sys.stderr
    lock = threading.Lock()

    def say(d):                                                             # noqa: F811
        with lock:
            out.write(json.dumps(d) + "\n")
            out.flush()

    # A game just booted has not read its trough yet: every ball looks as if it were in play, and none is
    tail, feed = LogTail(os.path.join(dump, "mode.log")), balldrive.Spike2Feed(m, plunge)
    end = time.monotonic() + BALLS_S
    while not tail.on and feed.in_play() > 0 and time.monotonic() < end:
        say({"wait": "balls"})
        time.sleep(0.5)
        tail.lines()

    if routes is None:
        import modebot_core
        import switchbot
        # the core takes stdout for itself, as this did
        sys.stdout = out
        rig = switchbot.Rig(game, tb["ids"], m, padsw, plunge, feed, clock, dump, game_up)
        return modebot_core.main(lambda: (rig, os.path.join(dump, "mode.log")))

    drv = balldrive.Driver(routes, tb["ids"], m=m, padsw=padsw, feed=feed, plan=plan,
                           log=lambda s: print(s, file=sys.stderr, flush=True), now=clock.now, sleep=nap,
                           start=start_game)
    table_plan = drv.table.plan
    drv.table.plan = lambda: wall_plan(table_plan(), clock.now(), padsw.speed(m), time.time())
    before = padsw.speed(m)
    bot = Bot(drv, own=routes.data.get("shots"), tail=tail, say=say,
              speed=lambda k: padsw.request_speed(m, k),
              touch=lambda n: open(os.path.join(dump, n), "a").close())
    bot.hands = (plunge.START, lambda: plunge.do_coin(m, 1), os.path.join(dump, "mode.log"), past_setup)

    def over(*_a):
        raise SystemExit(0)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, over)
    seen = [before]
    looked = [time.monotonic()]

    def gone():
        """The game's program ended (it crashed, or was stopped): nothing else here would notice."""
        if time.monotonic() - looked[0] < 2.0:
            return False
        looked[0] = time.monotonic()
        return not game_up()

    def pump(s):
        if gone():
            raise EOFError
        k = padsw.speed(m)
        if k != seen[0]:                    # the playfield draws a ball by the wall clock: tell it again
            seen[0] = k
            drv.table.changed = True
        drv.pump(s)
    q = queue.Queue()
    threading.Thread(target=read_commands, args=(sys.stdin, q), daemon=True).start()
    try:
        drv.pump(0.3)
        say({"ready": game, "routes": len(routes.routes), "t": round(clock.now(), 2)})
        serve(bot, q, pump)
    except BrokenPipeError:
        pass
    except EOFError:
        say({"fatal": "The game on the emulator ended."})
    finally:
        if bot.battle is not None:
            bot.battle.close()
        padsw.request_speed(m, before)
        for sid in drv._taken:
            padsw.set_held(m, sid, 0)
        try:
            os.remove(plan)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
