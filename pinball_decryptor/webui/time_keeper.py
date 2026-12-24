"""PAD-2343: the points of the project time machine (core/time_machine.py) made while the user works.

One worker thread takes them; the window's loop only decides when.  A point is taken when a project is opened, a while
after a change (:data:`QUIET` seconds of nothing new, at most one every :data:`APART`), and when the app closes.  What
replaces a lot at once (Write, Revert, Reset, an import) asks for one first and waits for it: :meth:`TimeKeeper.first`.
A change nothing told of (a file edited in another program) is found by the look every :data:`LOOK_EVERY` seconds.
"""
import logging
import threading
import time

from ..core import time_machine

log = logging.getLogger(__name__)

TICK_MS = 5000
QUIET = 20.0                # this long without a change before it is kept
APART = 300.0               # at most one point this often
LOOK_EVERY = 60.0           # a look at the files with nothing told
SLOW = 2.0                  # a look that took longer than this...
SLOW_EVERY = 300.0          # ...comes this often
CLOSE_WAIT = 15.0           # the app closing waits this long for the last one

#: the capability that keeps a maker's modes outside the project -> (root key, module) in :func:`_maker`
_CAPS = (("jjp_modes", "jjp"), ("spooky_modes", "spooky"), ("pb_modes", "pb"), ("bof_modes", "bof"),
         ("ap_modes", "ap"), ("dp_modes", "dp"), ("spike1_modes", "s1m"), ("cgc_modes", "cgm"),
         ("pedretti_modes", "pgm"))


def _maker(key):
    if key in ("jjp", "spooky", "pb", "bof"):
        import importlib
        return importlib.import_module("..plugins.%s.custom_modes" % key, __package__)
    from ..plugins import padrules_modes, proc_modes
    return (padrules_modes if key in padrules_modes.MAKERS else proc_modes).maker(key)


def modes_maker(window):
    """``(maker key, card)`` when the open game's modes are kept in the settings folder; ``("", "")`` for the makers
    that keep them in the project.  On the loop."""
    caps = getattr(getattr(window, "current_mfr", None), "capabilities", None)
    for cap, key in _CAPS:
        if getattr(caps, cap, False):
            # Chicago Gaming's modes tab reads the project folder, the others' the selected card
            var = getattr(window, "write_assets_var" if key in ("cgm", "pgm") else "extract_input_var", None)
            try:
                return key, (var.get() or "").strip() if var is not None else ""
            except Exception:                               # noqa: BLE001
                return key, ""
    return "", ""


def mode_roots(key, card):
    """``{root key: folder}`` of the modes of the game on *card*.  Off the loop: it may read the card."""
    if not key or not card:
        return {}
    try:
        cm = _maker(key)
        label = cm.label_for_card(card)
        return {"%s:%s" % (key, label): cm.title_dir(label, seed=False)} if label else {}
    except Exception:                                       # noqa: BLE001 - its modes are left out, not the project
        log.exception("the modes folder of %s", key)
        return {}


class TimeKeeper:
    """*root* is the UI loop (``after`` / ``after_cancel``); *look()*, called on it, answers ``(project, maker key,
    card)`` or None; *say(text, level)* is the log pane, called from any thread."""

    def __init__(self, root, look, say=lambda *_a: None, take=None):
        self._root, self._look, self._say = root, look, say
        self._take = take or time_machine.take
        self._cond = threading.Condition()
        self._timer = None
        self._thread = None
        self._next = None                   # (project, maker key, card) to look at
        self._working = False
        self._closed = False
        self._running = False
        self._held = 0
        self._stop = False                  # the look in hand is not wanted any more
        self._project = None
        self._changed = 0.0                 # when the last change was told; 0: none since the last look
        self._looked = 0.0
        self._point_at = 0.0
        self._every = LOOK_EVERY
        self._told = set()

    # -- from the app -------------------------------------------------------
    def start(self):
        self._tick()

    def poke(self, *_a):
        """Something of the project may have changed (any thread)."""
        self._changed = time.monotonic()

    def set_running(self, running):
        self._running = bool(running)
        if running:
            self._stop = True
        else:
            self.poke()

    def pause(self):
        return _Pause(self)

    def first(self, project, key="", card="", why="", cancel=None, progress=None):
        """Keep how *project* is now, before something replaces a lot of it.  Off the loop, or bounded by *cancel*.
        Returns its newest point's id (or "").  Raises only :class:`time_machine.Cancelled`: a disk that is full
        says so in the log and stops nobody's work."""
        with self.pause():
            return self._keep(project, key, card, why, cancel, progress)

    def close(self, wait=CLOSE_WAIT):
        """The app closes: the last point, no longer than *wait* seconds."""
        try:
            at = self._look()
        except Exception:                                   # noqa: BLE001
            at = None
        with self._cond:
            self._closed = self._stop = True
            timer, self._timer = self._timer, None
            self._root.after_cancel(timer)
            self._cond.notify_all()
            self._cond.wait_for(lambda: not self._working, timeout=5)
            busy = self._working
        if at and not busy and not self._running:
            until = time.monotonic() + wait
            try:
                self._keep(*at, "", lambda: time.monotonic() > until, None)
            except time_machine.Cancelled:
                pass

    # -- the loop's side ----------------------------------------------------
    def _tick(self):
        if self._closed:
            return
        try:
            self._decide()
        except Exception:                                   # noqa: BLE001
            log.exception("time keeper")
        self._timer = self._root.after(TICK_MS, self._tick)

    def _decide(self):
        if self._held or self._running or self._working:
            return
        at = self._look()
        if not at:
            self._project = None
            return
        now = time.monotonic()
        if at[0] != self._project:                          # another project: keep how it was opened
            self._project, self._point_at, self._every = at[0], 0.0, LOOK_EVERY
        elif self._point_at and now - self._point_at < APART:
            return
        elif self._changed:
            if now - self._changed < QUIET:
                return
        elif now - self._looked < self._every:
            return
        with self._cond:
            self._next, self._stop, self._working = at, False, True
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="pad-time-keeper", daemon=True)
                self._thread.start()
            self._cond.notify_all()

    # -- the worker ---------------------------------------------------------
    def _work(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._next is not None or self._closed)
                if self._closed:
                    self._working = False
                    self._cond.notify_all()
                    return
                at, self._next = self._next, None
            try:
                self._changed = 0.0
                began = time.monotonic()
                self._keep(*at, "", lambda: self._stop, None)
                self._looked = time.monotonic()
                self._every = SLOW_EVERY if self._looked - began > SLOW else LOOK_EVERY
            except time_machine.Cancelled:
                self._changed = time.monotonic()
            except Exception:                               # noqa: BLE001
                log.exception("time keeper")
            finally:
                with self._cond:
                    self._working = False
                    self._cond.notify_all()

    def _keep(self, project, key, card, why, cancel, progress):
        try:
            if not time_machine.limit_gb(project):
                return ""
            if time_machine.unfinished(project):
                time_machine.recover(project)
            got = self._take(project, why, mode_roots(key, card), cancel=cancel, progress=progress)
            if got:
                self._point_at = time.monotonic()
            newest = next(iter(time_machine.points(project)), None)
            return newest["id"] if newest else ""
        except time_machine.Cancelled:
            raise
        except time_machine.Busy:
            self.poke()
        except (time_machine.TimeMachineError, OSError) as e:
            log.warning("time machine: %s", e)
            if (project, str(e)) not in self._told:
                self._told.add((project, str(e)))
                self._say("Change history could not keep a copy of the project: %s" % e, "warning")
        return ""


class _Pause:
    """No point is taken inside; the one in hand is given up."""

    def __init__(self, keeper):
        self._k = keeper

    def __enter__(self):
        k = self._k
        with k._cond:
            k._held += 1
            k._stop = True
            k._cond.wait_for(lambda: not k._working, timeout=30)
        return self

    def __exit__(self, *_exc):
        with self._k._cond:
            self._k._held -= 1
        self._k.poke()
        return False
