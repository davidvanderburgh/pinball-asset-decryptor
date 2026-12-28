"""A Blocks mode for a Stern card from a sentence (PAD-2607).

:mod:`...core.mode_writer` turns the sentence into a plan (:mod:`...core.mode_words` has its shape) and has held it
against the sentence; :func:`build` turns the plan into a Blocks program, the same JSON the Blocks page edits. What it
makes is meant to be read and changed by hand afterwards, so it uses the plainest blocks that do the job."""
from __future__ import annotations

from ...core import mode_words as W
from ...core import mode_writer
from . import block_modes as BM
from . import mode_project as MP

#: What a sentence can ask for -> the part of the card it needs.
_PARTS = {"multiball": "multiball", "save": "ball_save", "say": "screen", "shake": "shaker", "show": "shows"}
MULTIBALL_SAVE = 10             # seconds, the block's own default
SHAKE_MS = 500


def can(p):
    """Which of ``mode_writer.EXTRAS`` the modes of title *p* can do."""
    return {x for x, part in _PARTS.items() if p.can(part)}


def start_shot(p, taken=()):
    """The shot that starts a mode when the sentence names none: one no other mode starts on."""
    names = MP.playfield_shots(p)
    first = [p.example_start_shot] if p.example_start_shot in names else []
    free = [n for n in first + names if n not in taken]
    return (free or first or names or [""])[0]


# ---- small pieces of a program -------------------------------------------------------------------------------------
def _num(v):
    return {"k": "num", "v": v}


def _var(name):
    return {"k": "var", "name": name}


def _op(op, a, b):
    return {"k": "op", "op": op, "a": a, "b": b}


def _cmp(op, a, b):
    return {"k": "cmp", "op": op, "a": a, "b": b}


def _all(conds):
    """*conds* and'ed in halves: an expression goes ten deep at most."""
    if len(conds) == 1:
        return conds[0]
    half = len(conds) // 2
    return {"k": "and", "a": _all(conds[:half]), "b": _all(conds[half:])}


def _if(conds, then, other=None):
    return [{"op": "if", "cond": _all(conds), "then": then, "else": other}] if conds else then


class _Builder:
    def __init__(self, plan, p):
        self.plan, self.p = plan, p
        self.vars, self.start, self.end, self.any = [], [], [], []
        self.shots, self.lefts, self.ticks = {}, [], []     # shot -> blocks; [(seconds, blocks)]; every second
        self.screen = False
        self.lit = p.can("lights")

    def var(self, name, reset="mode"):
        base, n = name, 2
        while any(v["name"] == name for v in self.vars):
            name, n = "%s %d" % (base, n), n + 1
        self.vars.append({"name": name, "reset": reset})
        return name

    def on_shot(self, shot, blocks):
        self.shots.setdefault(shot, []).extend(blocks)

    def light(self, shot):
        return [{"op": "light_shot", "shot": shot, "color": self.plan["color"], "pattern": "blink"}] if self.lit else []

    def dark(self, shot):
        return [{"op": "lights_off", "shot": shot}] if self.lit else []

    # -- what a rule does
    def points(self, a):
        """``(expression, blocks behind the score)`` of a score action."""
        n, how = a["points"], a.get("how")
        if how == "falling":
            low, secs = a.get("to") or 0, self.plan["seconds"]
            fall = _op("/", _op("*", _num(n - low), {"k": "secs_left"}), _num(secs))
            fall = _op("*", _op("/", fall, _num(10)), _num(10))         # a pinball score ends in a 0
            return (_op("+", _num(low), fall) if low else fall), []
        if how == "growing":
            more = self.var("bonus")
            return _op("+", _num(n), _var(more)), [{"op": "change", "var": more, "by": _num(a.get("step") or n)}]
        return _num(n), []

    def actions(self, rule):
        out, last = [], []
        saves = [a["seconds"] for a in rule["do"] if a["do"] == "save"]
        balls = any(a["do"] == "multiball" for a in rule["do"])
        for a in rule["do"]:
            kind = a["do"]
            if kind == "score":
                expr, more = self.points(a)
                out += [{"op": "score", "points": expr}] + more
            elif kind == "add":
                out.append({"op": "add_time", "seconds": _num(a["seconds"])})
            elif kind == "multiball":
                out.append({"op": "multiball", "balls": a["balls"], "save": min(60, saves[0] if saves else MULTIBALL_SAVE)})
            elif kind == "save" and not (balls and a["seconds"] <= 60):
                out.append({"op": "ball_save", "seconds": a["seconds"]})
            elif kind == "say":
                self.screen = True
                out.append({"op": "words", "text": a["text"], "value": None})
            elif kind == "shake":
                most = (tuple(self.p.shake_max_ms or ()) + (SHAKE_MS,) * 4)[BM.SHAKE_STRENGTH["hard"]]
                out.append({"op": "shake", "ms": _num(min(SHAKE_MS, most)), "strength": "hard"})
            elif kind == "show":
                out.append({"op": "show", "show": "burst"})
            elif kind == "end":
                last = [{"op": "end_mode"}]
        return out + last

    # -- when it does it
    def rule(self, rule):
        w, do = rule["when"], self.actions(rule)
        on = w["on"]
        conds = []
        if w.get("after"):
            conds.append(_cmp("<=", {"k": "secs_left"}, _num(w["after"])))
        if w.get("before"):
            conds.append(_cmp(">", {"k": "secs_left"}, _num(w["before"])))
        if on == "start":
            self.start += do
        elif on == "end":
            self.end += [b for b in do if b["op"] != "end_mode"]
        elif on == "left":
            self.lefts.append((w["seconds"], do))
        elif on == "any":
            self.any += _if(conds, do)
        elif on == "shots":
            nth = w.get("nth")
            count = self.var("hits") if nth else ""
            for shot in w["shots"]:
                if nth:
                    self.on_shot(shot, _if(conds, [{"op": "change", "var": count, "by": _num(1)}]
                                           + _if([_cmp("=", _var(count), _num(nth))], do)))
                else:
                    self.on_shot(shot, _if(conds, do))
        elif on == "all":
            paid = self.var("all made")
            made = [_cmp(">=", {"k": "mode_hits", "shot": s}, _num(1)) for s in w["shots"]]
            for shot in w["shots"]:
                self.on_shot(shot, self.dark(shot) + _if(
                    [_cmp("=", _var(paid), _num(0))] + conds + made,
                    [{"op": "set", "var": paid, "value": _num(1)}] + do))
        elif on == "order":
            self.order(w["shots"], conds, do)

    def order(self, shots, conds, do):
        """One after another. A shot has one chain of ifs, so one that comes twice is not taken twice by one hit."""
        step = self.var("next shot")
        for shot in dict.fromkeys(shots):
            chain = None
            for i in reversed([i for i, s in enumerate(shots) if s == shot]):
                if i + 1 < len(shots):
                    then = [{"op": "set", "var": step, "value": _num(i + 1)}] + self.dark(shot) + self.light(shots[i + 1])
                else:
                    then = [{"op": "set", "var": step, "value": _num(0)}] + self.dark(shot) + self.light(shots[0]) + do
                    then = _if(conds, then)
                chain = _if([_cmp("=", _var(step), _num(i))], then, chain)
            self.on_shot(shot, chain)

    def lights(self):
        """What the player should shoot is lit from the start; in an order, only the first one."""
        lit = []
        for r in self.plan["rules"]:
            w = r["when"]
            if w["on"] in ("shots", "all"):
                lit += w["shots"]
            elif w["on"] == "order":
                lit += w["shots"][:1]
        return [b for shot in dict.fromkeys(lit) for b in self.light(shot)]

    def program(self):
        plan = self.plan
        # a rule that ends the mode goes behind those that pay for the same hit
        for r in sorted(plan["rules"], key=lambda r: any(a["do"] == "end" for a in r["do"])):
            self.rule(r)
        balls = [a for r in plan["rules"] for a in r["do"] if a["do"] == "multiball"]
        if not plan["seconds"] and balls:                   # no clock: over when one ball is left
            more = self.var("multiball on")
            self.ticks += _if([_cmp(">=", {"k": "balls"}, _num(2))], [{"op": "set", "var": more, "value": _num(1)}],
                              _if([_cmp("=", _var(more), _num(1))], [{"op": "end_mode"}]))
        scripts = []

        def script(hat, do):
            if do:
                scripts.append({"hat": hat, "do": do})
        hits, can_start = plan["start"]["hits"], {"k": "can_start"}
        if hits > 1:
            count = self.var("start hits", "game")
        for shot in plan["start"]["shots"]:
            script({"kind": "shot", "shot": shot, "when": "idle"}, [{"op": "start_mode"}] if hits <= 1 else [
                {"op": "change", "var": count, "by": _num(1)}] + _if(
                    [_cmp(">=", _var(count), _num(hits)), can_start],
                    [{"op": "set", "var": count, "value": _num(0)}, {"op": "start_mode"}]))
        script({"kind": "mode_start"}, self.lights() + self.start)
        script({"kind": "any_shot", "when": "running"}, self.any)
        for shot, do in self.shots.items():
            script({"kind": "shot", "shot": shot, "when": "running"}, do)
        for secs, do in self.lefts:
            script({"kind": "seconds_left", "seconds": secs}, do)
        script({"kind": "every", "seconds": 1}, self.ticks)
        script({"kind": "mode_end"}, self.end)
        return BM.normalize({"name": plan["name"], "seconds": plan["seconds"], "ends_on_drain": True,
                             "screen": self.screen, "wait_multiball": True, "vars": self.vars, "scripts": scripts})


def build(plan, p):
    """The Blocks program of *plan* on title *p*."""
    return _Builder(plan, p).program()


def write(text, p, taken=(), on_text=None, cancel=None, run=None):
    """``(program, what is missing, what was filled in)`` for the sentence *text* on title *p*. The program is None
    when something is missing: a mode that does something else than was asked is never made."""
    result = mode_writer.write(text, MP.playfield_shots(p), start_shot(p, taken), can(p), on_text, cancel, run)
    if result.missing:
        return None, result.missing, []
    program = build(result.plan, p)
    wrong = BM.problems(program, **BM.card_checks(p))
    if wrong:
        return None, wrong, []
    return program, [], result.notes


__all__ = ["build", "can", "start_shot", "write", "W"]
