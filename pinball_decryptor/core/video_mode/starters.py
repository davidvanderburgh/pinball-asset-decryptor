"""The starter video modes (PAD-1670): whole, playable games to start from (five since PAD-1757).

Each lives in ``starter_games/<id>/`` (video_mode.json, art/, sound/, clips/, and preview.png for the wizard's card),
made by ``scripts/make_video_mode_starters.py`` from nothing: every picture drawn, every sound synthesized, every clip
rendered there. PAD ships no game content, so all of it is a placeholder made to be swapped.

``copy_into`` puts one into a mode's folder under the mode's own id and title, and writes down a fingerprint of every
file it brought in the document's ``editor`` object (the engine never reads it). ``placeholders`` reads those back
against the folder: what is still the starter's own file is what the editor suggests swapping first, and a file the
person has replaced (or removed) drops off the list by itself.

PAD-1757: a starter can have more than one look of its example art. The drawn art in its own folder is "simple";
another look lives in ``looks/<look>/`` (look.json, its pictures and clips, preview.png), made from pictures generated
on the PC by ``scripts/make_starter_looks.py``, each the same size, frames and hitbox as the drawn one, so the mode
plays the same (its recorded runs replay to the same hash in every look). ``copy_into`` brings every look in (another
look's files under ``<look>/`` in the mode folder) and writes each look's files into ``editor.starter.looks``;
``switch_look`` then points the pictures and clips that are still placeholders at the other look's files: a plain
edit of the document, so Undo takes it back, and a picture the person has already swapped stays theirs.
"""
import hashlib
import json
import os
import shutil

from . import document as D

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "starter_games")
KINDS_OF_FILE = (("pictures", "art"), ("sounds", "sound"), ("clips", "clips"))
_SKIP = {"preview.png"}
_SKIP_DIRS = {"machine", "__pycache__", "looks"}   # a build's generated files are never a starter's; looks: below
SIMPLE = "simple"                         # the drawn look, the starter's own folder
SIMPLE_TITLE = "Simple"
LOOK_KINDS = ("pictures", "clips")        # what a look changes (its sounds and music are the starter's own)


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
        pv = pv if pv and os.path.isfile(pv) else ""
        out.append(dict(r, preview=pv, looks=looks(r["id"], pv)))
    return out


def _look_manifest(sid, look):
    try:
        with open(os.path.join(DIR, sid, "looks", look, "look.json"), encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else None
    except (OSError, ValueError):
        return None


def looks(sid, simple_preview=""):
    """The looks of starter ``sid``'s example art (PAD-1757): [{"id", "title", "blurb", "preview"}], "simple" first."""
    out = [{"id": SIMPLE, "title": SIMPLE_TITLE, "blurb": "Drawn shapes", "preview": simple_preview}]
    base = os.path.join(DIR, sid, "looks")
    for look in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        m = _look_manifest(sid, look)
        if not m:
            continue
        pv = os.path.join(base, look, "preview.png")
        out.append({"id": look, "title": str(m.get("title") or look.title()), "blurb": str(m.get("blurb") or ""),
                    "preview": pv if os.path.isfile(pv) else ""})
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


def copy_into(sid, mode_dir, doc_id, title, look=None):
    """Copy starter ``sid`` into ``mode_dir`` (made if missing; files already there of the same name are replaced) as
    the mode ``doc_id`` called ``title``, its example art in ``look`` (PAD-1757; None or "simple": the drawn art).
    Every look's files come in, so the Video modes tab can switch between them later. Returns the saved document."""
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
    files = _files(doc)
    maps = {SIMPLE: {"title": SIMPLE_TITLE, "pictures": {}, "clips": {}}}
    for rel, (kind, aid) in files.items():
        if kind in LOOK_KINDS:
            maps[SIMPLE][kind][aid] = rel
    for lk in looks(sid)[1:]:                      # another look: its files under <look>/ in the mode folder
        m = _look_manifest(sid, lk["id"]) or {}
        row = {"title": lk["title"], "pictures": {}, "clips": {}}
        for kind in LOOK_KINDS:
            for aid, rel in (m.get(kind) or {}).items():
                s_p = os.path.join(src, "looks", lk["id"], *str(rel).split("/"))
                if not os.path.isfile(s_p):
                    continue
                dest_rel = "%s/%s" % (lk["id"], rel)
                dest = os.path.join(mode_dir, *dest_rel.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(s_p, dest)
                row[kind][aid] = dest_rel
        maps[lk["id"]] = row
    extra = [r for lk, m in maps.items() if lk != SIMPLE for k in LOOK_KINDS for r in m[k].values()]
    marks = {}
    for rel in list(files) + extra:
        p = os.path.join(mode_dir, *rel.split("/"))
        if os.path.isfile(p):
            marks[rel] = _digest(p)
    ed = doc.setdefault("editor", {})
    ed["starter"] = {"id": sid, "files": marks, "of": len(files), "look": SIMPLE}
    if len(maps) > 1:
        ed["starter"]["looks"] = maps
    ed.pop("tour_done", None)
    if look and look != SIMPLE:
        switch_look(doc, mode_dir, look)
    D.save(path, doc)
    return doc


def _still_starters(mode_dir, marks, rel):
    p = os.path.join(mode_dir, *str(rel).split("/"))
    try:
        return rel in marks and os.path.isfile(p) and _digest(p) == marks[rel]
    except OSError:
        return False


def switch_look(doc, mode_dir, look):
    """Point every picture and clip of ``doc`` that is still the starter's placeholder at ``look``'s file (PAD-1757).
    Changes the document only (every look's files are in the folder); returns how many assets changed, or None when
    the mode has no such look."""
    st = starter_of(doc)
    maps = (st or {}).get("looks") or {}
    if look not in maps:
        return None
    marks = st.get("files") or {}
    a = doc.get("assets") or {}
    n = 0
    for kind in LOOK_KINDS:
        for x in a.get(kind) or []:
            want = (maps[look].get(kind) or {}).get(x.get("id"))
            cur = x.get("file")
            if not want or want == cur or not _still_starters(mode_dir, marks, cur):
                continue
            if _still_starters(mode_dir, marks, want):
                x["file"] = want
                n += 1
    st["look"] = look
    return n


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
    maps = st.get("looks") or {}
    out = {"starter": st["id"], "title": next((r["title"] for r in catalog() if r["id"] == st["id"]), st["id"]),
           "pictures": [], "sounds": [], "clips": [], "of": int(st.get("of") or len(marks)),
           "dismissed": bool(st.get("dismissed")), "look": st.get("look") or SIMPLE,
           "looks": [{"id": k, "title": (v or {}).get("title") or k} for k, v in maps.items()]}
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
