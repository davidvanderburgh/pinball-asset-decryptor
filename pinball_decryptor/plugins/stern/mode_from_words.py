"""A Blocks mode for a Stern card from a sentence (PAD-2607).

:mod:`...core.mode_writer` turns the sentence into a plan (:mod:`...core.mode_words` has its shape) and has held it
against the sentence; :func:`build` turns the plan into a Blocks program, the same JSON the Blocks page edits. What it
makes is meant to be read and changed by hand afterwards, so it uses the plainest blocks that do the job. The rules
themselves are built by :mod:`..mode_from_words`, for every maker."""
from __future__ import annotations

from ...core import mode_words as W
from ...core import mode_writer
from ..mode_from_words import MULTIBALL_SAVE, Builder, cmp, num, tie, var, when  # noqa: F401
from . import block_modes as BM
from . import mode_project as MP

#: What a sentence can ask for -> the part of the card it needs.
_PARTS = {"multiball": "multiball", "save": "ball_save", "say": "screen", "shake": "shaker", "show": "shows"}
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


class _Builder(Builder):
    def __init__(self, plan, p):
        super().__init__(plan)
        self.p = p
        self.lit = p.can("lights")

    def light(self, shot):
        return [{"op": "light_shot", "shot": shot, "color": self.plan["color"], "pattern": "blink"}] if self.lit else []

    def dark(self, shot):
        return [{"op": "lights_off", "shot": shot}] if self.lit else []

    def hits(self, shot):
        return {"k": "mode_hits", "shot": shot}

    def shake(self):
        most = (tuple(self.p.shake_max_ms or ()) + (SHAKE_MS,) * 4)[BM.SHAKE_STRENGTH["hard"]]
        return [{"op": "shake", "ms": num(min(SHAKE_MS, most)), "strength": "hard"}]

    def starts(self):
        """The shot, or enough hits on it, starts the mode."""
        hits, out = self.plan["start"]["hits"], []
        said = self.plan["start"].get("words") or []
        if hits > 1:
            count = self.var("start hits", "game")
        for shot in self.plan["start"]["shots"]:
            start = tie([{"op": "start_mode"}], self.said("clock") or said)     # its clock runs from here
            do = start if hits <= 1 else [{"op": "change", "var": count, "by": num(1)}] + when(
                [cmp(">=", var(count), num(hits)), {"k": "can_start"}], [{"op": "set", "var": count, "value": num(0)}] + start)
            out.append({"hat": tie([{"kind": "shot", "shot": shot, "when": "idle"}], said)[0], "do": tie(do, said)})
        return out

    def finish(self, scripts):
        return BM.normalize({"name": self.plan["name"], "seconds": self.plan["seconds"], "ends_on_drain": True,
                             "screen": self.screen, "wait_multiball": True, "vars": self.vars, "scripts": scripts})


def build(plan, p, trace=None):
    """The Blocks program of *plan* on title *p*. *trace*: as :func:`write`'s."""
    b = _Builder(plan, p)
    program = b.program()
    if trace is not None:
        trace["steps"] = b.steps
    return program


def write(text, p, taken=(), on_text=None, cancel=None, run=None, trace=None):
    """``(program, what is missing, what was filled in)`` for the sentence *text* on title *p*. The program is None
    when something is missing: a mode that does something else than was asked is never made. *trace*, a dict, gets
    which words did what: ``steps`` (``[{"path", "words"}]``, a block's place in the program and the ``[from, to]`` places
    in *text*) of the program made, or ``lost``, the words behind what is missing."""
    trace = {} if trace is None else trace
    result = mode_writer.write(text, MP.playfield_shots(p), start_shot(p, taken), can(p), on_text, cancel, run)
    if result.missing:
        trace["lost"] = result.lost
        return None, result.missing, []
    program = build(result.plan, p, trace)
    wrong = BM.problems(program, **BM.card_checks(p))
    if wrong:
        return None, wrong, []
    return program, [], result.notes


__all__ = ["build", "can", "start_shot", "write", "W"]
