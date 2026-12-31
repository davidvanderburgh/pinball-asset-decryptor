"""The bot at the game (PAD-2554): the plays of :mod:`.mode_bot`, flown by a maker's helper.

:class:`Hands` is that helper's process: commands a line on its stdin, one JSON object a line on its stdout (Spike 2's
is tools/spike2_emu/modebot.py, which says what each line is). :class:`Player` plays the mode the wanted number of
times with it. Everything is timed by the ``now`` the helper sends, the game's own seconds, so a game that runs at
4x, slowly or not at all for a moment is played the same.
"""
from __future__ import annotations

import json
import queue
import random
import re
import threading
import time

from . import mode_bot as MB
from . import shot_ways

SILENT_S = 45.0                 # real seconds without a line: the helper or the game hangs
READY_S = 150.0                 # real: the game boots its first screens
BALL_S = 150.0                  # game: a ball on a flipper, from anywhere (a game over and a new game between)
LOAD_S = 90.0                   # real: and the first one, whose game still loads: slowed down it would only load longer
LATE_S = 30.0                   # real: a ball that takes longer has a game that cannot keep up
BALL_REAL_S = 300.0             # and real: a big game loads for minutes, or sits in its attract show on a busy computer
START_S = 3.0                   # game: the mode's start is in the log, after asking
START_TRIES = 6
HEAR_REAL_S = 3.0               # and real: the log comes late from a busy computer, whose game's clock runs on
END_S = 10.0                    # game: its end, after asking for it
AIM_S = (0.5, 1.4)              # game: from the ball at rest to the flip
SEEN_S = 0.3                    # real: until what a shot did has been told
HOLD_S = MB.WAIT_MS / 1000.0
END_RE = re.compile(r"^END \((.*?)\): .*?total (-?\d+)")
START_RE = re.compile(r"^START \(")
NOT_RE = re.compile(r"^not started\b[^:]*: ?(.*)$")
PATH_MAX = 400                  # points of one flight's path: more than any real one has
_HANDS_ON = ("shot", "any_shot", "combo", "switch", "drop_hit", "var_changed")


class BotError(Exception):
    """Said to the user as it is."""


class Later(Exception):
    """This game has no ball yet, and another one is free to play this play."""


class Stopped(Exception):
    """Stop was pressed."""


def played_ids(program):
    """The blocks that run because of a shot (not those of a clock, and not an If, which runs to say no too)."""
    hats = [s.get("hat") or {} for s in program.get("scripts") or [] if isinstance(s, dict)]
    return {n for n, (path, b) in enumerate(MB.block_watch.block_ids(program))
            if b.get("op") != "if" and hats[int(path.split("/")[1])].get("kind") in _HANDS_ON}


def done_ids(program):
    """Those of :func:`played_ids` that do something. A rule's own line runs for every hit, also when its If says no, so
    it does not show that the shot counted (:func:`core.mode_bot.needed_shots` goes by the same blocks)."""
    paths = [path for path, _b in MB.block_watch.block_ids(program)]
    return {n for n in played_ids(program) if not paths[n].endswith("/hat")}


def _point(p):
    return isinstance(p, (list, tuple)) and len(p) == 2 and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e5 for v in p)


def path_of(d):
    """The way the ball rolled, off a "done" line; [] from a helper that does not say."""
    path = d.get("path") if isinstance(d, dict) else None
    return [list(p) for p in path[:PATH_MAX] if _point(p)] if isinstance(path, list) else []


def field_of(d):
    """``{"size": [w, h], "at": {shot: [x, y]}}`` off a "can" line, or None: the picture the paths are measured on.
    With ``art``, the picture itself (PAD-2679), it comes from a rig that knows where its switches are and rolls no ball:
    there are no paths then."""
    f = d.get("field")
    if not isinstance(f, dict) or not _point(f.get("size")) or min(f["size"]) <= 0:
        return None
    at = f.get("at")
    out = {"size": list(f["size"]), "at": {str(n): list(p) for n, p in at.items() if _point(p)} if isinstance(at, dict) else {}}
    if "art" in f:
        art = f["art"]
        if not isinstance(art, str) or len(art) > shot_ways.ART_MAX or not shot_ways.ART_RE.match(art):
            return None
        out["art"] = art
    return out


class Numbers:
    """The plays still to be played, handed out one at a time to the games that share them (PAD-2664). Every one handed
    out is played to its end: starting spare ones and keeping the first to finish would favour the short ones."""

    def __init__(self, wanted, had=()):
        self.lock = threading.Lock()
        self.left, self.out = [n for n in range(1, wanted + 1) if n not in had], set()
        self.free = -9.0                        # when a game with a ball on a flipper last found nothing to play

    def take(self, ready=False):
        """The next play's number; 0 while another game still plays the last ones, which may come back; None: all done."""
        with self.lock:
            if not self.left:
                if self.out and ready:
                    self.free = time.monotonic()
                return 0 if self.out else None
            self.out.add(self.left[0])
            return self.left.pop(0)

    def back(self, n):
        """Its game ended before the play did: another game plays it."""
        with self.lock:
            self.out.discard(n)
            self.left = sorted(self.left + [n])

    def wanted_now(self):
        """Another game, with its ball ready, has nothing left to play. True once each time."""
        with self.lock:
            now, self.free = time.monotonic() - self.free < 1.0, -9.0
            return now

    def done(self, n):
        with self.lock:
            self.out.discard(n)

    def all_out(self):
        with self.lock:
            return not self.left

    def over(self):
        with self.lock:
            return not self.left and not self.out


#: a game that keeps up goes round this often in a minute of its clock; the part of it under which its speed is
#: lowered, over which it is raised again, and the part a new speed aims for
LOOPS = 3600.0
LOOPS_LOW, LOOPS_HIGH, LOOPS_AIM = 0.5, 0.85, 0.65


class Hands:
    """The helper: ``proc`` has ``stdin`` and ``stdout`` as a Popen in text mode has them. ``speed()`` = how fast the
    game is to run now; it may change while the bot plays."""

    def __init__(self, proc, stopped=lambda: False, speed=lambda: MB.SPEED, gone=lambda: False):
        self.proc, self.stopped, self.speed, self.gone = proc, stopped, speed, gone
        self.told_speed = None
        self.shared = lambda: False             # other games play beside this one: it is kept at a pace it can hold
        self.q = queue.Queue()
        self.now, self.ball, self.can = 0.0, "none", {}
        self.field = None                       # :func:`field_of`; None: this helper has no picture
        self.logs, self.done, self.error, self.ready, self.games = [], None, "", False, 0
        self.heard = time.monotonic()
        threading.Thread(target=self._read, daemon=True, name="mode-bot-read").start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.q.put(line)
        except (OSError, ValueError):
            pass
        self.q.put(None)

    def tell(self, line):
        try:
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise BotError("The game on the emulator ended.") from None

    def look(self, most=0.1):
        """Takes what has been said, waiting up to ``most`` real seconds for a line."""
        if self.stopped():
            raise Stopped()
        if self.gone():                         # the helper would go on by itself: its clock is not the game's
            raise BotError("The game on the emulator ended.")
        if self.told_speed is not None:
            self._tell_speed()
        end = time.monotonic() + most
        while True:
            try:
                line = self.q.get(timeout=max(0.0, end - time.monotonic()) or 0.001)
            except queue.Empty:
                if time.monotonic() - self.heard > (SILENT_S if self.ready else READY_S):
                    raise BotError("The game on the emulator does not answer.") from None
                return
            if line is None:
                raise BotError("The game on the emulator ended.")
            try:
                d = json.loads(line)
            except ValueError:                          # what WSL itself prints around a command
                continue
            if isinstance(d, dict):
                self._take(d)
                return

    def _take(self, d):
        self.heard = time.monotonic()
        if d.get("fatal"):
            raise BotError(str(d["fatal"]))
        for key in ("t", "now"):
            if isinstance(d.get(key), (int, float)):
                self.now = float(d[key])
        if "ready" in d:
            self.ready = True
        if isinstance(d.get("ball"), str):
            self.ball = d["ball"]
        if isinstance(d.get("can"), dict):
            self.can = d["can"]
            self.field = field_of(d)
            self.told_can = True
        if "game" in d:
            self.games = d["game"]
        if "log" in d:
            self.logs.append(d["log"])
        if isinstance(d.get("loops"), int):
            self._keep_up(d["loops"])
        if "done" in d:
            self.done = d
        if "error" in d:
            self.done, self.error = d, str(d["error"])

    told_can = False

    def until(self, what, game_s, why, real_s=0.0):
        """Looks until ``what()``; after ``game_s`` of the game: ``why`` as an error, or False when that is None."""
        end, real = self.now + game_s, time.monotonic() + real_s
        while not what():
            if self.now > end and time.monotonic() > real:
                if why is None:
                    return False
                raise BotError(why)
            self.look()
        return True

    def wait(self, game_s, real_s=0.0):
        end, real = self.now + game_s, time.monotonic() + real_s
        while self.now < end or time.monotonic() < real:
            self.look(0.05)

    pace = 99.0         # the most this game keeps up with (:meth:`Player._on_flipper`)

    held = 99.0         # the most it keeps its own time with, beside the other games (:meth:`_keep_up`)
    _settle = False     # the speed changed within the minute the next count is about

    def _keep_up(self, loops):
        """``loops`` = the game's rounds in the last minute of its clock, :data:`LOOPS` when it keeps up. Its ball saver
        counts rounds, not time: a game that falls behind saves balls for longer, and the report would be too good."""
        settle, self._settle = self._settle, False
        if settle or not self.shared() or self.told_speed is None:
            return
        part = loops / LOOPS
        if part < LOOPS_LOW or part > LOOPS_HIGH and self.held < self.speed():
            self.held = max(1.0, round(self.told_speed * part / LOOPS_AIM, 1))

    def _tell_speed(self):
        k = min(self.speed(), self.pace, self.held)
        if k != self.told_speed:
            self._settle = self.told_speed is not None
            self.told_speed = k
            self.tell("speed %s" % k)

    def begin(self, shots):
        while not self.ready:
            self.look()
        self.tell("can " + json.dumps(shots if isinstance(shots, dict) else list(shots)))
        while not self.told_can:
            self.look()
        self._tell_speed()
        self.tell("play 1")


class Player:
    """``live()`` = the running mode's own numbers (``block_watch.Watch.live[slug]``), ``names`` = its variables and
    timers in their order; ``title`` = the mode as the log calls it; ``tell(n, words)`` hears what goes on, and
    ``played(report)`` each play as it ends; ``others`` = {title: slug} of the modes that may be in the way."""

    def __init__(self, hands, brain, report, live, slug, title, names=((), ()), tell=None, played=None, seed=None,
                 others=None):
        self.h, self.brain, self.report, self.live = hands, brain, report, live
        self.slug, self.title, self.names = slug, title, names
        self.tell = tell or (lambda _n, _w: None)
        self.played = played or (lambda _r: None)
        self.rng = random.Random(seed)
        self.others = others or {}
        self.ids, self.did = played_ids(brain.program), done_ids(brain.program)

    def _hits(self):
        return dict((self.live() or {}).get("hits") or {})

    def _log(self, rx):
        """The first match of ``rx`` in this mode's log lines not used yet: ``(its ms, the match)``; it and all
        before it are used up."""
        for i, (ms, title, text) in enumerate(self.h.logs):
            m = rx.match(text) if title == self.title else None
            if m:
                del self.h.logs[:i + 1]
                return ms, m
        return None

    def _peek(self, rx):
        return any(title == self.title and rx.match(text) for _ms, title, text in self.h.logs)

    first = 1           # the first play of this game, whose ball waits for the game's own loading

    numbers = None      # what :meth:`run` plays from

    def _on_flipper(self, n):
        if self.h.ball != "rest":
            self.tell(n, "Waiting for the ball")

        def rest():
            if self.h.ball != "rest" and self.numbers and self.numbers.wanted_now():
                raise Later()
            return self.h.ball == "rest"
        if self.h.until(rest, 0.0, None, LOAD_S if n == self.first else LATE_S):
            return
        # a game that has too much to do at this speed falls behind and serves no ball: it gets the time it needs, and
        # goes on at half that speed (the first ball is late for the game's own loading, which says nothing)
        pace, self.h.pace = min(self.h.speed(), self.h.pace), 1.0
        try:
            self.h.until(rest, BALL_S, "The game puts no ball on a flipper.", BALL_REAL_S)
        finally:
            self.h.pace = pace if n == self.first else max(1.0, pace / 2.0)

    def _start(self, n):
        """Starts the mode; its start's time in the log. ``before`` = the counts it started from."""
        why = ""
        for _i in range(START_TRIES):
            self._on_flipper(n)
            if (self.live() or {}).get("on"):               # started by a shot between two plays
                self.h.tell("stop " + self.slug)
                self.h.wait(1.0, SEEN_S)
            self.h.logs.clear()
            before = self._hits()
            self.tell(n, "Starting the mode")
            self.h.tell("start " + self.slug)
            self.h.until(lambda: self._peek(START_RE) or self._peek(NOT_RE), START_S, None, HEAR_REAL_S)
            got = self._log(START_RE)
            if got:
                return got[0], before
            no = self._log(NOT_RE)
            why = no[1].group(1) if no else why
            other = self.others.get(why[:-len(" is running")]) if why.endswith(" is running") else None
            if other:                                       # another of the maker's modes, started by a shot
                self.h.tell("stop " + other)
            if why.startswith("the game's "):               # a mode of its own, which mostly ends with the ball
                self.h.tell("drain")
                self.h.until(lambda: self.h.ball != "rest", 5.0, None)
            elif "ball" in why:                             # it drained just then: the next one is waited for
                self.h.until(lambda: self.h.ball != "rest", 5.0, None)
            self.h.wait(1.0)
        raise BotError("The game did not start the mode%s" % (": " + why if why else "."))

    def play(self, n):
        h, brain = self.h, self.brain
        began, before = self._start(n)
        t0 = at = h.now
        play = MB.Play(n, before)
        brain.new_play()
        why = ""

        def over():
            return self._peek(END_RE)

        while not over():
            # what the last shot did, then the next one
            h.until(lambda: over() or h.ball == "rest" or h.now - t0 > MB.GIVE_UP_S, BALL_S + MB.GIVE_UP_S, "")
            if over():
                break
            if h.now - t0 > MB.GIVE_UP_S:
                why = "gave up"
                break
            brain.passed((h.now - at) * 1000)
            at = h.now
            brain.sync(self.live() or {}, self.names)
            want = brain.pick()
            if want == "" and not brain.waits and not brain.sim.has_clock:
                why = "gave up"                             # nothing it could do would ever change anything
                break
            if not want:
                self.tell(n, "Holding the ball")
                h.wait(HOLD_S)
                continue
            self.tell(n, "Aiming at " + want)
            play.aim(want)
            how, made = brain.roll(want)
            h.done, h.error = None, ""
            h.tell("shoot " + made if made else how)
            h.until(lambda: h.done is not None, 60.0, "The ball does not come back to a flipper.")
            if h.error:                                     # the ball left the flipper by itself just then
                h.wait(0.5)
                continue
            if made:
                play.flew(made)
            step = play.step(want, "press" if MB._button(want) else how, made, path_of(h.done))
            h.wait(self.rng.uniform(*AIM_S), SEEN_S)
            fresh = play.count(self._hits())
            brain.passed((h.now - at) * 1000)
            at = h.now
            if made:
                step["counted"] = bool(fresh & self.did)
                brain.flew(made, bool(fresh & self.ids))
        if why:
            h.tell("stop " + self.slug)
        h.until(over, END_S, None, HEAR_REAL_S)
        got = self._log(END_RE)
        h.wait(0.2, SEEN_S)
        fresh = play.count(self._hits())
        if play.steps and play.steps[-1]["made"] and fresh & self.did:      # told only after the mode's end was
            play.steps[-1]["counted"] = True
        if got:
            secs = max(0, got[0] - began) / 1000.0
            score, why = int(got[1].group(2)), why or got[1].group(1)
        elif why:                                           # not even the stop was heard: no play, but a dead game
            raise BotError("The game on the emulator does not answer.")
        else:
            secs, score = h.now - t0, 0
        done = play.end(why, score, secs, self.report.finish)
        if done.how == "stock":                             # the game's own mode is on: a new ball ends it
            h.tell("drain")
            h.until(lambda: h.ball != "rest", 5.0, None)
        return done

    def run(self, numbers=None, joins=False):
        """Plays what ``numbers`` hands out until every play is done; alone: all of them. ``joins`` =
        others play already, and it takes a play once it has a ball."""
        numbers = self.numbers = numbers or Numbers(self.report.wanted)
        self.first = 0
        if joins:                                           # still loading: the others play on without it
            self.h.until(lambda: self.h.ball == "rest" or numbers.over(), BALL_S, None, LOAD_S)
        while True:
            n = numbers.take(self.h.ball == "rest")
            if n is None:
                return
            if not n:
                self.h.look()
                continue
            self.first = self.first or n
            try:
                play = self.play(n)
            except Later:                               # nothing of it was played: the other game does it
                numbers.back(n)
                while self.h.ball != "rest" and not numbers.over():
                    self.h.look()
                continue
            except BaseException:
                numbers.back(n)
                raise
            self.report.add(play)
            numbers.done(n)
            self.played(self.report)
