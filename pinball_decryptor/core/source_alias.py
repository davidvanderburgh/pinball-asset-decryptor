"""Where a replacement file was copied or moved from, so its encodes are not done again (PAD-2022).

Each Write keeps what it made of every replacement (:class:`.video_slots.StagedCache`, the sounds',
the pictures', the random clips') under a recipe of the source file's path, size and modification
time.  Export replacement files ("Use the copies in this project") and Relink moved files point the
project at the same bytes under a new path, and the new path alone made every recipe new: "Making a
new export forces me to re-encode all the audio and video from scratch, which can take nearly 3
hours" (the modder who asked).

:func:`remember` notes, for each new path, the path it was copied or moved from and the new file's
size and modification time; :func:`origin` answers that first path for as long as the file still has
that size and time (an export copy keeps them: ``shutil.copystat``).  The recipes name
:func:`origin`'s path, so a copy is the file it was copied from.  A copy edited later has another
size or time, is its own file again, and is encoded, as any changed file is.  The size and time stay
in every recipe too, so a note can never pass one file off as another.

One small file for the PC (``%LOCALAPPDATA%\\pinball_decryptor\\source_aliases.json``,
``PAD_SOURCE_ALIASES`` overrides it): a project's caches are its own, and the note is about the
files, not a project.
"""

import json
import os
import threading

_LOCK = threading.Lock()
_MEMO = {"path": None, "stamp": None, "data": {}}

#: a note whose file is gone is dropped when the file is next written, past this many notes
_TIDY_PAST = 2000


def store_path():
    override = os.environ.get("PAD_SOURCE_ALIASES")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "pinball_decryptor", "source_aliases.json")


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def _load():
    path = store_path()
    try:
        st = os.stat(path)
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    if _MEMO["path"] == path and _MEMO["stamp"] == stamp:
        return _MEMO["data"]
    data = {}
    if stamp is not None:
        try:
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
            if isinstance(got, dict) and isinstance(got.get("aliases"), dict):
                data = got["aliases"]
        except (OSError, ValueError):
            data = {}
    _MEMO.update(path=path, stamp=stamp, data=data)
    return data


def _entry_holds(e, st):
    return (isinstance(e, dict) and isinstance(e.get("was"), str)
            and e.get("size") == st.st_size and e.get("mtime_ns") == st.st_mtime_ns)


def origin(path):
    """The full path the file at *path* was copied or moved from, while it is still that copy; else
    *path* itself (made absolute)."""
    full = os.path.abspath(path)
    try:
        with _LOCK:
            e = _load().get(os.path.normcase(full))
        if e is None:
            return full
        st = os.stat(full)
    except (OSError, TypeError, ValueError):
        return full
    return e["was"] if _entry_holds(e, st) else full


def remember(mapping):
    """Note each ``{old path: new path}`` of *mapping* whose new file is there: the new one is a copy
    (or the moved file) of the old one.  The old one's own origin is what is noted, so a copy of a
    copy leads back to the first.  Returns how many were noted; never raises."""
    try:
        with _LOCK:
            data = dict(_load())
            n = 0
            for old, new in (mapping or {}).items():
                if not old or not new or _norm(old) == _norm(new):
                    continue
                try:
                    st = os.stat(new)
                except OSError:
                    continue
                was = os.path.abspath(old)
                prev = data.get(_norm(old))
                if _entry_holds(prev, st):
                    was = prev["was"]
                if _norm(was) == _norm(new):
                    data.pop(_norm(new), None)
                    continue
                data[_norm(new)] = {"was": was, "size": st.st_size, "mtime_ns": st.st_mtime_ns}
                n += 1
            if not n:
                return 0
            if len(data) > _TIDY_PAST:
                data = {k: v for k, v in data.items() if os.path.isfile(k)}
            path = store_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            from .atomic_file import write_text_atomic
            write_text_atomic(path, json.dumps({"v": 1, "aliases": data}, indent=0, sort_keys=True))
            _MEMO["stamp"] = None
            return n
    except Exception:                                   # noqa: BLE001 -- a note is never worth a failed job
        return 0
