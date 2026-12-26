#!/usr/bin/env python3
"""PAD-2493: which playfield insert marks which shot, and the grammar of the keys that came with it.

A mode file's ``light_shots`` lights the inserts of the shots that score. No maker but Stern ties a switch to a lamp in
its program, so the ties are written here, one JSON a game: {"title": ..., "ties": {switch: [lamp, ...]}}. They are not
in the port files: those are made anew from the running game. What a tie is made on is what Spike 3's are made on
(tools/spike3_emu/s3ties.py): both names say the same place. A guess is left out, and an owner can add or change one
with a ``shot_lamp`` line in title.cfg.

The runtimes never read ``light_shots``: :func:`staged_text` writes it out as ``shot_lamps``, ``shot_lamp_color`` and
``shot_lamp_pattern`` in the copy of the mode file that goes on the game.
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PATTERNS = ("solid", "blink", "pulse", "chase")
EVENTS = ("ball_start", "first_ball", "last_ball", "valid_playfield", "ball_saved", "extra_ball", "multiball_end")
#: events that come only after the ball the mode ran on has ended it
TOO_LATE = ("ball_start", "first_ball", "last_ball")
SELECT_TITLE = "CHOOSE A MODE"
SELECT_TITLE_MAX = 32
MAX_SHOT_LAMPS = 64          # every runtime's list
STAGED_KEYS = ("shot_lamps", "shot_lamp_color", "shot_lamp_pattern", "select_buttons", "select_hold")
#: a switch named like one of these is under a ball at rest: a list opened there keeps the ball until the pick
_RESTS = re.compile(r"scoop|vuk|saucer|eject|kickout|lockup|hole|sinkhole|lifter", re.I)
_PASSES = re.compile(r"target|stand|(?<!c)enter|entr|arrow|made|exit|spin|orbit|loop|ramp|lane|trough|shooter|jet|pop|shield|drop", re.I)


def words(v):
    return [w for w in re.split(r"[ ,\t]+", (v or "").strip()) if w]


def parse_ends_on(v):
    """-> (problem or None, "drain" / "clock" / "event", the event or "")."""
    w = [x.lower() for x in words(v)] or ["drain"]
    if w in (["drain"], ["clock"]):
        return None, w[0], ""
    if w[0] == "event" and len(w) == 2 and w[1] in EVENTS:
        if w[1] in TOO_LATE:
            return ("event %s comes only once the ball is over, and the ball's end has ended the mode by then" % w[1],
                    "drain", "")
        return None, "event", w[1]
    return ("must be drain, clock or event <name> (%s)" % ", ".join(e for e in EVENTS if e not in TOO_LATE), "drain", "")


def parse_light_shots(v):
    """-> (problem or None, "#rrggbb" or None for off, pattern)."""
    w = words(v)
    if not w or [x.lower() for x in w] == ["off"]:
        return None, None, "blink"
    color, rest = w[0], w[1:]
    if not re.match(r"^#?[0-9a-fA-F]{6}$", color):
        return "must be a color like #ff0000, then solid, blink, pulse or chase", None, "blink"
    pat = rest[0].lower() if rest else "blink"
    if len(rest) > 1 or pat not in PATTERNS:
        return "%s: the pattern is solid, blink, pulse or chase" % " ".join(rest), None, "blink"
    return None, "#" + color.lstrip("#").lower(), pat


def token(name):
    """A lamp's name as a mode file writes it: one word (some games name theirs with spaces)."""
    return "_".join(name.split())


def _tokens(names):
    return {token(n).lower(): token(n) for n in names or ()}


def shot_lamp_problem(v, port=None):
    w = words(v)
    if len(w) < 2:
        return "must be a switch and then its lamps"
    if port is None:
        return None
    if port.get("switches") and w[0].lower() not in _tokens(port["switches"]):
        return "%s is not a switch of this game" % w[0]
    lamps = _tokens(port.get("lamps"))
    bad = [x for x in w[1:] if lamps and x.lower() not in lamps]
    return "%s: not a lamp of this game" % " ".join(bad) if bad else None


def check_value(kind, v, port=None):
    """The new kinds' values -> a problem, or None."""
    if kind == "ends_on":
        return parse_ends_on(v)[0]
    if kind == "light_shots":
        return parse_light_shots(v)[0]
    if kind == "shot_lamp":
        return shot_lamp_problem(v, port)
    if kind == "select_title":
        return None if len((v or "").strip()) <= SELECT_TITLE_MAX else "must be %d characters or fewer" % SELECT_TITLE_MAX
    raise KeyError(kind)


KINDS = ("ends_on", "light_shots", "shot_lamp", "select_title")


def load(port, own=""):
    """{switch: [lamps]} of *port*'s game, with title.cfg's ``shot_lamp`` lines (*own*, newline-joined) over it. Every name is one word (:func:`token`)."""
    out = {}
    sws, lps = _tokens((port or {}).get("switches")), _tokens((port or {}).get("lamps"))
    path = os.path.join(HERE, "%s.json" % (port or {}).get("game"))
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            ties = json.load(f)["ties"]
        for s, ls in ties.items():
            got = [token(x) for x in ls if token(x).lower() in lps]     # an older version of the game may lack one
            if token(s).lower() in sws and got:
                out[token(s).lower()] = got
    for line in (own or "").splitlines():
        w = words(line)
        if len(w) > 1:
            out[w[0].lower()] = [lps.get(x.lower(), x) for x in w[1:]]
    return out


def scoring_shots(m):
    """The mode's shots that score: its ``shots`` and its ``shot_points``."""
    out = words((m.get("shots") or "").replace("\n", " "))
    for line in (m.get("shot_points") or "").splitlines():
        out += words(line)[:1]
    return list(dict.fromkeys(out))


def lit(m, port):
    """-> (lamps to light in the shots' order, the shots with no known insert)."""
    ties, lamps, missing = load(port, m.get("shot_lamp") or ""), [], []
    for s in scoring_shots(m):
        got = ties.get(s.lower())
        if got:
            lamps += [x for x in got if x not in lamps]
        else:
            missing.append(s)
    return lamps[:MAX_SHOT_LAMPS], missing


def _num(v):
    v = (v or "").replace(",", "").replace("_", "").strip()
    return int(v) if re.match(r"^-?\d+$", v) else None


def problems(fn, m, port=None):
    """What the new keys of one mode file ask that could never happen."""
    out = []
    kind = parse_ends_on(m.get("ends_on"))[1]
    if kind == "clock" and _num(m.get("seconds") or "") == 0:
        out.append("%s: ends_on = clock with seconds = 0: no clock runs, so nothing would end the mode" % fn)
    if is_select(m) and not words(m.get("start")):
        out.append("%s: starts_on = select needs start switches: hitting one opens the list" % fn)
    if is_select(m) and (m.get("inside") or "").strip():
        out.append("%s: starts_on = select with inside: the list never opens while one of your modes runs" % fn)
    if parse_light_shots(m.get("light_shots"))[1]:
        if not scoring_shots(m):
            out.append("%s: light_shots without shots or shot_points: there is no shot to light" % fn)
        elif port is not None and not lit(m, port)[0]:
            out.append("%s: light_shots: no insert is known for any of its shots. Add a line like shot_lamp = %s <lamp> to "
                       "title.cfg" % (fn, scoring_shots(m)[0]))
    return out


def is_select(m):
    return (m.get("starts_on") or "").strip().lower() == "select"


def rests(switch):
    """A ball stays on this switch until the game kicks it out, going by its name."""
    return bool(_RESTS.search(switch)) and not _PASSES.search(switch)


def staged_text(text, m, port, buttons=None):
    """The mode file's *text* as the game gets it: ``light_shots`` written out as the lamps to light, and a list's
    *buttons* (left, right, pick) and the start shots that keep the ball while it is up."""
    out = []
    _p, color, pattern = parse_light_shots(m.get("light_shots"))
    lamps = lit(m, port)[0] if color else []
    if lamps:
        out += ["shot_lamps = " + " ".join(lamps), "shot_lamp_color = " + color, "shot_lamp_pattern = " + pattern]
    if is_select(m) and buttons:
        out.append("select_buttons = " + " ".join(str(b) for b in buttons))
        hold = [s for s in words(m.get("start")) if rests(s)]
        if hold:
            out.append("select_hold = " + " ".join(hold))
    if not out:
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + "# written by PAD from light_shots and starts_on\n" + "\n".join(out) + "\n"


def check(port):
    """Every name in the game's file that *port* does not have (tests/test_pad2493_ties.py)."""
    path = os.path.join(HERE, "%s.json" % port.get("game"))
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        ties = json.load(f)["ties"]
    return [n for s, ls in ties.items() for n in [s] + ls
            if n not in (port["switches"] if n == s else port["lamps"])]
