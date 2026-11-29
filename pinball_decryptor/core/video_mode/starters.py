"""The starter video modes (PAD-1670): three whole, playable games to start from.

Each lives in ``starter_games/<id>/`` (video_mode.json, art/, sound/, clips/, and preview.png for the wizard's card),
made by ``scripts/make_video_mode_starters.py`` from nothing: every picture drawn, every sound synthesized, every clip
rendered there. PAD ships no game content, so all of it is a placeholder made to be swapped.

``copy_into`` puts one into a mode's folder under the mode's own id and title, and writes down a fingerprint of every
file it brought in the document's ``editor`` object (the engine never reads it). ``placeholders`` reads those back
against the folder: what is still the starter's own file is what the editor suggests swapping first, and a file the
person has replaced (or removed) drops off the list by itself.
"""
import hashlib
import json
import os
import shutil

from . import document as D

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "starter_games")
KINDS_OF_FILE = (("pictures", "art"), ("sounds", "sound"), ("clips", "clips"))
_SKIP = {"preview.png"}
_SKIP_DIRS = {"machine", "__pycache__"}   # a build's generated files are never a starter's


def _catalog_file():
    return os.path.join(DIR, "catalog.json")


def catalog():
    """The starters as the wizard lists them: id, title, kind, blurb, phases, preview (an absolute path, or "")."""
    try:
        with open(_catalog_file(), encoding="utf-8") as f:
            rows = json.load(f).get("starters") or []
    except (OSError, ValueError):
        return []
    out = []
    for r in rows:
        if not os.path.isfile(os.path.join(DIR, r["id"], "video_mode.json")):
            continue
        pv = os.path.join(DIR, *str(r.get("preview") or "").split("/")) if r.get("preview") else ""
        out.append(dict(r, preview=pv if pv and os.path.isfile(pv) else ""))
    return out


def ids():
    return [r["id"] for r in catalog()]


def folder(sid):
    if sid not in ids():
        raise KeyError("no such starter: %s" % sid)
    return os.path.join(DIR, sid)


def _digest(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def _files(doc):
    """Every asset file the document names, as {relative path: (kind, asset id)}."""
    out = {}
    a = doc.get("assets") or {}
    for kind, _sub in KINDS_OF_FILE:
        for x in a.get(kind) or []:
            if x.get("file"):
                out[str(x["file"])] = (kind, x.get("id", ""))
    return out


def copy_into(sid, mode_dir, doc_id, title):
    """Copy starter ``sid`` into ``mode_dir`` (made if missing; files already there of the same name are replaced) as
    the mode ``doc_id`` called ``title``. Returns the saved document."""
    src = folder(sid)
    os.makedirs(mode_dir, exist_ok=True)
    for root, dirs, names in os.walk(src):
        rel = os.path.relpath(root, src)
        if rel == ".":
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        dest = mode_dir if rel == "." else os.path.join(mode_dir, rel)
        os.makedirs(dest, exist_ok=True)
        for n in names:
            if rel == "." and n in _SKIP:
                continue
            shutil.copyfile(os.path.join(root, n), os.path.join(dest, n))
    path = os.path.join(mode_dir, "video_mode.json")
    doc = D.load(path)
    doc["id"] = doc_id
    if title:
        doc["title"] = str(title)[:40]
    marks = {}
    for rel in _files(doc):
        p = os.path.join(mode_dir, *rel.split("/"))
        if os.path.isfile(p):
            marks[rel] = _digest(p)
    ed = doc.setdefault("editor", {})
    ed["starter"] = {"id": sid, "files": marks}
    ed.pop("tour_done", None)
    D.save(path, doc)
    return doc


def starter_of(doc):
    s = ((doc or {}).get("editor") or {}).get("starter")
    return s if isinstance(s, dict) and s.get("id") else None


def placeholders(mode_dir, doc):
    """What the starter brought that is still its own placeholder: {"starter", "title", "pictures": [ids],
    "sounds": [ids], "clips": [ids], "left", "of"} (left: how many are still placeholders, of: how many it brought),
    or None for a mode that did not start from one (or whose every placeholder has been swapped and the note
    dismissed)."""
    st = starter_of(doc)
    if not st:
        return None
    marks = st.get("files") or {}
    names = _files(doc)
    out = {"starter": st["id"], "title": next((r["title"] for r in catalog() if r["id"] == st["id"]), st["id"]),
           "pictures": [], "sounds": [], "clips": [], "of": len(marks), "dismissed": bool(st.get("dismissed"))}
    for rel, digest in sorted(marks.items()):
        if rel not in names:
            continue
        p = os.path.join(mode_dir, *rel.split("/"))
        try:
            same = os.path.isfile(p) and _digest(p) == digest
        except OSError:
            same = False
        if same:
            kind, aid = names[rel]
            out[kind].append(aid)
    out["left"] = len(out["pictures"]) + len(out["sounds"]) + len(out["clips"])
    return out
