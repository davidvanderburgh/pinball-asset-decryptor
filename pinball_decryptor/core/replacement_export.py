"""Export a project's replacement files to one folder, and put them back on a
fresh extract (PAD-1015).

A project records the PATH of every file it was given (:mod:`.staged_changes`),
wherever on the PC each one was picked from, so a retheme of a few hundred
clips ends up spread over every folder its maker ever worked in.  "I would
like to be able to export all of my replacement videos and random variant
videos to a single folder for cleanliness", the same for pictures and sounds,
and "needs to be able to rebuild my project folder from a fresh stock extract
using these new folders": the modder who asked.

:func:`plan` / :func:`export` copy every file the project records into one
folder, a subfolder per kind (:data:`KIND_DIRS`), and leave beside them
:data:`RECORD_NAME`, the project's replacement records (every slot's file, the
random clips, the music modes, the loudness and loop settings, the per-file
colour profiles...) with each file named relative to that folder.
:func:`repoint` points the project itself at the copies, so it builds from
the export folder from then on.  :func:`read_record` / :func:`import_record`
take that record into another project (a fresh stock extract), the files
found wherever the folder sits by then.

Every file is found by walking the whole sidecar (:func:`recorded_files`)
rather than a list of known sections, so a section added later (as music
modes, attract items and their shots all were) is exported with no change
here.  A file is a string that is an absolute path with a picture, video or
sound extension; slot keys and every other value are relative or not a file.

"This function should include any form of customization modification, and the
replacements.json file should be able to restore every customization" (the
same modder): :func:`export_rest` / :func:`import_rest` carry the rest of a
project beside the files, each in the form its own tab saves and loads it --
the Scenes edits (:data:`SCENES_NAME`), the modes (:data:`MODES_NAME`), the
Text tab's edits and text colors, the Defaults (the mod pack's records), and
every file of the extract changed in place (the Fonts window's letters, a file
a mod pack brought) under :data:`CHANGED_DIR`.
"""

import json
import os
import re
import shutil
import time

from . import staged_changes
from .hidden_data import tidy as _tidy

#: the subfolder each kind of file is copied into, the names the modder asked for
KIND_DIRS = {"video": "Video", "audio": "Audio", "image": "Images"}
KINDS = ("video", "audio", "image")

#: the record left in the export folder, read back by :func:`read_record`
RECORD_NAME = "replacements.json"
RECORD_FORMAT = "pad-replacements"
#: 2 (PAD-2073): every section of the sidecar and the project's own files; a version 1 record still reads
RECORD_VERSION = 2

#: which kind a file under each sidecar section is (a section not here goes by
#: the file's extension: attract items, a later section)
_SECTION_KIND = {"video": "video", "video_variants": "video",
                 "audio": "audio", "sound_modes": "audio", "image": "image"}

_ABS_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]{2}[^\\/]|/)")

#: the project's own working folders: nothing in them is a file of the user's
_PROJECT_INTERNAL = (".orig", ".timemachine", ".write_cache", ".hydrate", ".uncorrected", ".git", ".hg", ".svn")

_CHUNK = 4 << 20


def _exts():
    from .audio_slots import AUDIO_EXTS
    from .image import REPLACEMENT_EXTS as IMAGE_IN
    from .video import REPLACEMENT_EXTS as VIDEO_IN
    return {"audio": tuple(AUDIO_EXTS) + (".mp3", ".flac", ".aif", ".aiff", ".m4a"),
            "image": tuple(IMAGE_IN) + (".dds",), "video": tuple(VIDEO_IN)}


def kind_of(path, section=None):
    """``"video"``, ``"audio"``, ``"image"`` for a recorded file, else ``None``.
    The section it is recorded under decides first (a ``.gif`` on the Video tab
    is a clip), then the extension."""
    ext = os.path.splitext(path or "")[1].lower()
    exts = _exts()
    k = _SECTION_KIND.get(section)
    if k and ext in exts[k]:
        return k
    for k in ("audio", "image", "video"):
        if ext in exts[k]:
            return k
    return None


def _looks_like_file(s, section):
    return (isinstance(s, str) and len(s) > 3 and _ABS_RE.match(s) is not None
            and kind_of(s, section) is not None)


def _walk(node, section, fn):
    """Call ``fn(string, section)`` for every string VALUE under *node*;
    ``fn``'s answer (not ``None``) replaces it.  Returns the new node."""
    if isinstance(node, dict):
        return {k: _walk(v, section, fn) for k, v in node.items()}
    if isinstance(node, list):
        return [_walk(v, section, fn) for v in node]
    if isinstance(node, str):
        got = fn(node, section)
        return node if got is None else got
    return node


def recorded_files(staged):
    """``{path: {"kind", "uses"}}`` for every user file *staged* records, in
    the order first met (``uses``: how many times it is named)."""
    out = {}

    def see(s, section):
        if _looks_like_file(s, section):
            e = out.setdefault(s, {"kind": kind_of(s, section), "uses": 0})
            e["uses"] += 1
        return None

    for key, val in (staged or {}).items():
        _walk(val, key, see)
    return out


#: the sections whose slot names a file first: a slot's own pick before its
#: random clips and music mode files, so a file picked for a slot and also a
#: random clip of another is named after the slot it was picked for
_SLOT_ORDER = ("video", "audio", "image", "video_variants", "sound_modes")


def _slot_like(key):
    """Is *key* (a dict key on the way to a file) an extracted slot's rel?"""
    return (isinstance(key, str) and "/" in key and not _ABS_RE.match(key)
            and kind_of(key) is not None)


def slots_of(staged):
    """``{path: the slot rel it is first recorded for}``: the key on the way to
    each file that is a slot (``video/attract/GZ_Intro.mp4``), the one of the
    earliest section of :data:`_SLOT_ORDER`.  A file recorded for no slot (an
    attract item) is not in it."""
    out = {}
    order = [k for k in _SLOT_ORDER if k in (staged or {})] + [
        k for k in (staged or {}) if k not in _SLOT_ORDER]

    def walk(node, slot, section):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, slot or (k if _slot_like(k) else None), section)
        elif isinstance(node, list):
            for v in node:
                walk(v, slot, section)
        elif slot and _looks_like_file(node, section):
            out.setdefault(node, slot)

    for key in order:
        walk(staged[key], None, key)
    return out


def stock_name(src, slot):
    """The file name an exported *src* gets: the game's own name for the slot
    it replaces first, then the file's own ("GZ_Intro - my intro.mp4"), so
    "they can be easily identified" (the modder who asked).  A file already
    named so, or recorded for no slot, keeps its own name."""
    own = os.path.basename(src) or "file"
    if not slot:
        return own
    stock = os.path.splitext(slot.replace("\\", "/").rsplit("/", 1)[-1])[0].strip()
    stock = re.sub(r'[<>:"/\\|?*]+', "_", stock)
    if not stock or re.match(re.escape(stock) + r"($|[^A-Za-z0-9])", os.path.splitext(own)[0],
                             re.IGNORECASE):
        return own
    return "%s - %s" % (stock, own)


def _inside(path, folder):
    try:
        a = os.path.normcase(os.path.abspath(path))
        b = os.path.normcase(os.path.abspath(folder))
        return os.path.commonpath([a, b]) == b
    except ValueError:                       # another drive
        return False


def _internal(path, project):
    if not project or not _inside(path, project):
        return False
    rel = os.path.relpath(path, project).replace("\\", "/")
    return rel.split("/", 1)[0].lower() in _PROJECT_INTERNAL


def _same_file(a, b):
    """Are *a* and *b* the same bytes?  Size first, then mtime (a copy we made
    keeps it), then the bytes themselves."""
    try:
        sa, sb = os.stat(a), os.stat(b)
    except OSError:
        return False
    if sa.st_size != sb.st_size:
        return False
    if sa.st_mtime_ns == sb.st_mtime_ns:
        return True
    with open(a, "rb") as f, open(b, "rb") as g:
        while True:
            x, y = f.read(_CHUNK), g.read(_CHUNK)
            if x != y:
                return False
            if not x:
                return True


def _copied(to, src):
    """Is *to* this export's copy of *src* as it is now: the same bytes, or a copy with its times whose hidden data
    was taken out (:func:`_copy`), so exporting again leaves it as it is (PAD-2073)."""
    if _same_file(to, src):
        return True
    try:
        return abs(os.stat(to).st_mtime - os.stat(src).st_mtime) < 0.01
    except OSError:
        return False


def plan(staged, dest, project=None, isfile=os.path.isfile):
    """Where each recorded file goes in *dest*: ``{"dest", "files": [{"src",
    "kind", "to", "size", "uses", "state"}], "gone": [path], "counts": {kind:
    n}, "bytes": n, "update": bool, "unused": [path]}``.  ``state`` is ``"copy"``, ``"there"``
    (already in its folder of *dest*, left as it is) or ``"same"`` (a copy of
    the same bytes is already there, a re-export).  Each file is named after
    the game's file of the slot it replaces (:func:`stock_name`); a file a
    v1.346.0 export left under its own name is ``"rename"``d to it.  Two
    different files of one name get "name (2).ext"; one file named by many
    slots is one copy.  Nothing is written.

    PAD-2022: exporting again into the same folder updates it ("update"): only
    new and changed files are copied, and the record is written again.  A copy
    the earlier export made (:func:`_earlier_copies`) that the project no
    longer names is ``"unused"``: left where it is, never overwritten or
    deleted, as it may be the only copy of a clip someone swapped out."""
    files, gone, taken = [], [], {}
    slots = slots_of(staged)
    named = {os.path.normcase(os.path.abspath(p)) for p in recorded_files(staged)}
    earlier = _earlier_copies(dest)
    counts = {k: 0 for k in KINDS}
    total = 0
    for src, e in recorded_files(staged).items():
        if _internal(src, project):
            continue
        try:
            present = isfile(src)
        except OSError:
            present = False
        if not present:
            gone.append(src)
            continue
        kind = e["kind"]
        sub = os.path.join(dest, KIND_DIRS[kind])
        try:
            size = os.path.getsize(src)
        except OSError:
            size = 0
        name = stock_name(src, slots.get(src))
        there = _inside(src, sub)
        if there and os.path.basename(src) == name:
            files.append({"src": src, "kind": kind, "to": src, "size": size,
                          "uses": e["uses"], "state": "there"})
            taken[os.path.normcase(os.path.abspath(src))] = src
            counts[kind] += 1
            continue
        stem, ext = os.path.splitext(name)
        k = 2
        while True:
            to = os.path.join(sub, name)
            key = os.path.normcase(os.path.abspath(to))
            if key in taken:
                if _same_file(taken[key], src):
                    state = "same"
                    break
            elif not os.path.exists(to):
                state = "rename" if there else "copy"
                break
            elif _same_file(to, src):
                state = "same"
                break
            name = "%s (%d)%s" % (stem, k, ext)
            k += 1
        taken[key] = src
        files.append({"src": src, "kind": kind, "to": to, "size": size,
                      "uses": e["uses"], "state": state})
        counts[kind] += 1
        if state in _COPIES:
            total += size
    unused = sorted(p for p in earlier if p not in named and p not in taken)
    return {"dest": dest, "files": files, "gone": gone, "counts": counts,
            "bytes": total, "update": os.path.isfile(os.path.join(dest, RECORD_NAME)),
            "unused": unused}


#: the states of :func:`plan` that copy a file
_COPIES = ("copy", "rename")


def _earlier_copies(dest):
    """The files (normcased full paths) the ``replacements.json`` already in
    *dest* names in its own Video / Audio / Images folders: the copies an
    earlier export made there."""
    path = os.path.join(dest, RECORD_NAME)
    if not os.path.isfile(path):
        return set()
    try:
        _rec, records, _missing = read_record(path)
    except (OSError, ValueError):
        return set()
    return {os.path.normcase(os.path.abspath(p)) for p in recorded_files(records)
            if _inside(p, dest)}


def last_export_folder(staged):
    """The folder this project was last exported into and pointed at, or "":
    the one holding a ``replacements.json`` beside the Video / Audio / Images
    folder most of the project's files are in (PAD-2022: exporting again
    starts there, so it updates that export)."""
    votes = {}
    for p in recorded_files(staged):
        sub = os.path.dirname(os.path.abspath(p))
        if os.path.basename(sub) not in KIND_DIRS.values():
            continue
        top = os.path.dirname(sub)
        votes[top] = votes.get(top, 0) + 1
    for top, _n in sorted(votes.items(), key=lambda kv: -kv[1]):
        if os.path.isfile(os.path.join(top, RECORD_NAME)):
            return top
    return ""


def _copy(src, to, progress, done_bytes, total, cancel):
    """Copy *src* to *to* through a ``.part`` file (a stopped export leaves
    no half file under the real name), keeping its times."""
    os.makedirs(os.path.dirname(to), exist_ok=True)
    part = to + ".part"
    try:
        with open(src, "rb") as f, open(part, "wb") as g:
            while True:
                if cancel is not None and cancel():
                    raise _Cancelled()
                buf = f.read(_CHUNK)
                if not buf:
                    break
                g.write(buf)
                done_bytes += len(buf)
                if progress is not None:
                    progress(done_bytes, total, os.path.basename(to))
        shutil.copystat(src, part)
        os.replace(part, to)
        _tidy(to, os.path.basename(src))  # Simon (2026-12-04): no hidden personal data
        shutil.copystat(src, to)            # PAD-2073: the source's times, so exporting again knows it is this one
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    return done_bytes


class _Cancelled(Exception):
    pass


def export(staged, result, progress=None, cancel=None, move_there=False):
    """Copy the files of a :func:`plan` *result*.  Returns ``{"mapping": {src:
    to}, "copied", "reused", "bytes", "cancelled"}``; the mapping names every
    file that is in the export folder now (copied, or already there).  A file
    to ``"rename"`` (already exported under its own name) is moved to its new
    name when *move_there* (the project is pointed at the new name after), else
    copied, so the project that still names the old one keeps it."""
    mapping, copied, reused, done = {}, 0, 0, 0
    total = result.get("bytes") or 0
    cancelled = False
    for f in result["files"]:
        if f["state"] == "rename" and move_there:
            os.replace(f["src"], f["to"])
            done += f["size"]
            copied += 1
        elif f["state"] in _COPIES:
            try:
                done = _copy(f["src"], f["to"], progress, done, total, cancel)
            except _Cancelled:
                cancelled = True
                break
            copied += 1
        else:
            reused += 1
        mapping[f["src"]] = f["to"]
    # PAD-2022: the next Write knows each copy as the file it was made from, so
    # it encodes none of them again
    from . import source_alias
    source_alias.remember(mapping)
    return {"mapping": mapping, "copied": copied, "reused": reused,
            "bytes": done, "cancelled": cancelled}


def repoint(staged, mapping):
    """*staged* (a copy) with every file in *mapping* named by its new path,
    in every section.  Returns ``(new staged, references changed)``."""
    n = [0]

    def swap(s, _section):
        new = mapping.get(s)
        if new is not None and new != s:
            n[0] += 1
            return new
        return None

    data = {k: _walk(v, k, swap) for k, v in (staged or {}).items()}
    return data, n[0]


# ---------------------------------------------------------------------------------------------
# the record beside the files
# ---------------------------------------------------------------------------------------------
def record_keys():
    """The sidecar sections a record carries: everything the project's
    replaced pictures, videos and sounds are (each slot's file and its
    settings, the random clips, the music modes, the attract items, the color
    profiles of those files), nothing about the card it was made from."""
    from . import project_reset, tab_settings
    keys = []
    for kind in ("images", "videos", "sounds"):
        keys += [k for k in project_reset._SIDECAR[kind] if k != "own_clips"]
    # every section a Replace tab saves to its own settings file (PAD-300)
    for kind in ("images", "audio", "video"):
        keys += list(tab_settings.SECTIONS[kind])
    keys += ["attract_items", "replacement_names"]
    keys += list(project_reset._SIDECAR["scenes"])      # the score panel's colors
    keys += list(project_reset._colour_keys())
    # Simon (2026-11-20): the themes too ("check saving and loading works ... in other areas where you can save the
    # entire project") - their names and each theme's own pictures (exported with the rest); their colors ride in the
    # color maps above. The Service menu rows ride in the Defaults (modpack.project_extras).
    keys += [_THEMES_KEY]
    return tuple(dict.fromkeys(keys))


# ---------------------------------------------------------------------------------------------
# every other section of the sidecar (PAD-2073)
# ---------------------------------------------------------------------------------------------
# DoomWalrus666 (PAD-2073): "The json file should be able to fully restore the project in it's entirety. Every mode,
# setting, feature, asset". The record carries EVERY section of the sidecar, not only the named ones above: co-op
# play, handicap, the lights shows, the editions, the Service menu's tick boxes, a feature added later. Left out:
# what a tab only shows (its filters), what stays private (the remote access keys, an online game's or a score feed's
# connection details: core/project_bundle leaves the same out of a card), and what the Defaults carry in their own
# form (:func:`defaults_of`).

def _view_key(key):
    """A tab's filter: what it shows, not what the project is."""
    return key.endswith(("_change_filter", "_source_filter", "_scene_filter", "_hide_unused", "_changed_only")) \
        or key == "image_group_by_scene"


def _defaults_keys():
    from . import modpack
    return (set(modpack._EXTRA_MAPS) | set(modpack._EXTRA_SCALARS)
            | {modpack._EXTRA_STOCK_MODES, modpack._EXTRA_SERVICE_MENU}) - set(record_keys())


def carried_key(key, _defaults=None):
    """Does a record carry the sidecar section *key*?"""
    from . import project_bundle as PB
    if not isinstance(key, str) or not key or _view_key(key) or key in PB.SIDECAR_DROP:
        return False
    return key not in (_defaults_keys() if _defaults is None else _defaults)


def carried_keys(staged):
    """The sections of *staged* a record carries (the ones with something in them)."""
    d = _defaults_keys()
    return [k for k, v in (staged or {}).items()
            if carried_key(k, d) and v not in (None, {}, [], "")]


def _private_out(key, val):
    """*val* of the section *key* without an online game's or a score feed's connection details."""
    from . import project_bundle as PB
    if key in PB.CONNECTION_RECORDS and isinstance(val, dict):
        return {k: v for k, v in val.items() if k not in PB.CONNECTION_KEYS}
    return val


#: the themes' record (plugins/stern/scene_variants.STAGED_KEY): taken whole, never merged key by key - a theme's
#: number only means something beside its own list of names
_THEMES_KEY = "scene_variants"


#: the Scenes tab's edits, beside the record: the Scenes tab's own file of edits
#: (``scene_edit.export_edits``: the ops, the pictures they add, how each scene
#: looked), so "Can this function please include scene modifications?" loads
#: them the way Load edits from a file does
SCENES_NAME = "Scenes.zip"


def export_scenes(project, dest):
    """Write *project*'s Scenes edits to :data:`SCENES_NAME` in *dest*.
    Returns the number of scenes written (0: none, and no file)."""
    from ..plugins.stern import scene_edit
    if not scene_edit.count(project):
        return 0
    path = os.path.join(dest, SCENES_NAME)
    part = path + ".part"
    try:
        n = scene_edit.export_edits(project, part)
        _put_part(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return n


def _zip_same(a, b):
    """True when the zips *a* and *b* hold the same names with the same bytes (their entries' times aside: a
    mode file stamps the time it was written)."""
    import zipfile
    try:
        with zipfile.ZipFile(a) as za, zipfile.ZipFile(b) as zb:
            ia, ib = za.infolist(), zb.infolist()
            if [(i.filename, i.file_size, i.CRC) for i in ia] != [(i.filename, i.file_size, i.CRC) for i in ib]:
                return False
            return all(za.read(x) == zb.read(y) for x, y in zip(ia, ib))
    except (OSError, zipfile.BadZipFile):
        return False


def _put_part(part, path):
    """*part* in place of *path*, unless *path* already holds the same files (exporting again leaves an unchanged
    zip as it was, PAD-2073)."""
    if os.path.isfile(path) and _zip_same(part, path):
        os.remove(part)
        return
    os.replace(part, path)


def scenes_file(record_path, rec):
    """The Scenes file a record names, when it is beside it, else ``None``."""
    name = rec.get("scenes") if isinstance(rec, dict) else None
    return _beside(record_path, SCENES_NAME) if name == SCENES_NAME else None


def modes_file(record_path, rec):
    """The file of modes a record names, when it is beside it, else ``None``."""
    name = rec.get("modes") if isinstance(rec, dict) else None
    return _beside(record_path, MODES_NAME) if name == MODES_NAME else None


def scenes_count(path):
    from ..plugins.stern import scene_edit
    try:
        return len(scene_edit.read_share(path))
    except scene_edit.SceneEditError:
        return 0


def import_scenes(project, path):
    """Load the Scenes file at *path* into *project* as the Scenes tab's Load
    edits from a file does for a project with no edits of its own: each scene
    it has takes the file's edits (a scene of the project's own is replaced),
    the pictures they add are copied in, and the scenes that already show some
    of them (a card built with them) are noted.  Returns ``(scenes loaded,
    scenes of the file this card does not have)``."""
    from ..plugins.stern import scene_edit
    trees = scene_edit.trees_of(project)
    got, missing = scene_edit.import_edits(project, path, trees.keys())
    if got:
        states = scene_edit.read_states(path)
        find = scene_edit.card_finder(states.keys())
        scene_edit.note_shown(project, {c: trees[c] for c in got if c in trees},
                              states={c: states[find(c)] for c in got
                                      if find(c) in states})
    return len(got), missing


#: the modes made in the project (the Modes tab's own file of modes)
MODES_NAME = "Modes.zip"
#: the extract's files changed in place, each at its path in the extract
CHANGED_DIR = "Changed files"
#: written by the app from the Text tab's edits, which travel as edits
_TEXT_MANIFEST = "text/strings.tsv"
#: the project's own files (PAD-2073), each at its path in the project
PROJECT_DIR = "Project files"
#: files of the project folder the record carries in another form (the sidecar is the record; the lineage names the
#: PC it was made on)
_NOT_PROJECT_FILES = frozenset({staged_changes.SIDE_CAR, ".pad-lineage.json"})


def export_modes(project, dest):
    """Write *project*'s modes to :data:`MODES_NAME` in *dest*; returns how many."""
    from ..plugins.stern import mode_project as MP
    part = os.path.join(dest, MODES_NAME + ".part")
    try:
        try:
            got = MP.export_modes(project, part)
        except MP.ModeProjectError:                     # no modes
            return 0
        _put_part(part, os.path.join(dest, MODES_NAME))
    finally:
        if os.path.exists(part):
            os.remove(part)
    return len(got)


def changed_files(project, staged=None, cancel=None):
    """The extract's files changed in place (rels): every baselined file whose
    bytes are not the extract's, except a slot given a file of the user's (its
    pick is in the record and rebuilds it), the Text tab's manifest (its edits
    travel as edits) and the working files a mod pack leaves out too."""
    from . import hashcache, modpack
    from .checksums import read_baseline_any
    baseline = read_baseline_any(project)
    if not baseline:
        return []
    staged = staged_changes.load(project) if staged is None else staged
    picked = set()
    for key in ("audio", "video", "image"):
        sec = staged.get(key)
        if isinstance(sec, dict):
            picked.update(rel for rel, src in sec.items() if src)
    cache = hashcache.load(project)
    out = []
    for rel, md5 in baseline.items():
        if cancel is not None and cancel():
            break
        rel = rel.replace("\\", "/")
        if rel in picked or rel == _TEXT_MANIFEST or not modpack._is_packable(rel):
            continue
        path = os.path.join(project, *rel.split("/"))
        if not os.path.isfile(path):
            continue
        got = hashcache.md5_for(path, rel, cache)
        if got is not None and got != md5:
            out.append(rel)
    hashcache.save(project, cache)
    return sorted(out)


def project_files(project, staged=None, dest=None, modes=False, scenes=False):
    """The files of *project* that are its own, not the extract's (rels): a lights recording, a co-op character's
    pictures, the Images tab's pixel edits, a mode's record, a file added beside the extract... (PAD-2073: "every
    single asset, setting and feature"). Not the extract's own files (changed ones are :func:`changed_files`), nor
    the working files a card bundle leaves out (core/project_bundle), nor a file the sidecar names (it goes with the
    picks), nor what Scenes.zip (*scenes*) and Modes.zip (*modes*) already hold, nor anything inside *dest*.
    *modes* is True (every file in a mode's folder) or the set of lowercase names Modes.zip holds: then a mode's
    build output and edit history, which Modes.zip leaves out, come here so the rebuilt project has them too."""
    from . import project_bundle as PB
    from .checksums import read_baseline_any
    baseline = {r.replace("\\", "/").lower() for r in (read_baseline_any(project) or {})}
    staged = staged_changes.load(project) if staged is None else staged
    named = {os.path.normcase(os.path.abspath(p)) for p in recorded_files(staged)}
    out = []
    for rel, path in PB._project_files(project):
        low = rel.lower()
        if low in baseline or rel in _NOT_PROJECT_FILES or rel.split("/", 1)[0].lower() in _PROJECT_INTERNAL:
            continue
        if scenes and low.startswith("images/scene_textures/scene_edits"):
            continue
        if modes and low.startswith("modes/") and rel.count("/") >= 2 and (modes is True or low in modes):
            continue                                    # a mode's own folder: Modes.zip
        if os.path.normcase(os.path.abspath(path)) in named or (dest and _inside(path, dest)):
            continue
        out.append(rel)
    return out


def _zip_names(path):
    """The lowercase names in the zip at *path*; True (all of a mode's folder) when it cannot be read."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            return {n.replace("\\", "/").lower() for n in z.namelist()}
    except (OSError, zipfile.BadZipFile):
        return True


def in_mode_folder(rel):
    """True for a project file inside a mode's folder: it is put back after the modes are loaded."""
    rel = str(rel).replace("\\", "/")
    return rel.lower().startswith("modes/") and rel.count("/") >= 2


def _safe_parts(rel):
    parts = str(rel).replace("\\", "/").split("/")
    if any(p in ("", ".", "..") for p in parts) or ":" in str(rel):
        return None
    return parts


def import_project_files(project, record_path, rels):
    """Put the record's own files of the project back in *project*, each at its path (one there already with other
    bytes takes the record's). Returns ``(rels written or already the same, rels not beside the record)``."""
    base = os.path.dirname(os.path.abspath(record_path))
    done, gone = [], []
    for rel in rels or ():
        parts = _safe_parts(rel)
        if parts is None or parts[0].lower() in _PROJECT_INTERNAL or "/".join(parts) in _NOT_PROJECT_FILES:
            continue
        src = os.path.join(base, PROJECT_DIR, *parts)
        if not os.path.isfile(src):
            gone.append(rel)
            continue
        to = os.path.join(project, *parts)
        if not (os.path.isfile(to) and _same_file(src, to)):
            _copy(src, to, None, 0, 0, None)
        done.append(rel)
    return done, gone


def text_edits(project):
    """``(the Text tab's edits [[scene, original, new], ...], its text colors
    {card: {text: [from, to]}})``."""
    from . import tab_settings, text_manifest
    try:
        edits = tab_settings.text_edits(text_manifest.load(project))
    except Exception:                                   # noqa: BLE001
        edits = []
    colours = {}
    try:
        from ..plugins.stern import text_colors as TC
        for card, by in TC.load(project).items():
            colours[card] = {t: [TC.to_hex(a), TC.to_hex(b)] for t, (a, b) in by.items()}
    except Exception:                                   # noqa: BLE001
        colours = {}
    return edits, colours


def defaults_of(project):
    """The Defaults tab's records and the rest a mod pack carries as values
    (:func:`modpack.project_extras`), the ones the record has already left out."""
    from . import modpack
    skip = {"sound_modes", "video_variants", "attract_items", "replacement_names",
            "audio_levels", "audio_eq", "audio_profiles"}
    return {k: v for k, v in modpack.project_extras(project).items() if k not in skip}


def export_title_modes(project, dest, mfr=None, source=""):
    """PAD-2363: the modes of a maker that keeps them outside the project, into *dest*'s "Title modes" folder.
    Returns their record, or None."""
    from . import title_modes
    home = title_modes.title_of(mfr, project, source) if mfr is not None else None
    rec = title_modes.record_of(home) if home else None
    if rec:
        title_modes.copy_out(home, rec, os.path.join(dest, title_modes.DIR_NAME))
        groups = title_modes.groups_of(home)
        if groups:
            rec["groups"] = groups
    return rec


def import_title_modes(project, path, rec, mfr=None, source=""):
    """Those modes from the export whose record is at *path*: one of the same name here takes the file's, and a copy
    of it goes in the project's Backups folder. Returns the lines for the person."""
    from . import title_modes
    try:
        home = title_modes.home_for(mfr, project, rec, source)
    except title_modes.TitleModesError as e:
        return [str(e)]
    res = title_modes.put(
        home, rec, os.path.join(os.path.dirname(path), title_modes.DIR_NAME), replace=True, groups=rec.get("groups"),
        backup=os.path.join(project, "Backups", "imported modes %s" % time.strftime("%Y-%m-%d %H%M%S")))
    return title_modes.result_lines(rec, res)


def export_rest(project, dest, progress=None, cancel=None, mfr=None, source=""):
    """Everything else of *project* into *dest*: the Scenes edits, the modes,
    the changed files, the project's own files (:func:`project_files`), and (returned, for the record) the text edits, text
    colors and defaults.  Returns the record's part ``{"scenes", "modes",
    "changed", "text", "text_colors", "defaults"}`` (empty ones left out)."""
    out = {}
    if progress is not None:
        progress(0, 0, "Scenes edits and modes")
    n = export_scenes(project, dest)
    if n:
        out["scenes"], out["scenes_n"] = SCENES_NAME, n
    n = export_modes(project, dest)
    if n:
        out["modes"], out["modes_n"] = MODES_NAME, n
    titled = export_title_modes(project, dest, mfr, source)
    if titled:
        out["title_modes"] = titled
    if progress is not None:
        progress(0, 0, "Finding the extract's files changed in place")
    changed = changed_files(project, cancel=cancel)
    done = []
    try:
        for i, rel in enumerate(changed):
            src = os.path.join(project, *rel.split("/"))
            to = os.path.join(dest, CHANGED_DIR, *rel.split("/"))
            if not (os.path.isfile(to) and _copied(to, src)):
                _copy(src, to, None, 0, 0, cancel)
            done.append(rel)
            if progress is not None:
                progress(i + 1, len(changed), rel)
    except _Cancelled:
        out["cancelled"] = True
    if done:
        out["changed"] = done
    if not out.get("cancelled"):
        if progress is not None:
            progress(0, 0, "The project's own files")
        own, done = project_files(project, dest=dest, modes=_zip_names(os.path.join(dest, out["modes"]))
                                  if out.get("modes") else False, scenes=bool(out.get("scenes"))), []
        try:
            for i, rel in enumerate(own):
                src = os.path.join(project, *rel.split("/"))
                to = os.path.join(dest, PROJECT_DIR, *rel.split("/"))
                if not (os.path.isfile(to) and _copied(to, src)):
                    _copy(src, to, None, 0, 0, cancel)
                done.append(rel)
                if progress is not None:
                    progress(i + 1, len(own), rel)
        except _Cancelled:
            out["cancelled"] = True
        if done:
            out["project_files"] = done
    edits, colours = text_edits(project)
    if edits:
        out["text"] = edits
    if colours:
        out["text_colors"] = colours
    d = defaults_of(project)
    if d:
        out["defaults"] = d
    return out


def rest_summary(rec):
    """The parts of a record besides its files, in words, for the question and the log."""
    bits = []
    if rec.get("scenes"):
        n = rec.get("scenes_n") or 0
        bits.append("the Scenes edits%s" % (" of %d scene%s" % (n, "" if n == 1 else "s")
                                            if n else ""))
    if rec.get("text"):
        bits.append("%d text edit%s" % (len(rec["text"]), "" if len(rec["text"]) == 1 else "s"))
    if rec.get("text_colors"):
        n = sum(len(v) for v in rec["text_colors"].values())
        bits.append("%d text color%s" % (n, "" if n == 1 else "s"))
    if rec.get("modes"):
        n = rec.get("modes_n") or 0
        bits.append("%s mode%s" % (n or "the", "" if n == 1 else "s"))
    if isinstance(rec.get("title_modes"), dict):
        from .title_modes import words as _title_words
        bits.append(_title_words(rec["title_modes"]))
    if rec.get("changed"):
        n = len(rec["changed"])
        bits.append("%d file%s of the extract changed in place (font letters, sounds or pictures changed on disk)"
                    % (n, "" if n == 1 else "s"))
    if rec.get("project_files"):
        n = len(rec["project_files"])
        bits.append("%d other file%s of its own (lights recordings, co-op pictures, pixel edits and the like)"
                    % (n, "" if n == 1 else "s"))
    feats = features_words(rec.get("records"))
    if feats:
        bits.append(feats)
    if rec.get("defaults"):
        bits.append("the Defaults")
        if isinstance(rec["defaults"], dict) and rec["defaults"].get("service_menu"):
            bits.append("the Service menu rows (in place of this project's)")
    words = themes_words(rec.get("records"))
    if words:
        bits.append(words)
    return bits


def features_words(records):
    """ "the settings of 2 features (co-op play, handicap)" for the sections a record carries beyond the named ones
    (PAD-2073), else ""."""
    named = set(record_keys())
    keys = sorted(k for k in (records or {}) if k not in named) if isinstance(records, dict) else []
    if not keys:
        return ""
    names = [k.replace("_", " ").replace("coop", "co-op") for k in keys]
    shown = ", ".join(names[:6]) + (", ..." if len(names) > 6 else "")
    return "the settings of %d feature%s (%s)" % (len(keys), "" if len(keys) == 1 else "s", shown)


def themes_words(records):
    """ "the themes DARK, LIGHT (in place of this project's)" for a record's themes (Simon, 2026-11-20: found in the
    app - the question named the pictures and said "everything else of it stays", though the themes are taken whole),
    else ""."""
    raw = (records or {}).get(_THEMES_KEY) if isinstance(records, dict) else None
    names = [str(n) for n in (raw.get("names") or ())] if isinstance(raw, dict) else []
    if len(names) < 2:
        return ""
    return "the themes %s (in place of this project's)" % ", ".join(names)


def _beside(record_path, name):
    path = os.path.join(os.path.dirname(os.path.abspath(record_path)), name)
    return path if os.path.isfile(path) else None


def import_changed(project, record_path, rels):
    """Put the record's changed files on *project*: each one this extract has
    goes over it, its extracted bytes backed up first (``.orig``, so Revert
    puts them back).  Returns ``(rels written, rels this extract has not)``."""
    from . import staged_originals
    from .checksums import read_baseline_any
    base = os.path.dirname(os.path.abspath(record_path))
    baseline = read_baseline_any(project)
    done, gone = [], []
    for rel in rels or ():
        parts = str(rel).replace("\\", "/").split("/")
        if any(p in ("", ".", "..") for p in parts) or ":" in rel:
            continue
        src = os.path.join(base, CHANGED_DIR, *parts)
        to = os.path.join(project, *parts)
        if not os.path.isfile(src) or not os.path.isfile(to):
            gone.append(rel)
            continue
        if _same_file(src, to):
            done.append(rel)
            continue
        md5 = baseline.get("/".join(parts))
        if md5 is not None:
            staged_originals.snapshot(project, "/".join(parts), md5)
        _copy(src, to, None, 0, 0, None)
        done.append(rel)
    return done, gone


def import_text_colors(project, colours):
    """Merge the record's text colors into *project*'s (the record's win). Returns how many."""
    from ..plugins.stern import text_colors as TC
    have = TC.load(project)
    n = 0
    for card, by in (colours or {}).items():
        if not isinstance(by, dict):
            continue
        for text, pair in by.items():
            if not (isinstance(pair, list) and len(pair) == 2):
                continue
            a, b = TC.parse_hex(pair[0]), TC.parse_hex(pair[1])
            if a is None or b is None:
                continue
            have.setdefault(card, {})[text] = (a, b)
            n += 1
    if n:
        TC.save(project, have)
    return n


def import_modes(project, path):
    """Load the record's file of modes: a mode of the same name here takes the
    file's, one already the same is left as it is.  Returns the :class:`CopyReport`
    or None."""
    from ..plugins.stern import mode_project as MP
    # PAD-2073: a fresh extract whose card name does not say the game is read once
    # here (it opens the card), as the Modes tab does, instead of failing
    MP.project_profile(project, probe=True)
    conflicts, same = MP.share_conflicts(path, project)
    return MP.import_modes(path, project, replace=[c["slug"] for c in conflicts], skip=same)


def _rel(path, dest):
    return os.path.relpath(path, dest).replace("\\", "/")


def make_record(staged, mapping, dest, game="", rest=None):
    """The record of *staged*'s replacements with every exported file (in
    *mapping*) named relative to *dest*; a file not exported (not on this PC)
    keeps its full path, for a later Relink to find.  *rest*: what
    :func:`export_rest` wrote beside it."""
    rel = {src: _rel(to, dest) for src, to in mapping.items()}
    carried = {k: _private_out(k, staged[k]) for k in carried_keys(staged)}
    carried, _n = repoint(carried, rel)
    out = {"format": RECORD_FORMAT, "version": RECORD_VERSION,
           "game": game or "", "made": time.strftime("%Y-%m-%d %H:%M"),
           "files": len(mapping), "records": carried}
    out.update(rest or {})
    return out


def write_record(dest, record):
    from .atomic_file import write_text_atomic
    path = os.path.join(dest, RECORD_NAME)
    write_text_atomic(path, json.dumps(record, indent=1, sort_keys=True))
    return path


NOT_A_RECORD = ("This is not a replacements file. Pick the %s file "
                "in the folder an export made." % RECORD_NAME)
NOT_A_RECORD_VPX = ("This is a Visual Pinball table, not a replacements file. "
                    "Pick the %s file in the folder an export made." % RECORD_NAME)


def _load_record_json(path):
    """The JSON at *path*, or ``ValueError`` (plain words) when it is not a
    text JSON object.  Looks at the first bytes before reading the rest, so a
    big table or clip picked by mistake is not read whole."""
    with open(path, "rb") as f:
        head = f.read(512)
        if not head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"{"):
            if path.lower().endswith(".vpx") or head.startswith(b"\xd0\xcf\x11\xe0"):
                raise ValueError(NOT_A_RECORD_VPX)
            raise ValueError(NOT_A_RECORD)
        data = head + f.read()
    try:
        return json.loads(data.decode("utf-8-sig"))
    except ValueError:              # UnicodeDecodeError, JSONDecodeError
        raise ValueError(NOT_A_RECORD) from None


def read_record(path):
    """The record at *path* with every file resolved against the folder it is
    in now: ``(record, records with full paths, [files not there])``.
    Raises ``ValueError`` for a file that is not one, its text a plain
    sentence for the operator (PAD-2103: a picked .vpx table showed Python's
    "'utf-8' codec can't decode byte" instead)."""
    rec = _load_record_json(path)
    if not isinstance(rec, dict) or rec.get("format") != RECORD_FORMAT \
            or not isinstance(rec.get("records"), dict):
        raise ValueError(NOT_A_RECORD)
    base = os.path.dirname(os.path.abspath(path))
    missing = []

    def resolve(s, section):
        if not isinstance(s, str) or _ABS_RE.match(s) or kind_of(s, section) is None \
                or "/" not in s or s.split("/", 1)[0] not in KIND_DIRS.values():
            if _looks_like_file(s, section) and not os.path.isfile(s):
                missing.append(s)
            return None
        parts = s.split("/")
        if any(p in ("", ".", "..") for p in parts):
            return None
        full = os.path.join(base, *parts)
        if not os.path.isfile(full):
            missing.append(full)
        return full

    d = _defaults_keys()
    records = {k: _walk(_private_out(k, v), k, resolve) for k, v in rec["records"].items()
               if carried_key(k, d)}
    return rec, records, sorted(set(missing))


def counts_of(records):
    """``{kind: files}`` a record's records name, for the question and the log."""
    out = {k: 0 for k in KINDS}
    for e in recorded_files(records).values():
        out[e["kind"]] += 1
    return out


def import_record(staged, records):
    """*staged* (a project's, a copy) with *records* taken in: a map keyed by
    slot is merged slot by slot, the record's winning; anything else (the
    music modes, the attract items, a feature such as co-op play) is the record's, whole (PAD-2073).  Returns
    ``(new staged, slots given a file)``."""
    data = dict(staged or {})
    n = 0
    for key, val in records.items():
        if key in ("audio", "video", "image", "video_variants"):
            n += len(val) if isinstance(val, dict) else 0
        if isinstance(val, dict) and isinstance(data.get(key), dict) and key in record_keys() \
                and key not in (staged_changes.SOUND_MODES_KEY, "attract_items", _THEMES_KEY):
            merged = dict(data[key])
            merged.update(val)
            data[key] = merged
        else:
            data[key] = val
    return data, n


def words(counts):
    """ "3 videos, 2 sounds and 1 picture" """
    names = {"video": ("video", "videos"), "audio": ("sound", "sounds"),
             "image": ("picture", "pictures")}
    bits = ["%d %s" % (counts[k], names[k][counts[k] != 1])
            for k in KINDS if counts.get(k)]
    if not bits:
        return "no files"
    return bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]
