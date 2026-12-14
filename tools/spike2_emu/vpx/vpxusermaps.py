"""vpxusermaps.py - a player's own table maps (PAD-2097).

Visual Pinball table maps are made and shared by players, not by PAD. A map
in ~/.pad-vpx/maps (%USERPROFILE%\\.pad-vpx\\maps on Windows) is read before
the kit's own: the controller and launcher always did (padcontroller.VpxMap,
padlaunch.table_map), and since PAD-2097 `padvpx patch`, the tab's Patch
buttons and its table list do too (padvpx.maps). So a map is added, changed
or shared with no release of the app and no pull request:

    padvpx maps                     every map, and which are the player's
    padvpx add-map <file>           a .json map, or a .zip someone shared
    padvpx share-map <title> [--out FILE]
                                    the map and a note on the table it fits,
                                    as one .zip to post anywhere
    padvpx remove-map <title>       back to the map the app came with

Adding over a map of the player's own keeps the old one in maps/old, so
nothing they made is ever lost to a click.
"""

import json
import os
import re
import shutil
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
USER_MAPS = os.path.join(os.path.expanduser("~"), ".pad-vpx", "maps")
SUFFIXES = (".shadow.json", ".vpxmap.json")
NOTE_NAME = "About this map.txt"
_TITLE_RE = re.compile(r"^[a-z0-9_]+$")


class MapError(Exception):
    """A map file the kit cannot use, with the reason in plain words."""


def kit_maps_dir():
    return HERE


def user_maps_dir():
    return USER_MAPS


def map_files(directory):
    """{title: path} of the maps in one folder (by file name, as the
    controller looks them up)."""
    out = {}
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return out
    for f in names:
        for suffix in SUFFIXES:
            if f.endswith(suffix) and os.path.isfile(os.path.join(directory, f)):
                out.setdefault(f[:-len(suffix)], os.path.join(directory, f))
    return out


def _read_source(path):
    """(file name, map dict) from a .json, or from a shared .zip (the one
    .json in it)."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".json") and not n.endswith("/")]
            if len(names) != 1:
                raise MapError("%s holds %s map files; a shared map holds one."
                               % (os.path.basename(path), len(names) or "no"))
            raw = z.read(names[0])
            name = os.path.basename(names[0])
    else:
        with open(path, "rb") as f:
            raw = f.read()
        name = os.path.basename(path)
    try:
        m = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise MapError("%s is not a map: it is not readable JSON (%s)." % (name, e))
    if not isinstance(m, dict):
        raise MapError("%s is not a map: a map is one JSON object." % name)
    return name, m


def _kind_and_title(name, m):
    """("shadow"|"mashup", title) of a map: the kind from its file name, else
    from whether it names a patcher; the title from its `title`, else its
    file name (a starter map's ".starter" dropped)."""
    low = name.lower()
    if low.endswith(".vpxmap.json"):
        kind, stem = "mashup", name[:-len(".vpxmap.json")]
    elif low.endswith(".shadow.json"):
        kind, stem = "shadow", name[:-len(".shadow.json")]
    else:
        kind = "mashup" if m.get("patcher") else "shadow"
        stem = os.path.splitext(name)[0]
    stem = re.sub(r"\.starter$", "", stem, flags=re.I)
    title = m.get("title") or stem
    return kind, str(title).strip().lower()


def check(name, m):
    """What is wrong with a map (MapError) or ([warnings], kind, title)."""
    kind, title = _kind_and_title(name, m)
    if not _TITLE_RE.match(title):
        raise MapError("%s names its game \"%s\". A map's title is the game's short name, like rush_le "
                       "(lower case letters, digits and _)." % (name, title))
    kit = map_files(HERE)
    if kind == "mashup":
        patcher = m.get("patcher")
        if not patcher and title in kit:
            try:
                patcher = json.load(open(kit[title], encoding="utf-8")).get("patcher") or "patch_godzilla.py"
            except (OSError, ValueError):
                patcher = None
        if not patcher:
            raise MapError("%s is a rebuilt table's map (.vpxmap.json), and those need a patcher the app has. "
                           "Name one in \"patcher\", or make it a shadow map (.shadow.json)." % name)
        if not os.path.isfile(os.path.join(HERE, os.path.basename(patcher))):
            raise MapError("%s names the patcher %s, which this copy of the app does not have." % (name, patcher))
    parts = [k for k in ("switches", "solenoids", "lamps", "switch_rewrite", "switch_by_object", "trough")
             if m.get(k)]
    if not parts:
        raise MapError("%s has no switches, coils or lights in it, so it would play nothing." % name)
    warnings = []
    detect = m.get("detect")
    if detect is not None and (not isinstance(detect, list) or not all(isinstance(w, str) for w in detect)):
        raise MapError("%s: \"detect\" must be a list of words from the table's script." % name)
    if not detect:
        warnings.append("It has no detect words, so Patch cannot tell which table it is for. "
                        "It still plays a table that is already patched for %s." % title)
    # the controller's own reader is the judge: a map it cannot load would
    # leave the table dead when it opens
    try:
        import padcontroller
    except Exception:                                           # noqa: BLE001
        return warnings, kind, title    # no controller here (a bare checkout's tests)
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(m, f)
        padcontroller.VpxMap(None).load(tmp)
    except Exception as e:                                      # noqa: BLE001
        raise MapError("%s: the game's link to Visual Pinball cannot read it (%s: %s)."
                       % (name, type(e).__name__, e))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return warnings, kind, title


def add(path, directory=None):
    """Copy a map (a .json, or a shared .zip) into the player's maps folder
    as <title>.<kind>.json. Returns {"title", "path", "replaces_app",
    "kept_old", "warnings"}; raises MapError."""
    directory = directory or USER_MAPS
    name, m = _read_source(path)
    warnings, kind, title = check(name, m)
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, title + (".shadow.json" if kind == "shadow" else ".vpxmap.json"))
    kept = ""
    for old in map_files(directory).get(title), target:
        if old and os.path.isfile(old):
            olddir = os.path.join(directory, "old")
            os.makedirs(olddir, exist_ok=True)
            kept = os.path.join(olddir, "%s.%s%s" % (title, time.strftime("%Y%m%d-%H%M%S"),
                                                     os.path.basename(old)[len(title):]))
            shutil.move(old, kept)
            break
    with open(target, "w", encoding="utf-8", newline="") as f:
        json.dump(m, f, indent=1)
        f.write("\n")
    return {"title": title, "path": target, "replaces_app": title in map_files(HERE),
            "kept_old": kept, "warnings": warnings}


def remove(title, directory=None):
    """The player's own map for *title* moved to maps/old: the title plays
    with the app's map again (or none). Returns the path it went to."""
    directory = directory or USER_MAPS
    path = map_files(directory).get(title)
    if not path:
        raise MapError("You have no map of your own for %s." % title)
    olddir = os.path.join(directory, "old")
    os.makedirs(olddir, exist_ok=True)
    dest = os.path.join(olddir, "%s.%s%s" % (title, time.strftime("%Y%m%d-%H%M%S"),
                                            os.path.basename(path)[len(title):]))
    shutil.move(path, dest)
    return dest


def note(title, m, mine):
    """The short note that goes with a shared map: the table it fits and how
    to add it."""
    t = m.get("table") or {}
    lines = ["Visual Pinball table map for Pinball Asset Decryptor (PAD)", "",
             "Game: %s%s" % (m.get("game") or title, " (%s)" % m["model"] if m.get("model") else ""),
             "Map title: %s" % title]
    if t.get("name"):
        lines.append("Table: %s" % t["name"])
    if t.get("by"):
        lines.append("Table author: %s" % t["by"])
    if t.get("version"):
        lines.append("Table version: %s" % t["version"])
    if t.get("url") or t.get("where"):
        lines.append("Get the table from: %s" % (t.get("url") or t.get("where")))
    if m.get("detect"):
        lines.append("Fits a table whose script has: %s" % ", ".join(m["detect"]))
    if m.get("detect_not"):
        lines.append("Not a table whose script has: %s" % ", ".join(m["detect_not"]))
    lines.append("Made by: %s" % ("a player (shared from their own maps folder)" if mine
                                  else "the map the app came with (a starting point, no longer updated)"))
    lines += ["Shared: %s" % time.strftime("%Y-%m-%d"), "",
              "To use it: in PAD's Visual Pinball tab, click \"Add a map file...\" and pick this .zip.",
              "Or put the .json in %USERPROFILE%\\.pad-vpx\\maps. Then Patch the table again.",
              "It replaces the map PAD came with for this game, until you remove it."]
    return "\r\n".join(lines) + "\r\n"


def share(title, out, maps):
    """Write *title*'s map (the player's own, else the app's) and its note
    into the zip *out*. *maps* is padvpx.maps(). Returns {"path", "mine"}."""
    info = maps.get(title)
    path = info["map"] if info else (map_files(USER_MAPS).get(title) or map_files(HERE).get(title))
    if not path:
        raise MapError("There is no map for %s to share." % title)
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    mine = os.path.normcase(os.path.dirname(os.path.abspath(path))) != os.path.normcase(HERE)
    if not out.lower().endswith(".zip"):
        out += ".zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(path, os.path.basename(path))
        z.writestr(NOTE_NAME, note(title, m, mine))
    return {"path": out, "mine": mine, "map": os.path.basename(path)}


def patcher_map(default, module_name):
    """A rebuilt table's patcher's map: the player's own when padvpx patch
    hands one over (PAD_VPX_MAP), else the kit's *default*. Only for the
    patcher being run (*module_name* "__main__"): patchers import each
    other's helpers, and an imported one keeps its own map."""
    mine = os.environ.get("PAD_VPX_MAP")
    return mine if mine and module_name == "__main__" else default
