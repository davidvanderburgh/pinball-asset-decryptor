"""Versions of a video mode (PAD-1671): whole copies of video_mode.json kept beside it, to go back to.

The undo history (history.py) is every step, but it starts again when the document is changed by something other
than the editor, and a hundred steps back is a long way to walk. A version is the whole document as it was at one
moment, with a name: kept by hand ("Before the new boss"), or by the app itself when the editor opens a mode that
has changed since the last version (so there is always "how it was when I sat down", one a sitting).

On disk: ``<mode>/.versions/<id>.json`` = {"v": 1, "id", "name", "auto", "t", "sha", "doc"}; ``id`` is the time in
milliseconds, so the files sort oldest first. The app's own versions are pruned to the newest AUTO_KEEP; a version
kept by hand stays until it is removed by hand. Restoring is the editor's business: it puts a version's document in
as one more undo step, so going back is itself something that can be undone.
"""
import copy
import json
import os
import time

from . import history as H

DIR_NAME = ".versions"
VERSION = 1
AUTO_KEEP = 20
NAME_MAX = 60


def _dir(mode_dir):
    return os.path.join(mode_dir, DIR_NAME)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get("v") != VERSION or not isinstance(rec.get("doc"), dict):
        return None
    return rec


def _write(path, rec):
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, ensure_ascii=False, separators=(",", ":"))
        H._sync(f)
    os.replace(tmp, path)


def _row(rec, sha_now=None):
    doc = rec["doc"]
    return {"id": str(rec.get("id") or ""), "name": str(rec.get("name") or ""), "auto": bool(rec.get("auto")),
            "t": int(rec.get("t") or 0), "phases": len(doc.get("phases") or []),
            "things": sum(len(p.get("place") or []) for p in doc.get("phases") or []),
            "same": sha_now is not None and rec.get("sha") == sha_now}


def listing(mode_dir, doc=None):
    """Every version, newest first: [{"id", "name", "auto", "t", "phases", "things", "same"}]; ``same`` says the
    version is the document ``doc`` as it is now."""
    sha = H.fingerprint(doc) if doc is not None else None
    out = []
    try:
        names = sorted(os.listdir(_dir(mode_dir)), reverse=True)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json"):
            continue
        rec = _read(os.path.join(_dir(mode_dir), n))
        if rec is not None:
            out.append(_row(rec, sha))
    return out


def keep(mode_dir, doc, name="", auto=False):
    """Keep ``doc`` as a version. An automatic one is skipped (None) when the newest version is this very document.
    Returns the version's row."""
    sha = H.fingerprint(doc)
    if auto:
        rows = listing(mode_dir, doc)
        if rows and rows[0]["same"]:
            return None
    os.makedirs(_dir(mode_dir), exist_ok=True)
    vid = int(time.time() * 1000)
    while os.path.exists(os.path.join(_dir(mode_dir), "%d.json" % vid)):
        vid += 1
    rec = {"v": VERSION, "id": str(vid), "name": " ".join(str(name or "").split())[:NAME_MAX], "auto": bool(auto),
           "t": int(time.time()), "sha": sha, "doc": copy.deepcopy(doc)}
    _write(os.path.join(_dir(mode_dir), "%d.json" % vid), rec)
    if auto:
        autos = [r for r in listing(mode_dir) if r["auto"]]
        for r in autos[AUTO_KEEP:]:
            remove(mode_dir, r["id"])
    return _row(rec, sha)


def _path(mode_dir, vid):
    vid = str(vid or "")
    if not vid.isdigit():
        return None
    return os.path.join(_dir(mode_dir), vid + ".json")


def load(mode_dir, vid):
    """The record of version ``vid`` ({"name", "doc", ...}), or None."""
    path = _path(mode_dir, vid)
    return _read(path) if path else None


def rename(mode_dir, vid, name):
    """Name version ``vid``. A version given a name is one to keep: the app no longer prunes it."""
    rec = load(mode_dir, vid)
    if rec is None:
        return False
    rec["name"] = " ".join(str(name or "").split())[:NAME_MAX]
    rec["auto"] = False
    _write(_path(mode_dir, vid), rec)
    return True


def remove(mode_dir, vid):
    path = _path(mode_dir, vid)
    try:
        os.remove(path)
        return True
    except (OSError, TypeError):
        return False


def label(row):
    """What a version is called where one line names it: its name, or when it was kept."""
    if row.get("name"):
        return row["name"]
    return time.strftime("%d %b %Y, %H:%M", time.localtime(row.get("t") or 0))
