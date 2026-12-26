"""PAD-2364: a title's custom modes move to a newer version of the game, for every maker but Stern Spike 2 / 3.

Those modes are not in the project: they are kept per title AND version in the app's settings folder
(:mod:`.staged_modes`), so a project of the new version starts without them. :func:`plan` says what can move and
:func:`carry` copies it (:func:`.title_modes.put`). The old version keeps its own. A version the app has no report of
gets nothing, and the lines say so: a mode written against the wrong addresses can hang a game.
"""

import os
import re
import shutil

from . import staged_modes, title_modes


def _same_version(a, b):
    """Whether two versions are the same one ("3.03" is "v03.03"), or None when that can't be told: one says no
    version, or one says more than the other ("2026.09.15" and "2026.09.15.11")."""
    a, b = (re.sub(r"(\D0+)+$", "", "." + t) for t in (a or "", b or ""))
    a, b = (tuple(int(n) for n in re.findall(r"\d+", t)) for t in (a, b))
    if not a or not b:
        return None
    n = min(len(a), len(b))
    return True if a == b else None if n >= 3 and a[:n] == b[:n] else False


def port_version(mod, label):
    """The game version the modes of *label* are for, or "" when neither its report nor its name says one."""
    port = (mod.load_port(label) or {}) if label else {}
    if port.get("version"):
        return str(port["version"])
    tail = re.search(r"[-_]v?(\d+(?:[._]\d+)+[A-Z]?)$", label or "", re.I)
    return tail.group(1).replace("_", ".") if tail else ""


def _port_version(home):
    return port_version(home.mod, home.label)


def plan(mfr, src, dst, dst_file="", dst_version=""):
    """What becomes of the modes of the old project *src* in the new project *dst*. *dst_file* is the new version's
    update, *dst_version* the version it says it is. ``{"state", "old", "new", "names", "lines"}``: *state* is
    ``none`` (no modes), ``unknown`` (the app does not know the new version's modes: they stay behind), ``same`` (one
    folder serves both versions) or ``carry``. May read the update: off the window's thread."""
    out = {"state": "none", "old": None, "new": None, "names": [], "lines": []}
    old = title_modes.title_of(mfr, src)
    if old is None:
        line = title_modes.unknown_title(mfr) if staged_modes.capability(mfr) else ""
        out["lines"] = [("warning", line)] if line else []
        return out
    return plan_homes(old, lambda: title_modes.title_of(mfr, dst, dst_file), dst_version)


def plan_homes(old, find_new, dst_version=""):
    """:func:`plan` with the old version's :class:`.title_modes.Home` at hand; *find_new* answers the new one's, asked
    only when there are modes to move."""
    out = {"state": "none", "old": None, "new": None, "names": [], "lines": []}
    files = title_modes.files_of(old)
    if not files:
        return out
    here = set(files)
    out["old"] = old
    out["names"] = [n for f, n in staged_modes.staged(old.mod, old.label) if f in here]
    n = out["names"]
    what = title_modes.words(out) + (" (%s%s)" % (", ".join(n[:4]), ", ..." if len(n) > 4 else "") if n else "")
    new = find_new()
    known = new is not None and new.game == old.game
    right = _same_version(_port_version(new), dst_version) if known else None
    if known and new.label == old.label:
        out["state"], out["new"] = "same", new
        out["lines"] = [("info", "Modes: your %s already work with this project. PAD keeps one set for %s."
                         % (what, old.name))]
        if right is False:
            out["lines"] = [("warning", "Modes: PAD knows %s on version %s, and this project is %s, so your %s may not "
                                        "run on it yet. Try them before you rely on them."
                             % (old.name, _port_version(old), dst_version, what))]
        return out
    if not known or right is False:
        out["state"] = "unknown"
        out["lines"] = [("warning", "Modes: PAD can't run modes on this version of the game yet, so your %s did not "
                                    "move. They are still there for %s." % (what, old.name))]
        return out
    out["new"] = new
    out["state"] = "carry"
    out["lines"] = [("info", "Modes: %s will be copied from %s to %s." % (what, old.name, new.name))]
    return out


def carry(p, replace=False, backup=""):
    """Do what :func:`plan` answered. ``{"state", "moved": [names], "lines": [(level, text)]}``; what the person
    already made for the new version stays unless *replace*."""
    if p["state"] != "carry":
        return {"state": p["state"], "moved": [], "lines": list(p["lines"])}
    old, new = p["old"], p["new"]
    rec = title_modes.record_of(old)
    if rec is None:                                     # taken away since the plan
        return {"state": "none", "moved": [], "lines": []}
    res = title_modes.put(new, rec, old.folder, replace=replace, backup=backup, groups=title_modes.groups_of(old))
    # the same PC: the score feed, co-op, board and room light settings hold here too, though they never go to another PC
    for name in title_modes.SECRETS:
        a, b = os.path.join(old.folder, name), os.path.join(new.folder, name)
        if os.path.isfile(a) and not os.path.exists(b):
            shutil.copy2(a, b)
    lines = [("info", t) for t in title_modes.result_lines(rec, res)]
    try:
        problems = new.mod.check(new.label)[1]
    except Exception as e:                              # noqa: BLE001 - the modes are there, only unchecked
        problems = ["they could not be checked here (%s)" % e]
    lines += [("warning", "Modes to fix on %s: %s" % (new.name, t)) for t in problems]
    left = set(res["kept"]) | set(res["left_out"])
    names = dict(staged_modes.staged(new.mod, new.label))
    moved = [names[f["path"]] for f in rec["files"] if f["path"] in names and f["path"] not in left]
    return {"state": "carry", "moved": moved, "lines": lines}
