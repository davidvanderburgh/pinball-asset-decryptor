"""The project time machine (PAD-2343): a project goes back, whole, to how it was at an earlier moment.

``<project>/.timemachine/`` holds *points* (``points/<stamp>.json``: what the project was made of) and *pieces*
(``pieces/<aa>/<md5>-<size>``: the bytes, each once however many points use them).  A project is gigabytes of extracted
card and a few changes, so a point only says what is NOT simply the extraction:

* ``files``    every other file of the project ``{rel: [md5, size]}``: the sidecars, the modes, the edited files;
* ``picked``   extracted files a Replace tab's pick covers: made again from the pick at the Write, so no bytes;
* ``gone``     extracted files that were deleted;
* ``outside``  the user's own files the project names elsewhere on the disk ``{path: [md5, size]}``;
* ``roots``    folders outside the project that belong to it (a title's modes in the settings folder);
* ``baseline`` the extract's list of files, itself a piece.

Whether the bytes are kept is whether the piece is there.  Going back (:func:`go_back`) keeps the state it leaves as a
point first, readies every file beside its place, then swaps them in; the files taken out wait in the journal's folder
until all is done, so a failure or a crash (:func:`recover`) puts every one of them back.

No user interface and no maker's knowledge in here.
"""
import hashlib
import json
import os
import re
import shutil
import threading
import time

from . import checksums, hashcache, project_file, staged_changes, staged_originals
from .atomic_file import write_json_atomic

DIR = ".timemachine"
RESTORED_DIR = checksums.RESTORED_FILES_DIR
FORMAT = 1
GB = 1024 ** 3
LIMITS_GB = (1, 2, 5, 10, 20)
DEFAULT_LIMIT_GB = 5
#: a file over this is only kept while there is room for it; everything smaller always is
BIG = 64 * 1024 * 1024
#: what a big file must leave free on the disk, and what any copy must
KEEP_FREE, LEAST_FREE = 5 * GB, 512 * 1024 * 1024
DAY = 86400.0
#: the state left by going back is never removed for room while it is younger than this
SAFE_DAYS = 7

# The project folder's own things a point leaves out: builds, logs, what the app makes again by itself, and the
# records of what was done (card builds, the history, a team's sync), which going back does not undo.
_SKIP_ROOT = frozenset({"build", "logs", "Backups", ".write_cache", ".hydrate", "card_files", staged_originals.ORIG_DIR,
                        ".orig.prev", DIR, checksums.TEAM_FILES_DIR}) | checksums.VCS_DIRS
_SKIP_ANYWHERE = frozenset({"__pycache__", ".runtime"})
_SKIP_FILES = frozenset({".history.log", ".hashcache.json", ".probecache.json", ".zipcrc.json", ".picsearch.npz", ".soundsearch.npz", ".film_draft.json",
                         ".team_sync.json",
                         ".pad-lineage.json", "desktop.ini", "Thumbs.db", ".DS_Store", checksums.CHECKSUMS_FILE,
                         checksums.VOICE_PRINTS})
_SKIP_EXTS = frozenset({".img", ".raw", ".iso", ".vhd", ".vhdx", ".sdcard", ".dd", ".part", ".tmp", ".stage"})
_TEXT_EXTS = frozenset({".json", ".tsv", ".txt", ".csv", ".cfg", ".ini", ".mode"})
_ANCHOR = ".pinproj"
_ORIG = staged_originals.ORIG_DIR + "/"

_LOCK = threading.RLock()


class TimeMachineError(Exception):
    """Plain words for the user."""


class Cancelled(TimeMachineError):
    pass


class Busy(TimeMachineError):
    """The project was being written meanwhile: no point this time."""


# ------------------------------------------------------------------------------------------------ the store

def store_dir(project):
    return os.path.join(project, DIR)


def _points_dir(project):
    return os.path.join(project, DIR, "points")


def piece_path(project, md5, size):
    return os.path.join(project, DIR, "pieces", md5[:2], "%s-%d" % (md5, size))


def has_piece(project, ent):
    return os.path.isfile(piece_path(project, ent[0], ent[1]))


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def limit_gb(project):
    """How much the copies of *project* may take, in GB; 0 is off."""
    got = (_read_json(os.path.join(store_dir(project), "settings.json"), {}) or {}).get("limit_gb")
    return got if got == 0 or got in LIMITS_GB else DEFAULT_LIMIT_GB


def set_limit_gb(project, gb):
    """Set the limit.  0 turns the time machine off and deletes what it kept."""
    if gb != 0 and gb not in LIMITS_GB:
        raise ValueError(gb)
    with _LOCK:
        if gb == 0:
            for name in ("points", "pieces"):
                shutil.rmtree(os.path.join(store_dir(project), name), ignore_errors=True)
        os.makedirs(store_dir(project), exist_ok=True)
        write_json_atomic(os.path.join(store_dir(project), "settings.json"), {"limit_gb": gb})
        if gb:
            prune(project)


_POINTS = {}            # {path: (mtime_ns, size, point)}


def points(project):
    """Every point of *project*, newest first.  Read-only: shared between callers."""
    folder = _points_dir(project)
    out = []
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        return out
    seen = set()
    for n in names:
        path = os.path.join(folder, n)
        seen.add(path)
        try:
            st = os.stat(path)
        except OSError:
            continue
        got = _POINTS.get(path)
        if got is None or got[:2] != (st.st_mtime_ns, st.st_size):
            data = _read_json(path)
            if not isinstance(data, dict) or data.get("format") != FORMAT:
                continue
            data["id"] = n[:-5]
            got = _POINTS[path] = (st.st_mtime_ns, st.st_size, data)
        out.append(got[2])
    for path in [p for p in _POINTS if os.path.dirname(p) == folder and p not in seen]:
        _POINTS.pop(path, None)
    out.sort(key=lambda p: (p["time"], p["id"]), reverse=True)
    return out


def point(project, pid):
    return next((p for p in points(project) if p["id"] == pid), None)


def _write_point(project, data):
    data = {k: v for k, v in data.items() if k != "id"}
    folder = _points_dir(project)
    os.makedirs(folder, exist_ok=True)
    stem = pid = time.strftime("%Y%m%d-%H%M%S", time.localtime(data["time"]))
    n = 1
    while os.path.exists(os.path.join(folder, pid + ".json")):
        n += 1
        pid = "%s-%03d" % (stem, n)
    write_json_atomic(os.path.join(folder, pid + ".json"), data)
    return point(project, pid)


def _rewrite_point(project, p, **changes):
    data = {k: v for k, v in p.items() if k != "id"}
    data.update(changes)
    write_json_atomic(os.path.join(_points_dir(project), p["id"] + ".json"), data)
    return point(project, p["id"])


def mark(project, pid, why):
    """Say *why* on the point *pid* ("Built x.raw"): the card came from that state."""
    with _LOCK:
        p = point(project, pid)
        if p is None:
            return None
        return _rewrite_point(project, p, marks=p.get("marks", []) + [{"time": time.time(), "why": why}])


def keep_files(project, rels, cancel=None):
    """Copies of the project's files *rels* as they are now: something is about to write over them."""
    with _LOCK:
        for rel in rels:
            path = _abs(project, rel)
            if os.path.isfile(path):
                ent = [_md5(path, cancel), os.path.getsize(path)]
                if not has_piece(project, ent):
                    _store(project, path, ent, cancel)


def _entries(p):
    """Every ``[md5, size]`` the point *p* wants kept."""
    yield p["baseline"]
    yield from p["files"].values()
    yield from p["outside"].values()
    for r in p["roots"].values():
        yield from r["files"].values()


def _refs(p):
    return {(e[0], e[1]) for e in _entries(p)}


def _pieces(project):
    """``{(md5, size): path}`` of the pieces on disk."""
    out = {}
    root = os.path.join(store_dir(project), "pieces")
    for folder, _d, names in os.walk(root):
        for n in names:
            md5, _, size = n.partition("-")
            if size.isdigit():
                out[(md5, int(size))] = os.path.join(folder, n)
    return out


def usage(project):
    """The bytes the copies of *project* take."""
    total = sum(size for _m, size in _pieces(project))
    try:
        with os.scandir(_points_dir(project)) as it:
            total += sum(e.stat().st_size for e in it)
    except OSError:
        pass
    return total


def _free(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


def _md5(path, cancel=None):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                return h.hexdigest()
            if cancel and cancel():
                raise Cancelled("Canceled.")
            h.update(block)


def _copy(src, dst, cancel=None):
    """Copy the bytes of *src* (never its time) to *dst*; their ``(md5, size)``."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    h, size = hashlib.md5(), 0
    with open(src, "rb") as f, open(dst, "wb") as g:
        while True:
            block = f.read(1 << 20)
            if not block:
                return h.hexdigest(), size
            if cancel and cancel():
                raise Cancelled("Canceled.")
            h.update(block)
            size += len(block)
            g.write(block)


def _store(project, src, ent, cancel=None):
    """Keep *src* as the piece *ent*; ``False`` when its bytes are no longer those."""
    dst = piece_path(project, ent[0], ent[1])
    if os.path.isfile(dst):
        return True
    tmp = dst + ".tmp"
    try:
        if _copy(src, tmp, cancel) != (ent[0], ent[1]):
            return False
        os.replace(tmp, dst)
        return True
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------------------------------------ what is there

def _skipped(rel):
    """Whether the project file *rel* is one a point leaves out."""
    parts = rel.split("/")
    if len(parts) > 1 and parts[0] in _SKIP_ROOT:
        return True
    if any(p in _SKIP_ANYWHERE for p in parts[:-1]):
        return True
    return parts[-1] in _SKIP_FILES or parts[-1].endswith(".prev.json")


def _walk(root, project=False, skip_dirs=(), keep=()):
    """``{rel: stat}`` of the files under *root*.  *project*: leave out what a point does (*skip_dirs*: also these
    root-relative folders; *keep*: rels of the extract, never left out for their type)."""
    out = {}
    stack = [("", root)]
    while stack:
        prefix, folder = stack.pop()
        try:
            it = os.scandir(folder)
        except FileNotFoundError:
            continue
        with it:
            for e in it:
                rel = prefix + e.name
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir():
                        if e.name in _SKIP_ANYWHERE or e.name.startswith(".padswap"):
                            continue
                        if project:
                            if not prefix and e.name in _SKIP_ROOT or rel in skip_dirs:
                                continue
                            if checksums.is_other_extract(e.path):
                                continue
                        stack.append((rel + "/", e.path))
                        continue
                    if e.name in _SKIP_FILES:
                        continue
                    if rel not in keep and os.path.splitext(e.name)[1].lower() in _SKIP_EXTS:
                        continue
                    out[rel] = os.stat(e.path)          # e.stat() lags behind on Windows
                except FileNotFoundError:
                    continue
    return out


def _abs(root, rel):
    return os.path.join(root, *rel.split("/"))


def _build_dirs(project):
    from .project_vcs import _build_dirs as dirs
    try:
        return frozenset(dirs(project))
    except Exception:                                   # noqa: BLE001 - an unreadable anchor has no build folder
        return frozenset()


class _Stats:
    """What is known of each file by its size and time, so only what moved is read again."""

    def __init__(self, project):
        self.path = os.path.join(store_dir(project), "last.json")
        got = _read_json(self.path, {})
        self.old = got if isinstance(got, dict) else {}
        self.hashes = hashcache.load(project)
        self.new = {}

    def known(self, key, st, rel=None):
        for ent in (self.old.get(key), self.hashes.get(rel) if rel else None):
            if isinstance(ent, list) and len(ent) == 3 and ent[0] == st.st_size and ent[1] == st.st_mtime_ns:
                return ent[2]
        return None

    def note(self, key, size, mtime_ns, md5):
        self.new[key] = [size, mtime_ns, md5]

    def save(self):
        if self.new != self.old:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            write_json_atomic(self.path, self.new)
            self.old = self.new


def _hash_all(stats, wanted, cancel, progress=None):
    """``{key: (md5, size)}`` for *wanted* ``[(key, path, stat, rel or None)]``; a file gone meanwhile is left out."""
    out, todo = {}, []
    for key, path, st, rel in wanted:
        md5 = stats.known(key, st, rel)
        if md5 is None:
            todo.append((key, path))
        else:
            out[key] = (md5, st.st_size)
            stats.note(key, st.st_size, st.st_mtime_ns, md5)
    done = 0
    for (key, _p), got in zip(todo, checksums.hash_files([p for _k, p in todo], cancel=cancel, threads=4)):
        done += 1
        if progress and done % 50 == 0:
            progress(done, len(todo))
        if isinstance(got, FileNotFoundError):
            continue
        if isinstance(got, OSError):
            raise Busy("%s could not be read: %s" % (key, got))
        size, mtime_ns, md5 = got
        out[key] = (md5, size)
        stats.note(key, size, mtime_ns, md5)
    if cancel and cancel():
        raise Cancelled("Canceled.")
    return out


_NAMED = {}             # {md5 of a text file: [the absolute paths written in it]}


def _strings(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str):
        yield obj


def _named_paths(path, md5):
    """The absolute paths written in the text file *path*, as they are written."""
    got = _NAMED.get(md5)
    if got is None:
        got = []
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if path.lower().endswith(".tsv") or not text.lstrip().startswith(("{", "[")):
                from .project_bundle import _ABS_PATH
                got = [m.group(0).rstrip() for m in _ABS_PATH.finditer(text)]
            else:
                got = [s for s in _strings(json.loads(text)) if "\n" not in s and os.path.isabs(s)]
        except (OSError, ValueError):
            pass
        if len(_NAMED) > 4000:
            _NAMED.clear()
        got = _NAMED[md5] = list(dict.fromkeys(got))
    return got


def _outside_paths(project, files, folders):
    """The user's own files that the text files in *files* ``{rel: (md5, size)}`` name, outside *folders*."""
    from .project_bundle import CARD_EXTS, OUTSIDE_EXTS, _is_media
    inside = tuple(os.path.normcase(os.path.abspath(f)) + os.sep for f in folders)
    out = {}
    for rel, (md5, size) in files.items():
        if rel == _ANCHOR or size > 16 * 1024 * 1024 or os.path.splitext(rel)[1].lower() not in _TEXT_EXTS:
            continue
        for s in _named_paths(_abs(project, rel), md5):
            ext = os.path.splitext(s)[1].lower()
            if ext in CARD_EXTS or not (ext in OUTSIDE_EXTS or _is_media(s)):
                continue
            if s not in out and not os.path.normcase(os.path.abspath(s)).startswith(inside) and os.path.isfile(s):
                out[s] = True
    return list(out)


def _picked_rels(project):
    data = staged_changes.load(project)
    out = set()
    for kind in ("audio", "video", "image"):
        picks = data.get(kind)
        if isinstance(picks, dict):
            out |= {str(r).replace("\\", "/") for r in picks}
    return out


class _Now:
    """The project as it is on the disk: the same fields a point has, and where every file is."""

    def __init__(self, project, roots, cancel=None, progress=None):
        from .extract_feed import active_feed
        if active_feed(project) is not None:
            raise Busy("The card is still being extracted.")
        self.base_path = os.path.join(project, checksums.CHECKSUMS_FILE)
        if not os.path.isfile(self.base_path):
            raise Busy("The project has not been extracted yet.")
        if (_read_json(os.path.join(project, _ANCHOR), {}) or {}).get("archived"):
            raise Busy("The project is archived.")
        self.project, self.stats = project, _Stats(project)
        self.base = checksums.parse_baseline(self.base_path)
        base_st = os.stat(self.base_path)
        walked = _walk(project, True, _build_dirs(project), self.base)
        wanted = [(rel, _abs(project, rel), st, rel) for rel, st in walked.items()]
        wanted.append((checksums.CHECKSUMS_FILE, self.base_path, base_st, None))
        for key, root in roots.items():
            wanted += [("<%s>/%s" % (key, rel), _abs(root, rel), st, None) for rel, st in _walk(root).items()]
        got = _hash_all(self.stats, wanted, cancel, progress)
        if checksums.CHECKSUMS_FILE not in got:
            raise Busy("The project has not been extracted yet.")
        self.baseline = list(got.pop(checksums.CHECKSUMS_FILE))
        self.roots = {key: {"path": root, "files": {}} for key, root in roots.items()}
        self.all = {}                       # every walked file of the project
        for key, ent in got.items():
            if key.startswith("<"):
                name, _, rel = key[1:].partition(">/")
                self.roots[name]["files"][rel] = list(ent)
            else:
                self.all[key] = ent
        covered = _picked_rels(project)
        self.files, self.picked = {}, {}
        for rel, ent in self.all.items():
            if self.base.get(rel) == ent[0]:
                continue
            if rel in self.base and rel in covered:
                self.picked[rel] = list(ent)
            else:
                self.files[rel] = list(ent)
        self.gone = sorted(r for r in self.base if r not in self.all and not _skipped(r)
                           and not os.path.isfile(_abs(project, r)))
        self.outside = {}
        names = _outside_paths(project, self.files, [project] + list(roots.values()))
        for key, root in roots.items():
            names += [p for p in _outside_paths(root, self.roots[key]["files"], [project] + list(roots.values()))
                      if p not in names]
        wanted = []
        for p in names:
            try:
                wanted.append((p, p, os.stat(p), None))
            except OSError:
                continue
        self.outside = {p: list(e) for p, e in _hash_all(self.stats, wanted, cancel, progress).items()}

    def state(self):
        return {"baseline": self.baseline, "files": self.files, "picked": self.picked, "gone": self.gone,
                "outside": self.outside, "roots": self.roots}

    def where(self):
        """``[(entry, path)]`` of everything a point of this state keeps."""
        yield self.baseline, self.base_path
        for rel, e in self.files.items():
            yield e, _abs(self.project, rel)
        for r in self.roots.values():
            for rel, e in r["files"].items():
                yield e, _abs(r["path"], rel)
        for p, e in self.outside.items():
            yield e, p


def _same(a, b):
    """Whether two states are the same project.  What the picks were staged to is left out: the Write makes it again."""
    return (all(a[k] == b[k] for k in ("baseline", "files", "gone", "outside"))
            and {k: r["files"] for k, r in a["roots"].items()} == {k: r["files"] for k, r in b["roots"].items()})


# ------------------------------------------------------------------------------------------------ making a point

def take(project, why="", roots=None, *, cancel=None, now=None, safety=False, mark=False, progress=None):
    """Keep how *project* is now.  Returns the point, or ``None`` when nothing changed since the newest one (or the
    time machine is off).  *why*: words for the list ("Built x.raw"); *mark*: put them on the newest point when
    nothing changed.  *roots*: ``{key: folder}`` that belong to the project but sit elsewhere.  *safety*: the state
    going back leaves: always kept, and always returned.  Raises :class:`Busy` when files were being written."""
    project = os.path.abspath(project)
    roots = {k: os.path.abspath(v) for k, v in (roots or {}).items()}
    limit = limit_gb(project)
    if not limit and not safety:
        return None
    when = now or time.time()
    with _LOCK:
        for attempt in range(3):
            state = _Now(project, roots, cancel, progress)
            newest = next(iter(points(project)), None)
            if newest is not None and _same(newest, state.state()):
                state.stats.save()
                if not (mark or safety):
                    return None
                marks = newest.get("marks", []) + ([{"time": when, "why": why}] if why else [])
                return _rewrite_point(project, newest, marks=marks, safety=bool(safety or newest.get("safety")))
            if _keep(project, state, limit or max(LIMITS_GB), cancel):
                break
        else:
            raise Busy("The project was being changed.")
        from .. import __version__
        out = _write_point(project, {"format": FORMAT, "time": when, "why": why, "app": __version__,
                                     "project": project, "safety": bool(safety), **state.state()})
        state.stats.save()
        prune(project, now=when)
        return point(project, out["id"]) or out


def _keep(project, state, limit, cancel):
    """Copy what *state* needs and the store lacks, small files first.  ``False``: a file changed under it."""
    todo = {}
    for ent, path in state.where():
        if not has_piece(project, ent):
            todo.setdefault((ent[0], ent[1]), path)
    big = sum(s for _m, s in {(e[0], e[1]) for e, _p in state.where() if e[1] > BIG and has_piece(project, e)})
    for (md5, size), path in sorted(todo.items(), key=lambda kv: kv[0][1]):
        free = _free(project)
        if size > BIG:
            # big files share half the limit, so they never push every older point out
            if big + size > limit * GB // 2 or free - size < KEEP_FREE:
                continue
            big += size
        elif free - size < LEAST_FREE:
            raise TimeMachineError("The disk is too full to keep a copy of the project.")
        try:
            if not _store(project, path, (md5, size), cancel):
                return False
        except FileNotFoundError:
            return False
        except OSError as e:
            raise Busy("%s could not be kept: %s" % (os.path.basename(path), e))
    return True


# ------------------------------------------------------------------------------------------------ making room

def _thinned(pts, now):
    """The points too many: every one of the last 2 days stays, then one a day for 30 days, then one a week.  A built
    one is the day's (or week's) pick before a later one, and every built one of the last 30 days stays."""
    drop, best = [], {}
    for i, p in enumerate(pts):
        age = now - p["time"]
        built = bool(p.get("why") or p.get("marks"))
        if i == 0 or age < 2 * DAY or (p.get("safety") and age < SAFE_DAYS * DAY):
            continue
        if age < 30 * DAY:
            if built:
                continue
            slot = time.strftime("%Y-%m-%d", time.localtime(p["time"]))
        else:
            slot = time.strftime("%G-%V", time.localtime(p["time"]))
        if slot not in best:
            best[slot] = p
        elif built and not (best[slot].get("why") or best[slot].get("marks")):
            drop.append(best[slot])
            best[slot] = p
        else:
            drop.append(p)
    return drop


def prune(project, cap=None, now=None, dry=False):
    """Remove the points there are too many of, then the oldest ones until the copies fit *cap* bytes (the project's
    limit).  The newest point and a young "before going back" one always stay.  Returns the points removed."""
    now = now or time.time()
    if cap is None:
        cap = (limit_gb(project) or max(LIMITS_GB)) * GB
    with _LOCK:
        pts = points(project)
        gone = _thinned(pts, now)
        left = [p for p in pts if p not in gone]
        pieces = _pieces(project)
        refs = {}
        for p in left:
            for r in _refs(p):
                refs[r] = refs.get(r, 0) + 1
        size = sum(r[1] for r in pieces if r in refs)
        for p in reversed(left[1:]):
            if size <= cap:
                break
            if p.get("safety") and now - p["time"] < SAFE_DAYS * DAY:
                continue
            gone.append(p)
            for r in _refs(p):
                refs[r] -= 1
                if not refs[r]:
                    del refs[r]
                    size -= r[1] if r in pieces else 0
        if not dry:
            for p in gone:
                _remove(os.path.join(_points_dir(project), p["id"] + ".json"))
            for r, path in pieces.items():
                if r not in refs:
                    _remove(path)
        return gone


def _remove(path):
    try:
        staged_originals._remove_patiently(path)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


# ------------------------------------------------------------------------------------------------ what changed

KINDS = ("sounds", "videos", "images", "text", "fonts", "scenes", "colours", "modes", "settings")
_STATE_FILES = frozenset({"scene_edits_built.json"})        # what the last Write baked: not a change of the user's


def _json_piece(project, ent):
    return _read_json(piece_path(project, *ent), None) if ent else None


def _sidecar_kinds():
    from . import project_reset
    out = {k: kind for kind, keys in project_reset._SIDECAR.items() for k in keys}
    try:
        out.update({k: "colours" for k in project_reset._colour_keys()})
    except Exception:                                   # noqa: BLE001
        pass
    return out


def _kind_of(rel):
    from . import project_reset
    if rel.startswith("modes/"):
        return "modes"
    if "scene" in rel.split("/")[-1].lower() and rel.lower().endswith(".json"):
        return "scenes"
    return project_reset.kind_of_rel(rel) or "settings"


def _keys_differ(a, b):
    """How many entries of two settings are not the same (1 for a plain value)."""
    if isinstance(a or b, dict) and isinstance(a or {}, dict) and isinstance(b or {}, dict):
        a, b = a or {}, b or {}
        return sum(1 for k in set(a) | set(b) if a.get(k) != b.get(k))
    return 1


def _lines(project, ent):
    try:
        with open(piece_path(project, *ent), encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except (OSError, TypeError):
        return []


def _stock_lines(project, rel):
    try:
        with open(staged_originals.pristine_path(project, _abs(project, rel)), encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


def _users_of(project, path, *states):
    """``{(kind, entry)}`` of the picks in *states* that use the user's own file *path*."""
    want, kinds, out = os.path.normcase(os.path.normpath(path)), _sidecar_kinds(), set()

    def names(v):
        if isinstance(v, str):
            return bool(v) and os.path.normcase(os.path.normpath(v)) == want
        return any(map(names, v.values() if isinstance(v, dict) else v)) if isinstance(v, (dict, list)) else False
    for st in states:
        side = _json_piece(project, st["files"].get(staged_changes.SIDE_CAR)) or {}
        for key, val in side.items():
            if isinstance(val, dict) and kinds.get(key, "settings") != "settings":
                out |= {(kinds[key], k) for k, v in val.items() if names(v)}
    return out


def changes(project, a, b):
    """``{kind: how many}`` things that differ between the points (or states) *a* and *b*, only the kinds that do."""
    units = {}

    def add(kind, unit):
        units.setdefault(kind, set()).add(unit)

    extra = {}
    for rel in set(a["files"]) | set(b["files"]):
        ea, eb = a["files"].get(rel), b["files"].get(rel)
        if ea == eb or rel in _STATE_FILES:
            continue
        if rel == staged_changes.SIDE_CAR:
            da, db = _json_piece(project, ea) or {}, _json_piece(project, eb) or {}
            kinds = _sidecar_kinds()
            for key in set(da) | set(db):
                if (da.get(key) or None) == (db.get(key) or None) or key.endswith("_filter"):     # what a list shows
                    continue
                kind = kinds.get(key, "settings")
                va, vb = da.get(key), db.get(key)
                if isinstance(va or vb, dict) and kind != "settings":
                    va, vb = va or {}, vb or {}
                    if isinstance(va, dict) and isinstance(vb, dict):
                        for k in set(va) | set(vb):
                            if va.get(k) != vb.get(k):
                                add(kind, k)
                        continue
                add(kind, "*" + key)
        elif rel.startswith("text/") and rel.endswith(".tsv"):
            la, lb = (_lines(project, e) or _stock_lines(project, rel) for e in (ea, eb))
            n = len(set(lb) - set(la)) or len(set(la) - set(lb))
            extra["text"] = extra.get("text", 0) + n
        elif rel == _ANCHOR and not (ea and eb):
            continue                            # the first save of the project: its fields, not a change to it
        elif rel == _ANCHOR:
            da, db = _json_piece(project, ea) or {}, _json_piece(project, eb) or {}
            for key in set(da) | set(db):
                if (da.get(key) or None) != (db.get(key) or None) and key not in ("saved_with", "format"):
                    add("settings", key)
        elif rel.startswith("modes/"):
            parts = rel.split("/")
            add("modes", parts[1] if len(parts) > 2 else rel)
        else:
            kind = _kind_of(rel)
            va, vb = _json_piece(project, ea), _json_piece(project, eb)
            if kind == "scenes" and (va is not None or vb is not None):
                extra["scenes"] = extra.get("scenes", 0) + _keys_differ(va, vb)
            else:
                add(kind, rel)
    for rel in set(a["gone"]) ^ set(b["gone"]):
        add(_kind_of(rel), rel)
    if a["baseline"] != b["baseline"]:
        ba, bb = _baseline_of(project, a), _baseline_of(project, b)
        for rel in set(bb) - set(ba):
            add(_kind_of(rel), rel)
    for path in set(a["outside"]) & set(b["outside"]):
        if a["outside"][path] != b["outside"][path]:
            for kind, unit in _users_of(project, path, a, b) or [("settings", path)]:
                add(kind, unit)
    for key in set(a["roots"]) | set(b["roots"]):
        ra = a["roots"].get(key, {}).get("files", {})
        rb = b["roots"].get(key, {}).get("files", {})
        for rel in set(ra) | set(rb):
            if ra.get(rel) != rb.get(rel):
                add("modes", rel.split("/")[0].partition(".")[0])
    out = {k: len(v) for k, v in units.items()}
    for k, n in extra.items():
        out[k] = out.get(k, 0) + n
    return {k: out[k] for k in KINDS if out.get(k)}


_BASES = {}


def _baseline_of(project, p):
    """The baseline of the point *p*, ``{rel: md5}``; ``{}`` when its piece is missing."""
    md5 = p["baseline"][0]
    if md5 not in _BASES:
        try:
            got = checksums.parse_baseline(piece_path(project, *p["baseline"]))
        except OSError:
            return {}
        if len(_BASES) > 8:
            _BASES.clear()
        _BASES[md5] = got
    return _BASES[md5]


# ------------------------------------------------------------------------------------------------ going back

def _merged_baseline(then, now):
    """The baseline to have after going back: *then*, plus what a later extract added; ``None`` when the folder holds
    a different extract now."""
    if then == now:
        return then
    left = {}
    for md5 in now.values():
        left[md5] = left.get(md5, 0) + 1
    for md5 in then.values():
        if not left.get(md5):
            return None
        left[md5] -= 1
    out = dict(then)
    for rel, md5 in now.items():
        if left.get(md5) and (rel not in then or then[rel] != md5):
            if rel in out:
                return None
            left[md5] -= 1
            out[rel] = md5
    return out


OTHER_CARD = "A different card was extracted into this folder since."


def why_not(project, p, base=None):
    """Why the project can't go back to *p*, as far as a quick look can tell; ``""`` when it can."""
    then = _baseline_of(project, p)
    if not then:
        return "The copies of this point are missing."
    if base is None:
        base = checksums.read_baseline_any(project)
    return OTHER_CARD if _merged_baseline(then, base) is None else ""


class Plan:
    """What going back to a point does: ``puts`` ``{key: (entry, source path)}``, ``removes`` ``[key]``, ``need_card``
    (rels only the source card still has), ``missing`` ``[(name, why)]``, ``restored`` ``{the user's path: new path}``,
    ``changes`` ``{kind: how many}``.  A key is ``(root key or "", rel)``."""

    def __init__(self):
        self.puts, self.removes, self.need_card, self.missing = {}, [], [], []
        self.restored, self.changes, self.reason, self.roots = {}, {}, "", {}
        self.baseline = None

    @property
    def ok(self):
        return not self.missing and not self.reason


def plan(project, p, roots=None, *, cancel=None, state=None):
    """What :func:`go_back` to the point *p* would do.  Changes nothing."""
    project = os.path.abspath(project)
    roots = {k: os.path.abspath(v) for k, v in (roots or {}).items()}
    now = state or _Now(project, roots, cancel)
    out = Plan()
    out.roots = roots
    out.reason = why_not(project, p, now.base)
    if out.reason:
        return out
    out.changes = _changes_from_now(project, now, p)
    base = _merged_baseline(_baseline_of(project, p), now.base)
    out.baseline = base

    # where bytes can come from: the project itself, its stock snapshots, the pieces
    have = {}
    for rel, (md5, _s) in now.all.items():
        have.setdefault(md5, _abs(project, rel))
    orig = {}
    for rel in staged_originals.snapshot_rels(project):
        path = _abs(project, _ORIG + rel)
        md5 = now.stats.known(_ORIG + rel, os.stat(path)) or _md5(path, cancel)
        orig[rel] = md5
        have.setdefault(md5, path)

    def source(md5, size=None):
        if size is not None and has_piece(project, (md5, size)):
            return piece_path(project, md5, size)
        return have.get(md5)

    target = {}                                     # the project's files after, but for .orig
    gone = set(p["gone"])
    for rel, md5 in base.items():
        if rel in gone or _skipped(rel):
            continue
        cur = now.all.get(rel)
        if rel in p["files"]:
            continue
        want = p["picked"].get(rel)
        if want and cur and cur[0] == want[0]:
            target[rel] = cur
        elif cur and cur[0] == md5:
            target[rel] = cur
        elif source(md5):
            target[rel] = (md5, None)
            out.puts[("", rel)] = ((md5, None), source(md5))
        elif want and cur:
            target[rel] = cur                       # the pick is staged over it at the next Write
        elif now.base.get(rel) == md5:
            target[rel] = (md5, None)
            out.need_card.append(rel)
        else:
            out.missing.append((rel, "no copy of it is left"))
    for rel, ent in p["files"].items():
        target[rel] = tuple(ent)
        cur = now.all.get(rel)
        if cur and cur[0] == ent[0]:
            continue
        src = source(*ent)
        if src:
            out.puts[("", rel)] = (tuple(ent), src)
        else:
            out.missing.append((rel, "it was too big to keep a copy of"))
    for rel in now.all:
        if rel not in target:
            out.removes.append(("", rel))
    # the stock snapshots: one beside every extracted file that is not the extraction
    for rel, md5 in base.items():
        cur = target.get(rel)
        changed = cur and cur[0] != md5 or rel in gone and rel in now.all
        if changed and orig.get(rel) != md5 and source(md5):
            out.puts[("", _ORIG + rel)] = ((md5, None), source(md5))
    for rel in orig:
        cur = target.get(rel)
        if rel in base and cur and cur[0] == base[rel] or rel not in base:
            out.removes.append(("", _ORIG + rel))
    # the folders outside the project
    for key, r in p["roots"].items():
        if key not in now.roots:
            continue
        there = now.roots[key]["files"]
        for rel, ent in r["files"].items():
            if there.get(rel) == ent:
                continue
            if has_piece(project, ent):
                out.puts[(key, rel)] = (tuple(ent), piece_path(project, *ent))
            else:
                out.missing.append((rel, "it was too big to keep a copy of"))
        out.removes += [(key, rel) for rel in there if rel not in r["files"]]
    # the user's own files: a changed one comes back as a copy, never over theirs
    for path, ent in p["outside"].items():
        if now.outside.get(path) == ent:
            continue
        try:
            st = os.stat(path)
            if st.st_size == ent[1] and (now.stats.known(path, st) or _md5(path, cancel)) == ent[0]:
                continue
        except OSError:
            pass
        src = source(*ent)
        if not src:
            out.missing.append((os.path.basename(path), "it has changed or gone since, and was too big to keep a copy"))
            continue
        stem, ext = os.path.splitext(re.split(r"[\\/]", path)[-1])
        rel = "%s/%s%s" % (RESTORED_DIR, stem, ext)
        if (now.all.get(rel) or target.get(rel) or (ent[0],))[0] != ent[0] or ("", rel) in out.puts:
            rel = "%s/%s-%s%s" % (RESTORED_DIR, stem, ent[0][:6], ext)
        out.restored[path] = _abs(project, rel)
        if ("", rel) in out.removes:
            out.removes.remove(("", rel))
        elif rel not in now.all:
            out.puts[("", rel)] = (tuple(ent), src)
    return out


def _changes_from_now(project, now, p):
    """:func:`changes` between now and *p*; what is only in the project yet is read from there."""
    state = now.state()
    for rel in (staged_changes.SIDE_CAR, _ANCHOR):
        ent = now.files.get(rel)
        if ent and ent != p["files"].get(rel):
            _store(project, _abs(project, rel), ent)
    for rel, ent in now.files.items():
        if ent != p["files"].get(rel) and ent[1] <= 4 * 1024 * 1024 and rel.lower().endswith((".json", ".tsv")):
            _store(project, _abs(project, rel), ent)
    return changes(project, state, p)


def _variants(path):
    """*path* as it can be written: as is, with either slash; each also escaped as JSON does."""
    out = []
    for s in (path, path.replace("\\", "/"), path.replace("/", "\\")):
        for t in (json.dumps(s)[1:-1], json.dumps(s, ensure_ascii=False)[1:-1], s):
            if t not in out:
                out.append(t)
    return out


def _repoint(text, moved, old_root, new_root):
    """*text* with the paths in *moved* swapped, and *old_root* for *new_root*."""
    as_json = text.lstrip().startswith(("{", "["))

    def esc(s):
        return json.dumps(s, ensure_ascii=False)[1:-1] if as_json else s
    end = r'(?=["\t\r\n]|$)'
    for old, new in moved.items():
        for v in _variants(old):
            text = re.sub(re.escape(v) + end, lambda _m, n=esc(new): n, text)
    if os.path.normcase(old_root) != os.path.normcase(new_root):
        for v in _variants(old_root):
            text = re.sub(re.escape(v) + r'(?=["\\/\t\r\n]|$)', lambda _m, n=esc(new_root): n, text)
    return text


def go_back(project, p, roots=None, *, cancel=None, progress=None, label="", safety=True, now=None):
    """Make *project* what it was at the point *p*.  Returns ``(plan, the point of the state left)``.  Raises :class:`TimeMachineError` with the project as it was."""
    project = os.path.abspath(project)
    roots = {k: os.path.abspath(v) for k, v in (roots or {}).items()}
    say = progress or (lambda *_a: None)
    with _LOCK:
        recover(project)
        left = safety if isinstance(safety, dict) else None     # the caller kept it already
        if safety is True:
            say("Keeping how the project is now", 0, 0)
            left = take(project, label or "Before going back", roots, cancel=cancel, safety=True, now=now)
        state = _Now(project, roots, cancel)
        todo = plan(project, p, roots, cancel=cancel, state=state)
        if todo.reason:
            raise TimeMachineError(todo.reason)
        if todo.missing:
            name, why = todo.missing[0]
            raise TimeMachineError("%s can't be put back: %s." % (name, why))
        if todo.need_card:
            raise TimeMachineError("%d extracted file(s) have to be read from the source card again."
                                   % len(todo.need_card))
        need = sum(os.path.getsize(src) for _e, src in todo.puts.values())
        if _free(project) - need < LEAST_FREE:
            raise TimeMachineError("The disk is too full: going back needs %d MB free."
                                   % ((need + LEAST_FREE) // 2 ** 20 + 1))
        ops = _prepare(project, p, todo, roots, state, cancel, say)
        _swap(project, ops, say)
        _finish(project, ops, left, state)
        state.stats.save()
        return todo, left


def _swap_dir(root):
    return os.path.join(root, ".padswap")


def _journal(project):
    return os.path.join(store_dir(project), "pending.json")


def _prepare(project, p, todo, roots, state, cancel, say):
    """Every file to put in place, ready beside it, and the journal of what will move."""
    where = dict(roots)
    where[""] = project
    for key in where:
        shutil.rmtree(_swap_dir(where[key]) if key else os.path.join(store_dir(project), "swap"), ignore_errors=True)
    dirs = {key: (_swap_dir(root) if key else os.path.join(store_dir(project), "swap")) for key, root in where.items()}
    ops, puts = [], list(todo.puts.items())
    old_root = p["project"]
    moved_folder = os.path.normcase(old_root) != os.path.normcase(project)
    try:
        # the extract's own list goes in first, with its old time: every file put back must look newer than it
        if todo.baseline != state.base:
            ready = os.path.join(dirs[""], "new", "baseline")
            _write_baseline(ready, state.base_path, todo.baseline)
            ops.append({"dst": state.base_path, "new": ready})
        for i, ((key, rel), (ent, src)) in enumerate(puts):
            if cancel and cancel():
                raise Cancelled("Canceled.")
            say("Getting the files ready", i, len(puts))
            ready = os.path.join(dirs[key], "new", str(i))
            md5, size = _copy(src, ready, cancel)
            if md5 != ent[0] or (ent[1] is not None and size != ent[1]):
                raise TimeMachineError("The copy of %s is damaged. Nothing was changed." % rel)
            ops.append({"dst": _abs(where[key], rel), "new": ready})
        # the settings that name a file which has a new place now
        if todo.restored or moved_folder:
            by_dst = {o["dst"]: o for o in ops}
            texts = [("", r) for r in p["files"]] + [(k, r) for k in p["roots"] if k in where
                                                    for r in p["roots"][k]["files"]]
            for key, rel in texts:
                if os.path.splitext(rel)[1].lower() not in _TEXT_EXTS and rel != _ANCHOR:
                    continue
                dst = _abs(where[key], rel)
                op = by_dst.get(dst)
                try:
                    with open(op["new"] if op else dst, encoding="utf-8", newline="") as f:
                        text = f.read()
                except (OSError, UnicodeDecodeError):
                    continue
                fixed = _repoint(text, todo.restored, old_root, project)
                if fixed != text:
                    if op is None:
                        op = {"dst": dst, "new": os.path.join(dirs[key], "new", "t%d" % len(ops))}
                        os.makedirs(os.path.dirname(op["new"]), exist_ok=True)
                        ops.append(op)
                    with open(op["new"], "w", encoding="utf-8", newline="") as f:
                        f.write(fixed)
        ops += [{"dst": _abs(where[key], rel), "new": None} for key, rel in todo.removes]
        for i, o in enumerate(ops):
            o["had"] = os.path.lexists(o["dst"])
            key = next((k for k, r in roots.items() if o["dst"].startswith(r + os.sep)), "")
            o["old"] = os.path.join(dirs[key], "old", str(i))
        for d in set(dirs.values()):
            if any(o["old"].startswith(d + os.sep) for o in ops):
                os.makedirs(os.path.join(d, "old"), exist_ok=True)
        if cancel and cancel():
            raise Cancelled("Canceled.")
        write_json_atomic(_journal(project), {"ops": ops, "dirs": list(dirs.values())})
    except BaseException:
        for d in dirs.values():
            shutil.rmtree(d, ignore_errors=True)
        raise
    return ops


def _write_baseline(path, like, baseline):
    """*baseline* in the flavour the file *like* is in, with that file's time."""
    with open(like, encoding="utf-8", errors="replace") as f:
        first = next((ln for ln in f if ln.strip()), "")
    tabbed = checksums._MD5SUM_LINE.match(first.strip()) is None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for rel, md5 in sorted(baseline.items()):
            f.write("%s\t%s\n" % (rel, md5) if tabbed else "%s  ./%s\n" % (md5, rel))
    st = os.stat(like)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def _move(src, dst):
    """``os.replace``, given a moment when something is reading the file."""
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(wait)
    os.replace(src, dst)


def _swap(project, ops, say=lambda *_a: None):
    try:
        for i, o in enumerate(ops):
            if i % 20 == 0:
                say("Putting the files back", i, len(ops))
            if os.path.lexists(o["dst"]):
                _move(o["dst"], o["old"])
            if o["new"]:
                os.makedirs(os.path.dirname(o["dst"]), exist_ok=True)
                _move(o["new"], o["dst"])
                if os.path.basename(o["dst"]) == _ANCHOR:
                    project_file._set_hidden(o["dst"], True)
    except OSError as e:
        name = os.path.basename(o["dst"])
        if not recover(project):
            raise TimeMachineError("%s could not be changed (%s), and not every file could be put back. Close what is "
                                   "using the project and open it again." % (name, e.strerror or e))
        raise TimeMachineError("%s could not be changed: %s. The project is as it was." % (name, e.strerror or e))
    except BaseException:
        recover(project)
        raise


def recover(project):
    """Put back what a going back that never finished had moved.  ``True`` when all is well."""
    with _LOCK:
        path = _journal(project)
        data = _read_json(path)
        if not data:
            return True
        if data.get("done"):                            # it had finished, but for clearing up
            try:
                _clear(project, data)
            except OSError:
                return False
            return True
        ok = True
        for o in reversed(data["ops"]):
            try:
                if os.path.lexists(o["old"]):
                    os.makedirs(os.path.dirname(o["dst"]), exist_ok=True)
                    _move(o["old"], o["dst"])
                elif not o["had"] and not os.path.exists(o["new"]) and os.path.exists(o["dst"]):
                    staged_originals._remove_patiently(o["dst"])        # a file the project did not have
            except OSError:
                ok = False
        if ok:
            _clear(project, data)
        return ok


def unfinished(project):
    return os.path.isfile(_journal(project))


def _clear(project, data):
    # the journal goes last: while it is there, the folders it names are still to be cleared
    for old, piece in data.get("adopt", ()):
        if os.path.isfile(old) and not os.path.isfile(piece):
            os.makedirs(os.path.dirname(piece), exist_ok=True)
            shutil.move(old, piece + ".tmp")
            os.replace(piece + ".tmp", piece)
    for d in data["dirs"]:
        shutil.rmtree(d, ignore_errors=True)
    _remove(_journal(project))


def _finish(project, ops, left, state):
    """All is in place.  What was taken out and the store has no copy of (too big at the time) is kept now: it is
    already on the disk, and the state left must stay whole."""
    adopt = []
    if left:
        want = {}
        for rel, ent in state.files.items():
            want[_abs(project, rel)] = ent
        for r in state.roots.values():
            for rel, ent in r["files"].items():
                want[_abs(r["path"], rel)] = ent
        for o in ops:
            ent = want.get(o["dst"])
            if ent and not has_piece(project, ent) and os.path.isfile(o["old"]):
                adopt.append([o["old"], piece_path(project, *ent)])
    data = _read_json(_journal(project)) or {"ops": ops, "dirs": []}
    data.update(done=True, adopt=adopt)
    write_json_atomic(_journal(project), data)
    try:
        _clear(project, data)
    except OSError:
        pass                                            # still in the journal: recover() does it when next opened
    for folder in {os.path.dirname(o["dst"]) for o in ops if not o["new"]}:
        top = next((r["path"] for r in state.roots.values() if folder.startswith(r["path"] + os.sep)), project)
        if folder.startswith(top + os.sep):
            staged_originals._prune_empty_dirs(top, folder)
