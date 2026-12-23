"""A project's own marks on its assets (PAD-2288): To do, Checked, Needs work.

Kept in ``<project>/.asset_marks.json`` as ``{"format": 1, "marks": {key: "checked" | "needs"}}``.  To do is what an
asset is until it is marked, so it is not stored.  A key is an asset's path in the project (``audio/idx0001.wav``), or
:func:`text_keys`' key for a line of text.

A file of its own, not a section of ``.staged_changes.json``: every save of that one starts the idle conversion and
the watchers of what a build would change, and a mark changes nothing a build makes.
"""
from __future__ import annotations

import json
import os
import shutil
import threading

FILE = ".asset_marks.json"
FORMAT = 1

TODO, CHECKED, NEEDS = "todo", "checked", "needs"
MARKS = (TODO, CHECKED, NEEDS)
LABELS = {TODO: "To do", CHECKED: "Checked", NEEDS: "Needs work"}
TEXT = "text:"

_LOCK = threading.RLock()


def path_of(project):
    return os.path.join(project, FILE)


def _read(project):
    """``(marks, damaged)``"""
    if not project:
        return {}, False
    try:
        with open(path_of(project), encoding="utf-8") as f:
            data = json.load(f)
        marks = data["marks"]
        return {str(k): v for k, v in marks.items() if v in (CHECKED, NEEDS)}, False
    except FileNotFoundError:
        return {}, False
    except OSError:
        return {}, True
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}, True


def load(project):
    """``{key: "checked" | "needs"}``; a missing or damaged file reads as no marks."""
    return _read(project)[0]


def _save(project, marks, damaged=False):
    from .atomic_file import write_json_atomic
    path = path_of(project)
    if damaged and os.path.isfile(path):
        shutil.copyfile(path, path + ".bak")            # what could not be read is kept beside it
    if not marks:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    write_json_atomic(path, {"format": FORMAT, "marks": dict(sorted(marks.items()))}, ensure_ascii=False)


def set_marks(project, keys, mark):
    """Mark *keys* (``"todo"`` takes their mark off).  Returns how many changed; raises OSError when it can't save."""
    if mark not in MARKS:
        raise ValueError("no such mark: %r" % (mark,))
    with _LOCK:
        marks, damaged = _read(project)
        n = 0
        for k in dict.fromkeys(keys):
            if marks.get(k, TODO) == mark:
                continue
            n += 1
            if mark == TODO:
                marks.pop(k, None)
            else:
                marks[k] = mark
        if n:
            _save(project, marks, damaged)
        return n


def rekey(project, renames):
    """Move the marks of renamed files (``{old rel: new rel}``)."""
    with _LOCK:
        marks, damaged = _read(project)
        moved = {renames[k]: marks.pop(k) for k in list(renames) if k in marks}
        if moved:
            marks.update(moved)
            _save(project, marks, damaged)


def clear(project, wanted=None):
    """Take off every mark, or those whose key *wanted(key)* is true.  Returns how many."""
    with _LOCK:
        marks, damaged = _read(project)
        keep = {} if wanted is None else {k: v for k, v in marks.items() if not wanted(k)}
        n = len(marks) - len(keep)
        if n:
            _save(project, keep, damaged)
        return n


def carry(source, target, media):
    """Take *source*'s marks to *target*, another extract: ``media(rel)`` gives the files there that are the same
    asset (``[]`` for none).  A line of text keeps its key.  The target's own marks win.  Returns how many."""
    with _LOCK:
        marks, damaged = _read(target)
        n = 0
        for key, mark in load(source).items():
            for new in ([key] if key.startswith(TEXT) else media(key)):
                if new not in marks:
                    marks[new] = mark
                    n += 1
        if n:
            _save(target, marks, damaged)
        return n


def text_keys(rows):
    """The key of each of *rows* (``text_manifest.load``): its path and the words it came with (a mode's own line has
    the mode in its path).  A line listed twice gets a number, so every row has a key of its own."""
    out, seen = [], {}
    for r in rows:
        k = "%s%s\t%s" % (TEXT, r.get("path") or "", r.get("original") or "")
        seen[k] = seen.get(k, 0) + 1
        out.append(k if seen[k] == 1 else "%s\t%d" % (k, seen[k]))
    return out
