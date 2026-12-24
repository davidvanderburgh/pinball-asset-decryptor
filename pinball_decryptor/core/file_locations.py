"""Where every file of a project is stored (PAD-2430).

"Please make a feature request to be able to easily see the locations of any
files in PAD (random clips, music modes, variant music, etc)": the modder who
asked.  :func:`locations` answers with one row per USE of a file, so a sound
picked for two slots is two rows.

Three places hold files:

* the project's sidecar (:mod:`.staged_changes`).  It is walked whole, as
  :mod:`.replacement_export` does, so a section added later is listed (as
  "Other") with no change here; :data:`_DESCRIBE` puts the ones known by name
  in plain words.
* the records of the modes, the Scenes edits and the split songs, which name
  files copied into the project (or, on the other makers, into the mode folder
  the caller passes in *mode_dirs*).
* the project folder itself: a video, sound or picture that is neither the
  extract's own nor named by any record.

Reading only: nothing here changes a project.
"""

import json
import logging
import os
import re

from . import staged_changes
from .replacement_export import _ABS_RE, _slot_like, kind_of, project_files

log = logging.getLogger(__name__)

FONT_EXTS = (".ttf", ".otf", ".ttc")
#: a record bigger than this is not one of ours
_RECORD_MAX = 8 << 20
#: the project folders a RELATIVE value of the sidecar may name.  Any other
#: relative value is a slot of the game, never a file of the user's
_KEPT_DIRS = ("coop/", "battle/", ".flipper_techniques/")


def _kind(path, section=None):
    if os.path.splitext(path or "")[1].lower() in FONT_EXTS:
        return "font"
    return kind_of(path, section)


# --------------------------------------------------------------- plain words
def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _nth(seq, i):
    if isinstance(seq, list) and isinstance(i, int) and 0 <= i < len(seq):
        return seq[i]
    return None


def _mode_name(data, m):
    m = _int(m, 1)
    name = _nth(data.get("names"), m - 1)
    if isinstance(name, str) and name.strip():
        return name.strip()
    from ..plugins.stern.sound_modes import default_name
    return default_name(m)


def _u_sound_modes(data, keys):
    part = keys[0]
    slot = keys[1] if len(keys) > 1 else None
    if part == "slots":
        return "Music mode: %s" % _mode_name(data, keys[2])
    if part == "turns":
        return "At random" if slot in (data.get("random") or ()) else "In turn"
    if part == "mode_turns":
        rnd = str(keys[2]) in [str(m) for m in (data.get("mode_random") or {}).get(slot) or ()]
        return "%s, music mode: %s" % ("At random" if rnd else "In turn", _mode_name(data, keys[2]))
    if part == "attract":
        return "Attract flipper button sound"
    if part == "shots":
        shot = _nth(data.get("shots"), slot) or {}
        where = [str(shot[k]) for k in ("mode_name", "switch_name") if shot.get(k)]
        return "Sound on a shot" + (": " + ", ".join(where) if where else "")
    return None


def _u_jukebox(data, keys):
    return "Jukebox video" if keys[-1] == "video" else "Jukebox song"


def _u_scene_variants(data, keys):
    if keys[0] in ("images", "clips"):
        n = keys[1]
    elif keys[0] == "scenes" and len(keys) > 2:
        n = keys[2]
    else:
        return "Theme"
    name = _nth(data.get("names"), _int(n, 1) - 1)
    return "Theme: %s" % (name if isinstance(name, str) and name.strip() else n)


def _u_coop(data, keys):
    chars = data.get("characters") or {}
    if "list" in keys[:-1]:
        i = keys[keys.index("list") + 1]
        name = (_nth(chars.get("list"), i) or {}).get("name")
        if name:
            return "Co-op character: %s" % name
    return "Co-op play"


def _u_battle(data, keys):
    if keys[0] == "fighters" and len(keys) > 2:
        name = (_nth(_nth(data.get("fighters"), keys[1]), keys[2]) or {}).get("name")
        if name:
            return "Battle fighter: %s" % name
    return "Battle"


_DESCRIBE = {
    "video": lambda d, k: "Replacement",
    "audio": lambda d, k: "Replacement",
    "image": lambda d, k: "Replacement",
    "video_variants": lambda d, k: "Random clip",
    "sound_modes": _u_sound_modes,
    "jukebox": _u_jukebox,
    "attract_items": lambda d, k: "Attract screen",
    "scene_variants": _u_scene_variants,
    "coop_play": _u_coop,
    "battle": _u_battle,
    "flipper_techniques": lambda d, k: "Flipper technique clip",
}


# ------------------------------------------------------------------ the walk
def _leaves(node, keys=()):
    """``(string, keys on the way to it)`` for every string value."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, keys + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _leaves(v, keys + (i,))
    elif isinstance(node, str):
        yield node, keys


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def _under(folder, rel):
    """The path of *rel* in *folder*, or None when it steps out of it."""
    parts = rel.replace("\\", "/").split("/")
    if ".." in parts or ":" in rel or rel[:1] in "/\\":
        return None
    return os.path.join(folder, *parts)


def _staged_path(s, section, keys, project):
    """The file the sidecar value *s* names, or None when it names none."""
    if len(s) < 4 or _kind(s, section) is None:
        return None
    if _ABS_RE.match(s):
        return s
    kept = s.replace("\\", "/").lower().startswith(_KEPT_DIRS)
    theme = section == "scene_variants" and keys[-1:] == ("file",)
    return _under(project, s) if kept or theme else None


def _staged_rows(project, staged):
    out = []
    for section, data in (staged or {}).items():
        words = _DESCRIBE.get(section)
        for s, keys in _leaves(data):
            path = _staged_path(s, section, keys, project)
            if path is None:
                continue
            use = None
            if words is not None:
                try:
                    use = words(data, keys)
                except Exception:                       # noqa: BLE001
                    log.warning("file locations: %s %r", section, keys, exc_info=True)
            slot = next((k for k in keys if _slot_like(k)), "")
            out.append((path, _kind(s, section), use or "Other", slot))
    return out


# --------------------------------------------------------------- the records
def _read_json(path):
    try:
        if os.path.getsize(path) > _RECORD_MAX:
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        log.warning("file locations: %s: %s", path, e)
        return None


def _record_rows(data, bases, use):
    """The files *data* names that sit in one of the folders *bases*.  A name
    found in none of them is a slot or a stock file, so it is left out."""
    out, seen = [], set()
    for s, _keys in _leaves(data):
        kind = _kind(s)
        if kind is None or len(s) < 4:
            continue
        for base in (None,) if _ABS_RE.match(s) else bases:
            path = s if base is None else _under(base, s)
            if path is None or (base is not None and not os.path.isfile(path)):
                continue
            if _norm(path) not in seen:
                seen.add(_norm(path))
                out.append((path, kind, use, ""))
            break
    return out


def _listdir(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def _mode_rows(project):
    """The custom modes and video modes kept in the project (``modes/<slug>``)."""
    out = []
    root = os.path.join(project, "modes")
    for slug in _listdir(root):
        folder = os.path.join(root, slug)
        for record, words in (("mode.json", "Custom mode"), ("video_mode.json", "Video mode")):
            path = os.path.join(folder, record)
            if not os.path.isfile(path):
                continue
            data = _read_json(path)
            name = data.get("name") if isinstance(data, dict) else None
            out += _record_rows(data, [folder] + [os.path.join(folder, d) for d in ("clips", "sounds", "assets")],
                                "%s: %s" % (words, name or slug))
    return out


_CFG_LINE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=\s*(.*?)\s*$")


def _mode_dir_rows(folder):
    """The media beside another maker's ``*.mode`` files, each with the mode
    that names it."""
    names = _listdir(folder)
    texts = []
    for fn in names:
        if not fn.lower().endswith(".mode"):
            continue
        try:
            with open(os.path.join(folder, fn), encoding="utf-8", errors="replace") as f:
                text = f.read(_RECORD_MAX)
        except OSError as e:
            log.warning("file locations: %s: %s", fn, e)
            continue
        title = next((m.group(2) for m in map(_CFG_LINE.match, text.splitlines())
                      if m and m.group(1).lower() == "name" and m.group(2)), fn[:-5])
        texts.append((title, text.lower()))
    out = []
    for fn in names:
        path = os.path.join(folder, fn)
        kind = _kind(fn)
        if kind is None or not os.path.isfile(path):
            continue
        whole = re.compile(r"(?<![\w.-])%s(?![\w.-])" % re.escape(fn.lower()))
        users = [t for t, text in texts if whole.search(text)]
        out += [(path, kind, "Custom mode: %s" % t, "") for t in users] or [
            (path, kind, "Kept with the custom modes", "")]
    return out


def _scene_rows(project):
    images = os.path.join(project, "images")
    path = os.path.join(images, "scene_textures", "scene_edits.json")
    if not os.path.isfile(path):
        return []
    return _record_rows(_read_json(path), [images], "Picture added to a scene")


def _split_rows(project):
    folder = os.path.join(project, "Split songs")
    path = os.path.join(folder, ".parts.json")
    if not os.path.isfile(path):
        return []
    return _record_rows(_read_json(path), [folder, project], "Split song")


def _kept_rows(project, staged):
    from .checksums import read_baseline_any
    if not read_baseline_any(project):
        return []                   # nothing to tell the game's own files by
    return [(os.path.join(project, *rel.split("/")), _kind(rel), "Kept in the project", "")
            for rel in project_files(project, staged) if _kind(rel)]


# ------------------------------------------------------------------ the list
def locations(project, staged=None, mode_dirs=(), multiboot=None):
    """``[{path, file, folder, kind, use, slot, missing}]``: every file of the
    user's *project* names or keeps, a row per use.  *kind* is "video",
    "audio", "image" or "font"; *slot* the game file it replaces, "" for one
    that replaces none.  *mode_dirs*: the open game's mode folders kept outside
    the project.  *multiboot*: the Multi-boot tab's form, whose start menu
    pictures, music and videos are listed too."""
    project = os.path.abspath(project)
    staged = staged_changes.load(project) if staged is None else staged
    found = []
    for what, fn in ([("picks", lambda: _staged_rows(project, staged)),
                      ("modes", lambda: _mode_rows(project))]
                     + [("modes of %s" % d, lambda d=d: _mode_dir_rows(d)) for d in mode_dirs]
                     + [("scenes", lambda: _scene_rows(project)),
                        ("multi-boot", lambda: _record_rows(multiboot or {}, [], "Multi-boot start menu")),
                        ("split songs", lambda: _split_rows(project)),
                        ("project folder", lambda: _kept_rows(project, staged))]):
        try:
            rows = fn()
        except Exception:                               # noqa: BLE001
            log.exception("file locations: %s", what)   # the rest is still listed
            continue
        if what == "project folder":
            named = {_norm(r[0]) for r in found}
            rows = [r for r in rows if _norm(r[0]) not in named]
        found += rows
    there, out = {}, []
    for path, kind, use, slot in found:
        path = os.path.normpath(path)
        if path not in there:
            there[path] = os.path.isfile(path)
        out.append({"path": path, "file": os.path.basename(path), "folder": os.path.dirname(path),
                    "kind": kind, "use": use, "slot": slot, "missing": not there[path]})
    return out


def nearest_folder(path):
    """The closest folder above *path* that exists, or ""."""
    folder = os.path.dirname(os.path.abspath(path))
    while not os.path.isdir(folder):
        up = os.path.dirname(folder)
        if up == folder:
            return ""
        folder = up
    return folder
