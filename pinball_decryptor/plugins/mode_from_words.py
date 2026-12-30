"""A mode from a sentence, for every maker (PAD-2607, PAD-2630).

:mod:`..core.mode_writer` turns the sentence into a plan (:mod:`..core.mode_words` has its shape) and has held it
against the sentence. Here the plan becomes a mode. :class:`Builder` makes the Blocks program, with what differs
between the makers' kits of blocks left to the maker; :class:`Card` is a title of any maker but Stern's Spike 2 and 3
(:mod:`.stern.mode_from_words` has those), where the start, the scoring shots and the seconds live in the ``.mode``.

Some games play no blocks (Spike 1, Chicago Gaming, Pedretti, Alice). There :func:`form` fills in the form, with what
the form does exactly; for the rest of a sentence it says what a mode on that game can't do, and nothing is made."""
from __future__ import annotations

import re

from ..core import mode_shots
from ..core import mode_words as W
from ..core import mode_writer

MULTIBALL_SAVE = 10             # seconds, the block's own default


# ---- small pieces of a program -------------------------------------------------------------------------------------
def num(v):
    return {"k": "num", "v": v}


def var(name):
    return {"k": "var", "name": name}


def op(op, a, b):
    return {"k": "op", "op": op, "a": a, "b": b}


def cmp(op, a, b):
    return {"k": "cmp", "op": op, "a": a, "b": b}


def every(conds):
    """*conds* and'ed in halves: an expression goes ten deep at most."""
    if len(conds) == 1:
        return conds[0]
    half = len(conds) // 2
    return {"k": "and", "a": every(conds[:half]), "b": every(conds[half:])}


def when(conds, then, other=None):
    return [{"op": "if", "cond": every(conds), "then": then, "else": other}] if conds else then


# ---- which words of the sentence a block came from (PAD-2658) ----------------------------------------------------------
_WORDS = "_words"               # on a block or a When while the program is built; :func:`untie` takes it off


def tie(blocks, *words):
    """*blocks*, and what they hold, tied to *words* (lists of ``[from, to]``) where they have no words of their own."""
    words = W.joined(words)
    for b in blocks if words else ():
        b.setdefault(_WORDS, words)
        for k in ("then", "else"):
            tie(b.get(k) or (), words)
    return blocks


def untie(program):
    """The words off *program* again -> ``[{"path", "words"}]``, a When before its blocks, a block before what it holds."""
    steps, held = [], []

    def add(b, path):
        held.append(b)
        steps.append({"path": path, "words": b.get(_WORDS) or []})

    def walk(blocks, path):
        for i, b in enumerate(blocks or ()):
            add(b, path + [i])
            for k in ("then", "else"):
                walk(b.get(k), path + [i, k])
    for i, script in enumerate(program["scripts"]):
        add(script["hat"], ["scripts", i, "hat"])
        walk(script["do"], ["scripts", i, "do"])
    for b in held:                                          # two shots of one rule can share a block
        b.pop(_WORDS, None)
    return steps


class Builder:
    """The Blocks program of a plan. What differs between the kits of blocks is in the methods a maker's own builder
    fills in: :meth:`light`, :meth:`dark`, :meth:`hits`, :meth:`shake`, :meth:`starts` and :meth:`finish`."""

    #: the runtime ends a multiball without a clock by itself, when one ball is left
    ends_multiball = False

    def __init__(self, plan):
        self.plan = plan
        self.vars, self.start, self.end, self.any = [], [], [], []
        self.shots, self.lefts, self.ticks = {}, [], []     # shot -> blocks; [(seconds, blocks)]; every second
        self.screen = False
        self.words, self.hats = [], {}                      # those of the rule being built; shot -> of its rules
        self.steps = []                                     # :func:`untie`'s, once the program is made

    def said(self, what):
        """The words for the "clock" or the "color"."""
        return (self.plan.get("words") or {}).get(what) or []

    def var(self, name, reset="mode"):
        base, n = name, 2
        while any(v["name"] == name for v in self.vars):
            name, n = "%s %d" % (base, n), n + 1
        self.vars.append({"name": name, "reset": reset})
        return name

    def on_shot(self, shot, blocks):
        self.shots.setdefault(shot, []).extend(tie(blocks, self.words))
        self.hats.setdefault(shot, []).append(self.words)

    # -- the maker's own
    def light(self, shot):
        """The blocks that light *shot*."""
        return []

    def dark(self, shot):
        return []

    def hits(self, shot):
        """How often *shot* was made in this run, the hit at hand counted."""
        raise NotImplementedError

    def shake(self):
        return []

    def starts(self):
        """The scripts that start the mode, where the program does that."""
        return []

    def finish(self, scripts):
        """The whole program, in the maker's own shape."""
        raise NotImplementedError

    # -- what a rule does
    def points(self, a):
        """``(expression, blocks behind the score)`` of a score action."""
        n, how = a["points"], a.get("how")
        if how == "falling":
            low, secs = a.get("to") or 0, self.plan["seconds"]
            fall = op("/", op("*", num(n - low), {"k": "secs_left"}), num(secs))
            fall = op("*", op("/", fall, num(10)), num(10))         # a pinball score ends in a 0
            return (op("+", num(low), fall) if low else fall), []
        if how == "growing":
            more = self.var("bonus")
            return op("+", num(n), var(more)), [{"op": "change", "var": more, "by": num(a.get("step") or n)}]
        return num(n), []

    def actions(self, rule):
        out, last = [], []
        saves = [a["seconds"] for a in rule["do"] if a["do"] == "save"]
        balls = any(a["do"] == "multiball" for a in rule["do"])
        for a in rule["do"]:
            kind, done = a["do"], len(out)
            if kind == "score":
                expr, more = self.points(a)
                out += [{"op": "score", "points": expr}] + more
            elif kind == "add":
                out.append({"op": "add_time", "seconds": num(a["seconds"])})
            elif kind == "multiball":
                out.append({"op": "multiball", "balls": a["balls"], "save": min(60, saves[0] if saves else MULTIBALL_SAVE)})
            elif kind == "save" and not (balls and a["seconds"] <= 60):
                out.append({"op": "ball_save", "seconds": a["seconds"]})
            elif kind == "say":
                self.screen = True
                out.append({"op": "words", "text": a["text"], "value": None})
            elif kind == "shake":
                out += self.shake()
            elif kind == "show":
                out.append({"op": "show", "show": "burst"})
            elif kind == "end":
                last = tie([{"op": "end_mode"}], a.get("words") or ())
            tie(out[done:], a.get("words") or ())
        return out + last

    # -- when it does it
    def rule(self, rule):
        self.words = rule.get("words") or []
        w, do = rule["when"], tie(self.actions(rule), self.words)
        on = w["on"]
        conds = []
        if w.get("after"):
            conds.append(cmp("<=", {"k": "secs_left"}, num(w["after"])))
        if w.get("before"):
            conds.append(cmp(">", {"k": "secs_left"}, num(w["before"])))
        if on == "start":
            self.hats["start"] = self.hats.get("start", []) + [self.words]
            self.start += do
        elif on == "end":
            self.hats["end"] = self.hats.get("end", []) + [self.words]
            self.end += [b for b in do if b["op"] != "end_mode"]
        elif on == "left":
            self.lefts.append((w["seconds"], do, self.words))
        elif on == "any":
            self.hats["any"] = self.hats.get("any", []) + [self.words]
            self.any += tie(when(conds, do), self.words)
        elif on == "shots":
            nth = w.get("nth")
            count = self.var("hits") if nth else ""
            for shot in w["shots"]:
                if nth:
                    self.on_shot(shot, when(conds, [{"op": "change", "var": count, "by": num(1)}]
                                           + when([cmp("=", var(count), num(nth))], do)))
                else:
                    self.on_shot(shot, when(conds, do))
        elif on == "all":
            paid = self.var("all made")
            made = [cmp(">=", self.hits(s), num(1)) for s in w["shots"]]
            for shot in w["shots"]:
                self.on_shot(shot, self.dark(shot) + when(
                    [cmp("=", var(paid), num(0))] + conds + made,
                    [{"op": "set", "var": paid, "value": num(1)}] + do))
        elif on == "order":
            self.order(w["shots"], conds, do)

    def order(self, shots, conds, do):
        """One after another. A shot has one chain of ifs, so one that comes twice is not taken twice by one hit."""
        step = self.var("next shot")
        for shot in dict.fromkeys(shots):
            chain = None
            for i in reversed([i for i, s in enumerate(shots) if s == shot]):
                if i + 1 < len(shots):
                    then = [{"op": "set", "var": step, "value": num(i + 1)}] + self.dark(shot) + self.light(shots[i + 1])
                else:
                    then = [{"op": "set", "var": step, "value": num(0)}] + self.dark(shot) + self.light(shots[0]) + do
                    then = when(conds, then)
                chain = when([cmp("=", var(step), num(i))], then, chain)
            self.on_shot(shot, chain)

    def lights(self):
        """What the player should shoot is lit from the start; in an order, only the first one."""
        lit, words = [], {}
        for r in self.plan["rules"]:
            w = r["when"]
            if w["on"] in ("shots", "all", "order"):
                mine = w["shots"][:1] if w["on"] == "order" else w["shots"]
                lit += mine
                for shot in mine:
                    words.setdefault(shot, []).append(r.get("words") or [])
        return [b for shot in dict.fromkeys(lit) for b in tie(self.light(shot), *words[shot], self.said("color"))]

    def program(self):
        plan = self.plan
        # a rule that ends the mode goes behind those that pay for the same hit
        for r in sorted(plan["rules"], key=lambda r: any(a["do"] == "end" for a in r["do"])):
            self.rule(r)
        balls = [a for r in plan["rules"] for a in r["do"] if a["do"] == "multiball"]
        if not plan["seconds"] and balls and not self.ends_multiball:   # no clock: over when one ball is left
            more = self.var("multiball on")
            self.ticks += tie(when([cmp(">=", {"k": "balls"}, num(2))], [{"op": "set", "var": more, "value": num(1)}],
                              when([cmp("=", var(more), num(1))], [{"op": "end_mode"}])), balls[0].get("words") or ())
        scripts = self.starts()

        def script(hat, do, *words):
            if do:
                scripts.append({"hat": tie([hat], *words)[0], "do": do})
        begins = plan["start"].get("words") or []
        first = self.lights() + self.start
        script({"kind": "mode_start"}, first, *self.hats.get("start") or [
            self.said("clock") or begins or (first and first[0].get(_WORDS))])
        script({"kind": "any_shot", "when": "running"}, self.any, *self.hats.get("any", ()))
        for shot, do in self.shots.items():
            script({"kind": "shot", "shot": shot, "when": "running"}, do, *self.hats[shot])
        for secs, do, words in self.lefts:
            script({"kind": "seconds_left", "seconds": secs}, do, words)
        script({"kind": "every", "seconds": 1}, self.ticks, *[a.get("words") or [] for a in balls[:1]])
        script({"kind": "mode_end"}, self.end, *self.hats.get("end", ()))
        out = self.finish(scripts)
        self.steps = untie(out)
        return out


# ---- the other makers' blocks -------------------------------------------------------------------------------------
#: What a runtime does its own way. ``list``: the switches one line of a .mode takes. ``end_first``: a shot's own rule
#: that ends the mode comes before the rule for every shot, which then never runs. ``end_pays``: points scored when the
#: mode ends count. ``one_ball``: a multiball ends the mode when one ball is left, clock or no clock.
_RUNTIME = {"list": 0, "end_first": False, "end_pays": True, "one_ball": False}
_OWN = {"jjp": {"list": 24, "end_first": True, "end_pays": False, "one_ball": True}, "pb": {"list": 16}}
#: What a sentence can ask for -> the block it needs. No kit but Stern's has a shaker block.
_PARTS = {"multiball": "multiball", "save": "ball_save", "say": "words", "show": "show"}
LAMPS = 2                       # lamps lit for one shot; some have a dozen
FORM_LIST, FORM_LINES = 8, 8    # switches on one line of a form mode, and its shot_points lines
FORM_MOST = 2 * 10 ** 9         # its points are 32 bits


class _Blocks(Builder):
    def __init__(self, plan, card):
        super().__init__(plan)
        self.card = card
        self.ends_multiball = card.runtime["one_ball"]

    def light(self, shot):
        return [{"op": "jjp_lamp", "lamp": n, "color": self.plan["color"], "blink": 2} for n in self.card.lamps(shot)]

    def dark(self, shot):
        return [{"op": "jjp_lamp_off", "lamp": n} for n in self.card.lamps(shot)]

    def hits(self, shot):
        return {"k": "hits", "shot": shot}

    def finish(self, scripts):
        most = self.card.runtime["list"]
        if self.any:
            listed = self.card.every[:most or None]
            for shot in self.card.every[len(listed):]:          # the list is full: these say it themselves
                mine = next((s for s in scripts if s["hat"].get("shot") == shot), None)
                if mine:
                    mine["do"] = self.any + mine["do"]
                else:
                    hat = tie([{"kind": "shot", "shot": shot, "when": "running"}], *self.hats["any"])[0]
                    scripts.append({"hat": hat, "do": list(self.any)})
            if self.card.runtime["end_first"]:
                for s in scripts:
                    if s["hat"].get("shot") in listed:
                        s["do"] = _before_end(s["do"], self.any)
        else:
            listed = list(dict.fromkeys(x for r in self.plan["rules"] for x in r["when"].get("shots") or ()))[:most or None]
        self.listed = listed or self.plan["start"]["shots"]
        return {"vars": self.vars, "scripts": scripts}


def _before_end(blocks, first):
    """*blocks* with *first* put in front of each block that ends the mode."""
    out = []
    for b in blocks:
        if b["op"] == "end_mode":
            out += first
        elif b["op"] == "if":
            b = dict(b, then=_before_end(b["then"], first), **{"else": _before_end(b["else"], first) if b["else"] else None})
        out.append(b)
    return out


def _settings(plan, shots, points=0, **more):
    start = plan["start"]
    out = {"start": " ".join(start["shots"]), "start_count": str(start["hits"]) if start["hits"] > 1 else "",
           "shots": " ".join(shots), "points": str(points), "seconds": str(plan["seconds"]), "complete": "0",
           "complete_points": "0", "lamps": ""}
    out.update(more)
    return out


# ---- the games with only a form ------------------------------------------------------------------------------------
class _Cannot(Exception):
    words = ()                  # those of the sentence that ask for it


def _no(what, *parts):
    """*parts*: the rules and actions of the plan that ask for it."""
    e = _Cannot("A mode on this game can't %s." % what)
    e.words = W.joined(p.get("words") for p in parts)
    raise e


_FORM_DOES = {"add": "add seconds", "multiball": "start a multiball", "say": "show words of your own",
              "shake": "shake the machine", "show": "play a light show"}


def form(plan, card):
    """The form of *plan*: ``{key: value}``. :class:`_Cannot` for a rule the form can't hold."""
    pays, ends, ladder, last, more = {}, [], False, None, {}
    scoring = [r for r in plan["rules"] if any(a["do"] == "score" for a in r["do"])]
    for r in plan["rules"]:
        w, acts = r["when"], r["do"]
        on, kinds = w["on"], [a["do"] for a in r["do"]]
        for a in acts:
            if a["do"] in _FORM_DOES:
                _no(_FORM_DOES[a["do"]], a)
        if on == "order":
            _no("wait for shots in order", r)
        if on == "all":
            _no("wait until every one of several shots was made", r)
        if on == "left" or w.get("after") or w.get("before"):
            _no("do something at a time on its clock", r)
        points = [a for a in acts if a["do"] == "score"]
        saves = [a["seconds"] for a in acts if a["do"] == "save"]
        if saves and on != "start":
            _no("save the ball later than its start", r)
        if saves:
            more["ball_save"] = str(min(120, max(saves)))
        if on in ("start", "end"):
            if points:
                _no("score points when it %ss" % on, r, *points)
            continue
        shots = list(card.every) if on == "any" else w["shots"]
        for a in points:
            if a.get("how") == "falling":
                _no("count points down", a)
        worth = sum(a["points"] for a in points)
        if w.get("nth"):
            if "end" not in kinds or last:
                _no("pay for one hit out of several, unless that hit ends it", r)
            last = (set(shots), w["nth"], worth)
            if any(a.get("how") == "growing" for a in points):
                _no("pay for one hit out of several, unless that hit ends it", r)
            continue
        for a in points:
            if a.get("how") == "growing":
                if len(scoring) > 1 or len(points) > 1 or (a.get("step") or a["points"]) != a["points"]:
                    _no("make points grow in that way: each hit can be worth one more time the first one, for every shot", a)
                ladder = True
        for s in shots if points else ():
            pays[s] = pays.get(s, 0) + worth
        if "end" in kinds:
            ends += shots
    if last:
        shots, nth, worth = last
        if pays and set(pays) != shots:
            _no("count the hits on one shot while others score too", *scoring)
        pays = pays or dict.fromkeys(sorted(shots, key=card.every.index), 0)
        more.update(complete=str(nth), complete_points=str(worth))
    if max(list(pays.values()) + [int(more.get("complete_points", 0))], default=0) > FORM_MOST:
        _no("score more than 2 billion at a time", *[a for r in scoring for a in r["do"] if a["do"] == "score"])
    groups = {}
    for shot, n in pays.items():
        groups.setdefault(n, []).append(shot)
    lines, main, points = [], [], 0
    for n, shots in sorted(groups.items(), key=lambda g: -len(g[1])):       # the biggest group is the form's own
        rest = shots
        if not main:
            main, points, rest = shots[:FORM_LIST], n, shots[FORM_LIST:]
        lines += ["%s %d" % (" ".join(rest[i:i + FORM_LIST]), n) for i in range(0, len(rest), FORM_LIST)]
    if len(lines) > FORM_LINES or len(set(ends)) > FORM_LIST:
        _no("take that many shots", *plan["rules"])
    if ladder:
        more["points_ladder"] = "rising"
    if lines:
        more["shot_points"] = "\n".join(lines)
    if ends:
        more["end_shots"] = " ".join(dict.fromkeys(ends))
    lamps = [n for s in list(pays) or ends for n in card.lamps(s)] if "lamps" not in card.out else []
    if lamps and len(pays) <= FORM_LIST:
        more.update(lamps=" ".join(dict.fromkeys(lamps)), lamp_color=plan["color"].lstrip("#"), lamp_blink="2")
    out = _settings(plan, main or plan["start"]["shots"], points, **more)
    no = [k for k in out if k in card.out and out[k] not in ("", "0")]
    if no:
        _no("do that (%s)" % ", ".join(no))
    return {k: v for k, v in out.items() if k not in card.out}


# ---- a title -------------------------------------------------------------------------------------------------------
class Card:
    """The open title of a maker. *key*: the maker's prefix on the Modes tab (jjp, spk, bof, pb, apm...). *mod*: its
    modes (``new_mode``, ``write_mode``, ``save_blocks``, ``check``)."""

    def __init__(self, key, mod, label):
        self.key, self.mod, self.label = key, mod, label
        self.port = mod.load_port(label) or {}
        self.runtime = dict(_RUNTIME, **_OWN.get(key, {}))
        self.shots = mode_shots.spoken(mod.names_for(self.port, "switches"))
        self.every = [self.shots[n] for n in W.Shots(list(self.shots)).real.values()]
        plays = getattr(mod, "plays_blocks", None)
        self.blocks = bool(plays(label)) if plays else True
        self.out = set() if self.blocks else set(mod.screen_keys_out(self.port))
        self._lit = None

    def can(self):
        """Which of ``mode_writer.EXTRAS`` its modes can do."""
        if not self.blocks:
            return set() if "ball_save" in self.out else {"save"}
        ops = self.mod.blocks_names(self.port, self.mod.title_dir(self.label))["has"]["ops"]
        return {x for x, op_ in _PARTS.items() if op_ in ops}

    def taken(self):
        """The switches its modes start on."""
        return {s for fn in self.mod.mode_files(self.label)
                for s in (self.mod.read_mode(self.label, fn).get("start") or "").replace(",", " ").split()}

    def start_shot(self, taken=()):
        """The shot that starts a mode when the sentence names none: one no other mode starts on."""
        shots = W.Shots(list(self.shots))
        aimed = [shots.real[n] for n in shots.aimed()]
        first = ((self.port.get("defaults") or {}).get("start") or "").split()
        names = [n for n in aimed if self.shots[n] in first] + aimed
        free = [n for n in names if self.shots[n] not in taken]
        return (free or names or [""])[0]

    def lamps(self, shot):
        """The lamps that belong to *shot*, as the Playfield page shows them; the two switches of a ramp share theirs."""
        if self._lit is None:
            from ..core import shot_places
            own = self.mod.read_title(self.label).get("shot_lamp", "")
            ties, token = shot_places._ties(), shot_places._ties().token
            known = {token(n).lower(): n for n in self.mod.names_for(self.port, "lamps")}
            by = ties.load(self.port, own)
            stem, self._lit = {}, {}
            for label, sw in self.shots.items():
                name = re.sub(r" (enter|exit|made)( \d+)?$", "", label)
                got = [known[token(n).lower()] for n in by.get(token(sw).lower(), ()) if token(n).lower() in known]
                self._lit[sw] = got[:LAMPS]
                stem.setdefault(name, []).append(sw)
            for mine in stem.values():
                got = next((self._lit[s] for s in mine if self._lit[s]), [])
                for s in mine:
                    self._lit[s] = self._lit[s] or got
        return self._lit.get(shot, [])

    def build(self, plan, trace=None):
        """``(settings, program)`` of *plan*; the program is None on a game with only a form. *trace*: as :meth:`write`'s."""
        # parity: these games' runtimes play a form, not blocks (Spike 1, Chicago Gaming, Pedretti, Alice), so there are no
        # blocks to land one by one (PAD-2658). The words the form can't do are marked, as everywhere else
        if not self.blocks:
            return form(plan, self), None
        if not self.runtime["end_pays"]:
            for r in plan["rules"]:
                if r["when"]["on"] == "end" and any(a["do"] == "score" for a in r["do"]):
                    _no("score points when it ends", r, *r["do"])
        for r in plan["rules"]:
            if r["when"]["on"] == "end" and any(a["do"] == "say" for a in r["do"]):
                _no("show words when it is over: they go with the mode", r, *r["do"])
        b = _Blocks(plan, self)
        program = b.program()
        if trace is not None:
            trace["steps"] = b.steps
        return _settings(plan, b.listed), program

    def write(self, text, on_text=None, cancel=None, run=None, trace=None):
        """``(made, what is missing, what was filled in)`` for the sentence *text*. *made* is ``{"name", "settings",
        "program"}``, for :meth:`save`, and None when something is missing. *trace*, a dict, gets which words did what: ``steps`` (:func:`untie`'s) of
        the program made, or ``lost``, the words behind what is missing."""
        trace = {} if trace is None else trace
        result = mode_writer.write(text, list(self.shots), self.start_shot(self.taken()), self.can(), on_text, cancel, run)
        if result.missing:
            trace["lost"] = result.lost
            return None, result.missing, []
        plan = result.plan
        for w in [plan["start"]] + [r["when"] for r in plan["rules"]]:
            if w.get("shots"):
                w["shots"] = [self.shots[n] for n in w["shots"]]
        try:
            settings, program = self.build(plan, trace)
        except _Cannot as e:
            trace["lost"] = list(e.words)
            return None, [str(e)], []
        notes = list(result.notes)
        if self.runtime["one_ball"] and plan["seconds"] and any(a["do"] == "multiball" for r in plan["rules"] for a in r["do"]):
            notes.append("On this game it also ends when one ball is left.")
        return {"name": plan["name"], "settings": settings, "program": program}, [], notes

    def save(self, name, made):
        """The mode *made* under *name* -> its file. Nothing stays behind when the game's own check refuses it."""
        mod, label = self.mod, self.label
        fn = mod.new_mode(label, name, "blocks" if self.blocks else "form")
        try:
            values = mod.read_mode(label, fn)
            values.update(made["settings"])
            mod.write_mode(label, fn, {k: v for k, v in values.items() if v != ""})
            if made["program"] is not None:
                mod.save_blocks(label, fn, made["program"])
            wrong = [p for p in mod.check(label)[1] if fn in p and "is not built yet" not in p]
            if made["program"] is not None and self.key == "jjp":        # its check reads the C++, once it is built
                has = mod.blocks_names(self.port, mod.title_dir(label))
                wrong += mod.BM.problems(made["program"], {"switches": has["shots"], "lamps": has["lamps"]})
            if wrong:
                raise ValueError(" ".join(wrong))
        except Exception:
            mod.delete_mode(label, fn)
            raise
        return fn


__all__ = ["Builder", "Card", "form"]
