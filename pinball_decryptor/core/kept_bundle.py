"""PAD-2705: the project a card carries, kept packed between builds.

A Write that puts the whole project on the card (core/project_bundle.assemble) used to pack every file from nothing
each time: hidden data taken out, sounds made into FLAC, everything read again for personal details - minutes for a
big project, for one changed clip. The bundle now stays in the project, in ``.write_cache/project``, beside the
other things a Write keeps there, and only the files that changed since are packed again.

- ``bundle/``: the pieces and the manifest, the very folder a Write hands on;
- ``undo/``: the original card's bytes that go on beside it (plugins/stern/project_on_card.undo_entries), apart from
  the bundle, which is measured and packed as a whole folder;
- ``index.json``: which source file each piece was made from. Beside the bundle, never in it: it names the author's
  files, and everything in the bundle folder goes on the card;
- ``lock``: held while a Write uses the folder.

A file is packed again when its size, time or identity on the disk is not what it was, when its piece is not as it was
left, and when :data:`RECIPE` changed. Nothing here can fail a Write: no store (the folder in use by another Write, on
a drive the card writer cannot read, short of room) means the bundle is made in the temp folder and removed after.
"""
import hashlib
import json
import os
import shutil
import sys
import threading
import time

DIR = os.path.join(".write_cache", "project")
#: How a piece is made from its file (project_bundle._Pieces, core/hidden_data) and what is looked for in it
#: (project_bundle.privacy_problems). Add one when that changes, or old pieces stay in use:
#: tests/test_pad2705_kept_bundle.py fails until it is.
RECIPE = 1
#: Room the project's drive keeps free after the bundle is made; short of it, nothing is kept
MARGIN = 5 << 30
#: A file changed this recently is not remembered: changed once more within the disk's own clock tick, its time could
#: stay the same
SETTLE_NS = 3 * 10 ** 9


def home(project):
    return os.path.join(os.path.abspath(project), DIR)


def drop(project):
    """Remove what is kept for *project* (its card no longer carries the whole project). In use: left alone."""
    top = home(project)
    if not os.path.isdir(top):
        return
    held = _hold(os.path.join(top, "lock"))
    if held is None:
        return
    held.close()
    shutil.rmtree(top, ignore_errors=True)


def open_for(project):
    """The :class:`Kept` store of *project*, held until its :meth:`Kept.close`; None when it cannot be used."""
    top = home(project)
    try:
        if not _reachable(top):
            return None
        for sub in ("bundle", "undo"):
            os.makedirs(os.path.join(top, sub), exist_ok=True)
        held = _hold(os.path.join(top, "lock"))
        return Kept(project, top, held) if held is not None else None
    except OSError:
        return None


def _reachable(path):
    """Whether the card writer can read files at *path*: it reads some through WSL, which sees fixed drives only, and
    hands some to debugfs, whose commands cannot hold a double quote. Also not past Windows' 260 characters."""
    if '"' in path:
        return False
    if sys.platform != "win32":
        return True
    drive = os.path.splitdrive(path)[0]
    if len(drive) != 2 or len(path) + 90 > 259:         # 90: /bundle/<64 hex>.<n>.part
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 3      # DRIVE_FIXED


def _hold(path):
    """The lock file *path*, open and locked, or None when another Write has it. Let go when closed, and by the
    system when the app dies."""
    f = open(path, "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def stamp(path):
    """What tells whether file *path* is still the one it was: ``[size, time, identity]``."""
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns, st.st_ino]


class _Shelf:
    """A kept folder of pieces, and the size and time each was left with."""

    def __init__(self, folder):
        self.dir = folder
        self._pieces = {}

    def has(self, piece):
        """Whether *piece* is in the folder as it was left there."""
        try:
            return self._pieces.get(piece) == stamp(os.path.join(self.dir, piece))[:2]
        except OSError:
            return False

    def stored(self, piece):
        """*piece* was just written."""
        self._pieces[piece] = stamp(os.path.join(self.dir, piece))[:2]

    def get(self, path, media):
        return None

    def put(self, path, media, before, entry):
        pass

    def sweep(self, used):
        """Drop every piece but *used*, and what a stopped Write left half made."""
        for n in os.listdir(self.dir):
            if n not in used:
                os.remove(os.path.join(self.dir, n))
        self._pieces = {p: s for p, s in self._pieces.items() if p in used}


class _Undo(_Shelf):
    """The original card's files a build replaced, as pieces: read off one card, by their path on it."""

    def __init__(self, folder):
        super().__init__(folder)
        self._card, self._rows, self._asked = None, {}, set()

    def of(self, card):
        """From now on the files of card image *card*: another card's, or one changed since, are not used."""
        now = [os.path.normcase(os.path.abspath(card))] + stamp(card)
        if now != self._card:
            self._card, self._rows = now, {}
        self._asked = set()

    def file(self, path):
        """``(piece, size)`` of the card's file *path*, or None when it has to be read."""
        self._asked.add(path)
        row = self._rows.get(path)
        return tuple(row) if row and self.has(row[0]) else None

    def note(self, path, piece, size):
        self._rows[path] = [piece, size]

    def sweep(self, used):
        super().sweep(used)
        self._rows = {p: r for p, r in self._rows.items() if p in self._asked and r[0] in used}

    def load(self, was):
        self._card, self._rows, self._pieces = was["card"], dict(was["files"]), dict(was["pieces"])

    def kept(self):
        return {"card": self._card, "files": self._rows, "pieces": self._pieces}


class Kept(_Shelf):
    """One project's kept bundle, held by one Write (:func:`open_for`)."""

    def __init__(self, project, top, held):
        super().__init__(os.path.join(top, "bundle"))
        self.project = os.path.normcase(os.path.abspath(project))
        self.top = top
        self.undo = _Undo(os.path.join(top, "undo"))
        self._held = held
        self._lock = threading.Lock()
        self._used = set()                              # the rows this Write asked for
        self._clean = set()
        self._words = ""
        self._files = {}
        try:
            with open(os.path.join(top, "index.json"), encoding="utf-8") as f:
                was = json.load(f)
            if was.get("recipe") == RECIPE:
                self._files, self._pieces = dict(was["files"]), dict(was["pieces"])
                self._words, self._clean = was["words"], set(was["clean"])
                self.undo.load(was["undo"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._files, self._pieces = {}, {}
            self.undo = _Undo(self.undo.dir)
            self._words, self._clean = "", set()
        self.had = bool(self._files)                    # an earlier build left something

    # -- the files they were made from
    def _key(self, path):
        n = os.path.normcase(os.path.abspath(path))
        return "@/" + n[len(self.project) + 1:] if n.startswith(self.project + os.sep) else n

    def get(self, path, media):
        """The entry *path* was packed as, or None when it has to be packed (again)."""
        key = self._key(path)
        self._used.add(key)
        row = self._files.get(key)
        try:
            if row and row["media"] == media and row["stamp"] == stamp(path) and self.has(row["entry"]["piece"]):
                return dict(row["entry"])
        except (OSError, KeyError, TypeError):
            pass
        return None

    def put(self, path, media, before, entry):
        """*path*, whose :func:`stamp` was *before* when its packing began, was packed as *entry*."""
        key = self._key(path)
        with self._lock:
            self._used.add(key)
            self._files.pop(key, None)
            try:
                if stamp(path) == before and abs(time.time_ns() - before[1]) > SETTLE_NS:
                    self._files[key] = {"media": media, "stamp": before, "entry": dict(entry)}
            except OSError:
                pass

    # -- the search for personal details
    def clean(self, words):
        """The pieces already searched for *words* (project_bundle.personal_words) and found clean: a set the search
        adds to."""
        h = hashlib.sha256(json.dumps(sorted(t.lower() for _w, t in words)).encode("utf-8")).hexdigest()
        if h != self._words:
            self._words, self._clean = h, set()
        self._clean = {p for p in self._clean if self.has(p)}
        return self._clean

    # -- keeping it tidy
    def sweep(self, used):
        super().sweep(used)
        self._files = {k: r for k, r in self._files.items() if k in self._used}

    def save(self):
        tmp = os.path.join(self.top, "index.json.part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"recipe": RECIPE, "words": self._words, "clean": sorted(self._clean), "files": self._files,
                       "pieces": self._pieces, "undo": self.undo.kept()}, f)
        os.replace(tmp, os.path.join(self.top, "index.json"))

    def room_for(self, need):
        """Whether *need* more bytes leave the drive its :data:`MARGIN`."""
        try:
            return shutil.disk_usage(self.top).free - need >= MARGIN
        except OSError:
            return False

    def close(self):
        if self._held is not None:
            self._held.close()
            self._held = None

    def drop(self):
        self.close()
        drop(self.project)
