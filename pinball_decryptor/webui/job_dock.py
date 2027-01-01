"""The dock in the status bar: the jobs that carry on when their window is closed (PAD-2765).

The list is kept here and not on the page, as a job can end with no window open and outlives a reload.  The page
(``static/js/core/dock.js``) draws a chip for each job whose window is not on the screen.  A job joins with::

    dock = dock_of(self)
    dock.run("split", "Split vocals and music", "music", name=..., pct=..., text=..., reopen=self._split_again)
    dock.end("split", failed=bool(err))     # or dock.gone("split"): its project closed

and ``dock="split"`` on its window's ``<Modal>``.  ``run`` is for every step of the job, so it goes where the job already
says how far it is.  ``reopen`` shows the window again; it returns "" or why it can't.  Everything here is on the UI loop."""

import logging

from . import compat
from .rpc import rpc

log = logging.getLogger(__name__)


class JobDock:
    """State: ``dock.jobs``, in the order they started: key, run (a number of its own for each start), title, icon, name,
    state ("work", "done" or "failed"), pct (None: not known) and text."""

    ns = "dock"

    def __init__(self, window):
        self.window, self.ctx = window, window.ctx
        self._jobs, self._reopen, self._runs = {}, {}, 0
        self.ctx.store.set(self.ns, jobs=[])

    # ---- what a job calls
    def run(self, key, title, icon, name="", pct=None, text="", reopen=None):
        """The job is at work, this far."""
        was = self._jobs.get(key)
        if was is None or was["state"] != "work":
            self._jobs.pop(key, None)                       # another go: it stands last, as the newest
            self._runs += 1
            was = {"run": self._runs}
        self._reopen[key] = reopen
        self._put(key, {"key": key, "run": was["run"], "title": title, "icon": icon, "name": name, "state": "work",
                        "pct": max(0, min(100, int(pct))) if pct else None, "text": text})

    def end(self, key, failed=False, stopped=False, reopen=None):
        """The job is over.  Nothing happens when it was not at work.  One the user stopped leaves no chip."""
        job = self._jobs.get(key)
        if job is None or job["state"] != "work":
            return
        if stopped and not failed:
            self.gone(key)
            return
        if reopen is not None:
            self._reopen[key] = reopen
        self._put(key, dict(job, state="failed" if failed else "done", pct=None, text=""))

    def gone(self, key):
        """There is nothing of the job left to open."""
        self._reopen.pop(key, None)
        if self._jobs.pop(key, None) is not None:
            self._publish()

    def _put(self, key, job):
        if self._jobs.get(key) != job:
            self._jobs[key] = job
            self._publish()

    def _publish(self):
        self.ctx.store.set(self.ns, jobs=[dict(j) for j in self._jobs.values()])

    def show(self, ns):
        """Go to the tab *ns*: False when the maker that is open has no such tab."""
        svc = self.window.service(ns)
        if svc is None or not getattr(svc, "_visible", False):
            return False
        self.window.select_tab(ns)
        return True

    # ---- what the page calls
    @rpc
    def seen(self, key, run):
        """The window of a job that has ended was on the screen: its chip goes."""
        job = self._jobs.get(key)
        if job is None or job["run"] != run or job["state"] == "work":
            return False
        self.gone(key)
        return True

    @rpc
    def open(self, key):
        """A chip was clicked: the job's window again."""
        job, reopen = self._jobs.get(key), self._reopen.get(key)
        if job is None or reopen is None:
            return False
        why = reopen()
        if not why:
            return True
        if job["state"] != "work" and self._jobs.get(key) is job:
            self.gone(key)
        compat.messagebox.showinfo(job["title"], why)
        return False


class _NoDock:
    """For a tab without a window (tests)."""

    def run(self, *_a, **_kw):
        pass
    end = gone = run

    def show(self, _ns):
        return False


def dock_of(tab):
    """The dock of *tab*'s window."""
    dock = getattr(getattr(tab, "window", None), "dock", None)
    return dock if isinstance(dock, JobDock) else _NoDock()


#: why a window can't be shown: the maker or the project it belongs to is not the one that is open
NOT_HERE = "This belongs to another project. Open that project again to see it."
