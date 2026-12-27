"""A THEME FILE: one theme saved from a project and loaded into another (or the same) project.

Simon (2026-12-16): "We need to add a facility to save themes and reload them. This would save everything that theme
would contain"; "Colour profile information should be saved with the theme. On a load the saved Themes would be loaded
into images and video as well as the theme tab and therefore restoring everything that is possible"; "if there are
conflicts - ask user to replace or skip (like a file copy)"; for files that are not there, "a drop down or button to
show any missing files - where they should be", "take the user to the file location in explorer", and beside it "a
count with what we are missing - or perhaps 'GOOD' if everything is there".

A ``.padtheme`` file is a zip:

* ``theme.json`` - what the theme holds (:data:`KIND`, version :data:`VERSION`): its name, the game it was made for,
  its own pictures (each with its color profile and Keep size), the color profiles it gives theme 1's pictures, its
  video look (on or off, and the profile), its own clips, and its music mode (the mode's name and, for each sound, the
  file it plays).
* ``pictures/``, ``media/`` - the theme's own files, by the person's choice (Simon, 2026-12-16: "I want to have three
  ticks - graphics, video, audio please. User needs choices"): its pictures (ticked to start with), its videos, its
  music files. A kind left unticked is named where it was, and loading looks for it there.

Loading makes a new theme (or fills one the person picks), puts the pictures in ``<project>/Theme files/<name>/``, and
sets everything the Images, Video and Themes tabs show. Whatever is already there and different is a CONFLICT the
person answers Replace or Skip, one by one or for all that are left (:func:`check` lists them, :func:`load` takes the
answers). A file the theme names that is not on this PC is listed by :func:`missing`, with where it should be.
"""
import copy
import hashlib
import json
import os
import shutil
import zipfile

from ...core import theme_dates
from . import scene_variants as SV

KIND = "pad-theme"
VERSION = 1
EXT = ".padtheme"
#: where a loaded theme's own files go, in the project folder (a folder the person can see and back up)
FILES_DIR = "Theme files"
LOOK_REL = SV.THEME_VIDEO_REL


class ThemeFileError(Exception):
    pass


def _side(project):
    from ...core import staged_changes
    return staged_changes.load(project)


def _save_side(project, side):
    from ...core import staged_changes
    staged_changes.save(project, side)


def _game(project):
    try:
        from . import picture_settings as PS
        prof = PS.project_title(project, probe=True)
        return getattr(prof, "label", "") or ""
    except Exception:                                   # noqa: BLE001 - not known
        return ""


def _music_modes(project):
    from . import sound_modes as SMo
    side = _side(project)
    raw = side.get(SMo.STAGED_KEY) if isinstance(side.get(SMo.STAGED_KEY), dict) else {}
    return raw


def _safe(name):
    keep = "".join(c if c.isalnum() or c in " -_." else "_" for c in str(name)).strip(" .")
    return keep or "theme"


def _digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _ref(path):
    """What a file the theme names is: where it was, its size (to tell it again)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        size = None
    return {"source": path, "name": os.path.basename(path), "size": size}


# ---- a theme's own scene edits (PAD-2256) ----------------------------------------------------------------------------
#: the pictures the scene edits add, inside the theme file: SCENES_IN + "images/scene_textures/added/..."
SCENES_IN = "scenes/"


def _scene_words(card):
    return "scene " + SV.scene_id(card)[:8]


def _scenes_of(project, n):
    """``{card: {"edits", "own"..., "looks": {rel: look}}}``: theme *n*'s own scenes, each with the color switches and
    profiles of the pictures and lines it adds."""
    from . import scene_edit as SE
    looks = SV.scene_looks(project, n)
    out = {}
    for card, src in sorted(SV.scene_edits(project, n).items()):
        rec = copy.deepcopy(src)
        added = {rel for rel, _c in SE.picture_rels(rec["edits"])}
        mine = {rel: e for rel, e in sorted(looks.items()) if rel in added or rel.rsplit("#", 1)[0] == card}
        if mine:
            rec["looks"] = mine
        out[card] = rec
    return out


def _scene_key(rec, digest):
    """What two versions of one scene are compared by: an added picture by its bytes, not by the name it got here."""
    from . import scene_edit as SE
    text = json.dumps(rec, sort_keys=True)
    for rel in sorted({r for r, _c in SE.picture_rels(rec.get("edits"))}, key=len, reverse=True):
        text = text.replace(json.dumps(rel), json.dumps(digest(rel) or rel))
    # looks are keyed by the name too: put back in one order
    return json.dumps(json.loads(text), sort_keys=True)


def _keys_here(project, scenes):
    from . import scene_edit as SE

    def digest(rel):
        safe = SE._safe_rel(rel)
        path = os.path.join(project, "images", *safe.split("/")) if safe else ""
        return _digest(path) if path and os.path.isfile(path) else None
    return {c: _scene_key(r, digest) for c, r in scenes.items()}


def _keys_in(path, scenes):
    out = {}
    with zipfile.ZipFile(path) as z:
        members = set(z.namelist())

        def digest(rel):
            arc = SCENES_IN + "images/" + rel
            return hashlib.sha256(z.read(arc)).hexdigest() if arc in members else None
        for c, r in scenes.items():
            out[c] = _scene_key(r, digest)
    return out


def _file_scenes(man):
    """The scene edits of the theme file *man*, only what reads as such."""
    out = {}
    for card, rec in (man.get("scenes") or {}).items() if isinstance(man.get("scenes"), dict) else ():
        if not isinstance(card, str) or not SV.has_edits(rec):
            continue
        rec = {k: copy.deepcopy(rec[k]) for k in ("edits", "own", "own_box", "looks") if k in rec}
        rec["edits"] = [op for op in rec["edits"] if isinstance(op, dict) and op.get("op")]
        out[card] = rec
    return out


def _load_scenes(project, path, n, take):
    """Put *take* (``{card: record}`` of the theme file *path*) into theme *n*, its other scenes as they are."""
    from . import scene_edit as SE
    renamed = {}
    with zipfile.ZipFile(path) as z:
        SE.copy_added(project, z, {c: r["edits"] for c, r in take.items()}, renamed, folder=SCENES_IN)
    have = _scenes_of(project, n)
    looks = {rel: None for c in take for rel in (have.get(c) or {}).get("looks") or {}}
    # a picture another scene of the theme still shows keeps its color
    for c, r in have.items():
        if c not in take:
            for rel in r.get("looks") or {}:
                looks.pop(rel, None)
    scenes = dict(SV.scene_edits(project, n))
    for card, rec in take.items():
        for rel, e in (rec.pop("looks", None) or {}).items():
            if isinstance(e, dict):
                looks[renamed.get(rel, rel)] = e
        scenes[card] = rec
    SV.put_scene_edits(project, n, scenes)
    if looks:
        SV.put_scene_looks(project, n, looks)


# ---- what a theme holds ----------------------------------------------------------------------------------------------
def gather(project, n):
    """``theme.json``'s dict for theme *n* of *project* (no files)."""
    n = int(n)
    names = SV.set_names(project)
    if not 1 <= n <= len(names):
        raise ThemeFileError("there is no theme %d" % n)
    side = _side(project)
    raw = side.get(SV.STAGED_KEY) if isinstance(side.get(SV.STAGED_KEY), dict) else {}
    keep = set((raw.get("keep") or {}).get(str(n)) or ())
    from . import scene_edit
    placed = scene_edit.placed_rels(scene_edit.theme_dir(project, n))
    out = {"kind": KIND, "v": VERSION, "name": names[n - 1], "game": _game(project), "from_theme": n,
           "pictures": [], "colours": {}, "look": None, "clips": [], "music": None}
    for rel, path in sorted(SV.set_pictures(project, n).items()):
        out["pictures"].append(dict(_ref(path), rel=rel, keep=rel in keep))
        out["pictures"][-1]["place"] = rel in placed
    scenes = _scenes_of(project, n)
    if scenes:                                          # only then: a theme saved before PAD-2256 stays as saved
        out["scenes"] = scenes
    pre = "@%d:" % n
    slots = side.get("image_color_slots") if isinstance(side.get("image_color_slots"), dict) else {}
    profs = side.get("image_color_profiles") if isinstance(side.get("image_color_profiles"), dict) else {}
    for key in sorted(set(slots) | set(profs)):
        if isinstance(key, str) and key.startswith(pre):
            out["colours"][key[len(pre):]] = {"on": slots.get(key), "profile": profs.get(key)}
    vprofs = side.get("video_color_profiles") if isinstance(side.get("video_color_profiles"), dict) else {}
    look = vprofs.get(pre + LOOK_REL)
    on = SV.video_switched(project, n, side)
    if look is not None or on:
        out["look"] = {"on": bool(on), "profile": look}
    for rel, path in sorted(SV.set_clips(project, n).items()):
        out["clips"].append(dict(_ref(path), rel=rel))
    m = SV.music_of(project, n)
    if m:
        modes = _music_modes(project)
        names_m = list(modes.get("names") or [])
        files = []
        for rel, per in sorted((modes.get("slots") or {}).items()):
            f = (per or {}).get(str(m)) if isinstance(per, dict) else None
            if f:
                files.append(dict(_ref(f), slot=rel))
        out["music"] = {"mode": m, "name": names_m[m - 1] if m - 1 < len(names_m) else "", "files": files}
    dates = SV.dates_of(project, n)
    if dates:                                           # PAD-2550 (only when set: an older saved theme is unchanged)
        out["dates"] = dates
    return out


def save(project, n, path, pictures=True, videos=False, music=False):
    """Theme *n* into the theme file *path*, with its picture, video and music files inside as *pictures*, *videos*
    and *music* say (each other one by where it was). Returns the manifest written."""
    man = gather(project, n)
    if not path.lower().endswith(EXT):
        path += EXT
    tmp = path + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        if pictures:
            for k, p in enumerate(man["pictures"], 1):
                src = p["source"]
                if os.path.isfile(src):
                    arc = "pictures/%d_%s" % (k, _safe(p["name"]))
                    z.write(src, arc)
                    p["file"] = arc
        from . import scene_edit as SE
        for rel in sorted({r for rec in (man.get("scenes") or {}).values() for r, _c in SE.picture_rels(rec["edits"])}):
            safe = SE._safe_rel(rel)                    # the project's own copies, so they always go inside
            src = os.path.join(project, "images", *safe.split("/")) if safe else ""
            if src and os.path.isfile(src):
                z.write(src, SCENES_IN + "images/" + safe)
        k = 0
        stored = {}                                     # one copy of a file several clips or sounds use
        for kind, items in (("videos", man["clips"] if videos else []),
                            ("music", ((man["music"] or {}).get("files") or []) if music else [])):
            for item in items:
                src = item["source"]
                if src in stored:
                    item["file"] = stored[src]
                elif os.path.isfile(src):
                    k += 1
                    arc = "media/%d_%s" % (k, _safe(item["name"]))
                    z.write(src, arc, compress_type=zipfile.ZIP_STORED)
                    item["file"] = stored[src] = arc
        man["inside"] = {"pictures": bool(pictures), "videos": bool(videos), "music": bool(music)}
        z.writestr("theme.json", json.dumps(man, indent=2))
    os.replace(tmp, path)
    return man


def read(path):
    """The manifest of the theme file *path*."""
    try:
        with zipfile.ZipFile(path) as z:
            man = json.loads(z.read("theme.json").decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise ThemeFileError("%s is not a theme file (%s)" % (os.path.basename(path), e)) from None
    if not isinstance(man, dict) or man.get("kind") != KIND:
        raise ThemeFileError("%s is not a theme file" % os.path.basename(path))
    if int(man.get("v") or 0) > VERSION:
        raise ThemeFileError("%s was saved by a newer version of the app" % os.path.basename(path))
    return man


# ---- loading ---------------------------------------------------------------------------------------------------------
def _theme_dir(project, name):
    return os.path.join(project, FILES_DIR, _safe(name))


def _not_a_file(arc):
    """True for a theme file entry that is no file to unpack: theme.json, a folder, a name of only
    ``.``/``..`` (which would name the theme's own folder or the one above it), or a picture the scene edits add
    (:func:`_load_scenes` copies those)."""
    return arc == "theme.json" or arc.startswith(SCENES_IN) or arc.endswith(("/", "\\")) or os.path.basename(arc) in ("", ".", "..")


def _arc_target(project, name, arc):
    """Where a file the theme file carries goes: its own name, numbered as saved (two pictures may share a name)."""
    return os.path.join(_theme_dir(project, name), os.path.basename(arc))


def check(project, path, into=0):
    """What loading the theme file *path* into *project* would meet: ``{"name", "game", "this_game", "same_name"
    (the theme of that name, 0 = none), "conflicts": [{"id", "what", "mine", "theirs"}]}``. *into* the theme it fills
    (0: a new one - then only the files it would put in the project folder can conflict)."""
    man = read(path)
    names = SV.set_names(project)
    name = str(man.get("name") or "Theme")
    same = next((i for i, x in enumerate(names, 1) if x.strip().lower() == name.strip().lower() and i > 1), 0)
    out = {"name": name, "game": man.get("game") or "", "this_game": _game(project), "same_name": same,
           "pictures": len(man.get("pictures") or ()), "clips": len(man.get("clips") or ()),
           "scenes": len(_file_scenes(man)), "look": bool(man.get("look")), "music": (man.get("music") or {}).get("name") or "", "conflicts": []}
    into = int(into or 0)
    cs = out["conflicts"]
    if into >= 2:
        have = SV.set_pictures(project, into)
        for p in man.get("pictures") or ():
            if p.get("rel") in have and not _same(path, p, have[p["rel"]]):
                cs.append({"id": "picture:" + p["rel"], "what": "picture " + p["rel"],
                           "mine": os.path.basename(have[p["rel"]]), "theirs": p.get("name") or ""})
        theirs, mine = _file_scenes(man), _scenes_of(project, into)
        both = [c for c in theirs if c in mine]
        if both:
            a, b = _keys_in(path, {c: theirs[c] for c in both}), _keys_here(project, {c: mine[c] for c in both})
            for c in both:
                if a[c] != b[c]:
                    cs.append({"id": "scene:" + c, "what": _scene_words(c), "mine": _edits_n(mine[c]),
                               "theirs": _edits_n(theirs[c])})
        side = _side(project)
        slots = side.get("image_color_slots") or {}
        profs = side.get("image_color_profiles") or {}
        pre = "@%d:" % into
        for rel, c in (man.get("colours") or {}).items():
            key = pre + rel
            if (key in slots or key in profs) and ({"on": slots.get(key), "profile": profs.get(key)} != c):
                cs.append({"id": "colour:" + rel, "what": "color profile of " + rel,
                           "mine": _prof_name(profs.get(key)), "theirs": _prof_name(c.get("profile"))})
        clips = SV.set_clips(project, into)
        for c in man.get("clips") or ():
            if c.get("rel") in clips and not _same(path, c, clips[c["rel"]]):
                cs.append({"id": "clip:" + c["rel"], "what": "video " + c["rel"],
                           "mine": os.path.basename(clips[c["rel"]]), "theirs": c.get("name") or ""})
        look = man.get("look")
        vprofs = side.get("video_color_profiles") or {}
        mine = vprofs.get(pre + LOOK_REL)
        if look and mine is not None and mine != look.get("profile"):
            cs.append({"id": "look", "what": "video look", "mine": _prof_name(mine),
                       "theirs": _prof_name(look.get("profile"))})
        m = SV.music_of(project, into)
        if man.get("music") and m:
            # the same music mode by name is no conflict (the app tests it: "music mode 2" against "Concrete" was
            # asked about when the project's mode 2 IS Concrete)
            mnames = list(_music_modes(project).get("names") or [])
            mine = str(mnames[m - 1]).strip() if m - 1 < len(mnames) else ""
            theirs = str(man["music"].get("name") or "").strip()
            if not theirs or mine.lower() != theirs.lower():
                cs.append({"id": "music", "what": "music",
                           "mine": "music mode %d%s" % (m, " (%s)" % mine if mine else ""),
                           "theirs": theirs or "music mode %s" % man["music"].get("mode")})
        mine, theirs = SV.dates_of(project, into), theme_dates.clean(man.get("dates"))
        if mine and theirs and mine != theirs:
            cs.append({"id": "dates", "what": "dates", "mine": theme_dates.text(mine),
                       "theirs": theme_dates.text(theirs)})
    if into >= 2:
        # Simon (2026-12-16: "I changed a video, then loaded the old theme into the existing one - no questions were
        # asked"): what the theme has that the file does not - Replace takes it back to the file's (theme 1's),
        # Skip keeps it
        cs.extend(_extras(project, man, into))
    # the files it would put in the project folder
    target_name = names[into - 1] if into >= 2 and into <= len(names) else name
    with zipfile.ZipFile(path) as z:
        for arc in z.namelist():
            if _not_a_file(arc):
                continue
            dst = _arc_target(project, target_name, arc)
            if os.path.isfile(dst):
                same_bytes = False
                try:
                    with z.open(arc) as f:
                        h = hashlib.sha256()
                        for block in iter(lambda: f.read(1 << 20), b""):
                            h.update(block)
                    same_bytes = h.hexdigest() == _digest(dst)
                except OSError:
                    pass
                if not same_bytes:
                    cs.append({"id": "file:" + arc, "what": "file " + os.path.relpath(dst, project),
                               "mine": "the file there now", "theirs": "the theme's copy"})
    return out


def free_name(names, name):
    """*name*, or "<name> 2", "<name> 3"... when the project has a theme of that name (24 characters at most)."""
    base = " ".join(str(name or "Theme").split())[:24] or "Theme"
    taken = {str(x).strip().lower() for x in names}
    if base.lower() not in taken:
        return base
    k = 2
    while True:
        tail = " %d" % k
        cand = base[:24 - len(tail)] + tail
        if cand.lower() not in taken:
            return cand
        k += 1


_THEIRS_NONE = "none - theme 1's"


def _edits_n(rec):
    n = len(rec.get("edits") or ())
    return "1 edit" if n == 1 else "%d edits" % n


def _extras(project, man, n):
    """The conflicts for what theme *n* holds that the theme file *man* does not."""
    out = []
    file_pics = {p.get("rel") for p in man.get("pictures") or ()}
    for rel, path in sorted(SV.set_pictures(project, n).items()):
        if rel not in file_pics:
            out.append({"id": "picture-:" + rel, "what": "picture " + rel, "mine": os.path.basename(path),
                        "theirs": _THEIRS_NONE})
    theirs = _file_scenes(man)
    for card, rec in _scenes_of(project, n).items():
        if card not in theirs:
            out.append({"id": "scene-:" + card, "what": _scene_words(card), "mine": _edits_n(rec),
                        "theirs": _THEIRS_NONE})
    file_clips = {c.get("rel") for c in man.get("clips") or ()}
    for rel, path in sorted(SV.set_clips(project, n).items()):
        if rel not in file_clips:
            out.append({"id": "clip-:" + rel, "what": "video " + rel, "mine": os.path.basename(path),
                        "theirs": _THEIRS_NONE})
    side = _side(project)
    pre = "@%d:" % n
    keys = {k for k in set(side.get("image_color_slots") or {}) | set(side.get("image_color_profiles") or {})
            if isinstance(k, str) and k.startswith(pre)}
    for key in sorted(keys):
        rel = key[len(pre):]
        if rel not in (man.get("colours") or {}):
            out.append({"id": "colour-:" + rel, "what": "color profile of " + rel,
                        "mine": _prof_name((side.get("image_color_profiles") or {}).get(key)), "theirs": _THEIRS_NONE})
    if not man.get("look") and SV.video_switched(project, n, side):
        out.append({"id": "look-", "what": "video look",
                    "mine": _prof_name((side.get("video_color_profiles") or {}).get(pre + LOOK_REL)),
                    "theirs": "none - videos play as they are"})
    if not man.get("music") and SV.music_of(project, n):
        out.append({"id": "music-", "what": "music", "mine": "music mode %d" % SV.music_of(project, n),
                    "theirs": "none - as the Music Mode row"})
    if not theme_dates.clean(man.get("dates")) and SV.dates_of(project, n):
        out.append({"id": "dates-", "what": "dates", "mine": theme_dates.text(SV.dates_of(project, n)),
                    "theirs": "none - only when it is picked"})
    return out


def _same(path, item, existing):
    """True when the theme file's *item* (a picture or clip) is the file *existing* already: the same file it names,
    or the same bytes as the copy it carries (Simon, 2026-12-16: loading a theme again asked about "1_inside
    picture.png" against "inside picture.png" - the same picture)."""
    if not existing:
        return False
    if item.get("file"):
        try:
            with zipfile.ZipFile(path) as z, z.open(item["file"]) as f:
                h = hashlib.sha256()
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            return os.path.isfile(existing) and h.hexdigest() == _digest(existing)
        except (OSError, KeyError):
            return False
    src = item.get("source") or ""
    return bool(src) and os.path.normcase(os.path.normpath(src)) == os.path.normcase(os.path.normpath(existing))


def _prof_name(prof):
    return (prof or {}).get("name") or ("a profile" if prof else "none")


def load(project, path, into=0, answers=None):
    """Load the theme file *path* into *project*. *into*: the theme to fill (0: a new one). *answers*: ``{conflict
    id: "replace" | "skip"}`` (a conflict with no answer is skipped); a new theme of a name the project has gets a
    name of its own. Returns ``{"n", "name", "done": [...], "skipped": [...], "missing": [...]}``."""
    man = read(path)
    answers = answers or {}
    ok = lambda cid: answers.get(cid) == "replace"                  # noqa: E731
    into = int(into or 0)
    if into >= 2:
        n = into
    else:
        n = SV.add_set(project, free_name(SV.set_names(project), man.get("name") or "Theme"))
    name = SV.set_names(project)[n - 1]
    done, skipped = [], []
    # the files first: pictures always, clips and music when the file carries them
    placed = {}
    tdir = _theme_dir(project, name)
    with zipfile.ZipFile(path) as z:
        for arc in z.namelist():
            if _not_a_file(arc):
                continue
            dst = _arc_target(project, name, arc)
            if os.path.isfile(dst):
                cid = "file:" + arc
                if not ok(cid):
                    with z.open(arc) as f:
                        h = hashlib.sha256()
                        for block in iter(lambda: f.read(1 << 20), b""):
                            h.update(block)
                    if h.hexdigest() != _digest(dst):
                        skipped.append("file " + os.path.relpath(dst, project))
                    placed[arc] = dst
                    continue
            os.makedirs(tdir, exist_ok=True)
            with z.open(arc) as src, open(dst + ".part", "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(dst + ".part", dst)
            placed[arc] = dst
    have_pics = SV.set_pictures(project, n) if n >= 2 else {}
    for p in man.get("pictures") or ():
        rel = p.get("rel")
        if not rel or n < 2:
            continue
        if rel in have_pics and _same(path, p, have_pics[rel]):
            continue                                    # already this very picture
        if rel in have_pics and not ok("picture:" + rel):
            skipped.append("picture " + rel)
            continue
        src = placed.get(p.get("file") or "") or p.get("source") or ""
        SV.set_picture(project, n, rel, src)
        if p.get("keep") and src:
            try:
                SV.set_keep_size(project, n, rel, True)
            except SV.SceneVariantError:
                pass
        if "place" in p and src:                        # (a file from before 2026-12-22 says only True)
            SV.set_placed(project, n, (rel,), bool(p["place"]))
        done.append("picture " + rel)
    scenes = _file_scenes(man) if n >= 2 else {}
    if scenes:
        mine = {c: r for c, r in _scenes_of(project, n).items() if c in scenes}
        a, b = _keys_in(path, {c: scenes[c] for c in mine}), _keys_here(project, mine)
        take = {}
        for c, rec in scenes.items():
            if c in mine and a[c] == b[c]:
                continue                                # already this very scene
            if c in mine and not ok("scene:" + c):
                skipped.append(_scene_words(c))
                continue
            take[c] = rec
            done.append(_scene_words(c))
        if take:
            _load_scenes(project, path, n, take)
    side = _side(project)
    slots = dict(side.get("image_color_slots") or {})
    profs = dict(side.get("image_color_profiles") or {})
    pre = "@%d:" % n
    for rel, c in (man.get("colours") or {}).items():
        key = pre + rel
        if (key in slots or key in profs) and {"on": slots.get(key), "profile": profs.get(key)} != c \
                and not ok("colour:" + rel):
            skipped.append("color profile of " + rel)
            continue
        if c.get("on") is not None:
            slots[key] = c["on"]
        if c.get("profile") is not None:
            profs[key] = c["profile"]
        done.append("color profile of " + rel)
    if slots:
        side["image_color_slots"] = slots
    if profs:
        side["image_color_profiles"] = profs
    look = man.get("look")
    look_on = None
    if look:
        vprofs = dict(side.get("video_color_profiles") or {})
        mine = vprofs.get(pre + LOOK_REL)
        if mine is not None and mine != look.get("profile") and not ok("look"):
            skipped.append("video look")
        else:
            if look.get("profile") is not None:
                vprofs[pre + LOOK_REL] = look["profile"]
                side["video_color_profiles"] = vprofs
            look_on = bool(look.get("on"))
            done.append("video look")
    _save_side(project, side)
    if look_on is not None:
        SV.set_video_on(project, n, look_on)
    have_clips = SV.set_clips(project, n) if n >= 2 else {}
    for c in man.get("clips") or ():
        rel = c.get("rel")
        if not rel or n < 2:
            continue
        if rel in have_clips and _same(path, c, have_clips[rel]):
            continue                                    # already this very clip
        if rel in have_clips and not ok("clip:" + rel):
            skipped.append("video " + rel)
            continue
        SV.set_clip(project, n, rel, placed.get(c.get("file") or "") or c.get("source") or "")
        done.append("video " + rel)
    mus = man.get("music")
    if mus:
        cur = SV.music_of(project, n)
        cur_name = ""
        if cur:
            mn = list(_music_modes(project).get("names") or [])
            cur_name = str(mn[cur - 1]).strip() if cur - 1 < len(mn) else ""
        if cur and cur_name.lower() == str(mus.get("name") or "").strip().lower():
            done.append("music (music mode %d, already)" % cur)
        elif cur and not ok("music"):
            skipped.append("music")
        else:
            m = _music_mode(project, mus, placed)
            if m:
                SV.set_music(project, n, m)
                done.append("music (music mode %d)" % m)
            else:
                skipped.append("music: the project has no room for another music mode (8 at most)")
    dates = theme_dates.clean(man.get("dates"))
    if dates and n >= 2:
        if SV.dates_of(project, n) not in (None, dates) and not ok("dates"):
            skipped.append("dates")
        else:
            SV.set_dates(project, n, dates)
            done.append("dates (%s)" % theme_dates.text(dates))
    if into >= 2:
        for c in _extras(project, man, n):
            cid = c["id"]
            if not ok(cid):
                skipped.append("kept " + c["what"])
                continue
            kind, _sep, rel = cid.partition(":")
            if kind == "picture-":
                SV.set_picture(project, n, rel, None)
            elif kind == "scene-":
                looks = (_scenes_of(project, n).get(rel) or {}).get("looks") or {}
                SV.drop_scene_edits(project, n, [rel])
                left = {r for rec in _scenes_of(project, n).values() for r in rec.get("looks") or {}}
                gone = {r: None for r in looks if r not in left}
                if gone:
                    SV.put_scene_looks(project, n, gone)
            elif kind == "clip-":
                SV.set_clip(project, n, rel, None)
            elif kind == "colour-":
                side = _side(project)
                for k in ("image_color_slots", "image_color_profiles"):
                    if isinstance(side.get(k), dict):
                        side[k].pop("@%d:%s" % (n, rel), None)
                _save_side(project, side)
            elif kind == "look-":
                SV.set_video_on(project, n, False)
            elif kind == "music-":
                SV.set_music(project, n, 0)
            elif kind == "dates-":
                SV.set_dates(project, n, None)
            done.append("took away " + c["what"])
    return {"n": n, "name": name, "done": done, "skipped": skipped, "missing": missing(project, n)}


def _music_mode(project, mus, placed):
    """The project's music mode for the theme's music: one of the same name, else a new one with the theme's files
    (each where the file carries it, else where it was). 0 when there is no room."""
    from . import sound_modes as SMo
    side = _side(project)
    raw = dict(side.get(SMo.STAGED_KEY) or {})
    names = list(raw.get("names") or [])
    want = str(mus.get("name") or "").strip()
    for i, x in enumerate(names, 1):
        if want and str(x).strip().lower() == want.lower() and i > 1:
            return i
    if not names:
        names = ["Standard"]
    if len(names) >= SMo.MAX_MODES:
        return 0
    m = len(names) + 1
    names.append(want or "Mode %d" % m)
    slots = {k: dict(v) for k, v in (raw.get("slots") or {}).items() if isinstance(v, dict)}
    for f in mus.get("files") or ():
        rel = f.get("slot")
        if rel:
            slots.setdefault(rel, {})[str(m)] = placed.get(f.get("file") or "") or f.get("source") or ""
    raw["names"] = names
    raw["slots"] = slots
    side[SMo.STAGED_KEY] = raw
    _save_side(project, side)
    return m


# ---- saved or not (Simon, 2026-12-16: "Save is a major function - button - grey if already saved but clickable, orange
# if not saved") ---------------------------------------------------------------------------------------------------------
SAVES_KEY = "theme_saves"


def fingerprint(project, n):
    """What theme *n* holds now, as one digest (its name, game and number left out: a renamed theme is a new one)."""
    man = gather(project, n)
    for k in ("name", "game", "from_theme"):
        man.pop(k, None)
    return hashlib.sha256(json.dumps(man, sort_keys=True).encode("utf-8")).hexdigest()


def remember(project, n, path):
    """Theme *n* is what *path* holds now (saved there, or loaded from it)."""
    name = SV.set_names(project)[int(n) - 1]
    side = _side(project)
    saves = dict(side.get(SAVES_KEY) or {})
    saves[name] = {"fp": fingerprint(project, n), "path": path}
    side[SAVES_KEY] = saves
    _save_side(project, side)


def saved(project, n, side=None):
    """``(True, path)`` when theme *n* is as it was last saved (or loaded), else ``(False, path or "")``."""
    try:
        name = SV.set_names(project)[int(n) - 1]
        rec = ((side if side is not None else _side(project)).get(SAVES_KEY) or {}).get(name) or {}
        if not rec:
            return False, ""
        return rec.get("fp") == fingerprint(project, n), rec.get("path") or ""
    except Exception:                                   # noqa: BLE001 - not known: not saved
        return False, ""


# ---- what is not there -----------------------------------------------------------------------------------------------
def missing(project, n):
    """``[{"what", "rel", "path", "folder"}]``: each file theme *n* names that is not on this PC - its pictures, its
    clips and its music mode's files - with where it should be and the nearest folder that is there."""
    n = int(n)
    out = []

    def add(what, rel, path):
        if path and os.path.isfile(path):
            return
        folder = os.path.dirname(path or "")
        while folder and not os.path.isdir(folder):
            up = os.path.dirname(folder)
            if up == folder:
                folder = ""
                break
            folder = up
        out.append({"what": what, "rel": rel, "path": path or "", "folder": folder})

    if n >= 2:
        for rel, path in sorted(SV.set_pictures(project, n).items()):
            add("picture", rel, path)
        for rel, path in sorted(SV.set_clips(project, n).items()):
            add("video", rel, path)
    m = SV.music_of(project, n)
    if m:
        for rel, per in sorted((_music_modes(project).get("slots") or {}).items()):
            f = (per or {}).get(str(m)) if isinstance(per, dict) else None
            if f:
                add("music", rel, f)
    return out
