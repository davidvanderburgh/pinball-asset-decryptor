#!/usr/bin/env python3
"""battlebot_core.py - the bot that plays a Split Flipper Battle from the start menu to its ending, again and again
(PAD-2738). Both players are its own: one has the left flipper, one the right.

It lives in the two helpers that already play Blocks modes (spike2_emu/modebot.py, spike3_emu/modebot.py), as one more
command on their stdin::

    battle {"tour": false, "titles": ["SPLIT FLIPPER BATTLE"], "folder": "SPLIT FLIPPER", "first": 0,
            "skills": [[0.62, 0.18], [0.62, 0.18]], "shots": {"Left ramp": "0x100000"}, "fighters": [2, 0]}

``skills`` = for each player the share of aimed shots that land and the share of the others that lose the ball,
``shots`` = the battle's own shots with their bits, ``fighters`` = one fighter each (none: every one in turn, from match
``first`` on), ``single``: after each match it waits for ``battle go N``. It steers by what the battle writes in the mode log. Answers, one JSON object a line, beside the
helper's own: ``{"log": [ms, "battle", TEXT]}`` for each line of the battle, ``{"battle": STEP, "match": N}`` as it goes
from menu to picks to round to combos to end, then over, ``{"error": TEXT, "do": "battle"}`` when the battle cannot be started.

The two players are a model: a ball that comes to rest on a flipper is that player's; they aim at their best lit shot
(4x first), a missed shot hits something else, nothing, or loses the ball. A flipper that is frozen or under mind
control aims at nothing. The rules, the harm, the abilities and the clocks are the battle's own on the running game.
"""
import math
import os
import re
import time

LINE_RE = re.compile(r"^\s*(\d+) \[[^\]]*\] battle: (.*)$")
PAD_RE = re.compile(r"^\s*(\d+) \[[^\]]*\] (challenge (?:menu|scores): .*)$")
SCORE_RE = re.compile(r"^challenge scores: .*'s (?:(own high score \()|(high score stands|new high score \d))")
GAME_RE = re.compile(r"^\s*\d+ \[mode\] game: in_game (?:\d+ -> )?(\d+)")
SHOWS_RE = re.compile(r"challenge menu: MODE CHALLENGE shows (.+?)(, a folder.*|, its only.*|, Start plays.*| - Action.*)?"
                      r" \((\d+) of (\d+)")
ON_MENU_RE = re.compile(r"challenge menu: (.+?) on the menu - picked")
OFF_MENU_RE = re.compile(r"challenge menu: .+ no longer picked")
BEGINS_RE = re.compile(r"begins - .*?(\d+) \+ (\d+) fighters, (\d+) places")
ROUNDS_RE = re.compile(r"^(\d+) rounds?, combo phase")
ROUND_RE = re.compile(r"^round (\d+) - (\d+) s, .* lit")
LIT_RE = re.compile(r"^lit (0x[0-9a-f]+) (0x[0-9a-f]+), 2x (0x[0-9a-f]+), 3x (0x[0-9a-f]+), 4x (0x[0-9a-f]+)")
FIRE_RE = re.compile(r"^player (\d) fires .*\((\w+) (\d+)\)$")
ALLY_RE = re.compile(r"^player (\d)'s ally .* comes in \((\w+),")
COMBO_RE = re.compile(r"^player (\d)'s turn at combo \d+: ([LRA]+) \(shown (\d+) s, (\d+) s to enter\)")
#: a round is over, whatever comes next
STOP_RE = re.compile(r"^(round \d+ over|the end \(|the fight is over|the combos|round \d+ goes to|round \d+ is a draw|"
                     r"auto quit|over \()")

THINK_S = (0.35, 1.0)           # game: a ball lies on the flipper before it is shot
#: game: from one shot of a ball to its next, with one ball in play, and how much longer for each more: two people's
#: real matches gave 6 to 7 separate lit shots a player a minute with one ball, 8 to 9 with three
PACE_S, PACE_MORE = 3.0, 0.3
CROWD = 0.93                    # an aimed shot lands this much less often for each more ball in play
RUSHED, RUSH_S = 0.35, 0.7      # and this much less when the same flipper shot another ball just before
DEAD_DRAIN = 0.6                # a ball on a flipper that is not its player's is lost this often
STRAY = 0.55                    # a miss that is not lost hits some other shot this often
SPINS, BUMPS = (4, 16), (2, 6)  # closures of a spinner that is hit, of a pop bumper
SPIN_S, SPIN_REAL_S = 0.09, 0.05
TAP_S, TAP_REAL_S = 0.15, 0.09  # a button
MENU_TAPS = 60
TRIES = 8                       # walks to the start menu before it is given up
COMBO_KEY_S = 0.45
WAITS_S = 12.0     # game seconds a stray game has no ball out before it gets a button press
HOME_S, HOME_REAL_S = 1.5, 0.4  # between two balls that go home


class Lines:
    """The mode log's battle and menu lines from ``since`` on (None: from its end)."""

    def __init__(self, path):
        self.path, self.rest = path, b""
        try:
            self.at = os.path.getsize(path)
        except OSError:
            self.at = 0
        self.on = None

    def read(self):
        """[(ms, "battle" or "menu", text)]"""
        try:
            with open(self.path, "rb") as f:
                if os.fstat(f.fileno()).st_size < self.at:
                    self.at, self.rest = 0, b""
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
            m = LINE_RE.match(text)
            if m:
                out.append((int(m.group(1)), "battle", m.group(2)))
                continue
            m = PAD_RE.match(text)
            if m:
                out.append((int(m.group(1)), "menu", m.group(2)))
                continue
            m = GAME_RE.match(text)
            if m:
                self.on = m.group(1) != "0"
        return out


class Field:
    """The balls and buttons of one rig."""

    def now(self):
        raise NotImplementedError

    def button(self, name, on):
        """left, right, action or start."""
        raise NotImplementedError

    def has(self, name):
        return True

    def coin(self):
        raise NotImplementedError

    def tick(self, now):
        """Keeps the balls: one in the shooter lane is launched."""

    def resting(self):
        """[(ball, 0 left or 1 right)] that can be shot now."""
        return []

    def out(self):
        """How many balls are in play."""
        return 0

    def shoot(self, ball, side, name):
        """The flipper is worked and the ball goes to that shot."""

    def soft(self, ball, side):
        """The flipper is worked and the ball hits nothing."""

    def lose(self, ball, side):
        """The ball drains."""

    def stuck(self):
        """The start menu does not come up: a setup page the game may be showing is left behind."""


class Battle:
    """``tick()`` is called often. ``can`` = the shots this rig can hit."""

    def __init__(self, field, lines, want, can, say, rng, real=time.monotonic):
        self.f, self.log, self.say, self.rng, self.real = field, lines, say, rng, real
        self.tour = bool(want.get("tour"))
        self.titles = [t.upper()[:31] for t in want.get("titles") or ["SPLIT FLIPPER BATTLE"]]
        self.folder = (want.get("folder") or "").upper()
        self.skills = [tuple(float(x) for x in s) for s in want["skills"]]
        self.shots = {n: int(str(m), 0) for n, m in (want.get("shots") or {}).items() if n in can}
        self.fixed = want.get("fighters")
        self.match = int(want.get("first") or 0)
        self.single = bool(want.get("single"))
        self.held = []                  # [(button, game time, real time)] to let go of
        self.script = None
        self.wake = (0.0, 0.0)
        self.heard = []                 # lines the script has not looked at
        self.step = None
        self.playing = False            # a round is on
        self.lit, self.bonus = [0, 0], [0, 0, 0]
        self.dead = [0.0, 0.0]          # each flipper is not its player's until then
        self.used = [-9.0, -9.0]
        self.due = {}                   # ball -> when it is shot
        self.shot = {}                  # ball -> when it was last shot
        self.home = (0.0, 0.0)          # when the next ball may go home between rounds
        self.n = [1, 1]
        self.rounds = 1
        self.places, self.allies, self.quiet_s = 1, False, 0.0
        self.shown = None
        self.letters = None             # a high score waits for its letters; None: this game's log never says
        self.ok = "action" if field is None or field.has("action") else "start"      # few games' ports name the Start button

    def go(self, match):
        """``single``: the match to play once this one is over."""
        self.match = int(match)

    # ---- the log
    def _hear(self):
        now = self.f.now()
        for ms, kind, text in self.log.read():
            if kind == "menu":
                m = SCORE_RE.match(text)
                if m:                               # the last game beat the score, or did not, or has its letters
                    self.letters = bool(m.group(1))
                m = SHOWS_RE.search(text) or ON_MENU_RE.search(text)
                if m:
                    self.shown = m.group(1).strip().upper()
                elif OFF_MENU_RE.search(text):
                    self.shown = None
                continue
            self.heard.append(text)
            m = LIT_RE.match(text)
            if m:
                v = [int(x, 16) for x in m.groups()]
                self.lit, self.bonus = v[:2], v[2:]
                continue                            # for the bot alone
            self.say({"log": [ms, "battle", text]})
            m = BEGINS_RE.search(text)
            if m:
                self.n = [max(1, int(m.group(1))), max(1, int(m.group(2)))]
                self.places = int(m.group(3))
            if ", allies o" in text:
                self.allies = text.endswith("allies on")
            m = ROUNDS_RE.match(text)
            if m:
                self.rounds = int(m.group(1))
            m = ROUND_RE.match(text)
            if m:
                self.playing, self.due, self.dead = True, {}, [0.0, 0.0]
                self._tell("round")
            elif STOP_RE.match(text):
                self.playing = False
            m = FIRE_RE.match(text)
            if m and m.group(2) in ("freeze", "mind"):
                self.dead[2 - int(m.group(1))] = now + int(m.group(3))
        del self.heard[:-200]

    def _tell(self, step):
        if step != self.step:
            self.step = step
            self.say({"battle": step, "match": self.match})

    # ---- the buttons
    def _down(self, name, secs=TAP_S):
        self.f.button(name, True)
        self.held = [h for h in self.held if h[0] != name]
        self.held.append((name, self.f.now() + secs, self.real() + max(TAP_REAL_S, 0.0)))

    def _let_go(self, every=False):
        now, real, keep = self.f.now(), self.real(), []
        for h in self.held:
            if every or (now >= h[1] and real >= h[2]):
                self.f.button(h[0], False)
            else:
                keep.append(h)
        self.held = keep

    # ---- one look
    def tick(self):
        now = self.f.now()
        self._hear()
        self._let_go()
        self.f.tick(now)
        if self.playing:
            self._balls(now)
        elif self.step not in (None, "menu"):
            self._clear(now)
        if self.script is None:
            self.script = self._play()
        if now >= self.wake[0] and self.real() >= self.wake[1]:
            w = next(self.script)               # (game seconds, real seconds) until it goes on
            self.wake = (self.f.now() + w[0], self.real() + w[1])

    def close(self):
        self._let_go(every=True)

    def _clear(self, now):
        """Between rounds the balls go home one after the other: two that reach the trough in the same moment are the
        end of the ball for the game, and of the match."""
        if now >= self.home[0] and self.real() >= self.home[1]:
            for ball, side in self.f.resting()[:1]:
                self.home = (now + HOME_S, self.real() + HOME_REAL_S)
                self.f.lose(ball, side)

    def _some(self, mask):
        """One of the shots with a bit in *mask*, or None."""
        names = sorted(n for n, m in self.shots.items() if m & mask)
        return self.rng.choice(names) if names else None

    def aim(self, side, now, out):
        """What the player on *side* does with a ball: ("shoot", shot), ("soft", None) or ("lose", None)."""
        a, drains = self.skills[side]
        a *= CROWD ** max(0, out - 1)
        if now - self.used[side] < RUSH_S:
            a *= RUSHED
        self.used[side] = now
        if self.dead[side] > now:
            if self.rng.random() < DEAD_DRAIN:
                return "lose", None
            a = 0.0
        r = self.rng.random()
        name = None
        for m in [self.bonus[2], self.bonus[1], self.bonus[0], ~0]:
            name = self._some(self.lit[side] & m)
            if name:
                break
        if name and r < a:
            return "shoot", name
        if self.rng.random() < drains:
            return "lose", None
        name = self._some(~0) if self.rng.random() < STRAY else None
        return ("shoot", name) if name else ("soft", None)

    def _balls(self, now):
        rest = self.f.resting()
        for gone in set(self.due) - {b for b, _s in rest}:
            del self.due[gone]
        for ball, side in rest:
            if ball not in self.due:
                pace = PACE_S * (1 + PACE_MORE * max(0, self.f.out() - 1)) * self.rng.uniform(0.45, 1.55)
                self.due[ball] = max(now + self.rng.uniform(*THINK_S), self.shot.get(ball, now - pace) + pace)
            elif now >= self.due[ball]:
                del self.due[ball]
                self.shot[ball] = now
                do, name = self.aim(side, now, self.f.out())
                self.say({"aim": [side + 1, do, name or ""]})
                if do == "shoot":
                    self.f.shoot(ball, side, name)
                elif do == "soft":
                    self.f.soft(ball, side)
                else:
                    self.f.lose(ball, side)

    # ---- a match, step by step: each yield is (game seconds, real seconds) to let pass
    def _tap(self, name, then=1.0, secs=TAP_S):
        self._down(name, secs)
        yield (max(then, secs), TAP_REAL_S * 2)

    def _both(self, secs=TAP_S, then=1.0):
        self._down("left", secs)
        self._down("right", secs)
        yield (max(then, secs), TAP_REAL_S * 2)

    def _wait(self, pattern, game_s, poke=None, every=1.3):
        """The first line from here on that *pattern* finds, or None after *game_s*. ``poke`` is pressed meanwhile."""
        rx, end = re.compile(pattern), self.f.now() + game_s
        press = self.f.now() + every
        while True:
            while self.heard:
                text = self.heard.pop(0)
                m = rx.search(text)
                if m:
                    return m
            now = self.f.now()
            if now >= end:
                return None
            if poke and now >= press:
                press = now + every
                for b in poke:
                    self._down(b)
            yield (0.05, 0.02)

    def _to_menu(self):
        """The battle is picked from the start menu. True when it began."""
        yield from self._over()
        for _i in range(3):
            self.f.coin()
            yield (0.8, 0.3)
        yield (2.0, 0.5)
        self.shown, seen = None, False
        goals = self.titles[:1] if len(self.titles) == 1 else [self.titles[1 if self.tour else 0]]
        for k in range(MENU_TAPS):
            if k % 10 == 0 and not seen:
                if k > 40:
                    return False                    # nothing answers: a page of the game's own is up
                if self.letters or self.letters is None and k == 20:    # they keep the menu away
                    yield from self._letters()
                yield from self._both(3.5, 4.5)
            yield from self._tap("left", 1.2)
            seen = seen or bool(self.shown)
            if self.shown in goals or (self.shown and self.shown == self.folder):
                break
        else:
            return False
        for _i in range(10):                        # the folder: open it (again, when it closed), then the battle's line
            if self.shown in goals:
                break
            yield from self._tap("action" if self.shown == self.folder else "right", 1.2)
        else:
            return False                            # Start on any other line is a game of the title's own
        self.heard.clear()
        yield from self._tap("start", 0.3, 0.2)
        if not (yield from self._wait(r"^picked", 60)):
            return False
        return bool((yield from self._wait(r"begins - ", 120)))

    def _pick(self, side, moves):
        """Player *side* + 1 takes the fighter *moves* to the right (a tournament: then the next ones in order)."""
        yield (1.0, 0.2)
        for _i in range(moves):
            yield from self._tap("right", 0.5)
        m = None
        for i in range(self.rounds if self.tour else 1):
            self._down(self.ok)
            m = yield from self._wait(r"^player %d picks" % (side + 1), 40, (self.ok,), 1.6)
            yield (0.9, 0.2)
        if m and self.allies:                       # an ally of several is picked too; one alone comes by itself
            yield from self._wait(r"^player %d's ally is" % (side + 1), 4, (self.ok,), 1.0)
        return m

    def _picks(self):
        self._tell("pick")
        if self.fixed and not self.tour:
            go = [int(x) for x in self.fixed]
        else:                                       # every pair comes up in turn
            again = self.match // math.lcm(*self.n)
            go = [self.match % self.n[0], (self.match + again) % self.n[1]]
        yield (3.0, 0.5)
        for side in (0, 1):
            if not (yield from self._pick(side, go[side] % self.n[side])):
                return False
        if self.places > 1:
            yield from self._wait(r"^the fight is at", 25, (self.ok,))
        return True

    def _combo(self, m):
        """One player's buttons, right as often as they hit their shots."""
        who, keys = int(m.group(1)) - 1, m.group(2)
        yield (int(m.group(3)) + 0.7, 0.2)
        wrong = -1 if self.rng.random() < self.skills[who][0] else self.rng.randrange(len(keys))
        for i, k in enumerate(keys):
            if i == wrong:
                k = "LRA"[("LRA".index(k) + 1) % 3]
            yield from self._tap({"L": "left", "R": "right", "A": "action"}[k], COMBO_KEY_S)
            if i == wrong:
                return

    def _fight(self):
        """From the picks to the battle's last line. The cards between are skipped as players skip them."""
        ends = 0.0
        while True:
            poke = None if self.playing or ends else ("left", "right")
            m = yield from self._wait(r"^(player \d's turn at combo|round \d+ - \d+ s, |the end \(|over \(|the combo battle|"
                                      r"auto quit - no|the combos come|round \d+ over)", 2.5, poke, 2.0)
            if m is None:
                if ends and self.f.now() - ends > 180:
                    return False
                if not self.playing and not ends:
                    self.quiet_s += 2.5
                    if self.quiet_s > 240:
                        return False
                continue
            self.quiet_s = 0.0
            text = m.string
            c = COMBO_RE.match(text)
            if c:
                self._tell("combo")
                yield from self._combo(c)
            elif text.startswith("the end ("):
                self._tell("end")
                ends = self.f.now()
            elif text.startswith("over (") or text.startswith("auto quit"):
                return bool(ends)

    def _home(self):
        """The game is over: its own end, then the letters of a high score."""
        end = self.f.now() + 120
        while self.f.now() < end:
            if self.log.on is False:
                break
            yield (0.5, 0.1)
        yield (4.0, 1.0)
        if self.letters:
            yield from self._letters()

    def _over(self):
        """A game of the title's own that is on is let run out: Action starts one where no letters are asked for."""
        end, idle = self.f.now() + 400, self.f.now()
        while self.log.on and self.f.now() < end:
            self._clear(self.f.now())
            if self.f.out():
                idle = self.f.now()
            elif self.f.now() - idle > WAITS_S:     # it waits for the player: a choice of character
                yield from self._tap("action")
                idle = self.f.now()
            yield (0.5, 0.1)

    def _letters(self):
        """Three letters and END; a slow computer misses a press now and then. Not one press too many where the log
        tells: Action begins a game of the title's own on some."""
        for _i in range(4 if self.letters is None else 10):
            if self.letters is False:
                break
            yield from self._tap("action", 1.2)

    def _play(self):
        failed = 0
        while True:
            self._tell("menu")
            ok = yield from self._to_menu()
            if ok:
                ok = yield from self._picks()
            if ok:
                self.quiet_s = 0.0
                ok = yield from self._fight()
            self.playing = False
            if ok:
                failed = 0
                done, self.match = self.match, self.match + 1
                if self.single:
                    self.match = None
                self.say({"battle": "over", "match": done})
                yield from self._home()
                while self.match is None:           # the next one is :meth:`go`'s to say
                    yield (0.2, 0.1)
                continue
            failed += 1
            if failed >= TRIES:
                self.say({"error": "The battle did not start from the start menu.", "do": "battle"})
                failed = 0
            self.f.stuck()
            self._tell("wait")                      # what is out rolls down, then again
            yield (12.0, 4.0)


class SwitchField(Field):
    """A rig with no paths for its balls: a ball that is out is on one of the flippers unless a shot of it is still
    under way, and a shot is its switch, made after the time a ball takes to get there. ``rig`` = modebot_core.Rig,
    ``can`` = {shot: [switch]}, ``buttons`` = {"left": switch, ..}."""

    FLY, BACK, SOFT = (0.6, 1.1), (0.8, 1.4), (0.9, 1.6)
    LANE_S, LANE_REAL_S = (0.8, 1.5), 1.0
    ROLL_S = 1.2

    def __init__(self, rig, can, buttons, coin, rng, real=time.monotonic):
        self.r, self.can, self.sw, self._coin, self.rng, self.real = rig, can, buttons, coin, rng, real
        self.balls = {}                 # number -> [side, free at]
        self.count, self.had, self.lane = 0, 0, None
        self.todo = []                  # [(game time, real time, call)]
        self.losing = []                # when each ball on its way out is given up on

    def now(self):
        return self.r.now()

    def has(self, name):
        return self.sw.get(name) is not None

    def button(self, name, on):
        if self.sw.get(name) is not None:
            self.r.switch(self.sw[name], on)

    def coin(self):
        self._coin()

    def out(self):
        return len(self.balls)

    def stuck(self):
        self.r.past_setup()

    def _in(self, secs, call, real_s=0.0):
        self.todo.append((self.now() + secs, self.real() + real_s, call))

    def tick(self, now):
        real = self.real()
        ripe = sorted((t for t in self.todo if now >= t[0] and real >= t[1]), key=lambda t: (t[0], t[1]))
        self.todo = [t for t in self.todo if t not in ripe]
        for t in ripe:
            t[2]()
        got = self.r.balls()
        if got is None:
            return
        n, lane = int(got[0]), bool(got[1])
        del self.losing[:max(0, self.had - n)]
        self.losing = [t for t in self.losing if t > now]
        self.had = n
        while len(self.balls) + len(self.losing) < n:
            self.count += 1
            self.balls[self.count] = [self.rng.randrange(2), now + self.ROLL_S]
        if len(self.balls) > n:                 # drained, or a lock has it
            for b in sorted(self.balls, key=lambda b: self.balls[b][1])[:len(self.balls) - n]:
                del self.balls[b]
        if not lane:
            self.lane = None
        elif self.lane is None:
            self.lane = (now + self.rng.uniform(*self.LANE_S), real + self.LANE_REAL_S)
        elif now >= self.lane[0] and real >= self.lane[1]:
            self.lane = None
            self.r.plunge()

    def resting(self):
        now = self.now()
        return [(b, v[0]) for b, v in self.balls.items() if now >= v[1]]

    def flip(self, side):
        name = "right" if side else "left"
        self.button(name, True)
        self._in(0.12, lambda: self.button(name, False), 0.05)

    def _away(self, ball, secs):
        self.balls[ball] = [self.rng.randrange(2), self.now() + secs]

    def shoot(self, ball, side, name):
        self.flip(side)
        there = self.rng.uniform(*self.FLY)
        n = closures(name, self.rng)
        self._in(there, lambda: self._close(self.can[name][0], n))
        self._away(ball, there + (n - 1) * SPIN_S + self.rng.uniform(*self.BACK))

    def _close(self, sw, n):
        self.r.switch(sw, True)
        self._in(SPIN_S / 2, lambda: self.r.switch(sw, False), SPIN_REAL_S / 2)
        if n > 1:
            self._in(SPIN_S, lambda: self._close(sw, n - 1), SPIN_REAL_S)

    def soft(self, ball, side):
        self.flip(side)
        self._away(ball, self.rng.uniform(*self.SOFT))

    def lose(self, ball, side):
        self.balls.pop(ball, None)
        self.losing.append(self.now() + 8.0)
        self._in(self.rng.uniform(0.5, 0.9), self.r.drain)


def closures(name, rng):
    """How often a shot's switch closes when a ball goes through it."""
    low = name.lower()
    return rng.randint(*SPINS) if "spinner" in low else rng.randint(*BUMPS) if "pop" in low else 1
