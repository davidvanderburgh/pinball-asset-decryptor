"""PAD-2770: Start on an Emulate tab plays the open project, with no Write.

The maker's own Write works out the project's changes (``core/lay_over.py``) and the rig lays them over the stock game
it keeps unpacked (``tools/xbox_emu/project.sh``).  The tab shows one tick box for it, on by default.

It plays the project when the tab's file is the project's original, or no file is picked.  Any other file, such as an
update built with Write, plays as it is, and the line under the tick box says so.

A tab mixes this in, calls ``_init_project()`` with its file field, asks ``_project_job()`` on the UI loop when it
starts, and on its worker puts ``_project_env(job)`` in the start's environment (None: the start ends there), with
``_project_end(job)`` after it.
"""

import os
import shutil
import time

from . import compat
from . import rig as _rig
from .rpc import rpc
from ..core import lay_over, pad_temp, staging_work
from ..core.boot_steps import EDITS

PROJECT_LABEL = "Play my project's changes, without a Write"
PROJECT_TIP = ("Start puts your project's changes over the original game and plays that. No update "
               "file is made, and the original game stays as it is. On by default. Untick it to play "
               "the file above as it is.")
NO_PROJECT = "No project is open, so the file above plays as it is."
NO_BASELINE = ("This project folder has no record of the original files, so the file above plays as it is. "
               "Extract the game again to get one.")
NO_ORIGINAL = "The Write tab has no original game file for this project, so the file above plays as it is."
GONE_ORIGINAL = "The project's original game file can't be found, so the file above plays as it is:\n%s"
OTHER_FILE = "The file above isn't this project's original game, so it plays as it is, without your project's changes."
PLAYS = "Start plays %s with your project's changes. Nothing is written."
PROJECT_EXIT = 16               # tools/xbox_emu/project.sh
PROJECT_EXIT_TEXT = ("Your project's changes could not be laid over the game. The log says why. Untick \"%s\" to "
                     "play the original." % PROJECT_LABEL)
USE_LABEL = "Play the project"


class Job:
    """One start of the project."""

    def __init__(self, original, assets):
        self.original, self.assets = original, assets
        self.folder = ""
        self.lay = self.pipeline = self.tracker = None
        self.canceled = False
        self.made = None            # (done, what it said) from the pipeline


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class PlayProjectMixin:
    _project_now = None
    _project_field = None

    def _init_project(self, field):
        """*field* is the tab's variable with the game's file."""
        self._project_field = field
        self.project_var = self.var("project", "bool", True)
        self.set(project_label=PROJECT_LABEL, project_tip=PROJECT_TIP, project_use_label=USE_LABEL,
                 project_note="", project_use=False, project_on=False, project_tone="")
        for var in (self.project_var, field):
            var.trace_add("write", lambda *_a: self._project_show())
        self._project_watched = False

    # -- what Start would do -------------------------------------------------
    def _project_folders(self):
        def value(name):
            var = getattr(self.window, name, None)
            try:
                return (var.get() or "").strip() if var is not None else ""
            except Exception:                              # noqa: BLE001
                return ""
        return value("write_upd_var"), value("write_assets_var")

    def _project_why_not(self, picked):
        """(the original, the project, None) when a start with *picked* in the field plays the project, else
        (original, project, why not)."""
        original, assets = self._project_folders()
        mfr = self.mfr
        if not assets or not os.path.isdir(assets) or mfr is None:
            return original, assets, NO_PROJECT
        if not os.path.isfile(os.path.join(assets, lay_over.BASELINE)):
            return original, assets, NO_BASELINE
        if not original:
            return original, assets, NO_ORIGINAL
        if not os.path.isfile(original):
            return original, assets, GONE_ORIGINAL % original
        why = mfr.plays_project(original)
        if why:
            return original, assets, "This game plays from its file only: %s." % why
        if picked and not same_file(picked, original):
            return original, assets, OTHER_FILE
        return original, assets, None

    def _project_picked(self):
        return (self._project_field.get() or "").strip()

    def _project_show(self):
        """The line under the tick box."""
        if not self._project_watched:
            self._project_watch()
        original, _assets, why = self._project_why_not(self._project_picked())
        on = bool(self.project_var.get())
        self.set(project_on=on and why is None,
                 project_note="" if not on else why or PLAYS % os.path.basename(original),
                 project_tone="" if why is None else "warn" if why == OTHER_FILE else "",
                 project_use=on and why == OTHER_FILE)

    def _project_watch(self):
        """Another project, or another original on the Write tab, changes the line."""
        for name in ("write_upd_var", "write_assets_var"):
            var = getattr(self.window, name, None)
            if var is None:
                return                      # the Write tab is not built yet
        self._project_watched = True
        for name in ("write_upd_var", "write_assets_var"):
            getattr(self.window, name).trace_add("write", lambda *_a: self._project_show())

    @rpc
    def project_use(self):
        """Play the project: its own original in the tab's file field."""
        original, _assets = self._project_folders()
        if not original or self._busy:
            return False
        self.project_var.set(True)
        self._project_field.set(original)
        return True

    # -- a start ---------------------------------------------------------------
    def _project_job(self, picked=None):
        """The job of a start that plays the project, None for one that plays its file, False for one that can't
        begin now.  On the UI loop."""
        if not self.project_var.get():
            return None
        original, assets, why = self._project_why_not(self._project_picked() if picked is None else picked)
        if why:
            self._log("%s%s" % (self.LOG_PREFIX, why.replace("\n", " ")))
            return None
        from ..core.extract_feed import active_feed
        if active_feed(assets) is not None or getattr(self.window, "_running", False):
            compat.messagebox.showinfo(
                "Emulate", "The app is still working on a project. Start again when it has finished, or untick "
                "\"%s\"." % PROJECT_LABEL)
            return False
        job = Job(original, assets)
        make = self.window.cb["on_play_project"]
        job.folder = pad_temp.mkdtemp(prefix="pad_play_")
        job.lay = lay_over.LayOver(job.folder)

        def phase(_i):
            pass

        def progress(done, total, _what=""):
            if total:
                self._project_say(EDITS.words, 100.0 * done / total)

        def done(ok, said=""):
            job.made = (bool(ok), said or "")
        try:
            job.pipeline = make(job.original, job.assets, job.lay, self._project_log, phase, progress, done)
        except Exception as exc:                           # noqa: BLE001
            self._project_end(job)
            compat.messagebox.showerror("Emulate", "Your project's changes could not be prepared: %s" % exc)
            return False
        self._project_now = job
        return job

    def _project_log(self, text, _level="info"):
        self._log(self.LOG_PREFIX + str(text).strip())

    def _project_say(self, words, pct):
        """The Your edits step's words and how far it is, at most five times a second."""
        now = time.monotonic()
        if now - getattr(self, "_project_said", 0) < 0.2:
            return
        self._project_said = now
        self._post(self._project_light, words, pct)

    def _project_light(self, words="", pct=None):
        if self._boot_under_way() and not self._cancelling:
            self._boot.before(EDITS, words, pct)
            self._boot_paint()

    def _project_cancel(self):
        """Cancel was pressed."""
        job = self._project_now
        if job is not None:
            job.canceled = True
            if job.pipeline is not None:
                job.pipeline.cancel()

    def _project_env(self, job):
        """What the start's environment gets so that it plays *job*, [] when the project has no changes, None when the
        start ends here (said and marked already).  On the start's worker."""
        if not job:
            return []
        t0 = time.monotonic()
        self._post(self._project_light)
        why = self._project_stage(job)
        if why is None and not job.canceled:
            self._log("%spreparing your project's changes: %s" % (self.LOG_PREFIX, job.assets))
            job.pipeline.run()
            ok, said = job.made or (False, "it stopped early. The log says why")
            why = None if ok else said
        if job.canceled or self._cancelling:
            return None
        if why:
            self._log("%snot started: %s" % (self.LOG_PREFIX, why))
            self._post(self._boot_fail, "Your project's changes could not be prepared: %s" % why)
            return None
        for note in job.lay.notes:
            self._project_log(note)
        if not job.lay:
            self._log("%syour project has no changes yet, so the original game plays." % self.LOG_PREFIX)
            return []
        folder = job.lay.write(_rig.wsl_path, carry=self._box_core.in_box())
        n = job.lay.changed
        self._log("%s%s over the original game, ready in %.1f s. Nothing was written."
                  % (self.LOG_PREFIX, "%d changed file%s" % (n, "" if n == 1 else "s") if n else "your changes",
                     time.monotonic() - t0))
        return ["PAD_PROJECT=%s" % _rig.wsl_path(folder)]

    def _project_stopped(self):
        """After ``_project_env`` gave None: what a canceled start says and clears."""
        self._started_here = False
        if self._cancelling:
            self._log("%sstart canceled." % self.LOG_PREFIX)
            self._post(self._boot_clear)

    def _project_end(self, job):
        if job:
            if self._project_now is job:
                self._project_now = None
            shutil.rmtree(job.folder, ignore_errors=True)

    def _project_stage(self, job):
        """Put what is assigned on the Replace tabs in the project, as a Write does.  Why it can't, or None."""
        stage = self.window.cb.get("on_stage_pending")
        if stage is None:
            return None

        def confirm(work):
            if not self._project_confirm(work):
                return False
            if work:
                job.tracker = staging_work.Tracker(work)
            return True

        def progress(kind, i, total, rel=""):
            if job.tracker is not None and not job.canceled:
                self._project_say(*job.tracker.step(kind, i, total, rel))
        try:
            got = stage(job.assets, cancel_cb=lambda: job.canceled or self._stopped,
                        progress_cb=progress, confirm_cb=confirm)
        except Exception as exc:                           # noqa: BLE001
            return "the replacements you assigned could not be applied: %s" % exc
        finally:
            if job.tracker is not None:
                job.tracker.finish(cancelled=job.canceled)
        if got is None:
            return "nothing was converted, and your project is as it was."
        pending, staged, failures = got
        if staged:
            self._log("%sapplied %d replacement%s you assigned on the Replace tabs."
                      % (self.LOG_PREFIX, staged, "" if staged == 1 else "s"))
            notify = getattr(self.window, "folder_staged", None)
            if callable(notify):
                self._post(notify, job.assets)
        if pending and not staged and not job.canceled:
            return ("none of the %d replacements you assigned could be applied. %s"
                    % (pending, "; ".join("%s: %s" % tuple(f[:2]) for f in failures[:3])))
        for what, err in [tuple(f[:2]) for f in failures[:10]]:
            self._log("%sleft out: %s: %s" % (self.LOG_PREFIX, what, err))
        return None

    def _project_confirm(self, work):
        """Ask before a conversion that takes a minute or more."""
        if not work:
            return True
        secs = staging_work.estimate(work)
        if not work.clips or secs < staging_work.ASK_FROM_S:
            return True
        what = work.says()
        return bool(compat.messagebox.askyesno(
            "Before the game starts",
            "%s to be converted before the game can start. That takes %s on this PC, once.\n\nConvert now?"
            % (what[:1].upper() + what[1:] + (" has" if len(work.clips) + work.pictures == 1 else " have"),
               staging_work.say_time(secs))))
