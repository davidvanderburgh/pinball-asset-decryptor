"""A game's switches under the names a player says (PAD-2630).

Outside Stern a mode's shots are the game program's own switch names: ``switch_l_ramp_made``, ``leftRampOpto``,
``mar_t_ian_target``, and among them the coin door, the ball trough and the flipper buttons. A sentence says "the left
ramp". :func:`spoken` gives each switch a ball can hit a name like that and leaves out the rest, so the sentence can be
held against them (:mod:`.mode_words`) and the mode gets the real switch.

Nothing here knows a maker or a game: only how such names are made up."""
from __future__ import annotations

import collections
import re

_EXPAND = {"rt": "right", "rgt": "right", "lt": "left", "lft": "left", "ctr": "center", "centre": "center", "btm": "bottom",
           "bot": "bottom", "bott": "bottom", "mid": "middle", "ul": "upper left", "ur": "upper right", "ll": "lower left",
           "lr": "lower right", "lc": "left center", "rc": "right center", "tgt": "target", "tgts": "targets",
           "su": "standup", "stand": "standup", "upf": "upper playfield", "lpf": "lower playfield",
           "lupf": "left upper playfield", "rupf": "right upper playfield", "mpf": "mini playfield", "plfd": "playfield",
           "pf": "playfield", "ret": "return", "make": "made", "entrance": "enter", "entry": "enter", "sling": "slingshot",
           "slings": "slingshots", "slingl": "left slingshot", "slingr": "right slingshot", "high": "hi",
           "low": "lo", "grn": "green", "righ": "right"}
_FIRST = {"l": "left", "r": "right", "c": "center", "u": "upper", "t": "top", "b": "bottom"}
_LAST = {"l": "left", "r": "right", "c": "center", "m": "middle"}
_PLACES = {"left", "right", "center", "middle", "upper", "lower", "top", "bottom", "inner", "outer", "side", "rear", "front"}
_RAMP = {"ramp", "target", "scoop", "vuk", "spinner"}              # "ramp_piano" is the Piano ramp
_KINDS = _RAMP | {"orbit", "loop", "lane", "inlane", "outlane", "slingshot", "jet", "bumper", "drop", "standup", "saucer",
                  "magnet", "lock", "lockup", "bank", "subway", "return", "eject"}
_PASS = ("enter", "exit", "made")

#: a word that makes the whole switch one no ball hits on the playfield, or one no player knows
_HIDDEN = {"coin", "trough", "tilt", "eos", "interlock", "power", "menu", "volume", "button", "plumb", "slam", "ticket",
           "shooter", "autolaunch", "headphone", "bluetooth", "always", "dummy", "placebo", "unused", "spare", "null",
           "cabinet", "motion", "dbv", "escape", "invalid", "reel", "credit", "flip", "service", "launch", "ballshooter",
           "launchbutton", "outhole", "position", "encoder", "error", "progress", "detect", "transit", "diverter", "divertor",
           "rubber", "input", "dswitch", "dollar", "notch", "flag", "check", "loaded", "plunger", "backpanel", "dispenser",
           "mech", "preload", "apron", "drain", "alarm", "select", "gate", "supply", "rail"}
#: states of a moving part, at the end of a name: "drawbridge_up"
_STATES = {"up", "down", "home", "away", "open", "closed"}
_ALONE = {"enter", "exit", "up", "down", "back", "start", "action", "left", "right", "ball", "sd", "tbd", "switch",
          "pswitch", "sw", "tournament", "minus", "plus", "cancel", "top", "player", "red", "special", "active"}
_JOINS = (("e", "o", "s"), "eos"), (("sling", "shot"), "slingshot"), (("out", "lane"), "outlane"), (("in", "lane"), "inlane"), \
    (("lock", "down", "bar"), "button")
_GLUED = re.compile(r"(left|right|upper|lower|top|bottom|center|middle)?(\w*?)(inlane|outlane|target|subway|scoop|flipper|ramp|orbit"
                    r"|slingshot|button)(exit|enter|made)?")


def _cut(name):
    """*name*'s words, small letters: camelCase, _ and digits apart, one word written as two joined, and the reverse."""
    out = []
    for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name):
        low = w.lower()
        m = _GLUED.fullmatch(low)
        if m and (m[1] or m[4] or m[3] in ("target", "subway") and len(m[2]) > 2):
            out += [x for x in m.groups() if x]
        else:
            out.append(low)
    i, joined = 0, []
    while i < len(out):
        for words, one in _JOINS:
            if tuple(out[i:i + len(words)]) == words:
                joined.append(one)
                i += len(words)
                break
        else:
            joined.append(out[i])
            i += 1
    return joined


def _spelled(cuts):
    """The switches that are the letters of one word: ``m_artian_target``, ``ma_r_tian_target``... -> {name: words}"""
    words = collections.defaultdict(list)
    for name, cut in cuts.items():
        tail = [w for w in cut if w in _KINDS]
        head = [w for w in cut if w not in _KINDS]
        if 2 <= len(head) <= 3 and any(len(w) == 1 for w in head) and all(w.isalpha() for w in head):
            words["".join(head), " ".join(tail)].append((name, head, tail))
    out = {}
    for (word, _tail), hits in words.items():
        if len(hits) >= 3:
            for name, head, tail in hits:
                letter = head[1] if len(head) == 3 else next(w for w in head if len(w) == 1)
                out[name] = [word] + tail + [letter]
    return out


def _plain(cut):
    return ["#" if w.isdigit() else w for w in cut[:-1]]


def _places(cut, cuts):
    """*cut* with l, r, c, u... as the places they stand for, where they do."""
    cut = list(cut)
    if cut[0] == "su" and len(cut) > 2:
        return ["standup"] + _places(cut[1:], [])
    named = {w for w in cut if w in _PLACES}
    if len(cut) > 1 and cut[0] in _FIRST and (len(cut[1]) > 1 and not cut[1].isdigit() or cut[0] in "lr" and cut[1].isdigit()
                                              and len(cut) > 2):
        cut[0] = _FIRST[cut[0]]
        if cut[0] == "upper" and cut[1] in _FIRST:
            cut[1] = _FIRST[cut[1]]
    elif len(cut) > 2 and cut[0] == "u" and cut[1] in ("l", "r"):
        cut[:2] = ["upper", _FIRST[cut[1]]]
    elif len(cut) > 2 and cut[0] == "up" and _FIRST.get(cut[1], cut[1]) in _PLACES:
        cut[:2] = ["upper", _FIRST.get(cut[1], cut[1])]
    if len(cut) > 1 and cut[-1] in _LAST and not named:
        same = _plain(cut)
        beside = {c[-1] for c in cuts if len(c) == len(cut) and len(c[-1]) == 1 and c[-1].isalpha() and _plain(c) == same}
        if beside <= set(_LAST) and (cut[-1] in "lr" or {"l", "r"} <= beside):
            cut[-1] = _LAST[cut[-1]]
    cut = ["upper" if w == "u" and cut[i + 1:i + 2] == ["plfd"] else w for i, w in enumerate(cut)]
    return [x for w in cut for x in _EXPAND.get(w, w).split()]


def _hidden(cut):
    if any(w in _HIDDEN or w.startswith(("trough", "eos")) for w in cut) or all(w in _ALONE or w.isdigit() for w in cut):
        return True
    if "flipper" in cut and not {"target", "lane", "drop"} & set(cut) or cut[0] in ("sd", "tbd", "pswitch"):
        return True
    return len(cut) > 1 and cut[-1] in _STATES and cut[0] != "target" or not any(len(w) > 1 and w.isalpha() for w in cut)


def _said(cut):
    """The words in the order a player says them: orbit left -> left orbit, target ramp left -> left ramp target."""
    kind, rest = cut[0], cut[1:]
    tail = []
    while rest and (rest[-1] in _PASS or rest[-1].isdigit()):
        tail.insert(0, rest.pop())
    if kind not in _KINDS or not rest:
        return cut
    if len(rest) > 1 and rest[0] in _PASS:                      # "ramp_made_left"
        tail.insert(0, rest.pop(0))
    if kind == "return" and rest[0] == "lane":
        return [w for w in rest if w in _PLACES] + ["return", "lane"] + [w for w in rest[1:] if w not in _PLACES] + tail
    if kind == "standup" and all(len(w) == 1 for w in rest):
        return cut
    if kind in ("target", "spinner", "vuk", "scoop", "standup") and not {"bank", "target", "spinner", "bumper"} & set(rest):
        return _said(rest) + [kind] + tail
    if kind == "ramp" and not (set(rest) & _KINDS):
        return rest + [kind] + tail
    n = 0
    while n < len(rest) and rest[n] in _PLACES:
        n += 1
    return rest[:n] + [kind] + rest[n:] + tail


def _front(words):
    """*words* with the places first: loop bottom right -> bottom right loop."""
    words = [w for w in words if w != "and"]                    # "bottom_and_right_pop_bumpers" is one switch
    n = len(words)
    while n and (words[n - 1] in _PASS or words[n - 1].isdigit()):
        n -= 1
    end = n
    while n and words[n - 1] in _PLACES:
        n -= 1
    if not n or n == end:
        return words
    places = [w for w in words[n:end] if w not in words[:n]]
    return sorted(places, key=lambda w: w in ("left", "right", "center", "middle")) + words[:n] + words[end:]


def spoken(switches):
    """``{a name a player says: the switch}``, in the game's own order. The two switches of one ramp stay apart here
    ("Left ramp enter", "Left ramp made"): :class:`.mode_words.Shots` makes them one shot."""
    cuts = {}
    for s in switches:
        cut = _cut(re.sub(r"^switch_(?=\w*[a-z]{2})", "", str(s)))
        cut = [w for w in cut if w not in ("switch", "sw", "opto", "leaf", "sensor", "prox")]
        if cut and str(s) not in cuts:
            cuts[str(s)] = cut
    letters = _spelled(cuts)
    every = list(cuts.values())
    bumpers = any({"bumper", "bumpers", "pop"} & set(cut) for cut in every)
    out, second = {}, {}
    for s, cut in cuts.items():
        if s in letters:
            words = letters[s]
        elif _hidden(cut):
            continue
        else:
            words = _places(cut, every)
            if _hidden(words):
                continue
            last = words[-1]                                    # an orbit's two switches, or a slingshot's: the first one counts
            if last in ("hi", "lo") and {"orbit", "loop", "slingshot", "uturn"} & set(words):
                words = words[:-1]
                if last == "lo":
                    second[" ".join(_front(_said(words))).capitalize()] = s
                    continue
            words = _said(words)
            if words[-1] == "rollover" and not set(words[:-1]) <= _PLACES:      # "left orbit rollover"
                words = words[:-1]
            if not bumpers and "jet" in words and (words + ["1"])[words.index("jet") + 1].isdigit():
                words.insert(words.index("jet") + 1, "bumper")  # a player says bumper, the switch says jet
        label = " ".join(_front(words)).capitalize()
        if "prox" in s and label in out:
            continue
        name, n = label, 2
        while name in out:
            name, n = "%s %d" % (label, n), n + 1
        out[name] = s
    for label, s in second.items():                             # only the low one is there
        out.setdefault(label, s)
    return out
