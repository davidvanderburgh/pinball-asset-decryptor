"""A bot plays a Blocks mode and says whether it can be finished (PAD-2554): the part every platform shares.

The emulator plays the mode; this module decides what to shoot at and adds up what happened. Nothing here knows a
maker: the platform hands :class:`Brain` a desk model of the program (Stern's is ``blocks_sim.Sim``) and flies what it
picks, and hands :class:`Play` what the running mode counted (the block counts of :mod:`.block_watch`).

* :func:`needed_shots` - the shots a program waits for while it runs, and the blocks each one runs.
* :func:`finish_rule` - which of its End the mode blocks count as finishing it.
* :class:`Brain` - what to shoot next: the shortest way to a finish on the desk model, else what gets the mode on.
* :class:`Report` - finish rate, scores, times and a line for every shot.

"Reached" is judged by the game, never by the desk model: a shot counts when one of the blocks under it ran. A hat
that ran into an If which said no is not a shot reached, or a stage nobody can get to would look fine.
"""
from __future__ import annotations

import random
import statistics
import threading
import time

from . import block_watch
from . import my_blocks as MY

PLAYS = 20
PLAYS_MAX = 200
SPEED = 4                       # times normal, while the bot plays
WATCH_SPEED = 1                 # while somebody watches it
GIVE_UP_S = 300                 # game seconds after which a play is stopped: "gave up"
AIM_MS = 2500                   # what one shot takes, about: the ball's flight and the aim
WAIT_MS = 2000                  # holding the ball instead
SEARCH_NODES = 1500
SEARCH_S = 0.12
#: a shot made this often in a row with nothing to show for it is left alone while there is another
DEAD_AFTER = 2

#: how good the bot is: the share of its shots that go where it aimed, and of its misses, the share that drains
SKILLS = {"beginner": (0.40, 0.22), "average": (0.62, 0.18), "good": (0.85, 0.12)}
SKILL = "average"

ANY, LIT = "*", "lit"           # a combo step's any shot, and any lit one
#: hats that run by the clock, not by the player
_CLOCK_HATS = ("timer_done", "seconds_left", "every", "ball_end", "drain", "ball_saved", "mode_end")
#: blocks that only get a mode going, as a start shot's script has them
_STARTERS = ("start_mode", "light_mode", "unlight_mode")
#: blocks that show the mode is played: a script with one is not only a start rule
_PLAYS = ("score", "end_mode", "light_shot", "lights_off", "add_time", "set_time")


def offered(mfr):
    """Can a bot play this maker's Blocks modes?"""
    return block_watch.offered(mfr)         # it plays by what the watch says of the blocks


# ------------------------------------------------------------------ reading a program
def _walk(stack):
    for b in stack if isinstance(stack, list) else []:
        if isinstance(b, dict):
            yield b
            yield from _walk(b.get("then"))
            yield from _walk(b.get("else"))


def _values(e):
    """Every value and condition inside a block or a value."""
    if isinstance(e, dict):
        if e.get("k"):
            yield e
        for key, v in e.items():
            if key not in ("then", "else", "do", "hat"):
                yield from _values(v)
    elif isinstance(e, list):
        for v in e:
            yield from _values(v)


def _scripts(program):
    return [(i, s, s.get("hat") if isinstance(s.get("hat"), dict) else {})
            for i, s in enumerate(MY.expand(program).get("scripts") or []) if isinstance(s, dict)]


def combo_shots(hat):
    """The shots a combo names, each once ("any shot" and "a lit shot" name none)."""
    out = []
    for step in hat.get("shots") if isinstance(hat.get("shots"), list) else []:
        for x in step if isinstance(step, list) else [step]:
            if x and x not in (ANY, LIT) and x not in out:
                out.append(x)
    return out


def _only_starts(hat, stack):
    """A script that is there to start the mode, not to be played in it."""
    if hat.get("when") == "idle":
        return True
    ops = {b.get("op") for b in _walk(stack) if not (b.get("op") in ("start_mode", "end_mode") and b.get("mode"))}
    return hat.get("when") != "running" and bool(ops & set(_STARTERS)) and not ops & set(_PLAYS)


def needed_shots(program):
    """One line a shot (or combo) the running mode waits for, in the program's order: ``{"key", "name", "shots",
    "combo", "ids"}``. ``ids`` are the blocks that show it counted; none for a shot only lit or only counted."""
    program = MY.expand(program)              # PAD-2711: the blocks of the user's own opened up
    index = block_watch.block_ids(program)    # several ids share a path inside one of those
    by_id = [b for _p, b in index]
    lines, at = [], {}

    def line(name, shots, combo=False):
        key = ("combo:" if combo else "") + name
        if key not in at:
            at[key] = {"key": key, "name": name, "shots": list(shots), "combo": combo, "ids": []}
            lines.append(at[key])
        return at[key]

    named = []
    for i, s, hat in _scripts(program):
        kind = hat.get("kind")
        if _only_starts(hat, s.get("do")):
            continue
        if kind == "shot" and hat.get("shot"):
            row = line(hat["shot"], [hat["shot"]])
        elif kind == "combo" and combo_shots(hat):
            row = line(str(hat.get("name") or "").strip() or " + ".join(combo_shots(hat)), combo_shots(hat), True)
        else:
            row = None
        inside = [n for n, (p, _b) in enumerate(index) if p.startswith("scripts/%d/do/" % i)]
        if row is not None:
            row["ids"] += [n for n in inside if by_id[n].get("op") != "if"]
        for b in _walk(s.get("do")):
            if b.get("op") == "light_shot" and b.get("pattern") != "off":
                named.append(b.get("shot"))
            named += [v.get("shot") for v in _values(b) if v.get("k") in ("hits", "mode_hits")]
    for shot in named:
        if shot and shot not in (ANY, LIT):
            line(shot, [shot])
    return lines


def finish_rule(program):
    """The ids of the End the mode blocks that finish the mode, or none: then only its clock (or a drain) ends it.
    With any marked as won, those only. An end that comes by the clock is no finish, unless the timer that brings it
    is itself started by a shot (a last screen shown for a moment)."""
    ids = block_watch.block_ids(program)
    ends = [(n, path, b) for n, (path, b) in enumerate(ids) if b.get("op") == "end_mode" and not b.get("mode")]
    won = [n for n, _p, b in ends if b.get("won")]
    if won:
        return won
    hats = {i: hat for i, _s, hat in _scripts(program)}
    earned = {b.get("timer") for _i, s, hat in _scripts(program)
              if hat.get("kind") in ("shot", "any_shot", "combo", "switch", "drop_hit", "var_changed")
              and not _only_starts(hat, s.get("do"))
              for b in _walk(s.get("do")) if b.get("op") == "timer_start"}
    out = []
    for n, path, _b in ends:
        hat = hats.get(int(path.split("/")[1])) or {}
        if hat.get("kind") not in _CLOCK_HATS or hat.get("kind") == "timer_done" and hat.get("timer") in earned:
            out.append(n)
    return out


def _deciding(program):
    """The variables something is decided by (an If, a clock, a stage), not the ones that only add up points."""
    out, more = set(), True
    feeds = []                                  # (variable, the variables its new value is made of)
    for _i, s, hat in _scripts(program):
        if hat.get("kind") == "var_changed":
            out.add(hat.get("var"))
        for b in _walk(s.get("do")):
            used = {v.get("name") for v in _values(b) if v.get("k") == "var"}
            if b.get("op") in ("set", "change"):
                feeds.append((b.get("var"), used))
            elif b.get("op") not in ("score", "hud_text", "hud_award"):
                out |= used
    while more:
        more = False
        for var, used in feeds:
            if var in out and used - out:
                out |= used
                more = True
    return sorted(x for x in out if x)


def _button(shot):
    """A button on the cabinet: pressed, never missed, and no ball ends up at it by accident."""
    return "button" in shot.lower()


# ------------------------------------------------------------------ what to shoot next
class Brain:
    """``sim`` = a desk model of ``program`` that is not running yet; ``can`` = the shots this game's bot can hit
    (None: any)."""

    def __init__(self, program, sim, can=None, skill=SKILL, seed=0, now=time.monotonic):
        if MY.expand(program) is not program:   # PAD-2711: with its own blocks opened up, the desk's very blocks
            program = sim.p
        self.program, self.fresh = program, sim
        self.skill = SKILLS.get(skill) or SKILLS[SKILL]
        self.rng = random.Random(seed)
        self.clock = now
        self.finish = {id(b) for n, (_p, b) in enumerate(block_watch.block_ids(program))
                       if n in set(finish_rule(program))}
        self.vars = _deciding(program)
        names = []
        kinds = set()
        for line in needed_shots(program):
            names += [x for x in line["shots"] if x not in names]
        for _i, s, hat in _scripts(program):
            kinds.add(hat.get("kind"))
            if hat.get("kind") == "combo" and any(x == ANY or isinstance(x, list) and ANY in x
                                                  for x in hat.get("shots") or []):
                kinds.add("any_shot")
        self.named = names
        self.can = None if can is None else set(can)
        self.any = bool(kinds & {"any_shot", "switch"})
        self.waits = bool(kinds & {"timer_done", "seconds_left", "every"})
        self.counted = {v.get("shot") for _i, s, _h in _scripts(program) for b in _walk(s.get("do"))
                        for v in _values(b) if v.get("k") in ("hits", "mode_hits")}
        self.others = sorted(n for n in self.can - set(names) if not _button(n)) if self.can else []
        self.new_play()

    def new_play(self):
        """A play begins: the mode has just started."""
        self.sim = self.fresh.copy()
        self.sim.events = []
        self.sim.start()
        self.seen = {self._state(self.sim)}
        self.tried = {}
        self.dead = {}                          # shot -> made in a row with nothing to show
        self.plan = []

    def _state(self, sim):
        return (sim.running, tuple(sim.vars.get(v, 0) for v in self.vars), tuple(sorted(sim.lit_shots)),
                tuple(sorted((i, at) for i, (at, _l) in sim.combo_at.items() if at)), tuple(sorted(sim.timers)),
                tuple(sorted((k, n) for k, n in sim.mode_hits.items() if k in self.counted)),
                tuple(sorted((k, n) for k, n in sim.hits.items() if k in self.counted)))

    def sync(self, live, names=((), ())):
        """The running game's own numbers over the model's: ``live`` as :class:`block_watch.Watch` keeps them,
        ``names`` = the variables' and the timers' names, in its order."""
        sim = self.sim
        for name, v in zip(names[0], live.get("vars") or ()):
            if name in sim.vars:
                sim.vars[name] = v
        sim._vc_sync()
        if len(live.get("timers") or ()) >= len(names[1]):
            sim.timers = {n: sim.now + ms for n, ms in zip(names[1], live.get("timers") or ()) if ms is not None and ms >= 0}
        if live.get("secs") is not None and sim.has_clock:
            sim.clock = max(0, int(live["secs"])) * 1000

    def passed(self, ms):
        """``ms`` of the game went by."""
        if ms > 0:
            self.sim.advance(int(ms))
        self._keep()

    def flew(self, shot, counted=True):
        """The ball made ``shot``; ``counted``: a block of the mode ran for it."""
        was = self._state(self.sim)
        self.sim.shot(shot)
        self.tried[shot] = self.tried.get(shot, 0) + 1
        # a shot that is only counted up for now (three hits light it) is not a dead one
        self.dead[shot] = 0 if counted else self.dead.get(shot, 0) + (1 if self._state(self.sim) == was else 0.1)
        self._keep()

    def _keep(self):
        """The game says when the mode is over; a model that thinks so too early goes on."""
        if not self.sim.running:
            keep = dict(self.sim.vars)
            self.sim.running = True
            self.sim.vars = keep
            self.sim.clock = max(self.sim.clock, 1000)
        self.sim.events = []

    # ---- choosing
    def shots(self):
        """What it can aim at: the shots the mode names, and one or two others when any shot will do."""
        out = [x for x in self.named if self.can is None or x in self.can]
        if self.any or not out:
            spare = [x for x in self.others if x not in out]
            out += self.rng.sample(spare, min(2, len(spare)))
        return out

    def _step(self, sim, shot):
        """The model after ``shot`` (None: the ball held a while), or None when that ended the mode unfinished;
        and whether it finished it."""
        to = sim.copy()
        to.events = []
        to.ended_by = None
        if shot is None:
            to.advance(WAIT_MS)
        else:
            to.advance(AIM_MS)
            if to.running:
                to.shot(shot)
        done = not to.running and id(to.ended_by) in self.finish and to.ended_by is not None
        return (to if to.running or done else None), done

    def _search(self, sim, shots):
        """The first shot of the shortest way to a finish, as the whole way; [] when none was found."""
        if not self.finish:
            return []
        end = self.clock() + SEARCH_S / 2
        seen, line, nodes = {self._state(sim)}, [(sim, ())], 0
        while line:
            nxt = []
            for at, way in line:
                for shot in shots + ([None] if self.waits else []):
                    nodes += 1
                    if nodes > SEARCH_NODES or self.clock() > end:
                        return []
                    to, done = self._step(at, shot)
                    if done:
                        return list(way) + [shot]
                    if to is None:
                        continue
                    key = self._state(to)
                    if key not in seen:
                        seen.add(key)
                        nxt.append((to, way + (shot,)))
            line = nxt
        return []

    def pick(self):
        """The shot to aim at now; None = hold the ball a moment; "" = there is nothing it could shoot."""
        shots = self.shots()
        if not shots:
            return ""
        alive = [x for x in shots if self.dead.get(x, 0) < DEAD_AFTER] or shots
        way = self._search(self.sim, alive)
        if not way and self.sim.has_clock:      # no time for it, by the model: go for it all the same
            longer = self.sim.copy()
            longer.clock = max(longer.clock, 3600 * 1000)
            way = self._search(longer, alive)
        if way:
            return way[0]
        return self._best(alive)

    def _best(self, shots):
        """No finish in sight: a new state first, then a lit shot, a scoring one, one not tried yet."""
        here = self._state(self.sim)
        rows = []
        for shot in shots:
            to, _done = self._step(self.sim, shot)
            if to is None:
                rows.append((-1, self.rng.random(), shot))
                continue
            key = self._state(to)
            tried = self.tried.get(shot, 0)
            worth = (8 if key != here and key not in self.seen else 0) + (4 if shot in self.sim.lit_shots else 0) \
                + (2 if to.points > self.sim.points else 0) + (5 if not tried else 0) - min(tried, 12) * 0.5
            rows.append((worth, self.rng.random(), shot))
        self.seen.add(here)
        return max(rows)[2]

    def roll(self, shot):
        """What becomes of an aimed shot: ("hit", shot), ("soft", None) - it bounces off and comes back -,
        ("stray", another shot) or ("drain", None)."""
        if _button(shot):
            return "hit", shot
        hits, drains = self.skill
        if self.rng.random() < hits:
            return "hit", shot
        x = self.rng.random()
        if x < drains:
            return "drain", None
        near = [n for n in (self.can or self.named) if n != shot and not _button(n)]
        if near and x < drains + 0.3:
            return "stray", self.rng.choice(sorted(near))
        return "soft", None


# ------------------------------------------------------------------ what happened
#: how a play ended -> the words after "N plays"
ENDS = {"finished": "finished the mode", "time": "ran out of time", "drain": "lost the ball",
        "block": "ended by a block that is not its finish", "stock": "cut short by a mode of the game's own",
        "gave_up": "gave up after 5 minutes of play", "game": "ended with the game", "other": "ended another way"}


def how_ended(why, finished):
    """A log's reason (``END (<why>)``) as a key of ENDS."""
    if finished:
        return "finished"
    w = str(why or "").lower()
    for key, words in (("gave_up", ("gave up",)), ("stock", ("own mode", "another mode", "the game's")),
                       ("time", ("time ran out", "time", "clock")), ("drain", ("ball", "drain")),
                       ("block", ("a block", "its blocks", "its code")), ("game", ("game",))):
        if any(x in w for x in words):
            return key
    return "other"


class Play:
    """One play. ``before`` / ``hits`` are the mode's block counts as it started and since."""

    def __init__(self, n, before=None):
        self.n = n
        self.before = dict(before or {})
        self.ran = {}                           # block id -> how often it ran in this play
        self.flown = {}                         # shot -> times the ball made it
        self.aimed = {}
        self.steps = []                         # each shot in its order (:meth:`step`)
        self.score = 0
        self.secs = 0.0
        self.how = ""

    def step(self, aim, how, made=None, path=None):
        """A shot aimed at ``aim`` and what became of it: ``how`` is one of :meth:`Brain.roll`'s words or "press" (a
        button), ``made`` the shot the ball made, ``path`` the way it rolled as [[x, y], ...] on the title's playfield
        picture. "counted" is set once a block of the mode has run for it."""
        self.steps.append({"aim": aim, "how": how, "made": made, "counted": False, "path": path or []})
        return self.steps[-1]

    def finisher(self):
        """The number (from 0) of the step that finished the mode, or None."""
        if not self.finished:
            return None
        for want in ("counted", "made"):
            for i in range(len(self.steps) - 1, -1, -1):
                if self.steps[i][want]:
                    return i
        return None

    def stuck(self, can_finish=True):
        """The shot a play that was not finished got no further than: ``{"shot", "why", "times"}``, or None.
        why: "never" (made ``times`` times, and not once did it count), "missed" (aimed at ``times`` times, never made),
        "again" (it counted before, then no more) or "last" (it counted, and the play was over)."""
        if self.finished or self.how in ("stock", "game", "block") or not self.steps:
            return None
        ok = {s["made"] for s in self.steps if s["counted"]}
        last = max((i for i, s in enumerate(self.steps) if s["counted"]), default=-1)
        since = self.steps[last + 1:]
        aimed = [s["aim"] for s in since]

        def most(steps, key, among):
            n = {}
            for s in steps:
                if s[key] in among:
                    n[s[key]] = n.get(s[key], 0) + 1
            return max(n.items(), key=lambda x: x[1]) if n else None

        new = set(aimed) - ok                       # what it still had to do, before what it had done already
        got = most(self.steps, "made", new)
        if got:
            return {"shot": got[0], "why": "never", "times": got[1]}
        if not can_finish:
            return None
        got = most(since, "aim", new)
        if got:
            return {"shot": got[0], "why": "missed", "times": got[1]}
        got = most(since, "made", set(aimed))
        if got:
            return {"shot": got[0], "why": "again", "times": got[1]}
        if since:
            shot, times = most(since, "aim", set(aimed))
            return {"shot": shot, "why": "missed", "times": times}
        return {"shot": self.steps[last]["made"], "why": "last", "times": 1}

    def count(self, hits):
        """Takes the counts so far; the ids that ran since the last look."""
        new = {i: c - self.before.get(i, 0) for i, c in (hits or {}).items() if c > self.before.get(i, 0)}
        fresh = {i for i, c in new.items() if c > self.ran.get(i, 0)}
        self.ran = new
        return fresh

    def aim(self, shot):
        self.aimed[shot] = self.aimed.get(shot, 0) + 1

    def flew(self, shot):
        self.flown[shot] = self.flown.get(shot, 0) + 1

    def end(self, why, score, secs, finish):
        self.score, self.secs = int(score or 0), round(float(secs or 0), 1)
        self.how = how_ended(why, any(self.ran.get(i) for i in finish))
        return self

    @property
    def finished(self):
        return self.how == "finished"


def _spread(values):
    if not values:
        return None
    return {"mid": round(statistics.median(values), 1), "low": min(values), "high": max(values)}


class Report:
    """What the plays add up to. ``can``: the shots the bot can hit on this game (None: all)."""

    def __init__(self, program, can=None, skill=SKILL, wanted=PLAYS):
        self.lines = needed_shots(program)
        self.finish = finish_rule(program)
        self.can = None if can is None else set(can)
        self.skill, self.wanted = skill, wanted
        self.plays = []                         # by number; a new list each time: games in other threads add to it
        self._lock = threading.RLock()

    def add(self, play):
        with self._lock:
            self.plays = sorted(self.plays + [play], key=lambda p: p.n)

    def counted(self):
        """The plays the finish rate is made of: one the game's own mode cut short says nothing about this one."""
        return [p for p in self.plays if p.how not in ("stock", "game")]

    def shots(self):
        """``[{"name", "combo", "status", "flown", "aimed", "plays", "dead", "blocks"}]``, the unreached first.
        status: "made", "partly" (some of its blocks never ran), "never" (made, but it never counted), "unwanted"
        (nobody had a reason to shoot it), "missed" (aimed at, never hit) or "cannot" (the bot cannot hit it)."""
        out = []
        for ln in self.lines:
            flown = min(sum(p.flown.get(x, 0) for p in self.plays) for x in ln["shots"])
            aimed = max(sum(p.aimed.get(x, 0) for p in self.plays) for x in ln["shots"])
            ran = {i for i in ln["ids"] if any(p.ran.get(i) for p in self.plays)}
            if ln["ids"]:
                reached = sum(1 for p in self.plays if any(p.ran.get(i) for i in ln["ids"]))
            else:
                reached = sum(1 for p in self.plays if all(p.flown.get(x) for x in ln["shots"]))
            if reached:
                status = "partly" if len(ran) < len(set(ln["ids"])) else "made"
            elif self.can is not None and any(x not in self.can for x in ln["shots"]):
                status = "cannot"
            elif flown:
                status = "never"
            else:
                status = "missed" if aimed else "unwanted"
            out.append({"name": ln["name"], "combo": ln["combo"], "status": status, "flown": flown, "aimed": aimed,
                        "plays": reached, "dead": len(set(ln["ids"])) - len(ran), "blocks": len(set(ln["ids"]))})
        return sorted(out, key=lambda r: {"made": 2, "partly": 1}.get(r["status"], 0))

    def best(self):
        """The number of the play to look at first: the quickest finished one, else the one in which most counted."""
        done = [p for p in self.plays if p.finished]
        if done:
            return min(done, key=lambda p: (p.secs, p.n)).n
        plays = self.counted() or self.plays
        return max(plays, key=lambda p: (sum(s["counted"] for s in p.steps), len(p.steps), -p.n)).n if plays else 0

    def game(self, n):
        """One play with its shots, for the playfield picture, or None. Not in :meth:`state`: that goes to the page
        again after every play, and the paths of 200 plays are megabytes."""
        p = next((p for p in list(self.plays) if p.n == n), None)
        if p is None:
            return None
        return {"n": p.n, "how": p.how, "words": ENDS[p.how], "score": p.score, "secs": p.secs,
                "steps": [dict(s) for s in p.steps], "finisher": p.finisher(), "stuck": p.stuck(bool(self.finish))}

    def state(self):
        """The report as the page takes it (plain values only)."""
        with self._lock:
            return self._state()

    def _state(self):
        counted = self.counted()
        done = [p for p in counted if p.finished]
        ends = {}
        for p in self.plays:
            ends[p.how] = ends.get(p.how, 0) + 1
        return {"plays": len(self.plays), "wanted": self.wanted, "counted": len(counted), "finished": len(done),
                "can_finish": bool(self.finish), "skill": self.skill, "best": self.best(),
                "score": _spread([p.score for p in counted]), "secs": _spread([p.secs for p in counted]),
                "done_secs": _spread([p.secs for p in done]),
                "ends": [{"how": k, "words": ENDS[k], "n": ends[k]} for k in ENDS if ends.get(k)],
                "shots": self.shots(), "rows": [{"n": p.n, "how": p.how, "words": ENDS[p.how], "score": p.score,
                                                 "secs": p.secs} for p in self.plays]}
