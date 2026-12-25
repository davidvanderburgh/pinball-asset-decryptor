"""What an Extract that is still running has found and written so far (PAD-2280).

The Replace tabs used to open on ``.checksums.md5``, the file an Extract
writes last, so nothing could be picked for the 13 seconds to 20 minutes a
card takes.  A running Extract now tells an :class:`ExtractFeed` which files
it is going to write (:meth:`~ExtractFeed.expect`) and when each has its final
name and content (:meth:`~ExtractFeed.landed`), and the tabs list from that.

    feed = ExtractFeed(folder)          # the app, one per run
    pipeline.set_feed(feed)
    feed.begin()                        # the pipeline, before its first write
    feed.expect("audio", [("audio/idx0001.wav", 2.5, 0), ...])
    feed.landed("audio/idx0001.wav", final=True)
    feed.finish(True)                   # the app, when the run ends

Each file is hashed as it lands.  That is what lets somebody change a file
while the rest is still decoding: the baseline keeps the md5 the file landed
with (:func:`core.checksums.generate_checksums`), not the edited one.

A pipeline that never calls :meth:`~ExtractFeed.begin` behaves as before.
While a run is on, and after one that did not finish, the folder holds a small
marker file (:data:`MARKER`).  The previous extract's baseline and saved
originals wait beside it and go back if the run ends with nothing changed.
"""

import json
import os
import shutil
import threading
import time

MARKER = ".extracting.json"
PREV_BASELINE = ".checksums.prev"
PREV_ORIG_DIR = ".orig.prev"

#: seconds between two calls of a feed's listener, however many files land
EVENT_GAP = 0.25

_EXT_KIND = {}
for _kind, _exts in (
        ("audio", ".wav .ogg .mp3 .flac"),
        ("video", ".mp4 .webm .mov .mkv .avi .ogv .m4v .wmv .cdmd"),
        ("images", ".png .jpg .jpeg .bmp .gif .webp .tga")):
    for _ext in _exts.split():
        _EXT_KIND[_ext] = _kind

_active = {}
_active_lock = threading.Lock()


def _key(folder):
    return os.path.normcase(os.path.abspath(folder))


def _norm(rel):
    rel = rel.replace("\\", "/")
    return rel[2:] if rel.startswith("./") else rel


def kind_of(rel):
    """Which Replace tab lists *rel*: "audio", "video", "images", "text" or
    ``None``."""
    if rel.startswith("text/"):
        return "text"
    return _EXT_KIND.get(os.path.splitext(rel)[1].lower())


def active_feed(folder):
    """The feed of the Extract writing into *folder* right now, or ``None``."""
    if not folder or not _active:
        return None
    with _active_lock:
        return _active.get(_key(folder))


def is_incomplete(folder):
    """True when the last Extract into *folder* was stopped, failed or was cut
    off, so not every file of the card is there."""
    return (bool(folder) and os.path.isfile(os.path.join(folder, MARKER))
            and not os.path.isfile(os.path.join(folder, ".checksums.md5"))
            and active_feed(folder) is None)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class FeedRow:
    """One file of the card: planned, or landed (``md5`` known)."""
    __slots__ = ("rel", "kind", "duration", "size", "stat", "md5", "final",
                 "failed")

    def __init__(self, rel, kind, duration=0.0, size=0):
        self.rel = rel
        self.kind = kind
        self.duration = duration
        self.size = size
        self.stat = None            # (size, mtime_ns) it was hashed at
        self.md5 = None
        self.final = False
        self.failed = False

    @property
    def waiting(self):
        return self.md5 is None


class ExtractFeed:
    """See the module docstring.  Every method may be called on any thread."""

    def __init__(self, folder, listener=None):
        self.folder = folder
        self.begun = False
        self.finished = False
        self.success = False
        self.restored = 0           # times the run wrote to the saved picks
        self._listener = listener
        self._lock = threading.RLock()
        self._rows = {}
        self._listed = set()
        self._held = set()
        self._wanted = []
        self._pool = self._tree_pool = None
        self._pending = []
        self._prune_at = 256
        self._fresh = set()
        self._sent = set()
        self._timer = None
        self._ask = None            # (see follow)

    # -- the run ----------------------------------------------------------
    def begin(self):
        """Files are about to be written: set the previous extract's baseline
        and saved originals aside and mark the folder as being extracted."""
        with self._lock:
            if self.begun:
                return
            self.begun = True
        if self._ask is None:
            self._set_previous_aside()
        with _active_lock:
            _active[_key(self.folder)] = self
        self._changed()

    def _set_previous_aside(self):
        os.makedirs(self.folder, exist_ok=True)
        from .checksums import CHECKSUMS_FILE
        from .staged_originals import ORIG_DIR
        old = self._path(CHECKSUMS_FILE)
        if os.path.isfile(old):
            os.replace(old, self._path(PREV_BASELINE))
        if os.path.isdir(self._path(ORIG_DIR)):
            if os.path.isdir(self._path(PREV_ORIG_DIR)):
                # an earlier run was cut off: its set-aside copies are older
                shutil.rmtree(self._path(PREV_ORIG_DIR), ignore_errors=True)
            try:
                os.replace(self._path(ORIG_DIR), self._path(PREV_ORIG_DIR))
            except OSError:
                shutil.rmtree(self._path(ORIG_DIR), ignore_errors=True)
        with open(self._path(MARKER), "w", encoding="utf-8") as f:
            json.dump({"started": int(time.time())}, f)

    def finish(self, success):
        """The run is over.  *success*: the marker goes and the folder is a
        whole extract.  Otherwise it stays marked, unless the run changed
        nothing the previous extract had, which then counts again."""
        with self._lock:
            if not self.begun or self.finished:
                self.finished = True
                return
            self.finished = True
            self.success = bool(success)
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        self.settle()
        if self._ask is None:
            self._close_folder(success)
        with _active_lock:
            if _active.get(_key(self.folder)) is self:
                del _active[_key(self.folder)]
        tree_pool, self._tree_pool = self._tree_pool, None
        if tree_pool is not None:
            tree_pool.shutdown(wait=False)
        pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=False)
        if self._listener is not None:
            self._listener(self, set())

    def _close_folder(self, success):
        from .checksums import CHECKSUMS_FILE
        whole = success and os.path.isfile(self._path(CHECKSUMS_FILE))
        if whole:
            self.discard_previous()
        elif self._same_as_before():
            from .staged_originals import ORIG_DIR
            os.replace(self._path(PREV_BASELINE), self._path(CHECKSUMS_FILE))
            if (os.path.isdir(self._path(PREV_ORIG_DIR))
                    and not os.path.exists(self._path(ORIG_DIR))):
                try:
                    os.replace(self._path(PREV_ORIG_DIR), self._path(ORIG_DIR))
                except OSError:
                    pass
            whole = True
        if whole:
            _remove(self._path(MARKER))

    def discard_previous(self):
        """The previous extract's set-aside baseline and originals: gone."""
        _remove(self._path(PREV_BASELINE))
        shutil.rmtree(self._path(PREV_ORIG_DIR), ignore_errors=True)

    def _same_as_before(self):
        prev = self._path(PREV_BASELINE)
        if not os.path.isfile(prev):
            return False
        from .checksums import CHECKSUMS_FILE, parse_baseline
        if os.path.isfile(self._path(CHECKSUMS_FILE)):
            return False
        old = parse_baseline(prev)
        with self._lock:
            if not all(old.get(r.rel) == r.md5 for r in self._rows.values()
                       if r.md5 is not None):
                return False
        return all(os.path.isfile(self._path(rel)) for rel in old)

    # -- what the run says --------------------------------------------------
    def expect(self, kind, rows):
        """The files of *kind* this run will write: ``(rel, seconds, bytes)``
        each, 0 for what is not known.  Opens the kind's tab."""
        with self._lock:
            for rel, duration, size in rows:
                rel = _norm(rel)
                row = self._rows.get(rel)
                if row is None:
                    self._rows[rel] = FeedRow(rel, kind, duration, size)
                else:
                    row.kind, row.duration = kind, duration or row.duration
                    row.size = size or row.size
            self._listed.add(kind)
        self._changed()

    def plan(self, files):
        """An archive's list of contents, ``(rel, bytes)`` each, read before
        it is unpacked: its sounds and clips are listed now, but for the kinds
        of file a tab only knows by opening them.  Its pictures wait
        for :meth:`all_listed`, their tab has no rows for files to come."""
        from .checksums import NON_ASSET_DIRS
        kinds = {}
        for rel, size in files:
            rel = _norm(rel)
            kind = kind_of(rel)
            if (kind in ("audio", "video")
                    and not rel.lower().endswith((".mp3", ".flac", ".cdmd"))
                    and not any(p.startswith(".") for p in rel.split("/"))
                    and rel.split("/")[0] not in NON_ASSET_DIRS):
                kinds.setdefault(kind, []).append((rel, 0, size))
        for kind, rows in kinds.items():
            if kind not in self._held:
                self.expect(kind, rows)

    def in_order(self, items, rel):
        """*items*, one at a time, those somebody is waiting for first.
        *rel* gives an item's path in the folder."""
        todo = {_norm(rel(item)): item for item in items}
        while todo:
            yield todo.pop(self.next_wanted(todo) or next(iter(todo)))

    def hold(self, *kinds):
        """More files of *kinds* are made after the baseline: their tabs stay
        closed until :meth:`kind_done` or the end of the run."""
        with self._lock:
            self._held.update(kinds)

    def all_listed(self):
        """Every sound, clip and picture is in the folder: the tabs of the
        kinds that are there open, and a planned file that never came goes.
        :func:`core.checksums.generate_checksums` says so for every maker."""
        self.settle()
        for row in [r for k in ("audio", "video") for r in self.rows(k)]:
            if row.waiting and not os.path.isfile(
                    self._path(*row.rel.split("/"))):
                self.failed(row.rel)
        from .checksums import NON_ASSET_DIRS
        there = set()
        for root, dirs, files in os.walk(self.folder):
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and not (root == self.folder and d in NON_ASSET_DIRS)]
            there.update(kind_of(fn) for fn in files)
            if there >= {"audio", "video", "images"}:
                break
        with self._lock:
            self._listed |= (there & {"audio", "video", "images"}) - self._held
        self._changed()

    def landed(self, rel, final=False, md5=None):
        """*rel* has its final name and content.  *final*: nothing in this run
        writes it again, so any later change to it is the user's.  *md5*: its
        checksum, from a run that already worked it out."""
        if not self.begun or self.finished:
            return
        with self._lock:
            if self._pool is None:
                self._pool = self._new_pool(2)
            self._submit(self._pool, _norm(rel), final, md5)

    @staticmethod
    def _new_pool(threads):
        from concurrent.futures import ThreadPoolExecutor
        return ThreadPoolExecutor(max_workers=threads,
                                  thread_name_prefix="pad-extract-feed")

    def _submit(self, pool, rel, final, md5=None):
        self._sent.add(rel)
        if len(self._pending) > self._prune_at:
            self._pending = [f for f in self._pending if not f.done()]
            self._prune_at = max(256, 2 * len(self._pending))
        self._pending.append(pool.submit(self._hash, rel, final, md5))

    def landed_tree(self, sub="", final=False, since=0.0):
        """Every file under the folder *sub* that has not landed yet: for a
        tool that writes a whole stage at once.  *since* (``time.time()`` as
        the stage began) passes over what an earlier extract left there.

        A stage can be 30,000 pictures (Fallout), so the dates come with the
        folder listing (a stat each took over a minute on Windows) and the
        files are hashed on as many threads as the baseline step uses."""
        from .checksums import HASH_THREADS
        if not self.begun or self.finished:
            return
        top = self._path(*sub.split("/")) if sub else self.folder
        for rel, entry in self._tree(top, sub.strip("/")):
            if rel in self._sent:
                continue
            try:
                # the listing's date can lag behind (a hard link), so an old
                # one is checked on the file itself
                if (entry.stat().st_mtime < since - 2        # (2 s: a FAT
                        and os.path.getmtime(entry.path) < since - 2):  # clock)
                    continue
            except OSError:
                continue
            with self._lock:
                if self._tree_pool is None:
                    self._tree_pool = self._new_pool(HASH_THREADS)
                self._submit(self._tree_pool, rel, final)

    def _tree(self, top, sub):
        """``(rel, os.DirEntry)`` of every file under *top* (*sub* in the
        project) that is part of the extract."""
        from .checksums import NON_ASSET_DIRS
        try:
            with os.scandir(top) as it:
                entries = list(it)
        except OSError:
            return
        for e in entries:
            if e.name.startswith("."):
                continue
            rel = sub + "/" + e.name if sub else e.name
            if e.is_dir():
                if not e.is_symlink() and (sub or e.name not in NON_ASSET_DIRS):
                    yield from self._tree(e.path, rel)
            elif not e.name.endswith(".part"):
                yield rel, e

    def failed(self, rel):
        """*rel* was planned but could not be made: its row goes."""
        self._forget(rel, failed=True)

    def dropped(self, rel):
        """The run took *rel* away again (an archive it has unpacked)."""
        self._forget(rel, failed=False)

    def _forget(self, rel, failed):
        self.settle()
        with self._lock:
            row = self._rows.get(_norm(rel))
            if row is None:
                return
            if failed:
                row.failed = True
            else:
                del self._rows[row.rel]
        self._changed()

    def kind_done(self, kind):
        """Every file of *kind* is listed."""
        with self._lock:
            self._listed.add(kind)
        self._changed()

    def _hash(self, rel, final, md5=None):
        from .checksums import _stat_and_md5
        path = self._path(*rel.split("/"))
        try:
            if md5:
                st = os.stat(path)
                size, mtime_ns = st.st_size, st.st_mtime_ns
            else:
                size, mtime_ns, md5 = _stat_and_md5(path)
        except OSError:
            return
        with self._lock:
            row = self._rows.get(rel)
            if row is None:
                row = self._rows[rel] = FeedRow(rel, kind_of(rel))
            self._land(row, size, mtime_ns, md5, final)
        self._changed()

    def settle(self):
        """Wait until every landed file is hashed."""
        with self._lock:
            pending, self._pending = self._pending, []
        for fut in pending:
            fut.result()

    # -- jumping the queue ----------------------------------------------------
    def want(self, rel):
        """Somebody pressed Play on *rel*: make it next.  False when it is not
        a file still to come."""
        rel = _norm(rel)
        with self._lock:
            row = self._rows.get(rel)
            if row is None or not row.waiting or row.failed or self.finished:
                return False
            if rel in self._wanted:
                self._wanted.remove(rel)
            self._wanted.insert(0, rel)
        if self._ask is not None:
            self._ask(rel)
        return True

    def next_wanted(self, among):
        """The rel of *among* (a dict or set of what is still to do) somebody
        is waiting for, newest first, or ``None``."""
        with self._lock:
            for rel in self._wanted:
                if rel in among:
                    self._wanted.remove(rel)
                    return rel
        return None

    # -- what the tabs read ----------------------------------------------------
    def rows(self, kind):
        """The rows of *kind*, planned and landed."""
        with self._lock:
            return [r for r in self._rows.values()
                    if r.kind == kind and not r.failed]

    def row(self, rel):
        with self._lock:
            return self._rows.get(_norm(rel))

    def open_kinds(self):
        """The kinds a tab can already work on: every file of them is listed
        (a tab opened on half a list would forget the saved picks of the rest)."""
        with self._lock:
            return sorted(self._listed)

    def picks_restored(self):
        """The run put replacements the card carries among the saved picks:
        a tab already open reads them again, at once."""
        with self._lock:
            if not self.begun or self.finished:
                return
            self.restored += 1
        if self._listener is not None:
            self._listener(self, set())

    def counts(self, kind):
        """``(landed, all)`` of *kind*."""
        rows = self.rows(kind)
        return sum(1 for r in rows if not r.waiting), len(rows)

    def baseline(self):
        """``{rel: md5}`` of what has landed."""
        with self._lock:
            return {r.rel: r.md5 for r in self._rows.values()
                    if r.md5 is not None}

    def known(self):
        """What :func:`core.checksums.generate_checksums` need not hash again:
        ``{rel: (size, mtime_ns, md5, final)}``."""
        self.settle()
        with self._lock:
            return {r.rel: r.stat + (r.md5, r.final)
                    for r in self._rows.values() if r.md5 is not None}

    # -- events ------------------------------------------------------------------
    def _changed(self):
        """Tell the listener, a few times a second at most."""
        if self._listener is None:
            return
        with self._lock:
            if self._timer is not None or self.finished:
                return
            self._timer = threading.Timer(EVENT_GAP, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def _fire(self):
        with self._lock:
            self._timer = None
            if self.finished:
                return
            fresh, self._fresh = self._fresh, set()
        self._listener(self, fresh)

    def _path(self, *parts):
        return os.path.join(self.folder, *parts)

    # -- a run in another process ------------------------------------------------
    def follow(self, ask):
        """The run is in another process, which keeps a :class:`RelayFeed` and
        looks after the folder: this feed only repeats what that one says
        (:meth:`heard`).  *ask(rel)* sends a :meth:`want` across."""
        self._ask = ask

    def heard(self, what, *args):
        """One message of the other process's :class:`RelayFeed`."""
        if what in ("begin", "expect", "failed", "dropped", "kind_done",
                    "picks_restored"):
            getattr(self, what)(*args)
        elif what == "landed":
            rel, kind, size, mtime_ns, md5, final = args
            with self._lock:
                row = self._rows.get(rel)
                if row is None:
                    row = self._rows[rel] = FeedRow(rel, kind)
                self._land(row, size, mtime_ns, md5, final)
            self._changed()

    def _land(self, row, size, mtime_ns, md5, final):
        row.size, row.stat, row.md5 = size, (size, mtime_ns), md5
        row.final, row.failed = final, False
        if row.rel in self._wanted:
            self._wanted.remove(row.rel)
        self._fresh.add(row.rel)


class RelayFeed(ExtractFeed):
    """The feed of a run in a helper process: *send(what, *args)* takes each
    thing it learns to the app's feed (:meth:`ExtractFeed.heard`)."""

    def __init__(self, folder, send):
        super().__init__(folder)
        self._send = send

    def begin(self):
        if not self.begun:
            super().begin()
            self._send("begin")

    def expect(self, kind, rows):
        rows = [list(r) for r in rows]
        super().expect(kind, rows)
        self._send("expect", kind, rows)

    def _forget(self, rel, failed):
        super()._forget(rel, failed)
        self._send("failed" if failed else "dropped", _norm(rel))

    def kind_done(self, kind):
        super().kind_done(kind)
        self._send("kind_done", kind)

    def all_listed(self):
        super().all_listed()
        for kind in self.open_kinds():
            self._send("kind_done", kind)

    def picks_restored(self):
        super().picks_restored()
        self._send("picks_restored")

    def _land(self, row, size, mtime_ns, md5, final):
        super()._land(row, size, mtime_ns, md5, final)
        self._send("landed", row.rel, row.kind, size, mtime_ns, md5, final)


class NoFeed:
    """Stands in for a feed in a run nobody is watching (a script, a test)."""
    begun = finished = False
    folder = ""

    def next_wanted(self, among):
        return None

    def known(self):
        return None

    def in_order(self, items, rel):
        return iter(items)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: None


NO_FEED = NoFeed()


class HasFeed:
    """A pipeline that can tell a feed about its files."""
    feed = NO_FEED
    #: PAD-2482: the project this Write carries for PAD (core/project_carrier.Carrier), None for none
    carry = None

    def set_feed(self, feed):
        """Wire the run's :class:`ExtractFeed`."""
        self.feed = feed
