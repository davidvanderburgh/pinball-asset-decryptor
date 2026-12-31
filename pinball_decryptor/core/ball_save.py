"""PAD-2743: the Ball save block's options, the same for every maker's blocks page.

A block with none of them, ``{"op": "ball_save", "seconds": 15}``, is the plain save the games' modes had before: the
game's own, with its own light and grace. One with any of them is the full save; what it does not say is
:data:`DEFAULTS`. A maker's page offers the options its runtime can keep (``ball_save_opts`` in its catalogue)."""
from __future__ import annotations

import re

SECONDS_MAX = 120
GRACE_MAX_MS = 10000
FLASH_MAX_MS = SECONDS_MAX * 1000
SAVES_MAX = 99
LAUNCH = {"auto": "launched for the player", "manual": "the player launches it"}
AGAIN = {"restart": "start it over", "keep": "let it run on"}
#: ``max_saves`` 0: no limit. ``insert`` "": the game's own shoot again light; "none": no light; else a light's name
DEFAULTS = {"flash_ms": 3000, "grace_ms": 3000, "launch": "auto", "again": "restart", "max_saves": 0, "insert": ""}
OPTIONS = tuple(DEFAULTS)


#: the lights that say "shoot again", by their names over the games; the second list only where none of the first is
_AGAIN_LIGHTS = re.compile(r"^(lp)?(shoot|bleed|wonder|rock|catch)?again(rgb)?(left|right|lower|arrow|lp)?$")
_SAVE_LIGHTS = re.compile(r"^(insert)?(ball)?save(light)?$")


def inserts(names):
    """The game's own ball save lights among its lamps' names."""
    plain = [(re.sub(r"[^a-z]", "", str(n).lower()), n) for n in names or ()]
    for want in (_AGAIN_LIGHTS, _SAVE_LIGHTS):
        got = [n for k, n in plain if want.match(k)]
        if got:
            return got[:4]
    return []


def is_full(b):
    """Whether a Ball save block says anything past its seconds."""
    return any(k in b for k in OPTIONS)


def _whole(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def filled(b):
    """Every option of a block, the unsaid and the senseless ones at their default (:func:`problems` names those)."""
    out = dict(DEFAULTS)
    for k, hi in (("flash_ms", FLASH_MAX_MS), ("grace_ms", GRACE_MAX_MS), ("max_saves", SAVES_MAX)):
        if _whole(b.get(k), 0, hi):
            out[k] = b[k]
    for k, known in (("launch", LAUNCH), ("again", AGAIN)):
        if b.get(k) in known:
            out[k] = b[k]
    if isinstance(b.get("insert"), str):
        out["insert"] = b["insert"].strip()
    out["seconds"] = b["seconds"] if _whole(b.get("seconds"), 1, SECONDS_MAX) else 10
    return out


def problems(b, offered=OPTIONS):
    """What is wrong with a block's options, as the ends of a "Block N ..." sentence. ``offered``: the options this
    game can keep; another one set to something is named, not dropped in silence."""
    out = []
    if not _whole(b.get("seconds"), 1, SECONDS_MAX):
        out.append("has a ball save of 1 to %d seconds." % SECONDS_MAX)
    if "flash_ms" in b and not _whole(b["flash_ms"], 0, FLASH_MAX_MS):
        out.append("flashes the ball save light for 0 to %d ms." % FLASH_MAX_MS)
    if "grace_ms" in b and not _whole(b["grace_ms"], 0, GRACE_MAX_MS):
        out.append("has a ball save grace of 0 to %d ms." % GRACE_MAX_MS)
    if "max_saves" in b and not _whole(b["max_saves"], 0, SAVES_MAX):
        out.append("saves at most 1 to %d balls (0: no limit)." % SAVES_MAX)
    if "launch" in b and b["launch"] not in LAUNCH:
        out.append("does not say who launches a saved ball.")
    if "again" in b and b["again"] not in AGAIN:
        out.append("does not say what to do when a ball save is already running.")
    if "insert" in b and not isinstance(b["insert"], str):
        out.append("lights an insert that is not one.")
    cannot = {"flash_ms": "flash its ball save light on time", "grace_ms": "give a ball save grace",
              "launch": "leave a saved ball for the player to launch", "again": "keep a running ball save's time",
              "max_saves": "count the balls it saves", "insert": "choose the ball save light"}
    asks = {"launch": lambda v: v == "manual", "again": lambda v: v == "keep", "max_saves": bool, "insert": bool}
    for k, words in cannot.items():
        if k in b and k not in offered and k in asks and asks[k](b[k]):
            out.append("asks for something this game's modes cannot do: %s." % words)
    return out


def _secs(ms):
    return "%g s" % (ms / 1000.0)


def words(b):
    """A block in words: what it says of itself (modes_views.js ballSaveWords says the same)."""
    head = "Ball save for %s s" % b.get("seconds")
    f = dict(filled(b), **{k: None for k in OPTIONS if k not in b})
    parts = []
    if f["insert"] == "none":
        parts.append("no light")
    elif "insert" in b or "flash_ms" in b:
        parts.append(("light %s" % f["insert"] if f["insert"] else "light on")
                     + (", flashing for the last %s" % _secs(f["flash_ms"]) if f["flash_ms"] else ""))
    if f["grace_ms"]:
        parts.append("%s of grace" % _secs(f["grace_ms"]))
    if f["launch"]:
        parts.append("the player launches it" if f["launch"] == "manual" else "a saved ball is launched")
    if f["max_saves"]:
        parts.append("at most %d ball%s" % (f["max_saves"], "" if f["max_saves"] == 1 else "s"))
    if f["again"] == "keep":
        parts.append("a running one keeps its time")
    return head + (": " + "; ".join(parts) if parts else "")
