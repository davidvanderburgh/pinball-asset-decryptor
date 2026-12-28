"""Chosen differences of a comparison kept in one file, to be merged into a project later or on another PC.

Simon (2026-12-22), of comparing two projects: "loadable packs of the differences".  A pack is project
(B) cut down to the ticked rows: the lists an extract writes, the scenes concerned, and only the
pictures and videos those rows show.  Opened, it is a project folder again (:func:`unpack`), so the
Compare projects window reads it as any other (B), draws it and merges it; the comparison lists only
what the pack was made of (:func:`only_of`).

It gets passed on, so nothing of the PC it was made on goes in: no folder names, no project settings
but the few that say how these pictures and scenes look, and the user's own files without their hidden
details (:mod:`.hidden_data`).  And it comes from someone else, so a path in it is only ever one of
its own files.
"""
import json
import os
import re
import shutil
import tempfile
import zipfile

from . import mod_transfer as MT
from . import project_compare as PC
from . import project_merge as PM
from . import project_parts as parts
from .project_layout import KINDS

EXT = ".padpack"
KIND = "pad-differences"
#: 2: a pack of another maker's project than Stern's, which says whose it is and what its files are
VERSION = 2
MANIFEST = ".padpack.json"
#: a file of the pack, named in its settings
TOKEN = "@pack/"
#: the user's own files, which were outside project (B)
FILES = "Pack files"
SIDE_CAR = ".staged_changes.json"

#: the project settings that say how a picture, a line or a theme looks
LOOKS = ("image", "image_keep_size", "image_place_own", "image_sharpen", "image_color_slots", "image_color_profiles",
         "color_all_images", "asset_color_profile", "image_color_unlocked", "text_color_slots", "text_color_profiles",
         "text_color_unlocked", "color_locked_switches", "scene_variants", "video_color_slots", "video_color_profiles")
#: the first letter of a row's id, by what it is a row of
ROW_LETTERS = {"pictures": "p", "scenes": "s", "themes": "t", **parts.LETTER}
_LISTS = ("images/manifest.txt", "images/scene_textures/manifest.txt", "images/scene_textures/radium_images.txt",
          "images/scene_textures/glyph_images.txt", "video/manifest.txt")


class PackError(PC.CompareError):
    """Why a pack cannot be made or opened, in the user's words."""


def is_pack(path):
    return bool(path) and str(path).lower().endswith(EXT) and os.path.isfile(path)


# ------------------------------------------------------------------ making one
def rows_of(cmp, ids):
    """The rows *ids* that can go in a pack: those a merge could bring in."""
    return [r for r in (cmp.row(i) for i in ids) if r is not None and not PM.why_not(r)]


def _keys(rows):
    """What the pack was made of, by (B)'s own names: ``{"pictures": [...], "scenes": [...], "themes": [[n, kind,
    name], ...]}``."""
    out = {"pictures": [], "scenes": [], "themes": []}
    for r in rows:
        if r["id"].startswith("p"):
            out["pictures"] += [b for _a, b in r.get("letters") or [(r["a"], r["b"])]]
        elif r["id"].startswith("s"):
            out["scenes"].append(r["b"])
        elif r["id"].startswith("t"):
            out["themes"].append([r["n"], r["kind"], r["b"]])
        else:
            out.setdefault(parts.part_of(r["id"]), []).append(parts.pack_key(r))
    return {k: v for k, v in out.items() if v}


def tokens(v, files):
    """A setting with every file the pack takes named as the pack's own."""
    if isinstance(v, dict):
        return {k: tokens(x, files) for k, x in v.items()}
    if isinstance(v, list):
        return [tokens(x, files) for x in v]
    return files.token(v) or v if isinstance(v, str) and os.path.isabs(v) else v


def for_slots(v, slots, files):
    """What the per-slot setting *v* says of *slots*."""
    if isinstance(v, dict):
        return tokens({k: x for k, x in v.items() if k in slots}, files)
    return [x for x in v if x in slots] if isinstance(v, list) else None


def _pairs(cmp, rows):
    """Which sound and video of (A) the pack's ones are, for a merge into (A)'s game version: a pack is too little of
    a project to pair them again."""
    out = {}
    for part, res in cmp.more.items():
        if any(parts.part_of(r["id"]) == part for r in rows) and res.get("match"):
            want = {r["b"] for r in rows if parts.part_of(r["id"]) == part} | {
                b for r in rows for b in (r.get("plan") or {}).values()}
            out[part] = {b: a for b, a in res["match"].items() if b in want and a}
    if not cmp.b.layout.listed:                          # a slot is the file at the same place in every project
        return {}
    ver = cmp.versions[0]
    had = pairs_of(cmp.b.folder) or {}                   # a pack made of a pack
    if ver and out:
        had = dict(had, **{"%s %s" % (MT._game_folder(cmp.a.folder), ver): out})
    return had


class _Files:
    """The files of (B) a pack takes, and where each goes in it."""

    def __init__(self, folder):
        self.root = os.path.normpath(str(folder))
        self.at, self.rels = {}, set()                   # rels: the project's own names of what they are for

    def _inside(self, path):
        rel = os.path.relpath(path, self.root) if os.path.splitdrive(path)[0].lower() == os.path.splitdrive(
            self.root)[0].lower() else ".."
        return "" if rel.startswith("..") else rel.replace("\\", "/")

    def add(self, path):
        path = os.path.normpath(path)
        key = os.path.normcase(path)
        if key not in self.at and os.path.isfile(path):
            arc = self._inside(path) or "%s/%d/%s" % (FILES, len(self.at), re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(path)))
            self.at[key] = (path, arc)

    def token(self, path):
        got = self.at.get(os.path.normcase(os.path.normpath(path))) if path else None
        return TOKEN + got[1] if got else None


def _scene_pictures(side, card, files, fonts, sheets):
    """Every picture *card* draws as *side* shows it, its lines' letters too."""
    from ..plugins.stern import scene_edit, scene_share
    rels = scene_share.manifest_pictures(side.trees.get(card)) | PC.art_of(side, card)
    man = side.scene(card)
    if man is not None:
        rels |= scene_share.manifest_pictures(man)
    rels |= {rel for rel, _c in scene_edit.picture_rels(side.edits.get(card))}
    for m in (man, side.trees.get(card)):
        for o in ((m or {}).get("objects") or {}).values():
            if o and o.get("kind") == "Text" and o.get("font") in fonts:
                rels |= set(fonts[o["font"]].values()) | sheets.get(o["font"], set())
    for rel in rels:
        _picture(side, rel, files)


def _picture(side, rel, files):
    files.rels.add(side.layout.key(rel))
    files.add(side.file(rel))
    # the project's own copy as well: it is what pairs the picture with the other project's, and gives its size
    files.add(side.layout.path(rel))


def _settings(folder, files, cards):
    """The looks of project (B) for the files and the scenes *cards* a pack takes, with every file named as the pack's
    own."""
    from . import staged_changes
    from ..plugins.stern import scene_variants as SV
    data = staged_changes.load(folder) or {}
    out = {k: data[k] for k in LOOKS if k in data}

    def ours(key):
        """Whether *key* - a file, a line of a scene, or either in a theme - is of something in the pack."""
        rel = SV.split_theme_key(key)[1] if str(key).startswith("@") else str(key)
        return rel in files.rels or rel.rpartition("#")[0] in cards or rel == SV.THEME_VIDEO_REL

    def picks(d):
        return {rel: files.token(p) for rel, p in (d or {}).items()
                if rel in files.rels and isinstance(p, str) and files.token(p)}
    for k, v in out.items():
        if k == "image":
            out[k] = picks(v)
        elif isinstance(v, dict) and k not in ("scene_variants", "asset_color_profile", "color_locked_switches"):
            out[k] = {x: y for x, y in v.items() if ours(x)}
        elif isinstance(v, list):
            out[k] = [x for x in v if ours(x)]
    sets = out.get("scene_variants")
    if isinstance(sets, dict):
        out["scene_variants"] = sets = dict(sets)
        for k in ("images", "clips"):
            if isinstance(sets.get(k), dict):
                sets[k] = {n: picks(d) for n, d in sets[k].items() if isinstance(d, dict)}
        if isinstance(sets.get("scenes"), dict):
            sets["scenes"] = {c: v for c, v in sets["scenes"].items() if c in cards}
    modes = SV.music_modes(folder)
    if modes:                                            # a theme picks one by its name
        out["pack_music_modes"] = modes
    return out


def _no_paths(obj):
    """*obj* without any path of this PC that is left in it."""
    if isinstance(obj, dict):
        return {k: _no_paths(v) for k, v in obj.items() if not (isinstance(v, str) and _is_path(v))}
    if isinstance(obj, list):
        return [_no_paths(v) for v in obj if not (isinstance(v, str) and _is_path(v))]
    return obj


def _is_path(v):
    return bool(re.match(r"^([A-Za-z]:[\\/]|[\\/]{2}[^\\/])", v)) or os.path.isabs(v) and os.path.exists(v)


def _mode_text(path):
    """A mode's settings file without the folders of this PC that are in it: a file elsewhere on it is named by its
    name alone (a font of Windows is on every PC)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()

    def bare(m):
        full = json.loads(m.group(0))
        return m.group(0) if re.match(r"^[A-Za-z]:[\\/]Windows[\\/]Fonts[\\/]", full, re.IGNORECASE) or not _is_path(full) \
            else json.dumps(re.split(r"[\\/]", full)[-1])
    return re.sub(r'"(?:[^"\\]|\\.)*"', bare, text)


def _json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _scene_records(folder, out, cards):
    """The edits, words and line looks of (B)'s scenes *cards*, written into *out*."""
    from . import text_manifest
    from ..plugins.stern import scene_edit as SE, text_colors, text_colour, text_layout
    raw = SE._raw(folder) or {}
    keep = {}
    for k, v in raw.items():
        if k.startswith("/") or "scene.radium" in k:
            if k in cards:
                keep[k] = v
        elif isinstance(v, dict):
            keep[k] = {c: x for c, x in v.items() if c in cards}
        else:
            keep[k] = v
    if any(k in cards for k in keep):
        _json(SE.path_of(out), keep)
    carried = SE._carried_load(folder)
    _json(SE._carried_path(out), {k: {c: x for c, x in v.items() if c in cards} if isinstance(v, dict) else v
                                  for k, v in carried.items()})
    for mod in (text_colors, text_layout):
        got = {c: v for c, v in mod.load(folder).items() if c in cards}
        if got:
            mod.save(out, got)
    record = {c: v for c, v in text_colour.load_record(folder).items() if c in cards}
    if record:
        _json(text_colour._record_path(out), record)
    text_manifest.save(out, [r for r in text_manifest.load(folder) if r.get("path") in cards])


def _slots(layout, files, only):
    """Which of the pack's files are pictures, videos and sounds: off Stern the project's folders say it, and a pack is
    too little of them to tell."""
    picked = files.rels | set(only.get("video", ())) | {k for kind, k in only.get("audio", ()) if kind == "sound"}
    at = {arc for _p, arc in files.at.values()}
    return {k: [r for r in layout.files(k) if r in picked or r in at] for k in KINDS}


def write(cmp, ids, path, progress=None, cancel=None):
    """Save the rows *ids* of *cmp* as the pack *path*; returns the pack's :func:`about`."""
    from . import hidden_data
    from ..plugins.stern import scene_variants as SV, text_colour
    rows = rows_of(cmp, ids)
    if not rows:
        raise PackError("Nothing that can go in a pack is ticked.")
    meter = PC._Meter(progress, cancel)
    side, folder, listed = cmp.b, str(cmp.b.folder), cmp.b.layout.listed
    files, only = _Files(folder), _keys(rows)
    letters = PC._font_letters(folder) if listed else {}
    fonts = text_colour.fonts_by_key(folder) if listed else {}
    sheets = {k: {r[7:] if r.startswith("images/") else r for r in text_colour.atlas_rels(f)} for k, f in fonts.items()}
    scenes = set(only.get("scenes", ()))
    themed = {}
    for n, kind, b in only.get("themes", ()):
        if kind == "scene":
            themed.setdefault(n, set()).add(b)
    for n in range(2, len(SV.set_names(folder)) + 1):    # a ticked scene as each theme shows it: the merge asks
        for card in PC.own_cards(side, n) & scenes if scenes else ():
            themed.setdefault(n, set()).add(card)
    todo = [(1, c) for c in sorted(scenes)] + [(n, c) for n, cs in sorted(themed.items()) for c in sorted(cs)]
    for i, (n, card) in enumerate(todo):
        meter.step(i, len(todo), "Reading the scenes: %d of %d" % (i, len(todo)))
        _scene_pictures(cmp.side_of("b", n), card, files, letters, sheets)
        if n > 1:                                        # and what it changes, as theme 1 has it
            _scene_pictures(side, card, files, letters, sheets)
    for rel in only.get("pictures", ()):
        _picture(side, rel, files)
    for n, kind, b in only.get("themes", ()):
        if kind == "font":
            _picture(cmp.side_of("b", n), b, files)
            for r in rows:
                if r["id"].startswith("t") and r["kind"] == "font" and r["b"] == b:
                    font = PC._font_of(b) or os.path.basename(b)[:-4]
                    for rel in (letters.get(font) or {}).values():
                        _picture(cmp.side_of("b", n), rel, files)
        elif kind == "clip":
            clip = SV.set_clips(folder, n).get(b)
            if clip:
                files.rels.add(b)
                files.add(clip)
    cards = scenes | {c for cs in themed.values() for c in cs}
    _at, used = PC._drawers(side) if listed else ({}, {})
    named = cards | {c for rel in only.get("pictures", ()) for c in used.get(rel, ())}
    in_fonts = {f for f, per in letters.items() if set(per.values()) & set(only.get("pictures", ()))} | {
        os.path.basename(b)[:-4] for _n, kind, b in only.get("themes", ()) if kind == "font"}
    named |= {c for c, man in side.trees.items() if in_fonts & {
        o.get("font") for o in ((man or {}).get("objects") or {}).values() if o and o.get("kind") == "Text"}}
    man = {"kind": KIND, "version": 1 if listed else VERSION,
           "game": (MT._game_folder(folder) if listed else PC.game_of(folder)) or "", "game_version": PC.version_of(folder),
           "only": only, "pairs": _pairs(cmp, rows), "rows": {k: sum(r["id"].startswith(x) for r in rows)
                                                                for k, x in ROW_LETTERS.items()}}
    if not listed:
        man.update(maker=side.layout.maker, label=side.layout.label(), sam=side.layout.sam)
    part = path + ".part"
    try:
        with tempfile.TemporaryDirectory(prefix="pad_diffpack_") as tmp:
            for rel in _LISTS if listed else ():
                src = os.path.join(folder, *rel.split("/"))
                if os.path.isfile(src):
                    dst = os.path.join(tmp, *rel.split("/"))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(src, dst)
            if listed:
                _json(os.path.join(tmp, "images", "scene_textures", "scene_tree.json"),
                      {c: side.trees[c] for c in sorted(named) if c in side.trees})
                _scene_records(folder, tmp, cards)
            _json(os.path.join(tmp, SIDE_CAR), _no_paths(dict(
                _settings(folder, files, cards), **parts.pack(folder, only, files, tmp, side.layout.maker))))
            if not listed:
                man["slots"] = _slots(side.layout, files, only)
            _json(os.path.join(tmp, ".extract_source.json"), {"card_version": man["game_version"]})
            _json(os.path.join(tmp, MANIFEST), man)
            lists = [(os.path.join(d, f), os.path.relpath(os.path.join(d, f), tmp).replace("\\", "/"))
                     for d, _s, fs in os.walk(tmp) for f in fs]
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
                for src, arc in lists:
                    z.write(src, arc)
                for i, (src, arc) in enumerate(files.at.values()):
                    if i % 20 == 0:
                        meter.step(i, len(files.at), "Saving the pack: %d of %d files" % (i, len(files.at)))
                    if arc.startswith(FILES + "/"):      # the user's own file
                        clean = os.path.join(tmp, "clean" + os.path.splitext(src)[1])
                        hidden_data.clean_copy(src, clean)
                        src = clean
                    if arc.startswith("modes/") and arc.endswith(".json"):
                        z.writestr(arc, _mode_text(src))
                    else:
                        z.write(src, arc, zipfile.ZIP_STORED)
        meter.step(1, 1, "Saving the pack")
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return about(path)


# ------------------------------------------------------------------ opening one
def _manifest(z):
    try:
        man = json.loads(z.read(MANIFEST).decode("utf-8"))
    except (KeyError, ValueError):
        man = None
    if not isinstance(man, dict) or man.get("kind") != KIND or not isinstance(man.get("only"), dict):
        raise PackError("This file is not a pack made by Compare projects.")
    if not isinstance(man.get("version"), int) or man["version"] > VERSION:
        raise PackError("This pack was made by a newer version of PAD. Update PAD to open it.")
    return man


def about(path):
    """``{"game", "game_version", "rows": {part: how many}}`` of the pack *path*."""
    try:
        with zipfile.ZipFile(path) as z:
            man = _manifest(z)
    except (OSError, zipfile.BadZipFile):
        raise PackError("This pack could not be read:\n%s" % path)
    rows = man.get("rows") if isinstance(man.get("rows"), dict) else {}
    return {"game": str(man.get("game") or ""), "game_version": str(man.get("game_version") or ""),
            "rows": {k: int(rows.get(k) or 0) for k in ROW_LETTERS}}


def unpack(path, tmp, progress=None, cancel=None):
    """The pack *path* as a project folder inside *tmp*; returns the folder."""
    meter = PC._Meter(progress, cancel)
    home = os.path.join(tmp, re.sub(r'[\\/:*?"<>|]+', "_", os.path.splitext(os.path.basename(path))[0]).strip(" .") or "pack", "Pack")
    try:
        with zipfile.ZipFile(path) as z:
            _manifest(z)
            infos = [i for i in z.infolist() if not i.is_dir()]
            need = sum(i.file_size for i in infos)
            os.makedirs(home, exist_ok=True)
            if need > shutil.disk_usage(home).free:
                raise PackError("There is not enough free space to open this pack. It needs %.1f GB." % (need / 1e9))
            for n, i in enumerate(infos):
                if n % 20 == 0:
                    meter.step(n, len(infos), "Opening the pack: %d of %d files" % (n, len(infos)))
                dst = _inside(home, i.filename)
                if dst is None:
                    raise PackError("This pack is damaged: it names a file outside itself.")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(i) as src, open(dst, "wb") as f:
                    shutil.copyfileobj(src, f, 1 << 20)
    except (OSError, zipfile.BadZipFile, RuntimeError, EOFError) as e:
        raise PackError("This pack could not be opened:\n%s" % e)
    _check_lists(home)
    side = os.path.join(home, SIDE_CAR)
    try:
        with open(side, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data = _own_files(data if isinstance(data, dict) else {}, home)
    modes = data.pop("pack_music_modes", None)
    if isinstance(modes, list) and modes and "sound_modes" not in data:
        data["sound_modes"] = {"names": [str(m) for m in modes], "slots": {}}
    _json(side, data)
    return home


def _inside(home, arc):
    arc = arc.replace("\\", "/")
    parts = arc.split("/")
    if not arc or ":" in arc or any(p in ("", ".", "..") for p in parts):
        return None
    return os.path.join(home, *parts)


def _leads_out(obj):
    """Whether a name in *obj*, a key or a value, goes up out of its folder."""
    if isinstance(obj, str):
        return ".." in re.split(r"[\\/]", obj)
    if isinstance(obj, dict):
        return any(_leads_out(x) for kv in obj.items() for x in kv)
    return isinstance(obj, list) and any(_leads_out(x) for x in obj)


def _check_lists(home):
    """Refuse an opened pack whose list of rows or scene records name a file outside it."""
    scenes = os.path.join(home, "images", "scene_textures")
    names = os.listdir(scenes) if os.path.isdir(scenes) else []
    for path in [os.path.join(home, MANIFEST)] + [os.path.join(scenes, n) for n in names if n.endswith(".json")]:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if _leads_out(data):
            raise PackError("This pack is damaged: it names a file outside itself.")


def _own_files(obj, home):
    """*obj* with the pack's own file names as they are here.  Any other path in it goes: a pack names no
    file of the PC it is opened on."""
    if isinstance(obj, str):
        if obj.startswith(TOKEN):
            return _inside(home, obj[len(TOKEN):])
        return None if _is_path(obj) or _leads_out(obj) else obj
    if isinstance(obj, dict):
        out = {k: _own_files(v, home) if isinstance(v, (str, dict, list)) else v
               for k, v in obj.items() if not (_is_path(k) or _leads_out(k))}
        return {k: v for k, v in out.items() if v is not None or obj[k] is None}
    if isinstance(obj, list):
        return [x for x in (_own_files(v, home) if isinstance(v, (str, dict, list)) else v for v in obj) if x is not None]
    return obj


def only_of(folder):
    """What a comparison with the opened pack *folder* lists (``{"pictures": set, "scenes": set, "themes": set of
    (theme, kind, name)}``), None for an ordinary project."""
    try:
        with open(os.path.join(str(folder), MANIFEST), encoding="utf-8") as f:
            only = json.load(f)["only"]
        return {k: {tuple(x) if isinstance(x, list) else x for x in only.get(k, ())} for k in ROW_LETTERS}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def pairs_of(folder):
    """``{"<model> <game version>": {"audio": {pack's sound: that version's}, "video": {...}}}`` of the opened pack
    *folder*, None for an ordinary project."""
    try:
        with open(os.path.join(str(folder), MANIFEST), encoding="utf-8") as f:
            got = json.load(f).get("pairs")
    except (OSError, ValueError, AttributeError):
        return None
    return {k: v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}
