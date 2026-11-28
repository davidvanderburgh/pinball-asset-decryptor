"""Rule cards (PAD-1665): when this happens, then do that, for what a phase's game kind does not cover.

A card is ``{"when": {...}, "then": [{...}, ...]}`` in a phase's ``rules`` (docs/plans/video_mode_rules.md).
The cards compile into the same packed document as everything else (two tables, after the particles); the
engine plays them in a bounded pass every step (vm_engine.c ``rules``), so there is no scripting language
and a card cannot run for ever.

This module is the one place the cards are described:

    catalog()          the events and actions as the editor shows them, in the Blocks views' wording
    problems(doc)      the cards' references, checked with the rest of the document (document.check)
    loops(doc)         the budget check: cards that would spawn without end, each in plain words
    Packer             what the compiler writes for each card (the engine's codes: keep in step with vm_engine.h)
"""

# ---- the engine's codes (vm_engine.h VM_RE_* and VM_RA_*, same order) ----
EVENTS = ["touch", "value_crosses", "timer_ends", "pressed", "held", "mashed", "released", "leaves_screen",
          "phase_starts"]
ACTIONS = ["add_health", "score", "spawn", "remove", "animate", "sound", "shake", "flash", "change_value",
           "set_value", "go_to", "win", "lose", "move"]
ON = ["a", "b", "all"]          # which thing an action works on: the card's first thing, its second, or every one
AT = ["a", "b", "xy"]           # where a spawn lands
DIRS = ["up", "down"]

MAX_RULES = 256                 # the whole document (VM_MAX_RULES)
MAX_ACTS = 1024                 # every card's then-steps together (VM_MAX_ACTS)
MAX_TOUCH = 32                  # touch cards in one phase: each thing keeps a bit for each (VM_MAX_TOUCH)
FIRES_A_STEP = 128              # card runs one step may make (VM_MAX_FIRES); past it they wait for nothing: dropped
MAX_COUNT = 8                   # things one spawn step makes
SPS = 60

BUTTON_WORDS = {"left": "the left flipper button", "right": "the right flipper button", "action": "the Action button"}

# What the editor shows: each event's sentence pieces and the fields it needs. "{a}" and "{b}" are pickers.
_EV = [
    ("touch", "When {a} touches {b}", ["a:thing", "b:thing"],
     "Once each time two things start to overlap (their hit boxes)."),
    ("value_crosses", "When {a} goes {dir} {value}", ["a:value", "dir", "value:number"],
     "Once each time the number passes the level: over it going up, under it going down."),
    ("timer_ends", "When the timer {a} runs out", ["a:timer"],
     "A timer counts down by itself from its start; set it again on a card to run it again."),
    ("pressed", "When {button} is pressed", ["button"], "The moment the button goes down."),
    ("held", "When {button} is held {value}", ["button", "value:hold"],
     "0 s: every moment it is held (for moving a thing). More: once a hold, when it has been held that long."),
    ("mashed", "When {button} is mashed {value} times in a second", ["button", "value:count"],
     "Pressed that many times within one second; it counts again from nothing after."),
    ("released", "When {button} is released", ["button"], "The moment the button comes up."),
    ("leaves_screen", "When {a} leaves the screen", ["a:thing"],
     "A thing that moves off the stage (or comes to the end of its path) is gone; this runs as it goes."),
    ("phase_starts", "When the phase starts", [], "Once, as the play starts (after the title card)."),
]
_ACT = [
    ("add_health", "Add {value} health", ["value:number"], "Take some with a minus number."),
    ("score", "Score {value}", ["value:number"], "Points to the mode's score; a minus number takes them off."),
    ("spawn", "Spawn {count} {target} {at} {spread}", ["target:thing", "at", "count", "spread"],
     "On the first or second thing of the card, or at a place on the stage."),
    ("remove", "Remove {on}", ["on"], "The thing is gone (no points: score it on the same card)."),
    ("move", "Move {on} by {x}, {y}", ["on", "x", "y"], "Pixels each time the card runs; kept on the stage."),
    ("animate", "Play {animation} on {on}", ["on", "animation"], "One of the thing's picture's animations."),
    ("sound", "Play the sound {target}", ["target:sound"], ""),
    ("shake", "Shake the screen {value}", ["value:px"], "How far, in pixels."),
    ("flash", "Flash the screen {colour}", ["colour"], ""),
    ("change_value", "Add {value} to {target}", ["target:value", "value:number"], "A minus number takes it off."),
    ("set_value", "Set {target} to {value}", ["target:value", "value:number"], "A timer set starts counting down."),
    ("go_to", "Go to the phase {target}", ["target:phase"], "Straight away, on the storyboard's card for it."),
    ("win", "Win the phase", [], ""),
    ("lose", "Lose the phase", [], ""),
]


# the pickers' own names for each (what the card waits for, what a step does)
LABELS = {"touch": "Two things touch", "value_crosses": "A number goes over or under",
          "timer_ends": "A timer runs out", "pressed": "A button is pressed", "held": "A button is held",
          "mashed": "A button is mashed", "released": "A button is released", "leaves_screen": "A thing leaves the screen",
          "phase_starts": "The phase starts",
          "add_health": "Add or take health", "score": "Score", "spawn": "Spawn a thing", "remove": "Remove a thing",
          "move": "Move a thing", "animate": "Play an animation", "sound": "Play a sound", "shake": "Shake the screen",
          "flash": "Flash the screen", "change_value": "Add to a number", "set_value": "Set a number",
          "go_to": "Go to a phase", "win": "Win the phase", "lose": "Lose the phase"}


def catalog():
    """The cards as the editor reads them (served as vmodes.rules)."""
    return {"events": [{"id": k, "label": LABELS[k], "words": w, "fields": f, "help": h} for k, w, f, h in _EV],
            "actions": [{"id": k, "label": LABELS[k], "words": w, "fields": f, "help": h} for k, w, f, h in _ACT],
            "limits": {"cards": 64, "then": 8, "touch": MAX_TOUCH, "count": MAX_COUNT}}


def cards(phase):
    """A phase's cards that play (a card turned off in the editor is kept but not compiled)."""
    return [r for r in phase.get("rules") or [] if isinstance(r, dict) and not r.get("off")]


def _name(i):
    return "card %d" % (i + 1)


# ---- references (document.check) -----------------------------------------------------------------------
def problems(doc, by_kind):
    """[(path, what)] for every card that names something the document does not have, or misses a field."""
    out = []
    values = {v.get("id"): v for v in doc.get("values") or [] if isinstance(v, dict)}
    things = {t.get("id"): t for t in doc.get("things") or [] if isinstance(t, dict)}
    pictures = {p.get("id"): p for p in (doc.get("assets") or {}).get("pictures") or [] if isinstance(p, dict)}
    flow_phases = {c.get("phase") for c in (doc.get("flow") or {}).get("cards") or [] if isinstance(c, dict)}

    def need(value, kind, path, what=None):
        if not isinstance(value, str):
            out.append((path, "needs %s" % (what or "a " + kind)))
        elif value not in by_kind.get(kind, {}):
            out.append((path, 'names "%s", but there is no %s with that id' % (value, kind)))

    for n, ph in enumerate(doc.get("phases") or []):
        if not isinstance(ph, dict):
            continue
        touch = 0
        for i, r in enumerate(ph.get("rules") or []):
            if not isinstance(r, dict) or not isinstance(r.get("when"), dict):
                continue
            base = ["phases", n, "rules", i]
            w = r["when"]
            ev = w.get("event")
            if ev == "touch":
                need(w.get("a"), "thing", base + ["when", "a"], "the first thing")
                need(w.get("b"), "thing", base + ["when", "b"], "the second thing")
                if not r.get("off"):
                    touch += 1
            elif ev == "leaves_screen":
                need(w.get("a"), "thing", base + ["when", "a"], "the thing that leaves")
            elif ev in ("value_crosses", "timer_ends"):
                need(w.get("a"), "value", base + ["when", "a"], "a value")
                v = values.get(w.get("a"))
                if ev == "timer_ends" and v is not None and v.get("type") != "timer":
                    out.append((base + ["when", "a"], '"%s" is a %s, not a timer' % (w["a"], v.get("type"))))
                if ev == "value_crosses" and "value" not in w:
                    out.append((base + ["when"], "says no level to go %s" % w.get("dir", "up")))
            elif ev in ("pressed", "held", "mashed", "released"):
                if w.get("button") not in BUTTON_WORDS:
                    out.append((base + ["when", "button"], "needs a button: left, right or action"))
                if ev == "mashed" and int(w.get("value", 5) or 0) < 2:
                    out.append((base + ["when", "value"], "a mash is 2 presses or more"))
            for j, a in enumerate(r.get("then") or []):
                if not isinstance(a, dict):
                    continue
                p = base + ["then", j]
                do = a.get("do")
                if do in ("spawn",):
                    need(a.get("target"), "thing", p + ["target"], "the thing to spawn")
                    if a.get("at") in ("a", "b") and ev not in ("touch",) and not (a["at"] == "a" and ev == "leaves_screen"):
                        out.append((p + ["at"], "spawns on the card's %s thing, but a '%s' card has none"
                                    % ("first" if a["at"] == "a" else "second", ev)))
                elif do in ("remove", "move", "animate"):
                    on = a.get("on", "a")
                    if on == "all":
                        need(a.get("target"), "thing", p + ["target"], "which things")
                    elif ev != "touch" and not (on == "a" and ev == "leaves_screen" and do != "move"):
                        out.append((p + ["on"], "works on the card's %s thing, but a '%s' card has none: pick every one "
                                    "of a thing instead" % ("first" if on == "a" else "second", ev)))
                    if do == "animate":
                        names = []
                        kinds = [things.get(a.get("target"))] if on == "all" else \
                            [things.get(w.get("a") if on == "a" else w.get("b"))]
                        for t in kinds:
                            pc = pictures.get((t or {}).get("picture")) or {}
                            names = [x.get("id") for x in pc.get("animations") or [] if isinstance(x, dict)]
                        if a.get("animation") not in names:
                            out.append((p + ["animation"], 'names "%s", but the thing\'s picture has no animation with '
                                        'that id%s' % (a.get("animation"), (" (it has %s)" % ", ".join(names)) if names else "")))
                elif do in ("change_value", "set_value"):
                    need(a.get("target"), "value", p + ["target"], "a value")
                elif do == "sound":
                    need(a.get("target"), "sound", p + ["target"], "a sound")
                elif do == "go_to":
                    need(a.get("target"), "phase", p + ["target"], "a phase")
                    if isinstance(a.get("target"), str) and a["target"] in by_kind.get("phase", {}) \
                            and a["target"] not in flow_phases:
                        out.append((p + ["target"], 'goes to "%s", which is on no card of the storyboard' % a["target"]))
        if touch > MAX_TOUCH:
            out.append((["phases", n, "rules"], "has %d touch cards; a phase holds up to %d" % (touch, MAX_TOUCH)))
    return out


# ---- the budget check: cards that spawn without end -------------------------------------------------------
def _thing_word(doc, tid):
    return "the %s" % str(tid).replace("_", " ")


def _cycle(graph, start):
    """A path start -> ... -> start through graph (dict node -> [node]), or None."""
    stack, seen = [(start, [start])], set()
    while stack:
        n, path = stack.pop()
        for m in graph.get(n, []):
            if m == start:
                return path
            if m not in seen:
                seen.add(m)
                stack.append((m, path + [m]))
    return None


def loops(doc, budget_things=300):
    """The budget check (PAD-1665): [(path, plain message)] for each card, or ring of cards, that would spawn things
    without end. Three ways a card can, each found from the cards alone, before the mode is played:

    - a touch card that spawns on its own toucher something that touches it again (a new one every step);
    - a leaves-the-screen card whose spawns leave again, more each time (or at once, spawned off the stage);
    - a card held with no hold time that spawns: 60 things a second while the button is down.

    The engine itself never runs away whatever a card says (it makes at most a fixed number of card runs a step and
    keeps its things to its table), so this check is about a mode that plays as its maker meant."""
    out = []
    for n, ph in enumerate(doc.get("phases") or []):
        if not isinstance(ph, dict):
            continue
        rs = [(i, r) for i, r in enumerate(ph.get("rules") or []) if isinstance(r, dict) and not r.get("off")
              and isinstance(r.get("when"), dict)]
        base = ["phases", n, "rules"]
        graph, why = {}, {}
        for i, r in rs:
            w = r["when"]
            ev = w.get("event")
            spawns = [a for a in r.get("then") or [] if isinstance(a, dict) and a.get("do") == "spawn"
                      and isinstance(a.get("target"), str)]
            if not spawns:
                continue
            if ev == "held" and not float(w.get("value") or 0):
                k = spawns[0]["target"]
                out.append((base + [i], "%s spawns %s every step while %s is held: 60 a second, more than the machine "
                            "keeps on the stage (%d). Give the hold a time, or use 'is pressed'."
                            % (_name(i).capitalize(), _thing_word(doc, k), BUTTON_WORDS.get(w.get("button"), "the button"),
                               budget_things)))
                continue
            removed = {a.get("on", "a") for a in r.get("then") or [] if isinstance(a, dict) and a.get("do") == "remove"
                       and a.get("on", "a") in ("a", "b")}
            for a in spawns:
                k, at, count = a["target"], a.get("at", "xy"), max(1, int(a.get("count", 1) or 1))
                for j, q in rs:
                    qw = q["when"]
                    qe = qw.get("event")
                    if ev == "touch" and at in ("a", "b") and qe == "touch":
                        # the new thing lands where the card's two things overlap, so it overlaps whichever is left
                        here = [w.get(s) for s in ("a", "b") if s not in removed]
                        pair = {qw.get("a"), qw.get("b")}
                        if any(pair == {k, h} for h in here) or (pair == {k} and (count > 1 or k in here)):
                            graph.setdefault(i, []).append(j)
                            why[(i, j)] = ("touch", k, [h for h in here if pair == {k, h} or pair == {k}][:1] or [k])
                    if qe == "leaves_screen" and qw.get("a") == k and ev == "leaves_screen":
                        if at == "a" or count > 1:
                            graph.setdefault(i, []).append(j)
                            why[(i, j)] = ("leave", k, count if at != "a" else 0)
        done = set()
        for i, _ in rs:
            if i in done:
                continue
            ring = _cycle(graph, i)
            if not ring:
                continue
            done.update(ring)
            first = why.get((ring[-1], ring[0])) or why.get((ring[0], ring[1 % len(ring)]))
            names = " and ".join(_name(x) for x in ring)
            who = names.capitalize() if len(ring) == 1 else "Cards %s" % " and ".join(str(x + 1) for x in ring)
            kind, k, extra = first
            if kind == "touch":
                on = extra[0]
                msg = ("%s spawn%s without end: each %s spawned lands on %s and touches it, which runs the card again, "
                       "a new one every step until the machine is full (%d). Spawn it somewhere else, or remove %s on "
                       "the same card." % (who, "s" if len(ring) == 1 else "", k.replace("_", " "), _thing_word(doc, on),
                                           budget_things, _thing_word(doc, on)))
            elif extra == 0:
                msg = ("%s spawn%s without end: %s is spawned where the last one left the screen, so it is off the stage "
                       "and leaves at once, every step. Spawn it at a place on the stage."
                       % (who, "s" if len(ring) == 1 else "", _thing_word(doc, k)))
            else:
                msg = ("%s spawn%s without end: each %s that leaves the screen brings %d more, so they double and double "
                       "until the machine is full (%d). Spawn one for each that leaves, or remove them another way."
                       % (who, "s" if len(ring) == 1 else "", k.replace("_", " "), extra, budget_things))
            out.append((base + [ring[0]], msg))
    return out


# ---- the packed cards (compiler.py) ---------------------------------------------------------------------
class Packer:
    """Rows of the two tables: a card [event, a, b, button, value, dir, act0, nact] and a then-step
    [do, target, on, value, x, y, spread, extra] (the engine's vm_rule and vm_act)."""

    def __init__(self, comp):
        self.c = comp
        self.rules, self.acts = [], []

    def phase(self, ph, where):
        """Packs the phase's cards; returns (first, count) for its phase record."""
        from .compiler import fx, BUTTONS, colour, NONE
        c = self.c
        r0 = len(self.rules)
        for i, r in enumerate(ph.get("rules") or []):
            if not isinstance(r, dict) or r.get("off"):
                continue
            w = r.get("when") or {}
            ev = w.get("event")
            if ev not in EVENTS:
                c.problem(where + [i, "when", "event"], "is not an event a card knows")
                continue
            a = b = -1
            if ev in ("touch", "leaves_screen"):
                a = c.kind_ix.get(w.get("a"), -1)
                b = c.kind_ix.get(w.get("b"), -1) if ev == "touch" else -1
            elif ev in ("value_crosses", "timer_ends"):
                a = c.value_ix.get(w.get("a"), -1)
            btn = BUTTONS.index(w["button"]) if w.get("button") in BUTTONS else -1
            val = w.get("value", 0) or 0
            if ev == "value_crosses":
                val = fx(val)
            elif ev == "held":
                val = int(round(float(val) * SPS))
            elif ev == "mashed":
                val = max(2, int(val or 5))
            else:
                val = 0
            act0 = len(self.acts)
            for j, s in enumerate(r.get("then") or []):
                if not isinstance(s, dict) or s.get("do") not in ACTIONS:
                    c.problem(where + [i, "then", j, "do"], "is not something a card can do")
                    continue
                do = s["do"]
                tgt, on, value, x, y, spread, extra = -1, ON.index(s.get("on", "a")) if s.get("on", "a") in ON else 0, 0, NONE, NONE, 0, 0
                if do == "spawn":
                    tgt = c.kind_ix.get(s.get("target"), -1)
                    on = AT.index(s.get("at", "xy")) if s.get("at", "xy") in AT else 2
                    value = max(1, min(MAX_COUNT, int(s.get("count", 1) or 1)))
                    x = fx(s["x"]) if "x" in s else NONE
                    y = fx(s["y"]) if "y" in s else NONE
                    spread = fx(s.get("spread", 0) or 0)
                elif do in ("remove", "move", "animate"):
                    tgt = c.kind_ix.get(s.get("target"), -1) if s.get("on") == "all" else -1
                    if do == "move":
                        x, y = fx(s.get("x", 0) or 0), fx(s.get("y", 0) or 0)
                    if do == "animate":
                        kid = s.get("target") if s.get("on") == "all" else w.get("a") if s.get("on", "a") == "a" else w.get("b")
                        t = c.things[c.kind_ix[kid]] if kid in c.kind_ix else {}
                        extra = c.anim_ix.get((t.get("picture"), s.get("animation")), -1)
                elif do in ("change_value", "set_value"):
                    tgt = c.value_ix.get(s.get("target"), -1)
                    value = fx(s.get("value", 0) or 0)
                elif do == "sound":
                    tgt = c.sound_ix.get(s.get("target"), -1)
                elif do == "go_to":
                    tgt = next((k for k, card in enumerate(c.cards) if card.get("card") == "phase"
                                and card.get("phase") == s.get("target")), -1)
                elif do == "flash":
                    extra = colour(s.get("colour"), 0xFFFFFFFF)
                    value = int(round(255 * float(s.get("value", 0.6) or 0.6)))
                elif do in ("add_health", "score", "shake"):
                    value = int(round(float(s.get("value", 1 if do != "shake" else 8) or 0)))
                self.acts.append([ACTIONS.index(do), tgt, on, value, x, y, spread, extra])
            self.rules.append([EVENTS.index(ev), a, b, btn, val, 1 if w.get("dir") == "down" else 0,
                               act0, len(self.acts) - act0])
        return [r0, len(self.rules) - r0]


# ---- the worked example: a whole game from an empty custom phase and cards only ---------------------------------
def apple_catch(slug="apple-catch", title="Apple catch"):
    """Catch the falling apples, three lives: what the ticket's proof makes in the app from a new custom phase, with
    nothing but two things, two numbers and five cards (scripts/shot_pad1665.py makes it there by hand). Returns
    (doc, art) like kinds.new_doc."""
    from . import kinds as K
    doc, art = K.new_doc("custom", slug, title)
    ph = doc["phases"][0]
    ph.update({"title": "Apple catch", "objective": "Catch them, miss three and it's over"})
    doc["assets"]["pictures"] += [
        {"id": "pic_basket", "file": "art/pic_basket.png", "frame_w": 150, "frame_h": 70, "frames": 1, "anchor": [0.5, 0.5],
         "hitbox": {"shape": "box", "x": -66, "y": -30, "w": 132, "h": 50}},
        {"id": "pic_apple", "file": "art/pic_apple.png", "frame_w": 52, "frame_h": 52, "frames": 1, "anchor": [0.5, 0.5],
         "hitbox": {"shape": "circle", "r": 22}}]
    art.update({"pic_basket": {"shape": "basket", "fill": "#c98a4b", "edge": "#1b1d1f"},
                "pic_apple": {"shape": "orb", "fill": "#e5484d", "edge": "#1b1d1f"}})
    doc["things"] += [
        {"id": "basket", "picture": "pic_basket", "team": "player", "depth": 10},
        {"id": "apple", "picture": "pic_apple", "team": "scenery", "mover": {"type": "straight", "speed": 300, "direction": 90}}]
    doc.setdefault("values", []).extend([
        {"id": "drop", "type": "timer", "start": 0.6, "max": 60},
        {"id": "caught", "type": "counter", "start": 0, "max": 9999}])
    doc["hud"].append({"id": "caught_hud", "part": "counter", "value": "caught", "x": 1332, "y": 60, "font": "hud",
                       "colour": "#f2c14e", "text": "CAUGHT {n}"})
    ph["place"] = [{"thing": "basket", "x": 680, "y": 660}]
    ph["rules"] = [
        {"when": {"event": "timer_ends", "a": "drop"},
         "then": [{"do": "spawn", "target": "apple", "at": "xy", "x": 680, "y": -30, "spread": 560},
                  {"do": "set_value", "target": "drop", "value": 0.9}]},
        {"when": {"event": "held", "button": "left", "value": 0}, "then": [{"do": "move", "on": "all", "target": "basket", "x": -14, "y": 0}]},
        {"when": {"event": "held", "button": "right", "value": 0}, "then": [{"do": "move", "on": "all", "target": "basket", "x": 14, "y": 0}]},
        {"when": {"event": "touch", "a": "basket", "b": "apple"},
         "then": [{"do": "score", "value": 100}, {"do": "remove", "on": "b"}, {"do": "change_value", "target": "caught", "value": 1}]},
        {"when": {"event": "leaves_screen", "a": "apple"}, "then": [{"do": "add_health", "value": -1}, {"do": "shake", "value": 8}]},
    ]
    return doc, art
