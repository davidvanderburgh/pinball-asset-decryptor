#!/usr/bin/env python3
"""modebot_core.py - the part of the bot that plays a Blocks mode which every emulator shares (PAD-2554, PAD-2579).

The app decides what to shoot (pinball_decryptor/core/mode_bot.py); a helper beside the game does it. Spike 2's
(spike2_emu/modebot.py) flies a ball along the title's own paths. The other rigs have no paths: their board keeps the
balls by itself, and a ball that left the shooter lane is in play until it is drained. There :class:`Bot` takes the
ball as resting on a flipper whenever nothing flies, and a shot is its switch, made after the time a ball takes to get
there. Everything goes by the GAME's seconds, so a shot takes the game as long at 4x as at 1x.

One command a line on stdin:

    can {"Left ramp": [3], ...}   which of these shots can be hit here: {"can": {"Left ramp": "3", ...}}. A list of
                                  names instead asks the rig for their switches. A rig that has its game's
                                  playfield picture adds "field": {"size": [w, h], "at": {shot: [x, y]}, "art": URL}
    speed K                       the game at K times normal (a rig that cannot stays at 1x)
    play 0|1                      keep a game going (1), or only do what is asked
    shoot NAME / soft / drain     a shot of the mode; one that hits nothing; the ball is lost
    start SLUG / stop SLUG        the mode's own triggers
    battle JSON / battle stop     plays the Split Flipper Battle, both players (battlebot_core.py)
    quit

One JSON object a line on stdout: {"ready": GAME, "t": S}; {"ball": "rest"|"play"|"none", "t": S} on a change;
{"done": "shoot", "shot": NAME, "ball": ...} or {"error": TEXT, "do": COMMAND}; {"log": [MS, TITLE, TEXT]} for each
start, end and refusal in the mode log; {"game": N} each time Start is pressed; {"now": S} twice a second.

The log is the one every runtime writes in a run that is watched: ``<ms> [<mode>] START (..)`` (the mode by its title
on Spike 2 and 3, by the name of its watch file elsewhere),
``END (<why>): total <points>``, ``not started: <why>`` and ``<ms> [mode] game: in_game 0 -> 1``.
"""
import base64
import io
import json
import os
import queue
import random
import re
import signal
import sys
import threading
import time

ART_HIGH, ART_BYTES = 800, 250000   # the picture sent to the app is one line: no higher, and no bigger, than this
LOG_RE = re.compile(r"^\s*(\d+) \[(.*?)\] ((?:START|END|not started).*)$")
GAME_RE = re.compile(r"^\s*\d+ \[mode\] game: in_game (?:\d+ -> )?(\d+)")
SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$")
BOOT_S = 60.0                   # real seconds: a game that is still coming up gets its board
BEAT_S = 0.4                    # real seconds between two {"now": ...}
LOG_EVERY_S = 0.1               # real seconds between looks at the mode log
FLY_S = (0.6, 1.1)              # game: from the flip to the shot's switch
BACK_S = (0.8, 1.4)             # game: from the switch back to a flipper
SOFT_S = (0.9, 1.6)             # game: a shot that hits nothing
HOLD_S = 0.12                   # game: a ball on a switch
HOLD_REAL_S = 0.06              # and no shorter than this, however fast the game runs: it has to see it
PLUNGE_S = (1.0, 1.8)           # game: a ball waits in the lane
LANE_REAL_S = 1.5               # and real: a busy game looks at its switches twice a second, and never counts a ball it saw arrive and leave at once
SETTLE_S = 1.2                  # game: from the plunge to a flipper
DRAIN_S = 8.0                   # game: a drain the board did not do is over
FIRST_GAME_S = 2.0              # game: no ball anywhere for this long at the beginning: a game is started
OVER_S = 20.0                   # game: a game that was on is over when it says so for this long (Guns N' Roses says it between balls)
ENTER_S, ENTER_REAL_S = 4.0, 0.8    # game and real: Start again and again, through the initials of a high score
START_AGAIN_S = 20.0            # game: Start did nothing (the attract show still loading): pressed again
NO_BALL_S = 25.0                # game: a game is on by the log, and no ball came
WAKE_S = 6.0                    # game: a ball is waited for: the title's own button (a select screen) again

#: how often the game went round in the last minute of its clock (PAD-2664): 60 a second when it keeps up
LOOPS_RE = re.compile(r"\s*\d+ \[pad\] frames: the game built \d+ of (\d+) ")


def picture(path, at, box=None):
    """What :meth:`Rig.field` answers: the picture in the file *path* with the places *at* = ``{shot: (x, y)}`` on it, in its
    own pixels or, with *box* = [x, y, w, h], in those of a drawing the picture fills that part of. None without a file."""
    if not path or not at or not os.path.isfile(path):
        return None
    from PIL import Image
    with Image.open(path) as im:
        w0, h0 = im.size
        k = min(1.0, ART_HIGH / float(h0))
        w, h = max(1, int(round(w0 * k))), max(1, int(round(h0 * k)))
        rgba = im.convert("RGBA").resize((w, h))
    flat = Image.new("RGB", (w, h), (24, 26, 30))
    flat.paste(rgba, mask=rgba.getchannel("A"))
    for quality in (82, 65, 45):
        out = io.BytesIO()
        flat.save(out, "JPEG", quality=quality)
        if len(out.getvalue()) <= ART_BYTES:
            break
    else:
        return None
    bx, by, bw, bh = box or (0, 0, w0, h0)
    return {"size": [w, h], "at": {n: [round((x - bx) * w / float(bw), 1), round((y - by) * h / float(bh), 1)]
                                   for n, (x, y) in at.items()},
            "art": "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")}


class LogTail:
    """The mode log's starts, ends and refusals from here on. ``on`` = is a game being played, by the last line that
    says so (None: none did yet). ``loops`` = what :data:`LOOPS_RE` last read, until it is taken."""

    def __init__(self, path):
        self.path, self.rest, self.at, self.on, self.loops = path, b"", 0, None, None
        self.lines()                            # what was there already only says whether a game is on

    def lines(self):
        try:
            with open(self.path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                if size < self.at:              # a new run's log
                    self.at, self.rest, self.on = 0, b"", None
                f.seek(self.at)
                data = f.read()
        except OSError:
            return []
        self.at += len(data)
        parts = (self.rest + data).split(b"\n")
        self.rest = parts.pop()
        out = []
        for raw in parts:
            text = raw.decode("utf-8", "replace").rstrip("\r")
            g = GAME_RE.match(text)
            if g:
                self.on = g.group(1) != "0"
            m = LOOPS_RE.match(text)
            if m:
                self.loops = int(m.group(1))
            m = LOG_RE.match(text)
            if m:
                out.append([int(m.group(1)), m.group(2), m.group(3)])
        return out


def read_commands(f, q):
    for line in f:
        q.put(line)
    q.put(None)


def serve(bot, commands, pump):
    """Until ``quit`` or the end of the commands. ``pump(s)`` lets time pass."""
    while True:
        try:
            while True:
                line = commands.get_nowait()
                if line is None or line.strip() == "quit":
                    return
                try:
                    bot.command(line)
                except (ValueError, KeyError, LookupError, OSError) as e:
                    bot.say({"error": str(e), "do": line.strip()})
        except queue.Empty:
            pass
        bot.tick()
        pump(0.01)


class Rig:
    """What a rig has to tell and do; the switches are its own numbers or names."""

    name = "game"
    serve_speed = None              # no faster than this while a ball is served, for a game that loses count of it then
    game_on = None                  # is a game being played, by the mode log (None: it has not said)

    def now(self):
        """The game's seconds, standing still while it is paused."""
        raise NotImplementedError

    def set_speed(self, k):
        """The game at k times normal; a rig that cannot does nothing."""

    def balls(self):
        """(balls in play, is one in the shooter lane), or None when the board does not say now."""
        raise NotImplementedError

    def switch(self, sw, on):
        raise NotImplementedError

    def find(self, name):
        """The switch a shot's name means, when the app does not say: a number or a name, or None."""
        return None

    def has(self, _sw):
        return True

    def field(self, _can):
        """``{"size", "at", "art"}``: the game's own playfield picture as a data: URL, and where the switches of
        ``{shot: [switch, ...]}`` are in its pixels; None without one."""
        return None

    def plunge(self):
        raise NotImplementedError

    def drain(self):
        raise NotImplementedError

    def start_game(self):
        """Coins and Start. It may wait: nothing else goes on then."""
        raise NotImplementedError

    def buttons(self):
        """{"left", "right", "action", "start"} -> switch, for the Split Flipper Battle; None: it has no battle."""

    def past_setup(self):
        """A setup page the game shows as it starts is left behind. It may wait."""

    def coin(self):
        """One coin (with ``buttons``)."""

    def enter(self):
        """A game is over and Start did not begin the next one: Start alone, for the letters of a high score."""

    def wake(self):
        """A ball is waited for: the button that gets the title on (a choice of player, a manual launch)."""

    def touch(self, name):
        """The trigger ``<slug>.start`` or ``<slug>.stop``."""
        raise NotImplementedError

    def close(self):
        """Lets go of everything."""


class Count:
    """The balls a machine has, told from its trough's and its lane's switches. A ball rolling from one switch to the
    next makes both for a moment: only a count that stays is believed."""

    STAYS_S = 1.0                   # real

    def __init__(self, n=0):
        self.n, self.more = n, None

    def out(self, home, real):
        """The balls that are not at home, with ``home`` of them there."""
        if home <= self.n:
            self.more = None
        elif not self.n:
            self.n = home
        elif self.more is None:
            self.more = real
        elif real - self.more >= self.STAYS_S:
            self.n, self.more = home, None
        return max(0, self.n - home)


class Bot:
    """``say(dict)`` tells the app. A shot in the air is ``doing``: [(when, what), ...] by the game's clock."""

    def __init__(self, rig, tail=None, say=None, rng=None, real=time.monotonic):
        self.r, self.tail, self.real = rig, tail, real
        self.say = say or (lambda _d: None)
        self.rng = rng or random.Random()
        self.can, self.playing = {}, False
        self.doing = None                       # {"op", "shot", "due": [(game s, fn)], "end": game s, "gone": bool}
        self.held = []                          # [(switch, game s, real s)] to let go of
        self.ball, self.games = None, 0
        self.speed = self.told = None           # what the app asked for, and what the game was told
        self.quiet = self.asked = self.woke = self.lane_due = self.entered = None
        self.was_on, self.off_at = False, None
        self.free_at = 0.0                      # a ball just launched is on its way until then
        self.had = (0, False)
        self._log_at = self._beat_at = -9.0
        self.battle = None              # PAD-2738: a battlebot_core.Battle while it plays one

    # ---- what is there
    def _on(self):
        return self.tail.on if self.tail is not None else None

    def _over(self, now):
        """Is no game on? One that was on may say so for a moment between two balls."""
        on = self._on()
        if on is not False:
            self.was_on, self.off_at = self.was_on or bool(on), None
            return False
        if self.off_at is None:
            self.off_at = now
        return not self.was_on or now - self.off_at >= OVER_S

    def _where(self, now):
        out, lane = self.had
        if self._on() is False:                 # what the boot moved is nobody's
            return "none"
        if out > 0:
            return "play" if self.doing is not None or now < self.free_at else "rest"
        return "play" if lane else "none"

    # ---- a command
    def command(self, line):
        op, _, arg = line.strip().partition(" ")
        arg = arg.strip()
        if op == "can":
            asked = json.loads(arg)
            self.can = {}
            for name in asked:
                sws = asked[name] if isinstance(asked, dict) else None
                if sws is None:
                    sw = self.r.find(name)
                    sws = [] if sw is None else [sw]
                sws = [s for s in (sws if isinstance(sws, list) else [sws]) if self.r.has(s)]
                if sws:
                    self.can[name] = sws
            told = {"can": {n: str(s[0]) for n, s in self.can.items()}}
            try:
                field = self.r.field(self.can)
            except Exception:                   # noqa: BLE001 - only a picture: the bot plays without it
                field = None
            self.say(dict(told, field=field) if field else told)
        elif op == "speed":
            self.speed, self.told = max(0.25, min(8.0, float(arg))), None
            self._pace()
        elif op == "play":
            self.playing = arg == "1"
        elif op == "battle":
            self._battle(arg)
        elif op in ("start", "stop"):
            if not SLUG_RE.match(arg):
                raise ValueError("not a mode's name: %r" % arg)
            self.r.touch("%s.%s" % (arg, op))
        elif op in ("shoot", "soft", "drain"):
            self._fly(op, arg)
        elif op:
            raise ValueError("unknown command %r" % op)

    def _battle(self, arg):
        """PAD-2738: the Split Flipper Battle, by battlebot_core.py, on a rig that says where its buttons are."""
        if arg.startswith("go ") and self.battle is not None:
            self.battle.go(arg[3:])
            return
        if self.battle is not None:
            self.battle.close()
            self.battle = None
        if arg == "stop":
            return
        buttons = self.r.buttons()
        if not buttons or self.tail is None:
            raise ValueError("the battle cannot be played by itself here")
        self.r.past_setup()
        import battlebot_core as B
        want = json.loads(arg)
        self.playing = False
        self.command("can " + json.dumps(sorted(want.get("shots") or {})))
        self.battle = B.Battle(B.SwitchField(self.r, self.can, buttons, self.r.coin, self.rng), B.Lines(self.tail.path),
                               want, self.can, self.say, self.rng)

    def _pace(self):
        """The speed the app asked for, but a ball on its way to the lane is served at the title's own."""
        k = self.speed
        if k is None:
            return
        if self.r.serve_speed and self._on() and (self.had[0] == 0 or self.had[1]):
            k = min(k, self.r.serve_speed)
        if k != self.told:
            self.told = k
            self.r.set_speed(k)

    def _fly(self, op, shot):
        now = self.r.now()
        if self.doing is not None:
            raise ValueError("the last shot is still in the air")
        if op == "shoot" and shot not in self.can:
            raise ValueError("%s cannot be hit here" % (shot or "nothing"))
        if op == "shoot" and "button" in shot.lower():
            self._press(self.can[shot][0], now)
            self.say({"done": op, "shot": shot, "ball": self._where(now), "t": round(now, 2)})
            return
        if self._where(now) != "rest":
            raise ValueError("no ball rests on a flipper")
        due = []
        if op == "shoot":
            at = now + self.rng.uniform(*FLY_S)
            sw = self.can[shot][0]
            due.append((at, lambda t: self._press(sw, t)))
            end = at + self.rng.uniform(*BACK_S)
        elif op == "soft":
            end = now + self.rng.uniform(*SOFT_S)
        else:
            at = now + self.rng.uniform(*FLY_S)
            due.append((at, lambda _t: self.r.drain()))
            end = at + DRAIN_S
        self.doing = {"op": op, "shot": shot, "due": due, "end": end, "had": self.had[0]}

    def _press(self, sw, now):
        self._let_go(now, sw)
        self.r.switch(sw, True)
        self.held.append((sw, now + HOLD_S, self.real() + HOLD_REAL_S))

    def _let_go(self, now, only=None, every=False):
        keep = []
        for sw, g, r in self.held:
            if every or sw == only or (only is None and now >= g and self.real() >= r):
                self.r.switch(sw, False)
            else:
                keep.append((sw, g, r))
        self.held = keep

    # ---- one look
    def tick(self):
        now, real = self.r.now(), self.real()
        self._let_go(now)
        self.r.game_on = self._on()
        got = self.r.balls()
        if got is not None:
            if got[0] > self.had[0]:            # just launched
                self.free_at = now + SETTLE_S
            self.had = (int(got[0]), bool(got[1]))
        self._air(now)
        if real - self._beat_at >= BEAT_S:
            self._beat_at = real
            self.say({"now": round(now, 2)})
        where = self._where(now)
        if where != self.ball:
            self.ball = where
            self.say({"ball": where, "t": round(now, 2)})
        self._pace()
        if self.playing:
            self._keep_going(now, where)
        if self.battle is not None:
            self.battle.tick()
        if self.tail is not None and real - self._log_at >= LOG_EVERY_S:
            self._log_at = real
            for row in self.tail.lines():
                self.say({"log": row})

    def _air(self, now):
        d = self.doing
        if d is None:
            return
        while d["due"] and now >= d["due"][0][0]:
            d["due"].pop(0)[1](now)
        if d["due"]:
            return
        gone = self.had[0] < d["had"]           # drained, or the shot's switch was a lock's
        if now >= d["end"] or (gone and d["op"] == "drain"):
            self.doing = None
            self.say({"done": d["op"], "shot": d["shot"], "ball": self._where(now), "t": round(now, 2)})

    def _keep_going(self, now, where):
        if not self.had[1]:
            self.lane_due = None
        elif self.lane_due is None:
            self.lane_due, self.lane_real = now + self.rng.uniform(*PLUNGE_S), time.monotonic() + LANE_REAL_S
        elif now >= self.lane_due and time.monotonic() >= self.lane_real:
            self.lane_due = None
            self.r.plunge()
        off = self._over(now)
        if off and self.had[0] > 0 and self.quiet is not None and now - self.quiet > FIRST_GAME_S:
            self.r.drain()                      # the game waits for every ball before it serves one
            self.quiet = now
        if where != "none":
            self.quiet = self.asked = self.woke = self.entered = None
            return
        if self.quiet is None:
            self.quiet = now
        # Start is a second player's while ball 1 is on: only pressed when no game is on, or no ball can be on its way
        if self._on() is False and not off:
            return
        wait = FIRST_GAME_S if off or not self.games else NO_BALL_S
        again = START_AGAIN_S if off else NO_BALL_S
        if not self._on() and now - self.quiet >= wait and (self.asked is None or now - self.asked >= again):
            self.games += 1
            self.say({"game": self.games})
            self.r.start_game()
            self.asked = self.woke = self.r.now()
            self.entered = (self.asked, self.real())
        elif off and self.was_on and self.entered and now - self.entered[0] >= ENTER_S and self.real() - self.entered[1] >= ENTER_REAL_S:
            self.entered = (now, self.real())
            self.r.enter()
        elif not off and now - self.quiet >= WAKE_S and (self.woke is None or now - self.woke >= WAKE_S):
            self.woke = now
            self.r.wake()


def main(make):
    """Runs a rig's helper. ``make(log)`` -> (the Rig, the mode log's path), or raises OSError / ValueError with what
    the app is to say."""
    out, sys.stdout = sys.stdout, sys.stderr            # only this file's lines belong on stdout
    lock = threading.Lock()

    def say(d):
        with lock:
            out.write(json.dumps(d) + "\n")
            out.flush()

    until = time.monotonic() + BOOT_S
    while True:
        try:
            rig, log = make()
            break
        except (OSError, KeyError) as e:                # its board, or the list of its switches, not there yet
            if time.monotonic() >= until:
                say({"fatal": "The game is not running." if isinstance(e, OSError) else str(e)})
                return 2
            time.sleep(0.5)
        except ValueError as e:
            say({"fatal": str(e)})
            return 2

    def over(*_a):
        raise SystemExit(0)
    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), over)
    q = queue.Queue()
    threading.Thread(target=read_commands, args=(sys.stdin, q), daemon=True).start()
    bot = Bot(rig, LogTail(log), say)
    try:
        say({"ready": rig.name, "routes": 0, "t": round(rig.now(), 2)})
        serve(bot, q, time.sleep)
    except BrokenPipeError:
        pass
    except OSError:
        say({"fatal": "The game on the emulator ended."})
    finally:
        try:
            if bot.battle is not None:
                bot.battle.close()
            bot._let_go(0.0, every=True)
        except OSError:
            pass
        rig.close()
    return 0
