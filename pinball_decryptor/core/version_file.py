"""PAD-2364: which game and which version of it a maker's update file is, for every maker but Stern Spike 2 / 3 (whose
card says both: :func:`.game_update.read_build`).

:func:`identify` asks what the app already knows about the file, cheapest and surest first: the record of releases
(:mod:`.lineage`, :mod:`.machines`), the custom modes' own knowledge of the title, then what the file is called.
:func:`check` is the question before an update, :func:`refuse` the shorter one before a port."""

import os
import re

from .game_update import UpdateRefused


def _numbers(version):
    """``"26.07.27"`` as (26, 7, 27), trailing zeros off, to compare two versions; () when it names none."""
    nums = [int(n) for n in re.findall(r"\d+", version or "")]
    while nums and not nums[-1]:
        nums.pop()
    return tuple(nums)


def _dotted(text):
    """The version a file's name or note says: "Metallica (V1.64)", "GOT_LE-1_37", "TBL-v1.15"."""
    m = re.search(r"(?:\bv|[-_ (]v?)(\d+(?:[._]\d+)+)(?![\d]*\w)", text or "", re.I)
    return m.group(1).replace("_", ".") if m else ""


def identify(mfr, path, project=""):
    """``{"game", "title", "version", "order"}`` of the update file *path*: *game* the maker's key of the title ("" not
    recognised), *version* in words ("" when nothing says it), *order* a tuple to compare two of them. Reads the file:
    off the window's thread when it can be."""
    from . import lineage, machines, registry
    out = {"game": "", "title": "", "version": "", "order": ()}
    if not path or not os.path.isfile(path):
        return out
    try:
        found, game = registry.detect_manufacturer(path) or (None, None)
    except Exception:                                   # noqa: BLE001 - unreadable is "not recognised"
        found, game = None, None
    if found is None or game is None or found.key != mfr.key:
        return out
    out["game"], out["title"] = game.key, game.display
    era = game.era
    if era in ("sam", "spike1"):    # parity: dispatch, no release record is kept for these two eras
        note = _dotted(getattr(game, "notes", "") or "") or _dotted(os.path.basename(path))
        major, _dot, minor = note.partition(".")
        # Stern writes 1.70 as "1.7" in places: the second number counts hundredths
        if era == "sam" and len(minor) == 1:            # parity: only SAM code is numbered in hundredths
            note = "%s.%s0" % (major, minor)
        out["version"], out["order"] = note, _numbers(note)
        return out
    try:
        rec = machines.release_info(lineage.card_print(path, measure=True) or {}) or {}
    except Exception:                                   # noqa: BLE001
        rec = {}
    if rec.get("version"):
        out["order"] = _numbers(".".join(str(n) for n in rec["version"]))
        out["version"] = str(rec.get("build") or "") or ".".join(str(n) for n in rec["version"])
        return out
    from . import staged_modes, version_modes
    said, cap = "", staged_modes.capability(mfr)
    try:
        mod = staged_modes.module(cap) if cap else None
        said = version_modes.port_version(mod, staged_modes.label_for(mod, path, project)) if mod else ""
    except Exception:                                   # noqa: BLE001
        said = ""
    named = _dotted(os.path.splitext(os.path.basename(path))[0])
    # the name is the file's own word; the modes' is the version they were made for, which may be all there is
    out["version"] = named or said
    out["order"] = _numbers(out["version"])
    return out


def label(info):
    return (info["title"] + (" " + info["version"] if info["version"] else "")).strip()


def refuse(mfr, path, project=""):
    """Why no project can move onto the file *path*, or "": it is not this maker's, or it holds only what changed."""
    name, info = os.path.basename(path), identify(mfr, path, project)
    if not info["game"]:
        return "%s is not a %s file the app can read." % (name, mfr.display)
    onto = mfr.patch_only(path, project)
    if onto:
        return ("%s holds only the files that changed since %s, not the whole game, so a new project can't be made from "
                "it. Pick the full update. To put this one on your project, use Apply Delta on the Write tab."
                % (name, onto))
    return ""


def check(mfr, project, old_file, new_file):
    """``(old_label, new_label, new_version)`` when *new_file* is the same game as *old_file* (the machine's) and not
    an older or the same version; :class:`.game_update.UpdateRefused` otherwise. A version nothing says is let
    through: the words then name only the game."""
    why = refuse(mfr, new_file)
    if why:
        raise UpdateRefused(why)
    new, old = identify(mfr, new_file), identify(mfr, old_file, project)
    name = os.path.basename(new_file)
    if old_file and os.path.isfile(old_file) and os.path.samefile(old_file, new_file):
        raise UpdateRefused("%s is the file this machine already has: pick the newer one." % name)
    if old["game"] and old["game"] != new["game"]:
        raise UpdateRefused("%s is %s, but this machine is %s: pick the update of its own game."
                            % (name, label(new), label(old)))
    if old["order"] and new["order"] and new["order"] <= old["order"]:
        raise UpdateRefused("%s is %s, and this machine already runs %s: pick the newer version."
                            % (name, label(new), label(old)))
    return (label(old) if old["game"] else ""), label(new), new["version"]
