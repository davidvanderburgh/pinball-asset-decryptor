"""PAD-2260: the music modes a project's own log says its sounds were given.

Naming the songs used to leave their music modes under the sounds' old names, and the next
change saved on the Audio tab then dropped them for good. What is left is the project's log
(``logs/project.log`` and its rolls): a line for every file picked for a music mode or to play
in turn, every one taken off and most loudness changes. :func:`read` goes through those lines
in order and gives each sound's music modes as the user last left them.

A line has a file's name but not its folder. The folders looked in are the ones the project's
other picks come from, now and in ``.history.log``, and one the user points at. Two different
files of one name are never guessed between.
"""

import filecmp
import os
import re
import unicodedata

from . import history_log, session_log

_LINE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (?:\[[A-Z]+\] )?(.*)$")
_LEAD = "Replace Audio: "
# a sound's path ends at its file extension; a file's name can hold anything, so it is read up
# to the LAST place the rest of the line fits
_REL = r"(?P<rel>.+?\.\w{2,5})"
_MODE = r"mode (?P<m>\d+) \(.*\)"
_DB = r"plays? at (?P<db>[+-]?\d+) dB\.$"
_EVENTS = [(kind, re.compile("^" + pat)) for kind, pat in (
    ("pick", _REL + r" ← (?P<f>.+), for music " + _MODE + r"\.$"),
    ("add", _REL + r" plays (?P<f>.+) in turn(?: in " + _MODE + r")? \(sound \d+ of \d+\)\.$"),
    ("off", _REL + r" no longer has a sound for music " + _MODE + r"\.$"),
    ("drop", _REL + r" no longer plays (?P<f>.+) in turn(?: in " + _MODE + r")?\.$"),
    ("level", _REL + r"'s sound for music " + _MODE + " " + _DB),
    ("turn_level", _REL + r"'s sound (?P<k>\d+)(?: in " + _MODE + r")? \(.*\) " + _DB),
    ("all_level", r"all \d+ of " + _REL + r"'s sounds in (?:turn|" + _MODE + ") " + _DB),
    ("order", _REL + r" plays its \d+ sounds (?:in " + _MODE
     + r" )?(?P<how>at random|one after another)\.$"),
)]
_EXTRACTED = re.compile(r"^Extracted .*\bsound\(s\)")
_VOID = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)  (?:revert  |time machine  went back to |reset  (.*) back as extracted)")
_PICKED = re.compile(r"  audio  .*?  replacement (?:picked|changed to): (.+?)(?:  \(was: (.*)\))?$")
_WAS = re.compile(r"  audio  .*?  replacement cleared  \(was: (.*)\)$")
#: how many files a folder the user points at is searched for
WALK_MAX = 300000


def _key(name):
    return unicodedata.normalize("NFC", name).casefold()


def _lines(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            yield from fh
    except OSError:
        return


def _history(folder):
    """``(when the sounds were last reset or reverted, folders replacements came from)``."""
    from .project_reset import LABELS
    void, dirs = "", []
    for line in _lines(history_log.path_for(folder)):
        line = line.rstrip("\r\n")
        m = _VOID.match(line)
        if m:
            if m.group(2) is None or m.group(2) == "everything" or LABELS["sounds"] in m.group(2):
                void = max(void, m.group(1))
            continue
        m = _PICKED.search(line) or _WAS.search(line)
        dirs.extend(os.path.dirname(p) for p in (m.groups() if m else ()) if p)
    return void, dirs


def _part(state, sound, mode, rel, at):
    """The record of *sound*'s files for music mode *mode* (0: its own in turn)."""
    p = state.setdefault(sound, {}).setdefault(
        mode, {"file": None, "db": 0, "turns": [], "random": False})
    p["rel"], p["at"] = rel, at
    return p


def _apply(state, sound, kind, m, at):
    g = m.groupdict()
    mode, rel = int(g.get("m") or 0), g["rel"]
    if kind == "off":
        state.get(sound, {}).pop(mode, None)
        return
    p = _part(state, sound, mode, rel, at)
    if kind == "pick":
        p["file"] = g["f"]
    elif kind == "add":
        p["turns"].append([g["f"], 0])
    elif kind == "drop":
        for t in p["turns"]:
            if t[0] == g["f"]:
                p["turns"].remove(t)
                break
    elif kind == "level":
        p["db"] = int(g["db"])
    elif kind == "turn_level":
        k = int(g["k"]) - 2
        if 0 <= k < len(p["turns"]):
            p["turns"][k][1] = int(g["db"])
    elif kind == "all_level":
        p["db"] = int(g["db"])
        for t in p["turns"]:
            t[1] = int(g["db"])
    elif kind == "order":
        p["random"] = g["how"] == "at random"


def replay(folder):
    """``({sound id: {mode: {"file", "db", "turns": [[file, db]], "random", "rel", "at"}}},
    folders)``: what the log of *folder* leaves each sound with. Mode 0 is the sound's own files
    in turn, "rel" the name the sound had then and "at" when it was last changed."""
    from .slot_rename import sound_id
    session_log.flush()
    void, dirs = _history(folder)
    path = session_log.project_log_path(folder)
    state = {}
    rolls = ["%s.%d" % (path, n) for n in range(session_log.KEEP_ROLLS, 0, -1)] + [path]
    for line in (ln for p in rolls for ln in _lines(p)):
        if _LEAD not in line and "Extracted " not in line:
            continue
        m = _LINE.match(line.rstrip("\r\n"))
        if not m or m.group(1) <= void:
            continue
        at, text = m.groups()
        if _EXTRACTED.match(text):
            state.clear()                       # its numbers can be other sounds from here on
        if not text.startswith(_LEAD):
            continue
        text = text[len(_LEAD):]
        for kind, rx in _EVENTS:
            got = rx.match(text)
            sound = sound_id(got.group("rel")) if got else None
            if sound:
                _apply(state, sound, kind, got, at)
                break
    return state, dirs


def _paths_in(obj):
    if isinstance(obj, str):
        if os.path.isabs(obj):
            yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _paths_in(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _paths_in(v)


def _one(paths):
    """The file all of *paths* are, or None when they are not all the same."""
    if not paths:
        return None
    try:
        same = all(filecmp.cmp(paths[0], p, shallow=False) for p in paths[1:])
    except OSError:
        same = False
    return paths[0] if same else None


def _listed(dirs, wanted):
    """``{name key: [paths]}`` of the *wanted* files right inside *dirs*."""
    out, seen = {}, set()
    for d in dirs:
        k = os.path.normcase(os.path.abspath(d)) if d else ""
        if not k or k in seen:
            continue
        seen.add(k)
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            p = os.path.join(d, n)
            if _key(n) in wanted and os.path.isfile(p):
                out.setdefault(_key(n), []).append(p)
    return out


def _walked(folder, wanted):
    """The same for *folder* and every folder in it."""
    out, n = {}, 0
    for d, _subs, files in os.walk(folder):
        for f in files:
            if _key(f) in wanted:
                out.setdefault(_key(f), []).append(os.path.normpath(os.path.join(d, f)))
        n += len(files)
        if n > WALK_MAX:
            break
    return out


def read(folder, data, look_in=None):
    """What :func:`.slot_rename.lost_modes` takes as *log*: ``{"sounds": replay's, "files": {name
    key: path}}``. *data* is the folder's staged changes, *look_in* a folder the user says the
    files are in. Reads the disk, so not for the UI thread."""
    data = data if isinstance(data, dict) else {}
    sounds, dirs = replay(folder)
    wanted = {_key(f) for by in sounds.values() for p in by.values()
              for f in [p["file"]] + [t[0] for t in p["turns"]] if f}
    known = list(_paths_in([data.get(k) for k in (
        "audio", "sound_modes", "audio_profiles", "transfers", "modes_let_go")]))
    wanted |= {_key(os.path.basename(p)) for p in known}
    found = _listed([os.path.dirname(p) for p in known] + dirs, wanted)
    if look_in:
        found.update(_walked(look_in, wanted))
    files = {k: _one(paths) for k, paths in found.items()}
    return {"sounds": sounds, "files": {k: p for k, p in files.items() if p}}


def path_of(log, name):
    """Where the file called *name* is, or None."""
    return ((log or {}).get("files") or {}).get(_key(name))
