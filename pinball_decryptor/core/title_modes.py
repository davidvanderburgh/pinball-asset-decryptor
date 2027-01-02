"""PAD-2363: a title's custom modes in a Mod Pack, a team share or an export, for every maker but Stern Spike 2 / 3.

A Stern project keeps its modes in the project, so whatever carries the project carries them. Everyone else's are kept
per TITLE in the app's settings folder (:mod:`.staged_modes`), so a project alone says nothing of them. This finds the
title a project is of (:func:`title_of`), says which files of that title's folder travel (:func:`travelling`) and puts
them into the same title's folder on another PC (:func:`put`), without writing over anything the person made there
unless they said so (:func:`clashes`).

What stays behind: the score feed, online co-op and board files (an address and this machine's own key), what a Write
makes again from the project's own picks (random clips, sound options, default settings), and build output.
"""

import hashlib
import os
import re
import shutil

from . import mode_groups, my_blocks, staged_modes
from .checksums import read_baseline_any

#: a record's key in a pack / share / export, and the folder its files sit in there
RECORD_KEY = "title_modes"
DIR_NAME = "Title modes"

#: never leave this PC: they hold an address and this machine's own key (plugins/mode_feed.py, mode_boards.py)
SECRETS = ("scorefeed.cfg", "onlinecoop.json", "modeboards.json", "roomlights.json")
#: a Write makes these again from what the project itself carries, or the person's own list folders
_REMADE = ("speaker.cfg", "clips.cfg", "themes.cfg", "sounds.cfg", "pad_defaults.seed", mode_groups.GROUPS_NAME,
           my_blocks.LIBRARY_NAME)     # PAD-2711: a mode carries the blocks of the user's own that it uses
_JUNK = ("thumbs.db", "desktop.ini")
_LEFT_FILES = frozenset(n.lower() for n in SECRETS + _REMADE + _JUNK)
_LEFT_DIRS = frozenset(("clips", "themes", "sounds", "speak", "build"))
#: a video mode's folder holds its drawing and assets, and one folder of build output per maker
_BUILD_DIRS = frozenset(("jjp", "spooky", "pb", "build"))
#: PAD-2495: what a mode's compiled code (.so, .dll) is built from
_BUILT_FROM = (".cpp", ".c", ".cs")
_LEFT_EXTS = (".tmp", ".bak", ".part")
_VIDEO_DOC = "video_mode.json"
_TITLE_CFG = "title.cfg"
_LIGHTS = "lights.show"
#: PAD-2688: the light by light patterns of the light shows (plugins/stern/cab_rec.py), each a .bin and its .json
_PATTERNS = "cab_rec"
_MODE_EXTS = (".mode", ".stock")
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.I)
_BAD_CHARS = re.compile(r'[<>:"|?*\\\x00-\x1f]')


class TitleModesError(ValueError):
    """Modes that cannot go into this project's title, in words for the person."""


class Home:
    """A title's folder on this PC: *cap* (core/registry.py), the maker's module and the title's label."""

    def __init__(self, cap, mod, label):
        self.cap, self.mod, self.label = cap, mod, label

    @property
    def folder(self):
        return self.mod.title_dir(self.label, seed=False)

    @property
    def game(self):
        return str((self.mod.load_port(self.label) or {}).get("game") or "")

    @property
    def name(self):
        return next((t.get("name") for t in self.mod.titles() if t.get("label") == self.label), "") or self.label


# ---- which title a project is of -----------------------------------------------------------
def title_of(mfr, project, source=""):
    """The :class:`Home` of the title *project* was extracted from, or None when *mfr* keeps no modes this way or the
    title can't be told. *source* is the card or update picked now, asked last. May read the card, so off the window's
    thread."""
    cap = staged_modes.capability(mfr) if mfr is not None else ""
    if not cap or not project or not os.path.isdir(project):
        return None
    mod = staged_modes.module(cap)
    from .extract_source import read_extract_source
    try:
        rec = read_extract_source(project) or {}
    except Exception:                                   # noqa: BLE001
        rec = {}

    def by_extract():
        return mod.label_for_extract(project) if hasattr(mod, "label_for_extract") else ""

    def by_sounds():
        return mod.label_for_sounds(list(read_baseline_any(project))) if hasattr(mod, "label_for_sounds") else ""

    for ask in (by_extract,
                lambda: mod.label_for_card(rec.get("input_path") or ""),
                lambda: mod.label_for_name(rec.get("input_name") or ""),
                by_sounds,
                lambda: mod.label_for_card(source or "")):
        try:
            label = ask()
        except Exception:                               # noqa: BLE001 - a card that does not read says nothing
            label = ""
        if label:
            return Home(cap, mod, label)
    return None


# ---- which files travel --------------------------------------------------------------------
def _md5(path):
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _path(folder, rel):
    return os.path.join(folder, *rel.split("/"))


def may_travel(rel):
    """Whether *rel* names a file that may travel: a plain relative path, and none of the files that stay behind (a
    pack made by hand could name one)."""
    if not isinstance(rel, str) or not rel or len(rel) > 240 or _BAD_CHARS.search(rel):
        return False
    parts = rel.split("/")
    if len(parts) > 6 or any(not p or p.startswith(".") or p[-1] in ". " or _RESERVED.match(p) for p in parts):
        return False
    if parts[-1].lower().endswith(_LEFT_EXTS):
        return False
    if len(parts) == 1:
        return parts[0].lower() not in _LEFT_FILES
    return parts[0].lower() not in _LEFT_DIRS and parts[1].lower() not in _BUILD_DIRS


def _read_cfg(home, path):
    read = getattr(home.mod, "read_cfg", None)
    if read is None:
        from ..plugins.spooky.custom_modes import read_cfg as read
    try:
        return dict(read(path))
    except Exception:                                   # noqa: BLE001 - a broken file is still the person's
        return {}


def _untouched(home, name):
    """Whether the title's folder holds *name* as the Modes tab made it, with nothing of the person's in it."""
    if staged_modes._is_example(home.mod, home.label, home.folder, name):
        return True
    if name == _TITLE_CFG:
        return not {k for k, v in _read_cfg(home, os.path.join(home.folder, name)).items() if v} - {"game"}
    return False


def _stale_object(folder, name):
    """A compiled mode older than its source: the other PC builds it again."""
    stem = os.path.join(folder, os.path.splitext(name)[0])
    for ext in _BUILT_FROM:
        try:
            if os.path.getmtime(stem + ext) > os.path.getmtime(os.path.join(folder, name)) + 1:
                return True
        except OSError:
            pass
    return False


def _patterns(folder):
    """The light by light patterns in the title's folder, whole pairs only."""
    d = os.path.join(folder, _PATTERNS)
    names = set(os.listdir(d)) if os.path.isdir(d) else set()
    return ["%s/%s" % (_PATTERNS, n) for n in sorted(names)
            if n.endswith((".bin", ".json")) and {os.path.splitext(n)[0] + x for x in (".bin", ".json")} <= names
            and may_travel("%s/%s" % (_PATTERNS, n)) and not os.path.islink(os.path.join(d, n))]


def files_of(home):
    """The files of the title's folder that travel, relative with "/". None when the person made nothing here."""
    folder = home.folder
    if not os.path.isdir(folder):
        return []
    lights = os.path.join(folder, _LIGHTS)
    if not staged_modes.staged(home.mod, home.label):
        return ([_LIGHTS] if os.path.isfile(lights) and os.path.getsize(lights) else []) + _patterns(folder)
    out = _patterns(folder)
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        if os.path.islink(p):
            continue
        if os.path.isfile(p):
            if not may_travel(n) or (n == _TITLE_CFG and _untouched(home, n)) or (
                    n.endswith((".so", ".dll")) and _stale_object(folder, n)):
                continue
            out.append(n)
        elif os.path.isfile(os.path.join(p, _VIDEO_DOC)):
            for d, dirs, names in os.walk(p):
                dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
                for f in sorted(names):
                    rel = os.path.relpath(os.path.join(d, f), folder).replace("\\", "/")
                    if may_travel(rel) and not os.path.islink(os.path.join(d, f)):
                        out.append(rel)
    return out


def digests(home):
    """``[[rel, size, md5]]`` of what travels: what a team compares to see a change."""
    out = []
    for rel in files_of(home):
        p = _path(home.folder, rel)
        out.append([rel, os.path.getsize(p) if os.path.isfile(p) else 0, _md5(p)])
    return out


def record_of(home, empty=False):
    """What a pack or share says of the title's modes beside the files themselves, or None with nothing to carry
    (unless *empty*: a team is told that the modes are gone)."""
    from .hidden_data import tidy
    folder = home.folder
    files = []
    for rel in files_of(home):
        p = _path(folder, rel)
        tidy(p)                                         # the app's own copy: no hidden personal data in a picture or clip
        try:
            st = os.stat(p)
        except OSError:
            continue
        files.append({"path": rel, "md5": _md5(p), "size": st.st_size, "mtime": round(st.st_mtime, 3)})
    if not files and not empty:
        return None
    here = {f["path"] for f in files}
    modes = [(f, n) for f, n in staged_modes.staged(home.mod, home.label) if f in here]
    return {"cap": home.cap, "label": home.label, "game": home.game, "title": home.name, "files": files,
            "names": [n for _f, n in modes]}


def groups_of(home):
    """The folders the person sorted the title's modes into (PAD-2264); a pack takes them along, a team does not."""
    return mode_groups.load(home.folder) if os.path.isdir(home.folder) else []


def unknown_title(mfr):
    """The line for a project whose title can't be told, or "" when no title of the maker has a mode to miss."""
    mod = staged_modes.module(staged_modes.capability(mfr))
    try:
        if not any(staged_modes.staged(mod, t["label"]) for t in mod.titles()):
            return ""
    except Exception:                                   # noqa: BLE001
        return ""
    return ("PAD can't tell which game this project is, so its modes were left out. Pick the game's card or update "
            "on the Extract tab and try again.")


def copy_out(home, rec, dest):
    """The record's files into *dest* (a share's or export's folder), only the ones that differ there. Returns their
    paths relative to *dest*."""
    out = []
    for f in rec["files"]:
        src, to = _path(home.folder, f["path"]), _path(dest, f["path"])
        if not (os.path.isfile(to) and os.path.getsize(to) == f["size"] and _md5(to) == f["md5"]):
            _copy(src, to, f["mtime"])
        out.append(f["path"])
    return out


def words(rec):
    """"3 modes" / "light shows" for a line about what came."""
    n = len(rec.get("names") or ())
    return "%d mode%s" % (n, "" if n == 1 else "s") if n else "light shows"


# ---- putting them into this PC's folder ----------------------------------------------------
def home_for(mfr, project, rec, source=""):
    """The :class:`Home` a record's modes go into. Raises :class:`TitleModesError` for modes of another maker or game,
    or a project whose title can't be told."""
    title = str(rec.get("title") or rec.get("label") or "another game")
    cap = staged_modes.capability(mfr) if mfr is not None else ""
    if not cap or cap != rec.get("cap"):
        raise TitleModesError("The modes are for %s, which is another maker's game, so they were left out." % title)
    home = title_of(mfr, project, source)
    if home is None:
        raise TitleModesError("PAD can't tell which game this project is, so the modes for %s were left out. Pick "
                              "the game's card or update on the Extract tab and import again." % title)
    if home.label != rec.get("label") and (not home.game or home.game != rec.get("game")):
        raise TitleModesError("The modes are for %s and this project is %s, so they were left out."
                              % (title, home.name))
    return home


def _incoming(rec, src):
    """``{rel: (path, md5, mtime)}`` of the record's files that are really in *src* and may go in."""
    out = {}
    listed = [f for f in rec.get("files") or () if isinstance(f, dict) and may_travel(f.get("path"))]
    video = {f["path"].split("/", 1)[0] for f in listed if f["path"].endswith("/" + _VIDEO_DOC)}
    for f in listed:
        rel = f["path"]
        if "/" in rel and rel.split("/", 1)[0] not in video:
            continue
        p = _path(src, rel)
        if not os.path.isfile(p) or os.path.islink(p):
            continue
        if rel.endswith((".so", ".dll")):
            with open(p, "rb") as fh:
                if fh.read(4) != b"\x7fELF":
                    continue
        mtime = f.get("mtime")
        out[rel] = (p, _md5(p), mtime if isinstance(mtime, (int, float)) and 0 < mtime < 1 << 33 else None)
    return out


def _clashing(home, incoming, known):
    folder, out = home.folder, []
    for rel, (_p, md5, _t) in incoming.items():
        here = _md5(_path(folder, rel))
        if here is None or here == md5 or here == (known or {}).get(rel):
            continue
        if "/" not in rel and _untouched(home, rel):
            continue
        out.append(rel)
    return sorted(out)


def clashes(home, rec, src, known=None):
    """The files of *src* this PC has its own, different version of. *known*: ``{rel: md5}`` an earlier import or
    share put here; a file still as it came is not the person's."""
    return _clashing(home, _incoming(rec, src), known)


def clash_words(home, rels, limit=8):
    """The clashing files as the person knows them: a mode by its name."""
    out = []
    for rel in rels:
        if rel.endswith(_MODE_EXTS):
            out.append(str(_read_cfg(home, _path(home.folder, rel)).get("name") or rel.rsplit(".", 1)[0]))
        elif rel == _TITLE_CFG:
            out.append("settings for all modes (title.cfg)")
        elif rel == _LIGHTS:
            out.append("light shows")
        elif rel.startswith(_PATTERNS + "/"):
            out.append("the light pattern \"%s\"" % os.path.splitext(rel.split("/", 1)[1])[0])
        else:
            out.append(rel)
    out = list(dict.fromkeys(out))
    return out[:limit] + (["and %d more" % (len(out) - limit)] if len(out) > limit else [])


def _names(home, holder, path, rels):
    """The files among *rels* that belong to the mode file *holder* (at *path*): named in it, or its code, video mode,
    blocks and notes."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read().lower()
    except OSError:
        return set()
    cfg = _read_cfg(home, path)
    stems = {s.lower() for s in (cfg.get("code"), cfg.get("video_mode")) if isinstance(s, str) and s}
    if holder != _TITLE_CFG:
        stems.add(holder.rsplit(".", 1)[0].lower())
    out = set()
    for rel in rels:
        top = rel.split("/", 1)[0].lower()
        if rel == holder or rel.endswith(_MODE_EXTS):
            continue
        if "/" in rel:
            if top in stems:
                out.add(rel)
        elif any(top.startswith(s + ".") for s in stems) or re.search(
                r"(?<![\w.-])%s(?![\w-]|\.\w)" % re.escape(top), text):
            out.add(rel)
    return out


def _copy(src, dest, mtime=None):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".padnew.tmp"
    try:
        shutil.copyfile(src, tmp)
        if mtime:
            os.utime(tmp, (mtime, mtime))
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _keep_mine(home, incoming, clash):
    """What stays out when the person keeps their own: the clashing files, every mode that is or uses one, and the
    files only those modes use."""
    out = set(clash)
    holders = [r for r in incoming if "/" not in r and (r.endswith(_MODE_EXTS) or r == _TITLE_CFG)]
    uses = {h: _names(home, h, incoming[h][0], incoming) for h in holders}
    dropped = {h for h in holders if h in out or uses[h] & out}
    out |= dropped
    wanted = set().union(*[uses[h] for h in holders if h not in dropped])
    for h in dropped:
        out |= uses[h] - wanted
    return out


def put(home, rec, src, replace=False, known=None, backup="", prune=False, groups=None):
    """Put the record's files (in the folder *src*) into the title's folder. A file the person has their own version of
    stays theirs, and the mode it belongs to stays out, unless *replace*; every file written over or taken away is
    copied to *backup* first. *known* as in :func:`clashes`; *prune* also takes away what an earlier share brought,
    still as it came, that this one no longer has. Returns ``{"written", "same", "kept", "left_out", "removed",
    "backup", "known", "notes", "names"}``."""
    known = dict(known or {})
    incoming = _incoming(rec, src)
    res = {"written": [], "same": [], "kept": [], "left_out": [], "removed": [], "backup": "", "known": {},
           "notes": [], "names": []}
    listed = len(rec.get("files") or ())
    if listed > len(incoming):
        res["notes"].append("%d file(s) of the modes could not come in." % (listed - len(incoming)))
    if not incoming and not (prune and known):
        return res
    folder = home.mod.title_dir(home.label)             # made with the title's own starter files the first time
    only_examples = not staged_modes.staged(home.mod, home.label)
    if home.label != rec.get("label"):
        res["notes"].append("The modes were made on %s and this project is %s: check them there."
                            % (rec.get("title") or rec.get("label"), home.name))
    clash = _clashing(home, incoming, known)
    out = set()
    if clash and not replace:
        out = _keep_mine(home, incoming, clash)
        res["kept"] = clash
        res["left_out"] = sorted(r for r in out if r not in clash and r.endswith(_MODE_EXTS))
    if home.label != rec.get("label"):                  # built against the other version: this PC builds it again
        out |= {r for r in incoming if r.endswith((".so", ".dll"))
                and any(os.path.splitext(r)[0] + e in incoming for e in _BUILT_FROM)}

    def save(rel):
        p = _path(folder, rel)
        if backup and os.path.isfile(p):
            to = _path(backup, rel)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copy2(p, to)
            res["backup"] = backup

    def drop(rel):
        os.remove(_path(folder, rel))
        d = os.path.dirname(_path(folder, rel))
        while os.path.normcase(d) != os.path.normcase(folder) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)

    # the starter examples go to the machine with everything else here, so they are not left beside someone's modes
    if only_examples and any(r.endswith(_MODE_EXTS) and r not in out for r in incoming):
        for n in sorted(os.listdir(folder)):
            if n.endswith(_MODE_EXTS) and n not in incoming and _untouched(home, n):
                drop(n)
    # the modes last, so a stop half way leaves none without its files
    for rel in sorted(incoming, key=lambda r: (r.endswith(_MODE_EXTS), r)):
        if rel in out:
            continue
        path, md5, mtime = incoming[rel]
        dest = _path(folder, rel)
        here = _md5(dest)
        if here == md5:
            res["same"].append(rel)
        else:
            if here is not None and not ("/" not in rel and _untouched(home, rel)):
                save(rel)
            _copy(path, dest, mtime)
            res["written"].append(rel)
        res["known"][rel] = md5
    if prune:
        gone = [r for r in sorted(known) if may_travel(r) and r not in incoming and _md5(_path(folder, r)) == known[r]]
        stay = [n for n in sorted(os.listdir(folder))
                if (n.endswith(_MODE_EXTS) or n == _TITLE_CFG) and n not in gone]
        used = set().union(*[_names(home, n, os.path.join(folder, n), gone) for n in stay])
        for rel in gone:
            if rel in used:                             # a mode still here plays it
                res["known"][rel] = known[rel]
                continue
            save(rel)
            drop(rel)
            res["removed"].append(rel)
    if groups:
        mine = {n for n in incoming if n.endswith(_MODE_EXTS) and n not in out}
        _groups_in(folder, groups, mine)
    res["names"] = [str(_read_cfg(home, _path(folder, r)).get("name") or r.rsplit(".", 1)[0])
                    for r in sorted(incoming) if r.endswith(_MODE_EXTS) and r not in out]
    return res


def _groups_in(folder, groups, files):
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pad_groups_") as tmp:
        mode_groups.save(tmp, mode_groups.clean(groups))
        mode_groups.carry(tmp, folder, {m: m for g in mode_groups.load(tmp) for m in g["modes"] if m in files})


def result_lines(rec, res):
    """What :func:`put` did, as lines for the person."""
    lines = []
    if res["names"]:
        shown = ", ".join(res["names"][:6]) + (" and %d more" % (len(res["names"]) - 6) if len(res["names"]) > 6 else "")
        lines.append("Modes: %d in the Modes tab now (%s)." % (len(res["names"]), shown))
    elif res["written"] or res["same"]:
        lines.append("The light shows came in.")
    if res["kept"]:
        n = len(res["kept"]) + len(res["left_out"])
        lines.append("Your own version was kept, so %d file(s) of the modes stayed out: %s."
                     % (n, ", ".join((res["kept"] + res["left_out"])[:6]) + (" and more" if n > 6 else "")))
    if res["removed"]:
        lines.append("%d mode file(s) no longer shared were taken out." % len(res["removed"]))
    if res["backup"]:
        lines.append("A copy of what was replaced is in %s." % res["backup"])
    return lines + list(res["notes"])
