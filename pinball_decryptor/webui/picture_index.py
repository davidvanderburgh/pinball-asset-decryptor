"""Search by content on the Images and Video tabs (PAD-2285), and on the Audio
tab (PAD-2653: :class:`SoundIndex`).

One :class:`PictureIndex` per window looks at the open project's pictures and
clips, once, in the background, and answers both tabs' searches; the tabs mix
in :class:`ContentSearchMixin`.  Everything here runs on the UI loop but
``_work`` and ``_answer``, which post back to it.
"""

import threading
import time

from ..core import picture_search as ps
from ..core import sound_search as ss
from .rpc import rpc

PREF = "search_by_content"
#: The page's tick box and progress line before anything is known.
EMPTY = {"offered": False, "on": False, "why": "", "mb": 0, "busy": False,
         "text": "", "stopped": False, "waits": False, "error": ""}


class PictureIndex:
    IDLE_MS = 60000         # the helper that reads the words ends after this
    TYPING_MS = 250

    engine = ps
    ATTR = "_picture_index"             # where the window keeps it
    PREF = PREF
    LOOKING = "Looking at pictures and clips: %d of %d"

    @classmethod
    def of(cls, window):
        got = getattr(window, cls.ATTR, None)
        if got is None:
            got = cls(window)
            setattr(window, cls.ATTR, got)
        return got

    @staticmethod
    def _see(helper, pics):
        return helper.pictures(pics)

    def __init__(self, window):
        self.loop = window.ctx.loop
        self.tabs = []
        self.on = False
        self.running = False            # an extract or a build has the files
        self.stopped = False
        self.closed = False
        self.error = ""
        self.text = ""
        self.job = None
        self.project = ""
        self.index = None
        self.model = None               # the helper's files, once checked
        self.everyday = None
        self.vectors = {}               # phrase -> vector; None: it failed
        self._want = None
        self._asking = None
        self._timer = self._idle = None
        self._lock = threading.Lock()
        self._reader = None             # the helper that reads the words
        self._found = (None, None, {})
        self._changes = 0

    def join(self, tab):
        self.tabs.append(tab)
        self.on = bool(tab._pref(self.PREF, bool))

    # ---- what the page shows ------------------------------------------
    def publish(self):
        why = self.engine.problem()
        size = 0 if why else self.engine.download_size()
        for tab in self.tabs:
            tab.set(content={
                "offered": self.engine.offered(tab.mfr), "on": self.on and not why,
                "why": why, "mb": round(size / 1e6), "busy": bool(self.job),
                "text": self.text, "stopped": self.stopped and self.on,
                "waits": self.on and self.running and not why
                and (self.index is None or self.index.project != self.project),
                "error": self.error if self.on else ""})

    def refresh(self):
        """New answers: list again, where something is typed."""
        self._changes += 1
        for tab in self.tabs:
            tab._ci_relist()

    # ---- the job ------------------------------------------------------
    def turn(self, on, tab):
        self.on = bool(on)
        tab._remember_pref(self.PREF, self.on)
        self.stopped = False
        self.error = ""
        self.vectors = {k: v for k, v in self.vectors.items()
                        if v is not None}
        if self.on:
            self.kick()
        else:
            self._halt()
        self.publish()
        self.refresh()

    def stop(self):
        self.stopped = True
        self._halt()
        self.publish()

    def _halt(self):
        if self.job:
            self.job["again"] = False
            self.job["stop"].set()

    def set_running(self, running):
        self.running = bool(running)
        if self.running:
            self._halt()
        else:
            self.kick()
        self.publish()

    def forget(self):
        """Another game or folder: what is on the page is not its."""
        self._halt()
        self.index = None
        self.project = ""
        self.stopped = False
        self.error = ""
        self.publish()

    def kick(self, tab=None):
        """Look at what is new, if anything is and nothing stands in the
        way.  *tab* has just listed its files."""
        if tab is not None:
            self.project = tab._ci_project()
        if not self.on or self.running or self.stopped or self.closed \
                or self.engine.problem():
            return
        project = self.project
        files = [f for t in self.tabs if t._ci_project() == project
                 for f in t._ci_files()]
        if not project or not files:
            return
        if self.job:
            if self.job["project"] != project \
                    or not self.job["files"].issuperset(files):
                self.job["again"] = True
                self.job["stop"].set()
            return
        self.error = ""
        job = self.job = {"project": project, "files": set(files),
                          "stop": threading.Event(), "again": False}
        had = self.index if self.index is not None \
            and self.index.project == project else None
        job["thread"] = threading.Thread(target=self._work,
                                         args=(job, files, had), daemon=True,
                                         name="pad-picture-index")
        job["thread"].start()

    def _post(self, fn, *args):
        self.loop.post(fn, *args)

    def _work(self, job, files, index):
        """The job's thread."""
        helper = []
        stop = job["stop"].is_set
        last = [0.0]
        error = ""

        def _say(text, every=0.25):
            now = time.monotonic()
            if now - last[0] >= every:
                last[0] = now
                self._post(self._progress, job, text)

        def _loading(done, total):
            if total > 1:
                _say("Downloading the search model: %d of %d MB"
                     % (done // 1000000, total // 1000000))

        def _looking(done, total):
            _say(self.LOOKING % (done, total))

        def _embed(pics):
            if stop():
                raise self.engine.Cancelled()
            if not helper:
                helper.append(self.engine.Helper(model))
            return self._see(helper[0], pics)
        try:
            if index is None:
                index = self.engine.Index(job["project"]).load()
            model = self.engine.ensure(_loading, stop)
            self._post(self._usable, job, index, model)
            self.engine.update(index, files, _embed, _looking, stop)
        except self.engine.Cancelled:
            pass
        except self.engine.SearchError as e:
            error = str(e)
        except Exception as e:                              # noqa: BLE001
            error = "Searching by content failed: %s" % e
        finally:
            for h in helper:
                h.close()
        self._post(self._ended, job, error)

    def _progress(self, job, text):
        if self.job is not job or job["stop"].is_set():
            return
        self.text = text
        self.publish()
        now = time.monotonic()
        if now - job.get("listed", 0) > 2:      # what is found so far
            job["listed"] = now
            self.refresh()

    def _usable(self, job, index, model):
        if self.job is job and not (job["stop"].is_set() and job["again"]):
            self.index, self.model = index, model
            self.refresh()

    def _ended(self, job, error):
        if self.job is not job:
            return
        self.job = None
        self.text = ""
        if not job["stop"].is_set():
            self.error = error
            if error:
                for tab in self.tabs[:1]:
                    tab.log(error, "error")
        # what comes next first: the page must not read "done" in between
        if job["again"] or (self.on and not self.running and not error
                            and job["stop"].is_set()):
            self.kick()
        self.publish()
        self.refresh()

    # ---- a search -----------------------------------------------------
    def hits(self, query, project):
        """``{rel_path: how clearly}`` for *query*; {} until it is known (the
        tabs list again then)."""
        if not self.on or self.index is None or self.model is None \
                or self.index.project != project or not self.engine.searchable(query):
            return {}
        key = self.engine.phrase(query)
        if key not in self.vectors:
            self._ask(key)
            return {}
        if self.vectors[key] is None:
            return {}
        if self._found[:2] != (key, self._changes):
            self._found = (key, self._changes, self.index.search(
                self.vectors[key], self.everyday))
        return self._found[2]

    def _ask(self, key):
        if key == self._want or self.closed:
            return
        self._want = key
        if self._timer is not None:
            self.loop.after_cancel(self._timer)
        self._timer = self.loop.after(self.TYPING_MS, self._ask_now)

    def _ask_now(self):
        self._timer = None
        if self._asking or self._want is None or self.closed:
            return                      # the next one goes when this is back
        if self._idle is not None:
            self.loop.after_cancel(self._idle)
            self._idle = None
        self._asking = self._want
        threading.Thread(target=self._answer, args=(self._asking, self.model),
                         daemon=True, name="pad-picture-words").start()

    def _answer(self, key, model):
        """The question's thread."""
        vector = everyday = None
        error = ""
        try:
            with self._lock:
                if self.closed:
                    return
                if self._reader is None:
                    self._reader = self.engine.Helper(model)
                reader = self._reader
            everyday = self.engine.everyday_vectors(reader) \
                if self.everyday is None else self.everyday
            vector = self.engine.word_vector(reader, key)
        except self.engine.SearchError as e:
            error = str(e)
            self._drop_reader()
        except Exception as e:                              # noqa: BLE001
            error = "Searching by content failed: %s" % e
            self._drop_reader()
        self._post(self._answered, key, vector, everyday, error)

    def _answered(self, key, vector, everyday, error):
        self._asking = None
        if everyday is not None:
            self.everyday = everyday
        self.vectors[key] = vector
        if error:
            self.error = error
            for tab in self.tabs[:1]:
                tab.log(error, "error")
            self.publish()
        if self._want == key:
            self._want = None
            self._idle = self.loop.after(self.IDLE_MS, self._drop_reader)
            self.refresh()
        elif self._timer is None:
            self._ask_now()

    def _drop_reader(self):
        with self._lock:
            reader, self._reader = self._reader, None
        if reader is not None:
            reader.close()

    def close(self):
        """The app closes: keep what was looked at, end the helpers."""
        self.closed = True
        job = self.job
        self._halt()
        self._drop_reader()
        if job:
            job["thread"].join(5)


class SoundIndex(PictureIndex):
    """The same for the Audio tab's sounds.  It has a tick of its own: its
    model is another download, and listening another few minutes."""

    engine = ss
    ATTR = "_sound_index"
    PREF = "search_sounds_by_content"
    LOOKING = "Listening to the sounds: %d of %d"

    @staticmethod
    def _see(helper, sounds):
        return helper.look(sounds)

    def __init__(self, window):
        super().__init__(window)
        self._near = (None, None, {})

    def like(self, rel, project):
        """``{rel_path: how near}`` of the sounds to *rel*; {} until it was
        listened to, and when there is nothing to hear in it."""
        if not self.on or self.index is None or self.index.project != project:
            return {}
        if self._near[:2] != (rel, self._changes):
            self._near = (rel, self._changes, self.index.like(rel))
        return self._near[2]

    def heard(self, rel, project):
        return self.index is not None and self.index.project == project \
            and self.index.heard(rel)


class ContentSearchMixin:
    """The tab's part.  A tab says where its files are (``_ci_project``,
    ``_ci_files``) and how to list again (``_ci_relist``)."""

    _CI = PictureIndex

    def _ci_init(self):
        self._ci = self._CI.of(self.window)
        self._ci_sorted = None          # the search a column was clicked in
        self._ci_ranked = False
        self.set(content=dict(EMPTY))
        self._ci.join(self)

    @rpc
    def set_content(self, on):
        """The "Search by content" tick box."""
        self._ci.turn(on, self)
        return True

    @rpc
    def content_stop(self):
        self._ci.stop()
        return True

    @rpc
    def content_go(self):
        self._ci.turn(True, self)
        return True

    def _ci_order(self, query, slots, by_name):
        """The slots that match *query*, and what finds and orders them.

        Returns ``(slots, hits, rank)``: *hits* the files their content found
        beyond their names, *rank* a sort key (names first, then the clearest
        picture) or None when a column decides."""
        found = self._ci.hits(query, self._ci_project()) if query else {}
        named = {s.rel_path for s in slots if by_name(s)}
        hits = {r: z for r, z in found.items() if r not in named}
        slots = [s for s in slots
                 if s.rel_path in named or s.rel_path in hits]
        self._ci_ranked = bool(hits) and self._sort == ("#0", False) \
            and self._ci_sorted != query

        def _rank(s):
            return (-hits.get(s.rel_path, 1e9), s.rel_path.lower())
        return slots, hits, _rank if self._ci_ranked else None

    def _ci_click(self, col, query):
        """A column was clicked: it orders this search's result from now on.
        True when that click only takes over from the best-first order."""
        self._ci_sorted = query
        return self._ci_ranked and col == "#0"

    @staticmethod
    def _ci_shown(slots, hits):
        """The count line's "(25 shown: 3 by name, 22 by content)"."""
        by = sum(1 for s in slots if s.rel_path in hits)
        return "  (%d shown: %d by name, %d by content)" % (
            len(slots), len(slots) - by, by)
