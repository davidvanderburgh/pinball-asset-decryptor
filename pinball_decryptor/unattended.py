"""Jobs nobody is watching (PAD-2291, and with :mod:`.overnight` PAD-2553).

:class:`JobWatch` looks after any job: it keeps the computer awake, fills the taskbar button and sends the notice at the
end.  :class:`QueueRunner` builds the projects of ``core/build_queue.py`` one after another, each the way a press of
Build would: the project is opened, the Write tab's fields are set, and the app's own ``_start_write`` runs with
``core.build_queue.Answers`` in place of its dialogs.  Afterwards the project that was open is opened again
(:class:`Home`).

Everything here runs on the UI loop.
"""

import contextlib
import logging
import os
import threading
import time

from .core import build_queue, desktop_notice
from .core.build_queue import BUILDING, CANCELED, DONE, FAILED, NEEDS_YOU
from .core.keep_awake import KeepAwake
from .core.messages import UiCallMsg
from .webui import compat
from .webui.taskbar import Taskbar

log = logging.getLogger(__name__)

KEEP_AWAKE_KEY, NOTICE_KEY = "keep_awake", "job_notice"
#: a job shorter than this was watched, or is not worth a notice
NOTICE_AFTER_S = 60
#: the window's fields a queued build borrows; put back in this order (the input mirrors into the original, the project
#: folder into the build location, so the plainer ones come first)
FIELDS = ("extract_input_var", "extract_output_var", "write_upd_var", "write_assets_var", "write_input_source_var",
          "write_output_var", "write_filename_var")
OPTION_FIELDS = {"card_size": "write_card_size_var", "card_fit": "write_card_fit_var",
                 "card_fit_spare": "write_card_fit_spare_var", "text_grow": "write_text_grow_var",
                 "version_auto": "write_version_auto_var", "version_date": "write_version_date_var"}


def first_line(text, most=200):
    line = next((s.strip() for s in str(text or "").splitlines() if s.strip()), "")
    return line if len(line) <= most else line[:most - 1].rstrip() + "…"


class JobWatch:
    def __init__(self, app):
        self.app = app
        self._awake = KeepAwake("Pinball Asset Decryptor is running a job")
        self.taskbar = Taskbar(self._hwnd)
        self.overall = None                             # the queue's own idea of how far, or None
        self.page_in_front = True                       # as the page last said (macOS, Linux)
        self._running = self._failed = self._told = False

    def _hwnd(self):
        from .webui import winbrand
        host = getattr(self.app.window.ctx, "host", None)
        win = getattr(host, "window", None)
        return winbrand._hwnd(win) if win is not None else None

    def _setting(self, key):
        return bool((getattr(self.app, "_settings", None) or {}).get(key, True))

    # a job starts, moves and stops ------------------------------------------
    def running(self, on):
        self._running = bool(on)
        if on:
            self._failed = False
            self.progress(None)
        elif self._failed:
            self.taskbar.failed()
        elif self.overall is None:
            self.taskbar.clear()
        self.settle()

    def settle(self):
        """Hold the computer awake, or let it go, as the job, the queue and the setting say now."""
        builds, overnight = getattr(self.app, "builds", None), getattr(self.app, "overnight", None)
        busy = self._running or (builds is not None and builds.active) or (overnight is not None and overnight.awake)
        if busy and self._setting(KEEP_AWAKE_KEY):
            self._awake.acquire()
            if not self._told:
                self.app.root.after(1500, self._check_awake)
        else:
            self._awake.release()

    def _check_awake(self):
        if self._awake._held and not self._told and not self._awake.granted():
            self._told = True
            self.app.window.append_log(
                "This computer may go to sleep while the job runs: the system did not let PAD keep it awake.",
                "warning")

    def progress(self, pct):
        self.taskbar.progress(self.overall(pct) if self.overall is not None else pct)

    def in_front(self):
        front = self.taskbar.in_front()
        return self.page_in_front if front is None else front

    # it ended ---------------------------------------------------------------
    def finished(self, name, success, canceled, summary, elapsed):
        """Before the app's own dialog about it, which waits for a click."""
        if canceled:
            return
        self._failed = not success
        if elapsed >= NOTICE_AFTER_S and not self.in_front():
            self.notice("%s %s" % (name, "finished" if success else "failed"), first_line(summary))

    def notice(self, title, text):
        if not self._setting(NOTICE_KEY):
            return
        desktop_notice.send(title, text)
        self.taskbar.flash()

    def close(self):
        self._running = False
        self._awake.release()
        self.taskbar.clear()


class Home:
    """The project and the fields the user had on screen, put away while a job of PAD's own uses the window."""

    def __init__(self, app):
        self.app = app
        self.driving = False                            # the window shows a job's project, not the user's
        self._was = None

    def _var(self, name):
        return getattr(self.app.window, name, None)

    def put(self, values):
        for name, value in values.items():
            var = self._var(name)
            if var is not None and value is not None and var.get() != value:
                var.set(value)

    def era(self, mfr, era):
        """*mfr* in the era *era*, with the open project's fields left alone."""
        if mfr is not None and era and hasattr(mfr, "set_era") and getattr(mfr, "_era", "") != era:
            mfr.set_era(era)
            self.app.window.apply_manufacturer(mfr, reset_era=False)
            self.app._recheck_prereqs()

    def leave(self):
        if self.driving:
            return
        app = self.app
        app.save_project_state(app._project_path)
        app._save_settings()                            # with no project open, this holds what is on screen
        names = FIELDS + tuple(OPTION_FIELDS.values())
        self._was = {
            "mfr": app._current_mfr, "era": getattr(app._current_mfr, "_era", ""), "project": app._project_path,
            "options": app.window.get_extract_options(),
            "values": {n: self._var(n).get() for n in names if self._var(n) is not None}}
        self.driving = True

    def back(self):
        if not self.driving:
            return
        from .core import project_file
        app, win, home = self.app, self.app.window, self._was
        try:
            with compat.unattended(build_queue.Answers()):
                data = None
                if home["project"]:
                    with contextlib.suppress(OSError, ValueError):
                        data = project_file.load_anchor(home["project"])
                if data is not None:
                    app._apply_project_folder(home["project"], data)
                else:
                    app._close_active_project()
                    if home["mfr"] is not None and app._current_mfr is not home["mfr"]:
                        app._on_manufacturer_change(home["mfr"])
                    app.apply_project_fields(app._settings.get("project_fields") or {})
                    app.restore_multiboot_state("", startup=False)
                    win.set_extract_options(home["options"])
                self.era(home["mfr"], home["era"])
                self.put(home["values"])
        except Exception:                               # noqa: BLE001
            log.exception("could not open the project from before the job")
        finally:
            self.driving, self._was = False, None
        app._save_settings()


class QueueRunner:
    def __init__(self, app, path, save=True):
        self.app = app
        self.queue = build_queue.BuildQueue(path, save=save)
        self.active = False                             # Start was pressed and there is more to do
        self.home = Home(app)
        self.stop_after = False
        self.current = None
        self.batch = []                                 # ids run since Start
        self._far = 0.0                                 # how full the taskbar button has been
        self._answers = None
        self._own_run = False
        self.changed = lambda: None                     # the Build queue window redraws

    @property
    def driving(self):
        """The window shows the queue's projects, not the user's."""
        return self.home.driving

    # the user's side --------------------------------------------------------
    def start(self):
        if self.active or not self.queue.waiting():
            return False
        self.active, self.stop_after, self.batch, self._far = True, False, [], 0.0
        self.app.jobs.settle()
        self._next()
        return True

    def stop(self, on=True):
        """Finish the build that is running, then stop."""
        self.stop_after = bool(on)
        if self.current is None and on:
            self._finish()
        self.changed()

    def position(self):
        """(this build's number, how many) since Start."""
        ahead = 0 if self.stop_after else len(self.queue.waiting())
        return len(self.batch), len(self.batch) + ahead

    def _overall(self, pct):
        at, of = self.position()
        if not of:
            return None
        # a build's own steps start over at 0; the button only goes forward
        self._far = max(self._far, (max(at - 1, 0) * 100.0 + (pct or 0)) / of)
        return self._far

    def owns_run(self):
        return self._own_run

    # one after another ------------------------------------------------------
    def _next(self):
        if not self.active:
            return
        waiting = self.queue.waiting()
        if self.stop_after or not waiting:
            self._finish()
            return
        overnight = getattr(self.app, "overnight", None)
        # the user's own job comes first, and an update PAD is building overnight has the window
        if self.app.window._is_running() or (overnight is not None and overnight.driving):
            self.changed()
            self.app.root.after(1000, self._next)
            return
        row = self.current = waiting[0]
        self.batch.append(row["id"])
        self.queue.begin(row)
        self.changed()
        mfr = self._maker(row["mfr"])

        def look():
            era = ""
            try:
                era = getattr(mfr.detect(row["original"]), "era", "") or ""
            except Exception:                           # noqa: BLE001 - the build says what is wrong with it
                log.debug("era of %s", row["original"], exc_info=True)
            self.app.msg_queue.put(UiCallMsg(lambda: self._begin(row, era)))
        if mfr is None or not os.path.isfile(row["original"]):
            self._begin(row, "")
        else:
            threading.Thread(target=look, name="queue-era", daemon=True).start()

    @staticmethod
    def _maker(key):
        from .core.registry import get_manufacturer
        return get_manufacturer(key)

    def _begin(self, row, era):
        if row is not self.current or not self.active:
            return
        app = self.app
        if app.window._is_running():
            app.root.after(1000, lambda: self._begin(row, era))
            return
        self._answers = build_queue.Answers(row["agreed"])
        try:
            with compat.unattended(self._answers):
                problem = self._drive(row, era)
        except Exception as e:                          # noqa: BLE001 - the next build still gets its turn
            log.exception("queued build of %s", row["folder"])
            problem = "%s: %s" % (type(e).__name__, e)
        if app.window._is_running():
            self._own_run = True
            self.changed()
            return
        title, text = self._answers.asked or ("", "")
        if self._answers.asked:
            self._ended(row, NEEDS_YOU, text or title, title if self._answers.can_agree else "")
        elif problem:
            self._ended(row, FAILED, problem)
        else:
            self._ended(row, FAILED, self._answers.said[-1][1] if self._answers.said else "The build did not start.")

    def _drive(self, row, era):
        """Open the row's project, set the Write tab and press Build.  Returns why it can't, or None."""
        from .core import project_file
        app = self.app
        mfr = self._maker(row["mfr"])
        if mfr is None:
            return "This project is for a manufacturer this app doesn't have loaded: %s" % row["mfr"]
        try:
            data = project_file.load_anchor(row["folder"])
        except (OSError, ValueError):
            return "The project folder could not be read: %s" % row["folder"]
        if data.get("archived"):
            return "This project is archived. Open it to extract it again, then build it."
        self.home.leave()
        app.jobs.overall = self._overall
        app._apply_project_folder(row["folder"], data)
        self.home.era(mfr, era)                         # the same maker's last project left its own era behind
        self.home.put({"write_input_source_var": "iso", "write_upd_var": row["original"],
                       "write_output_var": row["output_dir"]})
        self.home.put({OPTION_FIELDS[k]: v for k, v in row["options"].items() if k in OPTION_FIELDS})
        if row["filename"]:
            self.home.put({"write_filename_var": row["filename"]})
        app._start_write()
        return None

    def finished(self, success, summary, canceled):
        """The queue's own build ended: the app's usual clean-up, its dialogs answered, then the next one."""
        row, app = self.current, self.app
        self._own_run = False
        answers = self._answers = build_queue.Answers()
        try:
            with compat.unattended(answers):
                app._on_done(success, summary)
        except Exception:                               # noqa: BLE001
            log.exception("the end of a queued build")
            app.window.set_running(False, mode="write")
        if canceled:
            self.stop_after = True
            self._ended(row, CANCELED, "")
        elif success:
            warned = [text for title, text in answers.said if title != "Write Complete"]
            row["output"] = getattr(app, "_last_build_output", None) or row["output"]
            self._ended(row, DONE, "\n\n".join(warned))
        else:
            self._ended(row, FAILED, "\n\n".join([str(summary)] + answers.offers))

    def _ended(self, row, state, note="", question=""):
        self.queue.end(row, state, note, question)
        self.current = None
        at, of = self.position()
        name = row["name"]
        if state == DONE:
            self.app.jobs.notice("Built: %s" % name, "%sBuild %d of %d." % (
                "With a warning, see the build queue. " if note else "", at, of))
        elif state == FAILED:
            self.app.jobs.notice("Not built: %s" % name, first_line(note))
        elif state == NEEDS_YOU:
            self.app.jobs.notice("Needs you: %s" % name, first_line(" ".join(str(note).split())))
        self.changed()
        self.app.root.after(0, self._next)

    def _finish(self):
        ran = [r for r in (self.queue.get(i) for i in self.batch) if r is not None]
        self.active = self.stop_after = False
        self.current = None
        self.home.back()
        jobs = self.app.jobs
        jobs.overall = None
        built = sum(r["state"] == DONE for r in ran)
        if any(r["state"] in (FAILED, NEEDS_YOU) for r in ran):
            jobs.taskbar.failed()
        else:
            jobs.taskbar.clear()
        jobs.settle()
        if len(ran) > 1 and not any(r["state"] == CANCELED for r in ran):
            left = ", ".join(r["name"] for r in ran if r["state"] != DONE)
            jobs.notice("Build queue finished", "%d of %d built.%s" % (
                built, len(ran), " Look at: %s." % left if left else ""))
        if ran:
            self.app.window.append_log("Build queue: %d of %d built." % (built, len(ran)),
                                       "success" if built == len(ran) else "warning")
        self.changed()

    def close(self):
        """The app is closing: the build that is running starts over next time."""
        if self.current is not None:
            self.queue.update(self.current, state=build_queue.WAITING, started=None)
        self.active = False


__all__ = ["BUILDING", "Home", "JobWatch", "QueueRunner"]
