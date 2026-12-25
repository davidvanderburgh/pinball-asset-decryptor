"""PAD-2476: what a transfer moved, in groups the Mod Pack page can draw.

A transfer to a new version ends in a plan (:func:`.mod_transfer.plan_transfer`: what has a place, what has none) and
the counts :func:`.mod_transfer.apply_transfer` wrote. :func:`groups` turns the two into one entry per kind of change:
how many went over and which stayed behind, and why. The carried numbers are apply_transfer's own, so they are the ones
the log line and the closing dialog say. Nothing here reads a file or knows a maker: every plan has the same shape.
"""

import itertools

NAMES_CAP = 40

SOUND, CLIP, PICTURE = "sound", "clip", "picture"

#: (kind, the page's word, the plan's part, what the new version lacks when an entry gives no reason)
KINDS = (
    ("audio", "Sounds", "audio", SOUND),
    ("sound_modes", "Music for modes", "sound_modes", SOUND),
    ("video", "Videos", "video", CLIP),
    ("video_variants", "Random clips", "video_variants", CLIP),
    ("own_clips", "Clips of a mode's own", "own_clips", CLIP),
    ("image", "Pictures", "image", PICTURE),
    ("text", "Text", "text", "text"),
    ("group_tags", "Picture group names", "group_tags", "picture group"),
    ("edited", "Files you edited", "edited", "file"),
)

NO_MODES = "the app can't run modes on this version yet"
OWN_MODES = "your own modes for the new version were kept"
REUSED = "that number is a different sound in the new version"

_ids = itertools.count(1)


def _placed(kind, part, flagged):
    """How many of *part*'s changes have a place, counted the way they are written: per slot, and per line of text."""
    hits = list(part.get("matched") or ()) + list(part.get("remapped") or ())
    if flagged:
        hits += list(part.get("flagged") or ())
    if kind == "text":
        return sum(e.get("targets") or 1 for e in hits)
    if kind in ("own_clips", "edited"):
        return len(hits)
    if kind == "group_tags":
        return len({e["key"] for e in hits})
    return len({e.get("tgt_rel") or e.get("rel") or e.get("src_rel") for e in hits})


def _name(kind, e):
    if kind == "text":
        return e.get("original") or ""
    if kind == "group_tags":
        return e.get("name") or e.get("key") or ""
    return e.get("src_rel") or e.get("rel") or ""


def _why(e, lacks):
    if e.get("taken_by"):
        return "another of your replacements has its place (%s)" % e["taken_by"].rpartition("/")[2]
    if e.get("reason"):
        return e["reason"]
    if e.get("near"):
        return "the new version has one of the same length, but with other audio"
    return "the new version has no matching %s" % lacks


def _group(kind, label, carried, left, kept=0, extra=0):
    """One lane, or None when the project has none of that kind. *extra*: left behind without a name to give."""
    n = len(left) + extra
    if not (carried or n or kept):
        return None
    return {"kind": kind, "label": label, "carried": carried, "left": n, "kept": kept,
            "names": left[:NAMES_CAP], "more": n - len(left[:NAMES_CAP])}


def groups(plan, res=None, include_flagged=False, modes=None):
    """One entry per kind of change in *plan*: ``{"kind", "label", "carried", "left", "kept", "names": [{"name",
    "why"}], "more"}``, kinds with nothing in them left out. ``left`` can't go over; ``kept`` are settings the new
    project already has a value of its own for; ``more`` is how many of ``left`` are not in ``names``.

    *res* is what apply_transfer returned; without it the numbers are the plan's. *modes*: :func:`modes_of`'s answer."""
    out = []
    for kind, label, key, lacks in KINDS:
        part = plan.get(key) or {}
        flagged = list(part.get("flagged") or ())
        left = [{"name": _name(kind, e), "why": _why(e, lacks)} for e in part.get("dropped") or ()]
        if not include_flagged:
            left += [{"name": _name(kind, e), "why": REUSED} for e in flagged]
        n = _placed(kind, part, include_flagged)
        got = n if res is None else res.get(key, 0)
        missing = max(0, n - got)
        out.append(_group(kind, label, got, left,
                          kept=missing if kind == "group_tags" else 0,
                          extra=missing if kind in ("own_clips", "edited") else 0))      # a file that would not copy
    n = sum(len(v) for v in (plan.get("defaults") or {}).values())
    got = n if res is None else res.get("defaults", 0)
    out.append(_group("defaults", "Default settings", got,
                      [{"name": e.get("name") or e.get("key") or "", "why": _why(e, "setting")}
                       for e in plan.get("defaults_dropped") or ()], kept=max(0, n - got)))
    if modes:
        out.append(_group("modes", "Custom modes", modes["carried"], list(modes["left"])))
    return [g for g in out if g]


def modes_of(plan_, moved=None):
    """:func:`groups`' *modes* for a :func:`.version_modes.plan` answer: ``{"carried", "left"}``, or None when that
    run had no modes to move. *moved*: the names :func:`.version_modes.carry` really moved."""
    names, state = list((plan_ or {}).get("names") or ()), (plan_ or {}).get("state")
    if not names or state not in ("carry", "unknown"):
        return None
    if state == "unknown":
        return {"carried": 0, "left": [{"name": n, "why": NO_MODES} for n in names]}
    if moved is None:
        return {"carried": len(names), "left": []}
    stay = list(names)
    for n in moved:
        if n in stay:
            stay.remove(n)
    return {"carried": len(moved), "left": [{"name": n, "why": OWN_MODES} for n in stay]}


def also(plan, res):
    """What else came along, in sentences: the parts of a project that are not counted one by one."""
    from . import project_carry
    out = []
    if (res or {}).get("sections"):
        out.append("Also carried: %s." % project_carry.section_words(res["sections"]))
    if (res or {}).get("files"):
        out.append("Files of your own that came along: %s." % format(res["files"], ","))
    if (plan.get("sections") or {}).get("kept"):
        out.append("The new project keeps its own: %s." % project_carry.section_words(plan["sections"]["kept"]))
    return out


def new_id():
    return "trip-%d" % next(_ids)


def trip(tid, route, stage, old, new, plan, res=None, target="", include_flagged=False, modes=None):
    """What the page draws for one transfer. *stage* "ready": planned, nothing moved yet. "done": over, *res* is what
    was written (None: nothing had a place). *old* and *new* are ``{"name", "ver"}``. None when there is nothing to
    draw: no change of any kind."""
    if stage == "done" and res is None:
        res = {}
    gs = groups(plan, res, include_flagged, modes)
    more = also(plan, res)
    if not gs and not more:
        return None
    return {"id": tid, "route": route, "stage": stage, "old": old, "new": new, "target": target, "groups": gs,
            "carried": sum(g["carried"] for g in gs), "left": sum(g["left"] for g in gs), "also": more}
