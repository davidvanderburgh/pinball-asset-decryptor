"""Balance a Blocks mode (PAD-2665): other values for its own numbers, until a player finishes it as often as asked.

The part every platform shares. The bot (:mod:`.mode_bot`) says how often a mode is finished; this module finds the
numbers of the mode that decide that and which values come closest to a target. It changes a copy, never the mode.

* :func:`knobs` - the numbers that can be tuned: its seconds, the hits it needs, the time it adds, its timers' lengths
  and its combos' windows. Not its start shots' counts, not its stages, not its points (:func:`put` scales those by one
  percentage when asked).
* :func:`put` - a copy of the program with other values.
* :class:`Desk` - plays a program on the desk model with the same :class:`mode_bot.Brain`, fast enough to try hundreds
  of values, fitted to what the real plays of the emulator gave (:meth:`Desk.fit`).
* :func:`search` - the smallest change that reaches the target.

The desk only picks what to try: what is offered has been played in the game (webui/modes_balance.py).
"""
from __future__ import annotations

import copy
import math
import random
import re
import time

from . import block_change as BC
from . import mode_bot as MB
from . import my_blocks as MY

#: how hard the mode should be: the share of plays an average player finishes, in percent
TARGETS = (25, 50, 75)
TARGET = 50
NEAR = 10                       # percent points either way that are close enough
PLAYS = 40                      # real plays of each set of values that is tried in the game
LEAST = 20                      # plays a report needs before it says how hard the mode is
ROUNDS = 3                      # sets played in the game at most

EFFECT = 0.08                   # a number that moves the finish rate less than this is left alone
KNOBS_MAX = 12                  # numbers looked at, the likeliest first
TIMER_MS = 4000                 # a shorter timer is a pause for the screen or the balls, not a rule
SCORE_LEAST = 100               # smaller numbers in a score are counts, not points
LOOK, SURE = 40, 160            # desk plays to feel a value out, and to judge the sets that are left
SEARCH_S = 90.0                 # a search is content with what it has after this long, about
PLAY_S = 0.075                  # a mode that is slow to play gets fewer plays: this long for each one asked for,
FEWEST = 16                     # and this many at least
GOAL_MAX = 500                  # a bigger number in a compare is points, not a count

_GOAL = {">=": 0, ">": 1, "=": 0, "<": 0, "<=": 1, "!=": 0}     # the count meant by a compare's number, less the number
_FLIP = {">=": "<=", "<=": ">=", ">": "<", "<": ">", "=": "=", "!=": "!="}
#: blocks that only show something: an If over them decides nothing
_SHOWS = re.compile(r"^(hud_|clip|sound|show|log|light|lights_off|expression|speech|music|image|text|flash|topper)")


# ------------------------------------------------------------------ reading the numbers
def offered(mfr):
    """Can the bot balance this maker's Blocks modes?  Wherever it can play them."""
    return MB.offered(mfr)


def _num(e):
    """The whole number a value is, or None."""
    v = e.get("v") if isinstance(e, dict) and e.get("k") == "num" else e
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
        return None
    return int(v)


def _literal(e, at):
    """``(path, number)`` of the plain number in a value: itself, or the one factor of a product or term of a sum
    (5 x (rounds + 1) is tuned by its 5)."""
    n = _num(e)
    if n is not None:
        return (at + ("v",) if isinstance(e, dict) else at), n
    if isinstance(e, dict) and e.get("k") == "op" and e.get("op") in ("*", "+"):
        for side in ("a", "b"):
            if _num(e.get(side)) is not None:
                return at + (side, "v"), _num(e[side])
    return None


def _what(e):
    """What a compare counts: ("var", name) or ("hits", shot), or None."""
    if isinstance(e, dict) and e.get("k") == "var" and e.get("name"):
        return "var", e["name"]
    if isinstance(e, dict) and e.get("k") in ("hits", "mode_hits") and e.get("shot"):
        return "hits", e["shot"]
    return None


def _blocks(stack, at):
    """``(path, block, the Ifs around it)`` of every block, from the top."""
    def walk(stack, at, ifs):
        for i, b in enumerate(stack if isinstance(stack, list) else []):
            if not isinstance(b, dict):
                continue
            yield at + (i,), b, ifs
            if "_my" in b:                      # PAD-2711: inside a block of the user's own: other modes use it too
                continue
            for arm in ("then", "else"):
                yield from walk(b.get(arm), at + (i, arm), ifs + [b])
    yield from walk(stack, at, [])


def _compares(e, at):
    """``(path, compare)`` of every compare inside a value or a condition."""
    if isinstance(e, dict):
        if e.get("k") == "cmp":
            yield at, e
        for key in ("a", "b", "cond"):
            yield from _compares(e.get(key), at + (key,))


def _starts(program, i, hat, stack):
    return MB._only_starts(hat, stack)


def _begins(block):
    """An If that gets the mode started or lit: its count is how the mode is reached, not how hard it is."""
    return any(b.get("op") in MB._STARTERS and not b.get("mode")
               for arm in ("then", "else") for b in MB._walk(block.get(arm)))


def _only_shows(block):
    ops = [b.get("op") for arm in ("then", "else") for b in MB._walk(block.get(arm))]
    return all(op == "if" or _SHOWS.match(str(op)) for op in ops)


def _steps_of(program):
    """``{variable: {"up", "down", "sets"}}``: whether its scripts count it up or down, and the plain numbers they set."""
    out = {}
    for i, s, _hat in MB._scripts(program):
        for path, b, _ifs in _blocks(s.get("do"), ("scripts", i, "do")):
            row = out.setdefault(b.get("var"), {"up": False, "down": False, "sets": []}) if b.get("var") else None
            if row is None:
                continue
            if b.get("op") == "change":
                n, sign = _num(b.get("by")), BC.OPS.get(BC.how(b))
                if sign in (None, "-"):                 # times and divided by are no steps
                    row["down" if n is not None and (n < 0) != (sign == "-") else "up"] = True
            elif b.get("op") == "set":
                n = _num(b.get("value"))
                if n is not None:
                    row["sets"].append((path + ("value", "v") if isinstance(b.get("value"), dict) else path + ("value",), n))
    return out


def _get(program, path):
    for key in path:
        program = program[key]
    return program


def _knob(kind, key, label, value, places, lo, hi, unit="", easier=1):
    """``places`` = [(path, what is added to the value there, what it is multiplied by)]; ``easier``: which way makes the
    mode easier, 0 when only playing it tells."""
    return {"key": key, "kind": kind, "label": label, "value": value, "lo": lo, "hi": hi, "unit": unit,
            "places": places, "easier": easier}


def _hit_knobs(program):
    steps = _steps_of(program)
    found, stages = {}, {}
    for i, s, hat in MB._scripts(program):
        if _starts(program, i, hat, s.get("do")):
            continue
        for path, b, ifs in _blocks(s.get("do"), ("scripts", i, "do")):
            if b.get("op") != "if" or any(_begins(x) for x in ifs + [b]):
                continue
            shows = _only_shows(b)
            held = {(x.get("var"), _num(x.get("value"))) for x in b.get("then") or [] if isinstance(x, dict) and x.get("op") == "set"}
            for at, c in _compares(b.get("cond"), path + ("cond",)):
                op, what, lit = c.get("op"), _what(c.get("a")), _literal(c.get("b"), at + ("b",))
                if what is None or lit is None:
                    op, what, lit = _FLIP.get(op), _what(c.get("b")), _literal(c.get("a"), at + ("a",))
                if what is None or lit is None or op not in _GOAL:
                    continue
                if op in (">", "<", ">=", "<=") and what[0] == "var" and (what[1], lit[1]) in held:
                    continue                            # over 400? then 400: a limit, not something to reach
                goal = lit[1] + _GOAL[op]
                found.setdefault(what, {}).setdefault(goal, []).append((lit[0], op, shows))
                if op == "=" and not shows:
                    stages.setdefault(what, set()).add(goal)
    out = []
    for (kind, name), goals in found.items():
        row = steps.get(name) or {}
        if kind == "var" and not (row.get("up") or row.get("down")):
            continue                                    # a flag or a stage that is only set
        if len(stages.get((kind, name), ())) > 1:
            continue                                    # one number for each stage
        label = 'Hits of "%s" needed' % name if kind == "hits" else 'How far "%s" must count' % name
        for goal, at in sorted(goals.items()):
            if not 1 <= goal <= GOAL_MAX or not any(op in (">=", ">", "=") and not shows for _p, op, shows in at):
                continue
            out.append(_knob("hits", "%s:%s:%d" % (kind, name, goal), label, goal,
                             [(p, -_GOAL[op], 1) for p, op, _s in at], 1, max(goal * 4, goal + 10), easier=-1))
        # a count that runs down to nothing: what it starts from is what is needed
        down = kind == "var" and row.get("down") and any(
            goal in (0, 1) and any(not shows for _p, _op, shows in at) for goal, at in goals.items())
        if down and not row.get("up"):
            froms = {}
            for path, n in row["sets"]:
                if n > 1:
                    froms.setdefault(n, []).append((path, 0, 1))
            for v, d in enumerate(program.get("vars") or []):
                if isinstance(d, dict) and d.get("name") == name and (_num(d.get("start")) or 0) > 1:
                    path = ("vars", v, "start") + (("v",) if isinstance(d["start"], dict) else ())
                    froms.setdefault(_num(d["start"]), []).append((path, 0, 1))
            for n, places in sorted(froms.items()):
                out.append(_knob("hits", "from:%s:%d" % (name, n), 'What "%s" counts down from' % name, n, places, 1,
                                 max(n * 4, n + 10), easier=-1))
    return out


def knobs(program):
    """The numbers of ``program`` that may decide how hard it is, the likeliest first: ``{"key", "kind", "label",
    "value", "lo", "hi", "unit", "places", "easier"}``. The same number in several places is one of them, and is changed
    in all of them."""
    out = []
    secs = _num(program.get("seconds")) or 0
    if secs > 0:
        out.append(_knob("seconds", "seconds", "Seconds on the clock", secs, [(("seconds",), 0, 1)], 5, 600, "s"))
    out += _hit_knobs(program)
    adds, sets, timers = {}, {}, {}
    for i, s, hat in MB._scripts(program):
        if _starts(program, i, hat, s.get("do")):
            continue
        for path, b, ifs in _blocks(s.get("do"), ("scripts", i, "do")):
            if any(_begins(x) for x in ifs):
                continue
            op = b.get("op")
            if op in ("add_time", "set_time") and secs:
                lit = _literal(b.get("seconds"), path + ("seconds",))
                if lit and lit[1] > 0:
                    (adds if op == "add_time" else sets).setdefault(lit[1], []).append((lit[0], 0, 1))
            elif op == "timer_start":
                n = _num(b.get("ms"))
                if n is not None and n >= TIMER_MS and n % 1000 == 0:
                    at = path + ("ms",) + (("v",) if isinstance(b["ms"], dict) else ())
                    timers.setdefault((b.get("timer"), n // 1000), []).append((at, 0, 1000))
    for n, places in sorted(adds.items()):
        out.append(_knob("add_time", "add:%d" % n, "Seconds added", n, places, 1, 120, "s"))
    for n, places in sorted(sets.items()):
        out.append(_knob("set_time", "set:%d" % n, "Seconds the clock is set to", n, places, 3, 600, "s"))
    for (name, n), places in sorted(timers.items(), key=lambda x: (str(x[0][0]), x[0][1])):
        out.append(_knob("timer", "timer:%s:%d" % (name, n), 'Seconds on the timer "%s"' % name, n, places, 1, 600, "s", 0))
    windows = {}
    for i, _s, hat in MB._scripts(program):
        n = _num(hat.get("seconds"))
        if hat.get("kind") == "combo" and hat.get("when") != "idle" and n:
            windows.setdefault(n, []).append((("scripts", i, "hat", "seconds"), 0, 1))
    for n, places in sorted(windows.items()):
        out.append(_knob("combo", "combo:%d" % n, "Seconds to make the next shot of a combo", n, places, 1, 60, "s"))
    return out


SCORES = "scores"               # put()'s key for every score together, in percent


def _score_places(program):
    """Where the points are: the plain numbers in what a script scores, and in the variables that only add up points."""
    deciding = set(MB._deciding(program))
    out = []

    def numbers(e, at):
        if isinstance(e, dict):
            if e.get("k") == "num":
                n = _num(e)
                if n is not None and abs(n) >= SCORE_LEAST:
                    out.append((at + ("v",), n))
            for key in ("a", "b"):
                numbers(e.get(key), at + (key,))
        elif _num(e) is not None and abs(e) >= SCORE_LEAST:
            out.append((at, _num(e)))

    points, feeds = set(), []
    for i, s, _hat in MB._scripts(program):
        for path, b, _ifs in _blocks(s.get("do"), ("scripts", i, "do")):
            if b.get("op") in ("score", "score_weapon"):
                points |= {v.get("name") for v in MB._values(b) if v.get("k") == "var"}
            elif b.get("op") in ("set", "change") and b.get("var"):
                feeds.append((path, b))
    more = True
    while more:
        more = False
        for _path, b in feeds:
            used = {v.get("name") for v in MB._values(b) if v.get("k") == "var"}
            if b["var"] in points and used - points:
                points |= used
                more = True
    points -= deciding
    for i, s, _hat in MB._scripts(program):
        for path, b, _ifs in _blocks(s.get("do"), ("scripts", i, "do")):
            if b.get("op") in ("score", "score_weapon"):
                numbers(b.get("points"), path + ("points",))
    for path, b in feeds:
        if b["var"] in points:
            key = "value" if b.get("op") == "set" else "by"
            numbers(b.get(key), path + (key,))
    for v, d in enumerate(program.get("vars") or []):
        if isinstance(d, dict) and d.get("name") in points and "start" in d:
            numbers(d["start"], ("vars", v, "start"))
    return out


def scores(program):
    """How many numbers a change of the scores would touch."""
    return len(_score_places(program))


def _round_points(n):
    size = 10 ** max(1, len(str(abs(int(n)))) - 3)
    return int(math.floor(n / float(size) + 0.5)) * size


def put(program, values):
    """A copy of ``program`` with ``values`` (:func:`knobs`' keys, and :data:`SCORES` in percent)."""
    out = copy.deepcopy(program)
    for k in knobs(program):
        if k["key"] in values and values[k["key"]] != k["value"]:
            for path, plus, times in k["places"]:
                _get(out, path[:-1])[path[-1]] = (int(values[k["key"]]) + plus) * times
    percent = values.get(SCORES, 100)
    if percent != 100:
        for path, n in _score_places(program):
            _get(out, path[:-1])[path[-1]] = _round_points(n * percent / 100.0) or n
    return out


def texts_with(program, number):
    """The words the mode shows that have ``number`` in them."""
    rx, out = re.compile(r"(?<![\d,.])%d(?![\d]|[,.]\d)" % number), []

    def walk(e):
        if isinstance(e, dict):
            for key, v in e.items():
                if key in ("text", "sub", "line", "title", "message") and isinstance(v, str):
                    if rx.search(v) and v not in out:
                        out.append(v)
                else:
                    walk(v)
        elif isinstance(e, list):
            for v in e:
                walk(v)
    walk(program)
    return out


def rows(program, values):
    """``values`` as the page lists them: ``[{"key", "label", "was", "now", "unit", "note"}]``."""
    out = []
    for k in knobs(program):
        now = values.get(k["key"], k["value"])
        if now == k["value"]:
            continue
        said = texts_with(program, k["value"]) if k["value"] > 1 else []
        note = 'Check the words on the screen: "%s" keeps its %d.' % (said[0], k["value"]) if said else ""
        out.append({"key": k["key"], "label": k["label"], "was": k["value"], "now": now, "unit": k["unit"], "note": note})
    if values.get(SCORES, 100) != 100:
        out.append({"key": SCORES, "label": "Every score in the mode", "was": 100, "now": values[SCORES], "unit": "%",
                    "note": ""})
    return out


def picked(values, keys):
    return {k: v for k, v in values.items() if k in set(keys or ())}


# ------------------------------------------------------------------ playing on the desk
class Stopped(Exception):
    """Somebody pressed Stop."""


def _rules(program):
    """The variables a rule looks at. One that is only shown or scored tells no two moments apart."""
    out, feeds, more = set(), [], True
    for i, s, hat in MB._scripts(program):
        if hat.get("kind") == "var_changed":
            out.add(hat.get("var"))
        for _path, b, _ifs in _blocks(s.get("do"), ("scripts", i, "do")):
            op = str(b.get("op"))
            used = {v.get("name") for v in MB._values(b) if v.get("k") == "var"}
            if op in ("set", "change"):
                feeds.append((b.get("var"), used))
            elif op == "if" and _only_shows(b) or op in ("score", "score_weapon") or op != "light_shot" and _SHOWS.match(op):
                continue
            else:
                out |= used
    while more:
        more = False
        for var, used in feeds:
            if var in out and used - out:
                out |= used
                more = True
    return sorted(x for x in out if x)


def _bare(program):
    """``program`` without what only shows something: it plays the same on the desk, many times faster."""
    program = MY.expand(program)
    keep = set(_rules(program))
    for _i, s, _hat in MB._scripts(program):
        for b in MB._walk(s.get("do")):
            if b.get("op") in ("score", "score_weapon"):
                keep |= {v.get("name") for v in MB._values(b) if v.get("k") == "var"}

    def strip(stack):
        out = []
        for b in stack if isinstance(stack, list) else []:
            if not isinstance(b, dict):
                continue
            op = str(b.get("op"))
            if op == "if":
                b = dict(b, then=strip(b.get("then")))
                if b.get("else") is not None:
                    b["else"] = strip(b["else"])
                if not b["then"] and not b.get("else"):
                    continue
            elif op in ("set", "change") and b.get("var") not in keep:
                continue
            elif op not in ("light_shot", "lights_off", "light_mode") and _SHOWS.match(op):
                continue
            out.append(b)
        return out
    return dict(program, scripts=[dict(s, do=strip(s.get("do"))) if isinstance(s, dict) else s
                                  for s in program.get("scripts") or []])


class _DeskBrain(MB.Brain):
    """The bot's Brain, that remembers which way it found from where: the same moments come back in play after play."""
    NODES, FEW = 400, 60                        # looked at for one way; and once it keeps finding none
    TIRED = 12

    def __init__(self, *a, **kw):
        self.ways, self.worths = {}, {}
        self.none, self.gave_up = 0, set()      # searches in a row that found none; where one ended for want of looks
        super().__init__(*a, now=lambda: 0.0, **kw)
        self.vars = _rules(self.program)
        self.new_play()

    def _key(self, sim, shots):
        return self._state(sim), sim.clock // 4000 if sim.has_clock else 0, tuple(shots)

    def _search(self, sim, shots):
        if not self.finish:
            return []
        first = self._key(sim, shots)
        if first in self.ways:
            return self.ways[first]
        if sim is not self.sim and self._key(self.sim, shots) in self.gave_up:
            return []                           # it was not the clock that hid the way
        seen, line, left = {first[0]}, [(sim, (), (first,))], self.FEW if self.none > self.TIRED else self.NODES
        while line and left > 0:
            nxt = []
            for at, way, keys in line:
                for shot in shots + ([None] if self.waits else []):
                    left -= 1
                    if left < 0:
                        break
                    to, done = self._step(at, shot)
                    if done:
                        way = list(way) + [shot]
                        for i, key in enumerate(keys):          # and from each moment on the way
                            self.ways[key] = way[i:]
                        self.none = 0
                        return way
                    if to is None:
                        continue
                    key = self._key(to, shots)
                    if key[0] not in seen:
                        seen.add(key[0])
                        nxt.append((to, way + (shot,), keys + (key,)))
                if left < 0:
                    break
            line = nxt
        self.none += 1
        self.ways[first] = []
        if left < 0:
            self.gave_up.add(first)
        return []

    def _best(self, shots):
        here = self._state(self.sim)
        rows = self.worths.get(here)
        if rows is None:
            rows = self.worths[here] = {}
        for shot in shots:
            if shot not in rows:
                to, _done = self._step(self.sim, shot)
                rows[shot] = None if to is None else (self._state(to), to.points > self.sim.points)
        out = []
        for shot in shots:                      # as MB.Brain._best weighs them
            if rows[shot] is None:
                out.append((-1, self.rng.random(), shot))
                continue
            key, scores_it = rows[shot]
            tried = self.tried.get(shot, 0)
            out.append(((8 if key != here and key not in self.seen else 0) + (4 if shot in self.sim.lit_shots else 0)
                        + (2 if scores_it else 0) + (5 if not tried else 0) - min(tried, 12) * 0.5, self.rng.random(), shot))
        self.seen.add(here)
        return max(out)[2]


class Desk:
    """Plays on the desk model. ``report`` = the :class:`mode_bot.Report` of real plays its timing comes from."""

    def __init__(self, sim, skill, can=None, stop=None):
        self.sim, self.skill = sim, skill if skill in MB.SKILLS else MB.SKILL
        self.can, self.stop = can, stop or (lambda: False)
        self.shot_ms, self.ends_ball, self.shift = MB.AIM_MS + 1500, 0.6, 0.0
        self.seen = []                          # (a program, its real finished plays, its real plays)
        self.known = {}                         # the program as text -> ([was it finished, for each play], played, its brain), at this shift
        self.kin = {}

    def learn(self, program, report):
        """Takes the real plays of ``program`` in."""
        plays = report.counted()
        steps = [s for p in plays for s in p.steps]
        if steps:
            self.shot_ms = int(max(1000, min(15000, 1000.0 * sum(p.secs for p in plays) / len(steps))))
            lost = sum(1 for s in steps if s["how"] == "drain")
            if lost >= 5:
                self.ends_ball = max(0.05, min(1.0, sum(1 for p in plays if p.how == "drain") / float(lost)))
        self.seen.append((program, sum(1 for p in plays if p.finished), len(plays)))

    def fit(self):
        """Finds how much better or worse the desk's player must be to finish as often as the bot did in the game."""
        def off(shift):
            self.shift, self.known = shift, {}
            total = 0.0
            for i, (program, done, n) in enumerate(self.seen):
                total += n * (self.rate(program, LOOK * 2, "fit%d" % i) - done / float(n)) ** 2 if n else 0.0
            return total
        got = {s: off(s) for s in (-0.3, -0.15, 0.0, 0.15, 0.3)}
        for step in (0.075, 0.0375):
            mid = min(got, key=lambda s: (got[s], abs(s)))
            for s in (mid - step, mid + step):
                got[s] = off(s)
        self.shift, self.known = min(got, key=lambda s: (got[s], abs(s))), {}
        return self.shift

    def play(self, brain, rng):
        """One play: was it finished?"""
        brain.rng = rng
        brain.new_play()
        sim, end = brain.sim, MB.GIVE_UP_S * 1000
        hits, drains = brain.skill
        began = sim.now
        while sim.now - began < end:
            want = brain.pick()
            if want == "" and not brain.waits and not sim.has_clock:
                return False
            ms = MB.WAIT_MS if not want else int(self.shot_ms * rng.uniform(0.7, 1.3))
            sim.advance(ms // 2 if want else ms)
            if sim.running and want:
                how, made = brain.roll(want)
                if how == "drain" and rng.random() < self.ends_ball:
                    return False
                if made:
                    was = brain._state(sim)
                    sim.shot(made)
                    brain.tried[made] = brain.tried.get(made, 0) + 1
                    brain.dead[made] = brain.dead.get(made, 0) + 1 if brain._state(sim) == was else 0
                if sim.running:
                    sim.advance(ms - ms // 2)
            if not sim.running:
                return sim.ended_by is not None and id(sim.ended_by) in brain.finish
            sim.events = []
        return False

    def rate(self, program, plays=LOOK, kin=None):
        """The share of ``plays`` plays of ``program`` that is finished. The same luck for every program. Programs of
        one ``kin`` differ only in their times: the way to the finish is the same shots in all of them."""
        key = repr(program)
        done, n, brain = self.known.get(key) or ([], 0, None)
        if brain is None:
            bare = _bare(program)
            brain = _DeskBrain(bare, self.sim(bare), self.can, self.skill)
            if kin is not None:
                brain.ways, brain.worths, brain.gave_up = self.kin.setdefault(kin, (brain.ways, brain.worths, brain.gave_up))
            hits, drains = brain.skill
            brain.skill = (max(0.05, min(0.98, hits + self.shift)), drains)
        end = time.monotonic() + plays * PLAY_S
        while n < plays and (n < FEWEST or time.monotonic() < end):
            if self.stop():
                raise Stopped()
            done.append(bool(self.play(brain, random.Random(7919 * (n + 1)))))
            n += 1
        self.known[key] = (done, n, brain)
        return sum(done) / float(n)

    def beside(self, program, other):
        """How much more often ``program`` is finished than ``other``, over the plays both had: with the same luck, a few
        plays say more of the difference than of the rate."""
        a, b = self.known[repr(program)][0], self.known[repr(other)][0]
        n = min(len(a), len(b))
        return (sum(a[:n]) - sum(b[:n])) / float(n)


# ------------------------------------------------------------------ finding the values
def _nice(k, x):
    """``x`` as somebody would type it into this number."""
    if k["kind"] == "hits" or x < 10:
        n = int(math.floor(x + 0.5))
    else:
        n = int(math.floor(x / 5.0 + 0.5)) * 5
    return max(k["lo"], min(k["hi"], n))


def _ladder(k, up):
    """The values to try for one number, from the nearest to the farthest."""
    v, out = k["value"], []
    if k["kind"] == "hits":
        far = k["hi"] if up else k["lo"]
        steps = [v + d if up else v - d for d in range(1, abs(far - v) + 1)]
        if len(steps) > 8:                              # a big count goes in shares of itself
            steps = [_nice(k, v + (far - v) * i / 8.0) for i in range(1, 9)]
    else:
        steps = [_nice(k, v * m) for m in ((1.15, 1.3, 1.5, 1.75, 2, 2.5, 3, 4) if up else
                                           (0.87, 0.75, 0.65, 0.55, 0.45, 0.35, 0.25))]
    for n in steps:
        if n != v and (n > v) == up and n not in out:
            out.append(n)
    return out


def _cost(known, values):
    """How far a set is from the mode as it is: the smaller, the better."""
    return sum(0.25 + abs(math.log(max(v, 0.5) / float(known[k]["value"]))) for k, v in values.items())


def search(program, target, desk, skip=(), tell=None, now=time.monotonic):
    """The set of values that brings ``program`` closest to being finished in ``target`` (0 to 1) of the plays:
    ``{"values": {key: value}, "rate": what the desk says of it, "moves": how many numbers matter}``. ``skip`` = sets
    played already; ``tell(part 0 to 1)`` hears how far it is."""
    tell, began = tell or (lambda _part: None), now()

    def late(part):
        return now() - began > SEARCH_S * part
    skip = [dict(s) for s in skip]
    all_knobs = knobs(program)[:KNOBS_MAX]
    by_key = {k["key"]: k for k in all_knobs}

    def play(values, plays=LOOK):
        kin = repr((id(program), sorted((k, v) for k, v in values.items() if by_key[k]["kind"] == "hits")))
        changed = put(program, values) if values else program
        rate = desk.rate(changed, plays, kin)
        return max(0.0, min(1.0, base + desk.beside(changed, program))) if values else rate
    base = play({}, SURE)
    easier = target > base
    least = 0.0 if easier else target * 0.4             # a mode made harder can still be finished
    seen = []                                           # (rate, values)

    def look(values, plays=LOOK):
        rate = play(values, plays)
        if values and values not in skip:
            seen.append((rate, dict(values)))
        return rate

    def closes(ladders):
        """Along these ladders together, the two sets around the target."""
        most = max(len(x) for x in ladders.values())

        def at(i):
            out = {}
            for key, steps in ladders.items():
                j = int(math.ceil(i * len(steps) / float(most))) - 1
                if j >= 0:
                    out[key] = steps[min(j, len(steps) - 1)]
            return out
        lo, hi = 0, most                                # lo falls short of the target, hi is past it
        if (look(at(hi)) < target) == easier:
            return None
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if (look(at(mid)) < target) == easier:
                lo = mid
            else:
                hi = mid
        return at(lo), at(hi)

    # what each number does by itself, as far as it goes
    useful = []
    for i, k in enumerate(all_knobs):
        if late(0.5):
            break
        ways = (True, False) if k["easier"] == 0 else ((k["easier"] > 0) == easier,)
        for up in ways:
            steps = _ladder(k, up)
            if not steps:
                continue
            most = None
            for n in (steps[-1], steps[len(steps) // 2]):       # the farthest may be too far to be played at all
                rate = look({k["key"]: n})
                got = ((rate - base) * (1 if easier else -1), n)
                if rate >= least and (most is None or got > most):
                    most = got
                if rate >= least and got[0] >= EFFECT:
                    break
            if most is None:
                continue
            if most[0] >= EFFECT:
                useful.append((most[0], k["key"], steps[:steps.index(most[1]) + 1]))
        tell(0.5 * (i + 1) / len(all_knobs))
    useful.sort(key=lambda x: -x[0])
    useful = [u for n, u in enumerate(useful) if u[1] not in {x[1] for x in useful[:n]}][:4]
    ladders = {key: steps for _e, key, steps in useful}

    short = []
    clocks = {k["key"]: _ladder(k, easier) for k in all_knobs if k["kind"] in ("seconds", "add_time", "set_time")}
    clocks = {key: steps for key, steps in clocks.items() if steps}
    if len(clocks) > 1:                                 # each alone may do nothing while the others give the time back
        got = closes(clocks)
        if got:
            short.append(got)
    for key, steps in ladders.items():
        got = closes({key: steps}) if not late(0.75) else None
        if got:
            short.append(got)
    tell(0.65)
    for n in range(2, len(useful) + 1):                 # several of them, each a little
        got = closes({key: ladders[key] for _e, key, _s in useful[:n]}) if not late(0.75) else None
        if got:
            short.append(got)
    # a count that jumps over the target is helped the rest of the way by another number
    for got in short[:4]:
        for values in got:
            if not values or late(0.85) or abs(play(values) - target) <= NEAR / 200.0:
                continue
            under = (play(values) < target) == easier
            if not under:
                continue
            for key, steps in ladders.items():
                if key in values:
                    continue
                for n in steps[:4]:
                    if (look(dict(values, **{key: n})) < target) != easier:
                        break
    tell(0.8)

    def worth(row):
        miss = abs(row[0] - target)
        return max(0.0, miss - 0.02) * 30 + _cost(by_key, row[1])
    best, done = [], []
    for rate, values in sorted(seen, key=worth):
        if values not in done and rate >= least:
            done.append(values)
    for i, values in enumerate(done[:2 if late(1.0) else 6]):               # those left are played often enough to tell them apart
        best.append((play(values, SURE), values))
        tell(0.8 + 0.2 * (i + 1) / 6)
    if not best:
        return {"values": {}, "rate": base, "base": base, "moves": len(useful)}
    rate, values = min(best, key=worth)
    if abs(rate - target) >= abs(base - target) - 0.03:
        return {"values": {}, "rate": base, "base": base, "moves": len(useful)}
    return {"values": values, "rate": rate, "base": base, "moves": len(useful)}


# ------------------------------------------------------------------ judging a report
def share(report):
    """``(finished, counted)`` of a :class:`mode_bot.Report`."""
    plays = report.counted()
    return sum(1 for p in plays if p.finished), len(plays)


def near(done, plays, target):
    """Is ``done`` of ``plays`` close enough to ``target`` percent?"""
    return plays > 0 and abs(100.0 * done / plays - target) <= NEAR


def blocked(program, report):
    """Why no value of a number can help, in words, or ""."""
    if not MB.finish_rule(program):
        return "This mode cannot be finished: no shot leads to an End the mode block. Add one first."
    done, plays = share(report)
    if not plays:
        return "The game's own modes cut every play short, so there is nothing to go by."
    if done:
        return ""
    never = next((s["name"] for s in report.shots() if s["status"] == "never"), "")
    return "The ball made %s, but the mode never counted it. Fix that first: no other number helps." % never if never else ""


def no_path(report):
    """The first shot of the mode the bot cannot hit on this game, or ""."""
    return next((s["name"] for s in report.shots() if s["status"] == "cannot"), "")


def score_percent(before, after):
    """What every score is scaled to so the middle score stays ``before`` though the plays now give ``after``."""
    if not before or not after:
        return 100
    return int(max(25, min(400, round(100.0 * before / after / 5.0) * 5)))
