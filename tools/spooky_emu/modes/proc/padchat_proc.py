# -*- coding: utf-8 -*-
"""padchat_proc.py - PAD-2580: the vote in a streamer's Twitch chat, on the pinball games that run in Python
(American Pinball, Dutch Pinball's The Big Lebowski, Spooky's Rick and Morty and Alice Cooper).

The app reads the chat and counts.  The game asks it about once a second while a game is on (POST /chat beside the
score feed's own address), draws the vote and does what won.  What is asked and answered: core/twitch_votes.py
``Rounds.machine``.  Stern's is pad_mode_runtime.c's "PAD-2555"; this says and does the same.

The asking has a thread of its own, so an app that is slow or gone holds up neither a score nor the game.  Every call
into the game is made in tick(), which the runtime's mode_tick calls on the game's own thread.

Python 2.7 and 3: the games bring both.  padmodes_proc.py makes a Chat (join) and lends it its own functions (*api*,
its globals, looked up as they are used); padmodes_dp.py brings its own Ops and its own Glass.
"""
import json
import time
import traceback

POLL = 1.0                      # seconds between two questions
WAIT = 30.0                     # how long a win waits for its turn
TRY = 0.5
LAST = 15.0                     # how long a handicap lasts
FADE = 0.25
REDRAW = 1 / 30.0
SHOWN = ("open", "won", "none")
CAN_MAX, NAME_CHARS = 96, 28
SAVE_SECS, ADD_SAVE, ADD_WAIT = 15, 10, 12.0
#: PadRuntime's own calls take a mode; this one stands in
ME = {"name": "chat", "dir": "", "file": "", "cfg": {}}

ACCENT, BOX, ROW, WHITE, GOLD, SOFT, AMBER = 0x9a5cff, 0x0b0714, 0x2a2140, 0xffffff, 0xffd040, 0xc9b8f0, 0xffb000
#: the panel on a 1360 x 768 screen
DESIGN = (1360.0, 768.0)
PX, PY, PW, PSLIDE, PROW, PMOST = 884, 36, 440, 60, 56, 54 + 56 * 4 + 44


class Api(object):
    """padmodes_proc's names, as they are when they are asked for."""

    def __init__(self, names):
        self.__dict__["names"] = names

    def __getattr__(self, name):
        try:
            return self.__dict__["names"][name]
        except KeyError:
            raise AttributeError(name)


def text_of(s, most=NAME_CHARS):
    """*s* as text (Python 2's bytes too), one line, at most *most* characters."""
    if isinstance(s, bytes):
        s = s.decode("utf-8", "replace")
    return u" ".join((s if isinstance(s, type(u"")) else u"%s" % (s,)).split())[:most]


def rgb(v):
    return (v >> 16 & 255, v >> 8 & 255, v & 255)


def mixed(v, under, part):
    return tuple(int(b + (a - b) * part) for a, b in zip(rgb(v), rgb(under)))


# ============================================================================ what the game can really do
class Ops(object):
    """The game's own calls for each effect, on a procgame game.  A look at what is there, not at which title it is: an
    effect whose call a game lacks is not offered to its chat."""

    def __init__(self, rt, game, api, log):
        self.rt, self.game, self.api, self.log = rt, game, api, log
        self.exact = self._exact()
        self.flips = Flips(self, game, log)
        self.dark = Dark(api, game, log)

    # -------------------------------------------------------------- points
    def _exact(self):
        """The words that make this game's score() take a number as it is: no playfield multiplier, no rounding."""
        out = {}
        for cls in type(self.game).__mro__:
            fn = cls.__dict__.get("score")
            code = getattr(fn, "__code__", None)
            if code is not None:
                names = code.co_varnames[:code.co_argcount]
                for n, v in (("use_multiplier", False), ("raw", True), ("bypassMultiplier", True), ("bypassRounding", True)):
                    if n in names:
                        out[n] = v
                break
        return out

    def score(self):
        return self.api.to_int(str(self.api.pad_score(self.game)), 0)

    def add(self, points):
        """*points* (below 0: taken) on the player's score -> how much it moved."""
        was = self.score()
        self.game.score(points, **self.exact)
        return self.score() - was

    # -------------------------------------------------------------- balls
    def balls(self):
        return self.api._balls_in_play(self.game)

    def spare(self):
        """The balls that wait in the trough; -1 when the game does not say."""
        t = getattr(self.game, "trough", None)
        n = getattr(t, "num_balls", None)
        try:
            return int(n() if callable(n) else n)
        except Exception:
            return -1

    def can_add(self):
        t = getattr(self.game, "trough", None)
        return self.balls() >= 0 and (any(hasattr(t, n) for n in ("add_balls", "autolaunch", "launch_balls")) or hasattr(
            getattr(self.game, "utilities_mode", None), "launchBallIntoPlay"))

    def add_ball(self):
        self.rt.pad_add_balls(ME, 1)
        self.rt.pad_ball_save(ME, ADD_SAVE, balls=2)

    # -------------------------------------------------------------- the ball save
    def can_save(self):
        g = self.game
        return self.api._timed_trough(getattr(g, "trough", None)) or hasattr(g, "enable_ball_saver") or hasattr(
            getattr(g, "ball_save", None), "start")

    def save_left(self):
        """Seconds of ball save left, 0 when it is off, None when it is on and the game does not say how long."""
        g = self.game
        try:
            if self.api._timed_trough(getattr(g, "trough", None)):
                return float(g.trough.ball_save_time_remaining or 0)
            bs = g.ball_save
            on = bs.is_active() if callable(bs.is_active) else bs.is_active
            if not on:
                return 0
            left = getattr(bs, "time_remaining", None)
            return None if left is None else max(0.0, float(left()))
        except Exception:
            return 0

    def save(self):
        left = self.save_left()
        self.rt.pad_ball_save(ME, max(SAVE_SECS, int((left or 0) + 0.999)))
        return self.save_left() != 0

    # -------------------------------------------------------------- the extra ball
    def _setting(self, group, name):
        return self.game.user_settings[group][name]

    def extra_way(self):
        """The game's own extra ball, as a call, when it would give one now: past the operator's limit every one of these
        gives points in its place, or has none."""
        g = self.game
        try:
            if hasattr(g, "award_extra_ball") and hasattr(g, "is_extra_ball_collectable"):      # ApiLib
                return g.award_extra_ball if g.is_extra_ball_collectable() else None
            if callable(getattr(g, "extra_ball", None)):                                        # Houdini
                most = self.api.to_int(str(self._setting("Standard", "Max Number of Extra Balls")), 0)
                return (lambda: g.extra_ball(True)) if int(g.getPlayerState("extra_balls") or 0) < most else None
            b = getattr(g, "base", None)
            if hasattr(b, "award_extra_ball"):                                                  # Rick and Morty
                most = self._setting("Machine (Standard)", "Extra Ball Limit")
                if most == "OFF" or not int(g.getPlayerState("extra_balls_earned") or 0) < int(most):
                    return None
                return lambda: b.award_extra_ball("pad_chat", False, False)
            u = getattr(g, "utilities_mode", None)
            if hasattr(u, "awardExtraBall"):                                                    # Alice Cooper: no limit
                return lambda: u.awardExtraBall(1)
            for m in list(g.modes):
                if hasattr(m, "collect_extraball"):                                             # Legends of Valhalla
                    most = int(self._setting("Standard", "Maximum Extra Balls"))
                    have = int(g.getPlayerState("extra_balls_earned") or 0) + int(g.getPlayerState("extra_balls_pending") or 0)
                    return m.collect_extraball if have < most and not getattr(m, "challenge_active_EOB", False) else None
        except Exception:
            pass
        return None

    def extra(self):
        go = self.extra_way()
        if go is None:
            return False
        was = self.api._extra_balls(self.game)
        go()
        return self.api._extra_balls(self.game) > was

    # -------------------------------------------------------------- what the chat can vote for
    def effects(self):
        """[(what the app asks for, the call that says whether this game can do it now)]."""
        return (("award points", lambda: True), ("award save", self.can_save), ("award ball", self.can_add),
                ("award extra", lambda: self.extra_way() is not None), ("handicap points", lambda: True),
                ("handicap flippers", lambda: self.flips.can), ("handicap lights", lambda: self.dark.can))


class Flips(object):
    """Crossed flippers.  The board fires a flipper by itself when its button closes, by the rules the game's own
    enable_flippers() writes from the two buttons' switch numbers.  Crossed, the game writes the same rules with the two
    lower buttons' numbers exchanged; an upper flipper stays on its button.  So every word on power, hold and pulse is
    the game's own."""
    BUTTONS = ("flipperLwL", "flipperLwR")
    CALLS = ("enable_flippers",)

    def __init__(self, ops, game, log):
        self.ops, self.game, self.log = ops, game, log
        self.on = self.deep = False
        self.last = None                # the last enable_flippers of the game's: (on, args, words)
        self.can = False
        self.calls = {}

    def host(self):
        return self.game

    def install(self):
        try:
            a, b = [self.game.switches[n] for n in self.BUTTONS]
            if a.number == b.number or getattr(a, "type", None) != getattr(b, "type", None):
                return                  # one closes as the other opens: the exchanged rule would hold a flipper up
            h = self.host()
            for n in self.CALLS:
                self.calls[n] = getattr(h, n)
                setattr(h, n, self._wrap(n, self.calls[n]))
            self.pair, self.can = (a, b), True
        except Exception:
            self.log("chat: this game's flipper buttons cannot be exchanged: %s" % traceback.format_exc())

    def _wrap(self, name, fn):
        def run(*a, **k):
            if name == "enable_flippers":
                self.last = (bool(k["enable"] if "enable" in k else a[0] if a else False), a, k)
            if not self.on or self.deep or self.theirs():
                return fn(*a, **k)
            x, y = self.pair
            self.deep = True
            x.number, y.number = y.number, x.number
            try:
                return fn(*a, **k)
            finally:
                x.number, y.number = y.number, x.number
                self.deep = False
        return run

    def theirs(self):
        """The game plays with the flipper buttons itself just now (Houdini's Strait Jacket crosses them)."""
        try:
            return any(hasattr(m, "reverse_flippers") for m in list(self.game.modes))
        except Exception:
            return False

    def up(self):
        return self.last is not None and self.last[0]

    def again(self):
        """The game's own rules, written anew."""
        _on, a, k = self.last
        off = ((False,) + a[1:], k) if a else (a, dict(k, enable=False))
        h = self.host()
        h.enable_flippers(*off[0], **off[1])
        h.enable_flippers(*a, **k)

    def cross(self, on):
        if on == self.on:
            return
        self.on = on
        if self.up() and not self.theirs():
            self.again()


class Dark(object):
    """Lights out.  The game goes on writing its lights; while it is dark each is only told what it would have shown, and
    is given that as the light comes back.  All of them go through its LED class, and so do ours."""
    WRITES = ("color", "fade_to_color", "color_with_fade", "enable", "disable")

    def __init__(self, api, game, log):
        self.api, self.game, self.log = api, game, log
        self.on, self.deep = False, 0
        self.asked = {}                 # id(led) -> the last write kept from it
        self.leds, self.can = [], False

    def install(self):
        try:
            for x in self.api._items(getattr(self.game, "leds", None)):
                if isinstance(getattr(x, "current_color", None), list) and hasattr(x, "color"):
                    self.leds.append(x)
            for cls in set(type(x) for x in self.leds):
                for n in self.WRITES:
                    fn = getattr(cls, n, None)
                    if fn is not None:
                        setattr(cls, n, self._wrap(n, getattr(fn, "__func__", fn)))
            self.can = bool(self.leds)
        except Exception:
            self.log("chat: this game's lights cannot be put out: %s" % traceback.format_exc())

    def _wrap(self, name, fn):
        def run(led, *a, **k):
            if not self.on or self.deep:
                return fn(led, *a, **k)
            self.asked[id(led)] = (led, name, a, k)
            try:                        # what the game reads back
                n = len(led.current_color)
                c = {"enable": [255] * n, "disable": [0] * n}.get(name) or list(k.get("color", a[0] if a else ()))[-n:]
                if len(c) == n:
                    led.current_color = c
            except Exception:
                pass
            return None
        return run

    def out(self, on):
        if on == self.on:
            return
        if on:
            self.asked, self.was = {}, [(x, list(x.current_color)) for x in self.leds]
            self.deep += 1
            try:
                for x, c in self.was:
                    x.color([0] * len(c))
                    x.current_color = list(c)
            finally:
                self.deep -= 1
            self.on = True
            return
        self.on = False
        depth = self.api.ACCESS
        for x, c in self.was:
            if id(x) in self.asked:
                continue
            depth["depth"] += 1         # as it was shown: already in the colours of the color-blind choice
            try:
                x.color(c)
            finally:
                depth["depth"] -= 1
        for led, name, a, k in list(self.asked.values()):
            getattr(led, name)(*a, **k)
        self.asked, self.was = {}, []


# ============================================================================ the panel
def rows_of(view, now):
    """The panel, told to *view*.canvas: its rectangles and words on the 1360 x 768 screen, from its own corner."""
    c, o, a = view.canvas, view.o, view.a
    if o["state"] == "open":
        n = len(o["opts"])
        h, total = 54 + PROW * n + 44, float(max(1, o["votes"]))
        c.rect(0, 0, PW, h, BOX, 0.86 * a)
        c.rect(0, 0, PW, 5, ACCENT, a)
        c.text("CHAT VOTE", 16, 31, 34, WHITE, 300, "left")
        c.text("%d" % view.left(now), PW - 16, 31, 34, GOLD, 90, "right")
        y = 54
        for i, (name, votes) in enumerate(o["opts"]):
            c.rect(12, y, PW - 24, 48, ROW, 0.9 * a)
            if view.bar[i] > 0.005:
                c.rect(12, y, (PW - 24) * view.bar[i], 48, ACCENT, 0.85 * a)
            c.text("%d" % (i + 1), 26, y + 24, 30, GOLD, 26, "left")
            c.text(name, 58, y + 24, 28, WHITE, 290, "left")
            c.text("%d" % votes, PW - 26, y + 24, 30, WHITE, 60, "right")
            y += PROW
        c.text("TYPE THE NUMBER IN CHAT", PW / 2, y + 20, 24, SOFT, PW - 32, "middle")
        return
    won = o["state"] == "won"
    c.rect(0, 0, PW, 150, BOX, 0.86 * a)
    c.rect(0, 0, PW, 5, 0x808080 if view.bad else GOLD if won else ACCENT, a)
    c.text("CHAT CHOSE" if won else "CHAT VOTE", PW / 2, 30, 30, SOFT, PW - 32, "middle")
    if not won:
        c.text("NOBODY VOTED", PW / 2, 88, 40, WHITE, PW - 32, "middle")
        return
    c.text(o["name"], PW / 2, 78, 48, WHITE, PW - 32, "middle")
    c.text(foot_of(o, view.bad), PW / 2, 126, 26, AMBER if view.bad else SOFT, PW - 32, "middle")


def foot_of(o, bad):
    if bad:
        return "NOT THIS TIME"
    n = o["opts"][o["win"] - 1][1] if 0 < o["win"] <= len(o["opts"]) else 0
    return "%d OF %d VOTE%s" % (n, o["votes"], "" if o["votes"] == 1 else "S")


class Glass(object):
    """The panel as one layer over the game's screen, drawn with the game's own letters."""

    def __init__(self, rt, game, api, log):
        self.rt, self.game, self.api, self.log = rt, game, api, log
        self.layer = None
        self.sizes = {}
        self.size = None

    def scale(self):
        if self.size is None:
            self.size = self.api._display_size(self.game)
        return min(self.size[0] / DESIGN[0], self.size[1] / DESIGN[1])

    def draw(self, view, now):
        """Put *view* on the screen (None: nothing)."""
        if view is None:
            if self.layer is not None:
                self.layer = None
                self.rt.pad_draw()
            return
        k = self.k = self.scale()
        self.a = view.a
        dmd = self.api.AV.dmd_of(self.game)
        self.frame = dmd.Frame(int(PW * k), int(PMOST * k))
        self.font = self.api._font(self.game, "")
        view.canvas = self
        rows_of(view, now)
        x, y = int(self.size[0] - (DESIGN[0] - PX) * k + (1 - view.a) * PSLIDE * k), int(PY * k)
        # an apiav game sends a layer to its player as it is set: there each picture is a layer of its own
        fresh = self.layer is None or self.api.AV.on(self.game) is not None
        if fresh:
            self.layer = dmd.FrameLayer(opaque=False, frame=self.frame)
        else:
            self.layer.frame = self.frame
        self.layer.set_target_position(x, y)
        if fresh:
            self.rt.pad_draw()

    def rect(self, x, y, w, h, c, alpha):
        k = self.k
        self.frame.fill_rect(int(x * k), int(y * k), max(1, int(w * k)), max(1, int(h * k)), rgb(c) + (int(255 * alpha),))

    def text(self, s, x, cy, size, c, most, side):
        s, k = text_of(s), self.k
        if str is bytes:
            s = s.encode("utf-8")
        key = (s, size, most)
        if key not in self.sizes:
            if len(self.sizes) > 400:
                self.sizes.clear()
            self.sizes[key] = self.api._fit(self.font, s, int(most * k), int(size * k), int(size * 1.25 * k))
        pt, (w, h) = self.sizes[key]
        x = x * k - (0 if side == "left" else w if side == "right" else w / 2)
        self.font.draw(self.frame, s, int(x), int(cy * k - h / 2), mixed(c, BOX, self.a), None, font_size=pt)


class Lines(object):
    """Alice Cooper: its player shows words only, with no box to draw and no fade, so the vote is lines of text.  They
    are sent again each second, as the game takes every text off its screen when a mode of its own starts.  Each time
    under new names: the player takes a text off at the end of its picture, so one sent anew under its old name in the
    same picture would stay up for good.  On the left, under the score: the game's own cards come up on the right."""
    X, Y, STEP, SIZE = 118, 70, 24, 6

    def __init__(self, tcp, api, log):
        self.tcp, self.api, self.log = tcp, api, log
        self.shown, self.sent, self.layer = [], 0.0, None
        self.names, self.turn = [], 0

    def lines(self, view, now):
        o = view.o
        if o["state"] == "open":
            return [("CHAT VOTE - %d" % view.left(now), GOLD)] + [
                ("%d: %s (%d)" % (i + 1, name, n), WHITE) for i, (name, n) in enumerate(o["opts"])] + [
                ("TYPE THE NUMBER IN CHAT", SOFT)]
        if o["state"] == "won":
            return [("CHAT CHOSE", SOFT), (o["name"], WHITE), (foot_of(o, view.bad), AMBER if view.bad else SOFT)]
        return [("CHAT VOTE", SOFT), ("NOBODY VOTED", WHITE)]

    def draw(self, view, now):
        want = [] if view is None or view.going else self.lines(view, now)
        if want == self.shown and (not want or now - self.sent < self.api.UNITY_REFRESH):
            return
        a = self.api
        for n in self.names:
            self.tcp.remove_text(n)
        self.turn = (self.turn + 1) % 1000
        self.names = ["pad_chat%d_%d%s" % (self.turn, i, b) for i in range(len(want)) for b in ("_b", "")]
        for i, (s, c) in enumerate(want):
            s = text_of(s, 60)
            if str is bytes:
                s = s.encode("utf-8")
            s = s.replace("'", "").replace("\\", "")            # the message is a quoted dict
            y, size = self.Y + i * self.STEP, min(self.SIZE, a.unity_fit(s, 2 * self.X - 12, 24))
            r, g, b = [v / 255.0 for v in rgb(c)]
            self.tcp.append_text(self.names[2 * i], self.X + 2, y + 2, a.UNITY_DEPTH + 1, s, size, 0, 0, 0,
                                 justify="center", layer=a.UNITY_LAYER)
            self.tcp.append_text(self.names[2 * i + 1], self.X, y, a.UNITY_DEPTH, s, size, r, g, b, justify="center",
                                 layer=a.UNITY_LAYER)
        self.shown, self.sent = want, now


class View(object):
    """What the panel shows: the last answer with a vote in it, its bars and how far it has faded in."""

    def __init__(self):
        self.o = {"id": 0, "state": "none", "votes": 0, "opts": [], "win": 0, "name": ""}
        self.a, self.bar, self.up, self.at, self.bad, self.going, self.canvas = 0.0, [], False, 0.0, False, False, None
        self.key = None

    def take(self, o, now):
        up = bool(o["opts"]) and o["state"] in SHOWN
        if up:
            if o["id"] != self.o["id"] or len(self.bar) != len(o["opts"]):
                self.bar = [0.0] * len(o["opts"])
            self.o, self.at = o, now
        self.up = up

    def left(self, now):
        return max(0, int(self.o["left"] - (now - self.at) + 0.999)) if self.o["state"] == "open" else 0

    def step(self, dt, now, bad):
        """Move the fade and the bars -> (whether it is on the screen, whether it changed)."""
        self.bad, self.going = bad, not self.up
        d, moved = dt / FADE, False
        a = min(1.0, self.a + d) if self.up else max(0.0, self.a - d)
        if a != self.a:
            self.a, moved = a, True
        total = float(max(1, self.o["votes"]))
        for i, (_name, n) in enumerate(self.o["opts"]):
            to = n / total
            if self.bar[i] != to:
                self.bar[i] = min(to, self.bar[i] + d) if to > self.bar[i] else max(to, self.bar[i] - d)
                moved = True
        key = (self.o["id"], self.o["state"], self.o["votes"], tuple(n for _x, n in self.o["opts"]), self.left(now), bad)
        if key != self.key:
            self.key, moved = key, True
        return self.a > 0, moved


# ============================================================================ the asking and the doing
class Chat(object):
    def __init__(self, fd, rt, ops, glass, api, log):
        import threading
        self.fd, self.rt, self.ops, self.glass, self.api, self.log = fd, rt, ops, glass, api, log
        self.lock = threading.Condition()
        self.asks, self.got = [], []            # to post, and what came back: [(this game's number, ...)]
        self.told = False                       # the app's answer to a live event had "chat":1
        self.posting = False
        self.on = self.in_game = self.want = False
        self.game_no = self.tries = self.player = self.ball = 0
        self.next = self.tick_at = self.drawn = 0.0
        self.undrawn = False
        self.said = (0, "")
        self.did = self.done = 0
        self.act, self.ok, self.why = None, False, ""
        self.try_at = self.until = 0.0
        self.adding = None                      # an added ball on its way: (the balls in play before it, when it is given up)
        self.back = {}                          # "lights" / "flippers" -> when it is given back
        self.view = View()
        th = threading.Thread(target=self._run, name="pad-chat")
        th.daemon = True
        th.start()

    # -------------------------------------------------------------- the feed's thread
    def answered(self, st, got):
        """The answer to a live event: "chat":1 in it means the app has votes on."""
        if st == 200 and got and b'"chat"' in got:
            try:
                doc = json.loads(got.decode("utf-8"))
                if isinstance(doc, dict) and doc.get("chat"):
                    self.told = True
            except ValueError:
                pass

    # -------------------------------------------------------------- the asking's thread
    def _run(self):
        while True:
            with self.lock:
                while not self.asks:
                    self.lock.wait()
                n, body = self.asks.pop(0)
                self.posting = True
            try:
                st, why, got = self.api.http_ask(self.fd.host, self.fd.port, "POST", "/chat", body, 1.5, "", 6000)
            except Exception as e:                          # noqa: BLE001 - counted as no answer
                st, why, got = 0, e.__class__.__name__, b""
            with self.lock:
                self.posting = False
                self.got.append((n, st, why, got))

    # -------------------------------------------------------------- the game's thread
    def event(self, what):
        """game_start, ball_start, ball_end, game_end: from PadRuntime.pad_feed."""
        if what == "game_start":
            self.in_game, self.game_no, self.next, self.ball = True, self.game_no + 1, 0.0, 0
        elif what == "ball_start":
            self.ball += 1
        elif what == "ball_end":
            self.give("the ball ended")
        elif what == "game_end":
            self.end()

    def end(self):
        if not self.in_game:
            return
        self.in_game = False
        self.give("the game ended")
        if self.on:                                 # nothing more is asked until the next game
            with self.lock:
                self.asks = [(self.game_no, self.body(True))]
                self.lock.notify()
        self.act, self.done, self.adding = None, 0, None
        self.view.up, self.view.a = False, 0.0
        self.draw(None, time.time())

    def body(self, over=False):
        ops, api = self.ops, self.api
        doc = {"game": text_of(self.fd.title, 80), "player": api._player_index(ops.game) + 1, "ball": self.ball,
               "in_play": 0 if over else 1, "busy": 1 if self.act or self.running() else 0}
        if over:
            doc["over"] = 1
        elif ops.score() < 100:
            doc["zero"] = 1                         # 10% of it is nothing
        if self.done:
            doc["done"] = {"id": self.done, "ok": 1 if self.ok else 0, "why": self.why}
        if self.want and not over:
            doc["can"] = self.can()
        return json.dumps(doc, separators=(",", ":")).encode("utf-8")

    def running(self):
        return any(m["running"] or m.get("pending") for m in self.rt.pad_modes)

    def can(self):
        """What this very game can do now: the modes made for it, then the effects it has a call for."""
        out = []
        for i, m in enumerate(self.rt.pad_modes):
            if not m.get("all") and not self.rt.pad_blocked(m, busy=False):
                out.append(["mode %d" % i, text_of(m["name"])])
        for act, has in self.ops.effects():
            try:
                if has():
                    out.append([act, ""])
            except Exception:
                self.log("chat: %s: %s" % (act, traceback.format_exc()))
        return out[:CAN_MAX]

    def tick(self):
        now = time.time()
        dt, self.tick_at = min(1.0, max(0.0, now - self.tick_at)), now
        if self.told:
            self.told = False
            if not self.on:
                self.on = self.want = True
                self.tries, self.next = 0, 0.0
                self.log("chat: the app has votes on")
        if not self.on and self.view.a <= 0 and not self.back and not self.act:
            return
        with self.lock:
            got, self.got = self.got, []
            idle = not self.asks and not self.posting
        for n, st, why, data in got:
            self.answer(n, st, why, data, now)
        if self.back:
            up = self.api._player_index(self.ops.game)
            if up != self.player:
                self.give("the next player is up")
            for k in [k for k, t in self.back.items() if now >= t]:
                self.give("its %d seconds are over" % LAST, k)
        if self.act and now >= self.try_at:
            self.try_at = now + TRY
            self.turn(now)
        if self.on and self.in_game and idle and not got and now >= self.next:
            self.next = now + POLL
            body = self.body()
            with self.lock:
                self.asks.append((self.game_no, body))
                self.lock.notify()
        shown, moved = self.view.step(dt, now, self.bad())
        if shown and (moved and now - self.drawn >= REDRAW or isinstance(self.glass, Lines)):
            self.draw(self.view, now)
        elif shown and moved:
            self.view.key = None                    # not drawn: the next tick is a change again
        elif not shown and self.glass.layer is not None or isinstance(self.glass, Lines) and self.glass.shown and not shown:
            self.draw(None, now)

    def bad(self):
        o = self.view.o
        return o["state"] == "won" and self.did == o["id"] and self.act is None and not self.ok

    def draw(self, view, now):
        self.drawn = now
        try:
            self.glass.draw(view, now)
        except Exception:
            if not self.undrawn:                    # once: it is tried again with each answer
                self.log("chat: the vote could not be drawn: %s" % traceback.format_exc())
            self.undrawn = True
            self.view.up, self.view.a, self.glass.layer = False, 0.0, None

    def answer(self, n, st, why, data, now):
        o = None
        if st == 200:
            try:
                o = clean(json.loads(data.decode("utf-8")))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                why = "an answer it could not read"
        if n != self.game_no or not self.in_game:
            return                                  # what a game before this one had asked
        if o is None:
            self.tries += 1
            if self.tries >= 5:
                self.log("chat: the app is not there (%s) - no votes until it answers a live event again" % why)
                self.on = self.view.up = False
            return
        self.tries = 0
        if o["state"] == "off":
            self.log("chat: votes are off")
            self.on = self.view.up = False
            return
        if (o["id"], o["state"]) != self.said:
            self.said = o["id"], o["state"]
            if o["state"] == "open":
                self.log("chat: vote %d is open, %d choices, %d s" % (o["id"], len(o["opts"]), o["left"]))
            elif o["state"] == "won":
                self.log('chat: vote %d - "%s" won with %d of %d' % (
                    o["id"], o["name"].encode("utf-8") if str is bytes else o["name"], o["opts"][o["win"] - 1][1], o["votes"]))
            elif o["state"] == "none":
                self.log("chat: vote %d - nobody voted" % o["id"])
        self.want = o["want"]
        if self.done and (not o["do"] or o["id"] != self.done):
            self.done = 0                           # the app has heard it
        if o["do"] and o["id"] and o["id"] != self.did:
            self.did, self.done, self.act, self.why, self.ok = o["id"], 0, o["do"], "", False
            self.try_at, self.until, self.adding = now, now + WAIT, None
        self.view.take(o, now)

    # -------------------------------------------------------------- doing what won
    def turn(self, now):
        """One try at what won.  Each is done once: it answers None until it is done or can never be."""
        act, self.why = self.act, ""
        try:
            ok = self.do(act, now)
        except Exception:
            self.log("chat: %s: %s" % (act, traceback.format_exc()))
            ok, self.why = False, "the machine could not do it"
        if ok is None and (now < self.until or self.adding):
            return
        self.act, self.adding, self.ok, self.done, self.next = None, None, bool(ok), self.did, 0.0
        if ok:
            self.why = ""
        self.log("chat: %s done" % act if ok else "chat: %s not done - %s" % (act, self.why))

    def wait(self, why):
        self.why = why

    def do(self, act, now):
        rt, ops = self.rt, self.ops
        g = ops.game
        if self.adding:
            was, till = self.adding
            if ops.balls() > was:
                return True
            self.why = "the game refused another ball"
            return None if now < till else self.finish_adding()
        if getattr(g, "game_tilted", False):
            return self.wait("the ball was tilted")
        if not self.in_game or not rt.pad_playing():
            return self.wait("the game was between balls")
        kind, _s, what = act.partition(" ")
        if kind == "mode":
            i = int(what) if what.isdigit() else -1
            if not 0 <= i < len(rt.pad_modes):
                self.why = "the machine did not know it"
                return False
            m = rt.pad_modes[i]
            if self.running() or rt.blocks.menu is not None or rt.pad_video is not None:
                return self.wait("another mode was still running")
            if rt.pad_blocked(m):
                return self.wait("the mode could not start just now")
            rt.pad_earned(m, "chat voted for it", picked=True)
            if not (m["running"] or m.get("pending") or m.get("ran_ball")):
                self.why = "the mode did not start"
                return False
            self.log("chat: the vote's mode started")
            return True
        if act not in [a for a, _has in ops.effects()]:
            self.why = "the machine did not know it"
            return False
        if act == "award points":
            self.why = "the game did not take the points"
            return ops.add(max(100000, ops.score() // 10) // 10 * 10) > 0
        if act == "handicap points":
            n = ops.score() // 100 * 10
            if n <= 0:
                self.why = "there was no score to take from"
                return False
            self.why = "the game did not take the points"
            return ops.add(-n) < 0
        if rt.pad_video is not None or rt.blocks.menu is not None:      # it has the ball and the buttons
            return self.wait("another mode was still running")
        if act == "award save":
            self.why = "the game refused the ball save"
            return ops.can_save() and ops.save()
        if act == "award extra":
            self.why = "the game refused the extra ball"
            return ops.extra()
        if act == "award ball":
            if not ops.can_add():
                self.why = "the game refused another ball"
                return False
            if ops.balls() < 1:
                return self.wait("no ball was in play")
            if ops.spare() == 0:
                return self.wait("no ball was left to add")
            self.adding = ops.balls(), max(self.until, now + ADD_WAIT)     # a game waits for its shooter lane
            ops.add_ball()
            return None
        if act == "handicap lights":
            if not ops.dark.can or ops.dark.on:
                return self.wait("the lights were not free")
            ops.dark.out(True)
            self.lend("lights", now)
            return True
        if not ops.flips.can or ops.flips.on or ops.flips.theirs() or not ops.flips.up():
            return self.wait("the flippers were not free")
        ops.flips.cross(True)
        self.lend("flippers", now)
        return True

    def finish_adding(self):
        self.adding = None
        return False

    def lend(self, what, now):
        self.back[what], self.player = now + LAST, self.api._player_index(self.ops.game)

    def give(self, why, only=None):
        """The lights and the flippers are the game's again."""
        for k in [k for k in list(self.back) if only in (None, k)]:
            del self.back[k]
            try:
                self.ops.dark.out(False) if k == "lights" else self.ops.flips.cross(False)
                self.log("chat: the %s are the game's again (%s)" % (k, why))
            except Exception:
                self.log("chat: the %s: %s" % (k, traceback.format_exc()))


def clean(d):
    """The app's answer, each field the kind it should be."""
    opts = [(text_of(x[0], 40), max(0, int(x[1]))) for x in (d.get("opts") or [])[:4]]
    o = {"id": int(d.get("id") or 0), "state": str(d.get("state") or "idle"), "left": int(d.get("left") or 0),
         "votes": int(d.get("votes") or 0), "opts": opts, "win": int(d.get("win") or 0), "do": str(d.get("do") or ""),
         "want": bool(d.get("want")), "name": u""}
    if o["state"] == "won" and not 0 < o["win"] <= len(opts):
        o["state"] = "idle"
    if o["state"] == "won":
        o["name"] = opts[o["win"] - 1][0]
    return o


def join(rt, game, fd, names, log, ops=None, glass=None):
    """The chat for the runtime *rt* whose live score feed is *fd*; None without a live feed.  *names*: padmodes_proc's
    globals.  *ops*, *glass*: another framework's own (padmodes_dp.py)."""
    if fd is None or not fd.live:
        return None
    api = Api(names)
    ops = (ops or Ops)(rt, game, api, log)
    ops.flips.install()
    ops.dark.install()
    tcp = api.unity_client(game)
    c = Chat(fd, rt, ops, Lines(tcp, api, log) if tcp is not None else (glass or Glass)(rt, game, api, log), api, log)
    log("chat: ready - %d mode(s) of ours, %s%s" % (len(rt.pad_modes), "flippers" if ops.flips.can else "no flippers",
                                                   ", %d lights" % len(ops.dark.leds) if ops.dark.can else ", no lights"))
    return c
