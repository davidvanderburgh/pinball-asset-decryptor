"""PAD-2264: folders in the Modes list, for a person who has many modes to keep in order.

A folder here is only a heading in the app's list. The modes stay where they are on disk and in the
order they go on the card: a mode's place decides its slot, and that must not change because someone
tidied the list. Every maker's Modes tab uses this module.

The folders are kept in one small file, :data:`GROUPS_NAME`, in the folder that holds the modes::

    {"groups": [{"name": "Drop targets", "modes": ["drop_targets_0", "drop_targets_1"]}]}

A mode is known there by the name its place on disk has (a Stern mode's folder name, another maker's
``.mode`` file name), which giving it a new title does not change. The game never reads the file and the
builds leave it out of what they watch, so sorting modes into folders never rebuilds a card.
"""
import json
import os

GROUPS_NAME = "groups.json"
MAX_NAME = 40
_TMP = GROUPS_NAME + ".tmp"


def is_groups_file(name):
    """Whether a file name is this module's, for the build walks that must not see it."""
    return os.path.basename(str(name or "")).lower() in (GROUPS_NAME, _TMP)


def clean_name(name):
    return " ".join(str(name or "").split())[:MAX_NAME].strip()


def clean(raw):
    """``raw`` (anything a file held) as a list of ``{"name", "modes"}``: names once each whatever their
    capitals, and a mode in the first folder that names it only."""
    out, names, taken = [], set(), set()
    raw = raw.get("groups") if isinstance(raw, dict) else raw
    for g in raw if isinstance(raw, list) else ():
        name = clean_name(g.get("name")) if isinstance(g, dict) and isinstance(g.get("name"), str) else ""
        if not name or name.casefold() in names:
            continue
        names.add(name.casefold())
        modes = []
        for m in g.get("modes") if isinstance(g.get("modes"), list) else ():
            if isinstance(m, str) and m and m not in taken:
                taken.add(m)
                modes.append(m)
        out.append({"name": name, "modes": modes})
    return out


def load(folder):
    """The folders kept in ``folder``; none when there is no file or it does not read."""
    try:
        with open(os.path.join(folder, GROUPS_NAME), encoding="utf-8-sig") as f:
            return clean(json.load(f))
    except (OSError, ValueError, TypeError, RecursionError):
        return []


def save(folder, groups):
    """Write ``groups`` (none: take the file away). The folder that holds the modes must be there."""
    path = os.path.join(folder, GROUPS_NAME)
    groups = clean(groups)
    if not groups:
        if os.path.isfile(path):
            os.unlink(path)
        return groups
    from .audio_slots import replace_with_retry
    tmp = os.path.join(folder, _TMP)
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"groups": groups}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    replace_with_retry(tmp, path)
    return groups


def _find(groups, name):
    want = clean_name(name).casefold()
    return next((g for g in groups if g["name"].casefold() == want), None)


def _keys(modes):
    return list(dict.fromkeys(m for m in modes if isinstance(m, str) and m)) if isinstance(modes, (list, tuple)) else []


def _take(groups, modes):
    gone = set(modes)
    for g in groups:
        g["modes"] = [m for m in g["modes"] if m not in gone]


def _set(groups, args):
    """A folder made (``old`` empty) or edited: its name and exactly the modes ticked."""
    name, old = clean_name(args.get("name")), clean_name(args.get("old"))
    if not name:
        return "Give the folder a name."
    g = _find(groups, old) if old else None
    if old and g is None:
        return "There is no folder called %s any more." % old
    other = _find(groups, name)
    if other is not None and other is not g:
        return "There is already a folder called %s." % other["name"]
    modes = _keys(args.get("modes"))
    _take(groups, modes)
    if g is None:
        groups.append({"name": name, "modes": modes})
    else:
        g["name"], g["modes"] = name, modes
    return ""


def _remove(groups, args):
    g = _find(groups, args.get("name"))
    if g is not None:
        groups.remove(g)
    return ""


def _move(groups, args):
    """Modes put into the folder ``to``, or out of every folder when it is empty."""
    to, modes = clean_name(args.get("to")), _keys(args.get("modes"))
    g = _find(groups, to) if to else None
    if to and g is None:
        return "There is no folder called %s any more." % to
    if g is not None:
        modes = [m for m in modes if m not in g["modes"]]
    _take(groups, modes)
    if g is not None:
        g["modes"] += modes
    return ""


_OPS = {"set": _set, "remove": _remove, "move": _move}


def act(folder, op, args=None):
    """One change from the page: ``set`` {old, name, modes}, ``remove`` {name} or ``move`` {modes, to}.
    Returns ``{"ok", "error", "groups"}``."""
    groups = load(folder) if folder else []
    if op not in _OPS or not folder or not os.path.isdir(folder):
        return {"ok": False, "error": "There are no modes to put in a folder yet.", "groups": groups}
    error = _OPS[op](groups, args if isinstance(args, dict) else {})
    if error:
        return {"ok": False, "error": error, "groups": load(folder)}
    try:
        return {"ok": True, "error": "", "groups": save(folder, groups)}
    except OSError as e:
        return {"ok": False, "error": "The folder was not saved: %s" % e, "groups": load(folder)}


# ---- what happens to a mode happens to its place in a folder. None of these may stop the copy or
# delete they go with, so a file that will not write is left as it was.
def _quietly(folder, groups):
    try:
        save(folder, groups)
    except OSError:
        pass


def add_beside(folder, old, new):
    """``new`` is a copy of the mode ``old``: it goes in the same folder."""
    groups = load(folder)
    g = next((g for g in groups if old in g["modes"]), None)
    if g is not None and new:
        _take(groups, [new])
        g["modes"].append(new)
        _quietly(folder, groups)


def drop(folder, mode):
    """The mode was deleted. Its folder stays, even when that empties it."""
    groups = load(folder)
    if any(mode in g["modes"] for g in groups):
        _take(groups, [mode])
        _quietly(folder, groups)


def carry(src, dest, names):
    """Modes were copied from ``src`` to ``dest``; ``names`` maps each one's name there to its name here.
    Each goes in the folder of the same name, made when there is none. One that already sits in a folder
    of ``dest`` (it was copied over a mode that was there) stays in it."""
    groups = load(dest)
    placed = {m for g in groups for m in g["modes"]}
    changed = False
    for g in load(src):
        modes = [names[m] for m in g["modes"] if names.get(m) and names[m] not in placed]
        if not modes:
            continue
        there = _find(groups, g["name"])
        if there is None:
            there = {"name": g["name"], "modes": []}
            groups.append(there)
        there["modes"] += modes
        changed = True
    if changed:
        _quietly(dest, groups)


def only(groups, modes):
    """``groups`` with just these modes, and no folder that leaves empty: what a file of modes takes along."""
    keep = set(modes)
    out = [{"name": g["name"], "modes": [m for m in g["modes"] if m in keep]} for g in clean(groups)]
    return [g for g in out if g["modes"]]
