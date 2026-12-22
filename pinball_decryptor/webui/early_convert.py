"""The worker that converts picks before the build does (PAD-2278;
:mod:`..core.convert_ahead` has the how and why).

One thread, one conversion at a time, its programs below normal priority.  It
looks at the picks again a moment after anything about them is saved, and it
stands aside for everything else: a job the app runs, a staging, an emulator,
the app closing.  Nothing it does is reported; what it could not convert, the
build converts and reports as it always has.
"""

import contextlib
import logging
import os
import threading
import time

from ..core import convert_ahead

log = logging.getLogger(__name__)

SETTLE_MS = 1500            # after the last change
EMULATOR_MS = 15000         # look again while an emulator is up


class Job:
    """The picks at one moment.  *stagings* is ``{kind: fn or None}``: *fn()*
    gives the kind's staging arguments (worked out on the worker, some read
    the project), None says there are no picks.  *facts* is ``{kind: [...]}``,
    all that decides how the kind's picks convert: a dict in it is by rel."""

    def __init__(self, assets_dir, stagings, facts, on_display):
        self.assets_dir = assets_dir
        self.stagings = stagings
        self.facts = facts
        self.on_display = on_display

    def facts_of(self, kind, rel):
        return (self.assets_dir, self.on_display,
                [_of(fact, rel) for fact in self.facts.get(kind) or ()])


def _of(fact, rel):
    if isinstance(fact, dict):
        return fact.get(rel)
    if isinstance(fact, (set, frozenset)):
        return rel in fact
    return fact


class EarlyConverter:
    """*root* is the UI loop (``after`` / ``after_cancel``).  *gather()*,
    called on it, answers a :class:`Job` or None; *busy()*, called anywhere,
    answers whether an emulator is up or starting."""

    def __init__(self, root, gather, busy=lambda: False):
        self._root = root
        self._gather = gather
        self._busy = busy
        self._cond = threading.Condition()
        self._timer = None
        self._thread = None
        self._next = None           # the job to go over to
        self._held = 0              # pause() blocks open
        self._running = False       # a job of the app's is
        self._closed = os.environ.get("PAD_CONVERT_AHEAD") == "0"
        self._working = False
        self._scope = None          # of the conversion in hand
        self._in_hand = None        # its (kind, rel, facts)
        self._failed = set()

    # -- from the app -------------------------------------------------------
    def poke(self, *_a, delay=SETTLE_MS):
        """Something about the picks may have changed (any thread)."""
        with self._cond:
            if self._closed or self._held or self._running:
                return              # looked at again when that ends
            old, self._timer = self._timer, None
            self._root.after_cancel(old)
            self._timer = self._root.after(delay, self._look)

    def set_running(self, running):
        """A job of the app's started or ended."""
        with self._cond:
            self._running = bool(running)
            if running:
                self._stop()
        if not running:
            self.poke()

    @contextlib.contextmanager
    def pause(self):
        """Nothing is converted, and no file of the project read, inside."""
        with self._cond:
            self._held += 1
            self._stop()
            # its programs are killed; at most a picture is being finished
            self._cond.wait_for(lambda: not self._working, timeout=10)
        try:
            yield
        finally:
            with self._cond:
                self._held -= 1
            self.poke()

    def close(self):
        """The app is closing: stop at once, and wait for nothing."""
        with self._cond:
            self._closed = True
            self._stop()
            self._cond.notify_all()

    def idle(self):
        with self._cond:
            return not self._working and self._next is None \
                and self._timer is None

    # -- the loop's side ----------------------------------------------------
    def _blocked(self):
        return self._closed or self._held or self._running

    def _stop(self):
        self._next = None
        if self._scope is not None:
            self._scope.cancel()

    def _look(self):
        with self._cond:
            self._timer = None
            if self._blocked():
                return
        if self._emulator():
            self.poke(delay=EMULATOR_MS)
            return
        try:
            job = self._gather()
        except Exception:                               # noqa: BLE001
            log.debug("gathering the picks", exc_info=True)
            return
        with self._cond:
            if self._blocked():
                return
            if job is None:
                self._stop()
                return
            self._next = job
            if self._scope is not None and self._in_hand is not None:
                kind, rel, facts = self._in_hand
                if job.facts_of(kind, rel) != facts:
                    self._scope.cancel()    # not what is wanted any more
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._work, name="pad-convert-ahead", daemon=True)
                self._thread.start()
            self._cond.notify_all()

    def _emulator(self):
        try:
            return bool(self._busy())
        except Exception:                               # noqa: BLE001
            return False

    # -- the worker ---------------------------------------------------------
    def _work(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._next or self._closed)
                if self._closed:
                    return
                job, self._next = self._next, None
                self._working = True
            try:
                self._convert(job)
            except Exception:                           # noqa: BLE001
                log.debug("converting ahead", exc_info=True)
            finally:
                with self._cond:
                    self._working = False
                    self._scope = self._in_hand = None
                    self._cond.notify_all()

    def _convert(self, job):
        def over():
            return (self._next is not None or self._blocked()
                    or self._emulator())

        def scope(item, scope):
            with self._cond:
                self._scope = scope
                self._in_hand = item and (item.kind, item.rel,
                                          job.facts_of(item.kind, item.rel))
                if scope is not None and self._blocked():
                    scope.cancel()

        stagings = {}
        for kind, staging in job.stagings.items():
            if over():
                break
            stagings[kind] = staging and staging()
        else:
            convert_ahead.run(
                job.assets_dir, stagings,
                convert_ahead.project_colour(job.assets_dir, job.on_display),
                cancel_cb=over, stop_cb=self._emulator, scope_cb=scope,
                failed=self._failed,
                # pictures are converted by the app itself, not a program of
                # low priority: half the time is left to the window
                rest=lambda took: time.sleep(min(took, 0.25)))
        if self._emulator():
            self.poke(delay=EMULATOR_MS)
