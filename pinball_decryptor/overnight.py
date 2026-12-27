"""The overnight run (PAD-2553): one machine after another, the way Get and Update to on My machines do it by hand.

Which machine and what is remembered of it is :mod:`.core.overnight`.  Here the maker's file is downloaded with the
``shellx`` service's own download, the machine's project is opened (the user's is put away, :class:`.unattended.Home`)
and ``App._start_machine_update`` runs with a :class:`Run` that answers what the user would be asked.  A multi-boot
card is updated on a copy beside it.  What comes out is kept as the machine's ``ready`` build; the machine's row, its
card and the machine itself are not touched.

Everything here runs on the UI loop unless it says otherwise.
"""

import logging
import os
import shutil
import threading
import time

from .core import build_queue, machines
from .core import overnight as rules
from .core.game_update import UpdateRefused
from .unattended import Home, first_line
from .webui import compat

log = logging.getLogger(__name__)

FIRST_MS, EVERY_MS = 20 * 1000, 10 * 60 * 1000
#: between two looks at the Multi-boot tab, which has no word for "it failed"
PANEL_MS = 2000
#: the room a maker's packed file needs, in times its size: its project, the build and what is unpacked on the way
PACKED = 5
#: how long after the end of a run its results may take
RESULTS_MS = 10 * 1000


def unused(path, ext=None):
    """*path*, or the next free ``name (2).raw``."""
    ext = ext or os.path.splitext(path)[1]
    stem, out, n = path[:len(path) - len(ext)], path, 2
    while os.path.exists(out):
        out = "%s (%d)%s" % (stem, n, ext)
        n += 1
    return out


def unused_folder(path):
    """*path*, or the next free ``name (2)``."""
    out, n = path, 2
    while os.path.exists(out):
        out = "%s (%d)" % (path, n)
        n += 1
    return out


def card_stem(card):
    """A card's file name without its ending, ``.multi.raw`` counted as one."""
    name = os.path.basename(card)
    for ext in (".multi.raw", ".raw", ".img", ".multi.iso", ".iso", ".fun", ".pkg", ".upd", ".zip"):
        if name.lower().endswith(ext):
            return name[:-len(ext)]
    return name


def remove(paths):
    """Delete files and folders this module made (any thread)."""
    for p in paths:
        try:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.remove(p)
        except OSError:
            log.warning("could not remove %s", p, exc_info=True)


class Run:
    """One machine's update.  ``app.py`` calls this in place of asking the user, and tells it how each step ended."""

    def __init__(self, runner, row, record):
        self.runner, self.row, self.record = runner, row, record
        self.app = runner.app
        self.answers = build_queue.Answers()
        self.over = self.canceled = False
        self.waits = False                              # a run of ours ended, and its results are on their way
        self.raw = ""
        self.copy = ""                                  # the copy of a multi-boot card
        self.note = ""                                  # what to do before the build goes on the machine
        self.new = []                                   # projects this run made, not an earlier night's
        self._left = {}                                 # project -> lines
        self._idle = 0

    # what app.py asks -------------------------------------------------------
    def prepare(self, job):
        """Before *job* starts (any thread): nothing the user has is written over."""
        ws, t = job["workspace"], self.record
        if os.path.exists(ws) and ws not in t["made"]:
            raise UpdateRefused("There is already a project for the new version, and it was left alone: %s" % ws)
        made = job["output"]
        if job.get("own_folder"):                       # the machine wants this very file name
            made = unused_folder(os.path.dirname(job["output"]))
            job["output"] = os.path.join(made, os.path.basename(job["output"]))
        else:
            made = job["output"] = unused(job["output"])
        if ws not in t["made"]:
            t["made"].append(ws)
            self.new.append(ws)
        t["partial"].append(made)
        self.runner.save()

    def fresh_name(self, label):
        """Where a new multi-boot card goes, when the new version doesn't fit the old one's layout."""
        out = unused(os.path.join(os.path.dirname(self.row["card"]), "%s (%s).multi.raw" % (
            card_stem(self.row["card"]), label)), ".multi.raw")
        self.record["partial"].append(out)
        self.runner.save()
        return out

    def report(self, ws, report):
        """What can't be carried (any thread).  It is built without."""
        self.more(ws, list(report["left_out"]) + ([report["modes"]] if report["modes"] else []))

    def more(self, ws, lines):
        self._left.setdefault(ws, []).extend(" ".join(str(s).split()) for s in lines)

    def left_out(self):
        many = len(self.record["made"]) > 1
        return [("%s: %s" % (os.path.basename(ws), s) if many and ws else s)
                for ws, lines in self._left.items() for s in lines]

    # how it goes ------------------------------------------------------------
    def begin_run(self):
        """The window's run that starts now is this one's."""
        self.runner.own_run = True

    def stopped(self, results):
        """True, and it is over, when the user pressed Cancel."""
        self.waits = False
        if self.over:
            return True
        if self.canceled or any(st == "cancelled" for _j, st, _d in results):
            self.fail("", canceled=True)
            return True
        return False

    def ended(self, results):
        """The update of a one-game card is through."""
        if self.stopped(results):
            return
        job, state, detail = results[0] if results else ({}, "failed", "")
        if state == "ok":
            self.built(job["output"])
        else:
            self.fail(detail, refused=state == "skipped")

    def multi_ended(self, card, _replaced=None, _plan=None):
        self.built(card)

    def watch(self, panel):
        """The Multi-boot tab writes the card; it only says so when that went well."""
        if self.over:
            return
        self._idle = 0 if getattr(panel, "_busy", False) else self._idle + 1
        if self._idle < 2:
            self.app.root.after(PANEL_MS, lambda: self.watch(panel))
            return
        self.fail(getattr(panel, "_msg", "") or "", canceled=bool(panel.run_cancelled()))

    def built(self, build):
        if not self.over:
            self.over = True
            self.runner._built(self, build)

    def fail(self, text, refused=False, canceled=False, waiting=False):
        if not self.over:
            self.over = True
            self.runner._end(self, rules.CANCELED if canceled else rules.WAITING if waiting
                             else rules.REFUSED if refused else rules.FAILED, first_line(text, 400))


class OvernightRunner:
    def __init__(self, app, path, save=True):
        self.app, self.path, self._save = app, path, bool(save)
        self.home = Home(app)
        self.current = None                             # the Run that is on
        self.own_run = False                            # the window's run belongs to it
        self.last_used = time.time()
        self.waiting = False                            # something is to be built tonight
        self.now = time.time
        self._timer = False
        self._shell = None                              # the view and tab the user had
        self.state = rules.blank()
        self._read()

    # what others ask --------------------------------------------------------
    @property
    def active(self):
        return self.current is not None

    @property
    def driving(self):
        """The window shows a machine's project, not the user's."""
        return self.home.driving

    @property
    def awake(self):
        """Whether the computer is to stay awake: a run is on, or one is due tonight."""
        return self.active or self.waiting

    def owns_run(self):
        return self.own_run

    def _svc(self):
        return self.app.window.service("shellx")

    def _settings(self):
        return getattr(self.app, "_settings", None) or {}

    # the record -------------------------------------------------------------
    def save(self):
        if self._save:
            rules.save(self.path, self.state)

    def _read(self):
        """The record as it is on disk: another PAD window may have written it."""
        if not self._save and os.environ.get("PAD_UI_CAPTURE") is None:
            return
        self.state = rules.load(self.path)
        gone, partial = [t for t in self.state["tried"].values() if t.pop("closed", False)], []
        for t in gone:
            partial += t["partial"]
            t["partial"] = []
            rules.add_notice(self.state, rules.failed_line(t), False, self.now())
            self.state["notice"]["due"] = self.now()
        if gone:
            self.save()
        if partial and self._save:
            threading.Thread(target=remove, args=(partial,), name="overnight-tidy", daemon=True).start()

    # the clock --------------------------------------------------------------
    def start(self):
        """Called once the window is up."""
        if not self._timer:
            self._timer = True
            self.app.root.after(FIRST_MS, self._tick)

    def _tick(self):
        try:
            self.tick()
        except Exception:                               # noqa: BLE001 - the next look comes anyway
            log.exception("overnight updates")
        finally:
            self.app.root.after(EVERY_MS, self._tick)

    def free(self):
        """Nothing is going on in the app and nobody is using it."""
        app, svc = self.app, self._svc()
        panel = getattr(app.window, "_multiboot_panel", None)
        dialogs = getattr(app.window.ctx, "dialogs", None)
        return not (app.window._is_running() or app.builds.active or svc._sg_busy() or svc._mach_checking
                    or getattr(panel, "_busy", False) or getattr(dialogs, "_pending", None)
                    or not rules.idle(self.now(), self.last_used))

    def look(self):
        """Is there something to build tonight?  Then the computer stays awake for it.  -> the rows and the night."""
        settings, svc = self._settings(), self._svc()
        rows = svc.get("machines")["rows"] if rules.on(settings) else []
        night = rules.night_of(self.now(), settings)
        waiting = bool(rules.pick(rows, self.state, night, likely=True))
        if waiting != self.waiting:
            self.waiting = waiting
            self.app.jobs.settle()
        return rows, night

    def tick(self):
        from .core import code_watch
        if self.active:
            return
        self._read()
        self._morning()
        settings, svc, now = self._settings(), self._svc(), self.now()
        rows, night = self.look()
        if not rules.on(settings) or not rules.in_window(now, settings) or self.state["stopped"] == night \
                or not code_watch.allowed() or not self.free():
            return
        if svc._machines_check(force=False):            # the makers' pages first; the next look builds
            self.app.root.after(60 * 1000, self.tick)
            return
        todo = rules.pick(rows, self.state, night)
        if todo:
            self.begin(todo[0], night)

    # the notice -------------------------------------------------------------
    def _morning(self):
        """The notice about the night, once, from eight o'clock."""
        n = self.state["notice"]
        if n and not n["told"] and self.now() >= n["due"]:
            n["told"] = True
            self.save()
            self.app.jobs.notice("Update ready" if n["ok"] else "Overnight updates", rules.notice_text(n))

    def used(self):
        """The user is at the window."""
        self.last_used = self.now()
        n = self.state["notice"]
        if n and not self.active:
            self.state["notice"] = None
            self.save()
            self.app.window.toast(rules.notice_text(n), "success" if n["ok"] else "warning", ms=20000)

    # one machine ------------------------------------------------------------
    def begin(self, row, night):
        from .webui.shellx_get import DIR_KEY
        settings, svc = self._settings(), self._svc()
        run = self.current = Run(self, row, rules.begin(self.state, row, night, self.now()))
        self.save()
        self.app.jobs.settle()
        self.app.window.append_log("Overnight update: %s %s." % (run.record["name"], row["newer"]), "info")
        folder = settings.get(DIR_KEY) or ""
        if not os.path.isdir(folder):
            run.fail("The folder for downloads isn't there: %s" % (folder or "none is picked"))
            return
        target = svc._sg_target(row["id"])
        why = self._no_room(row) if target else "PAD has nothing to download for it"
        if why:
            run.fail(why)
            return
        svc._sg_start(row["id"], target, "card", folder, "", ended=lambda *a: self._got(run, *a))

    @staticmethod
    def _no_room(row):
        """Why the new project and the new card don't fit beside the old ones, or ""."""
        from .core import big_download, sparse_card
        try:
            with open(row["card"], "rb") as fh:
                size = os.path.getsize(row["card"])
                held = sum(n for _o, n in sparse_card.allocated_ranges(fh, size))
            # an install ISO or update file is packed: its project alone is up to three times its size
            need = (PACKED if row.get("shared_move") else 2) * held
            big_download.need_room(os.path.dirname(os.path.abspath(row["project"] or row["card"])), need, size)
        except big_download.NoRoom as e:
            return str(e)
        except OSError as e:
            return "The machine's card can't be read: %s" % e
        return ""

    def _got(self, run, step, words, path, refused):
        """The download ended."""
        if run is not self.current or run.over:
            return
        if step != "done":
            run.fail(words, canceled=step == "stopped", waiting=refused)
            return
        if not self.free():
            self._put_off(run)
            return
        run.raw = path
        if run.row.get("multi"):
            self._copy(run)
        else:
            self._drive(run)

    def _put_off(self, run):
        """The user is back.  Once PAD is left alone again the same night, it goes on with the file it has."""
        run.over = True
        self._home_again()
        remove(run.record["partial"])
        rules.put_off(self.state, run.row["id"])
        self.app.window.append_log("Overnight update: put off while PAD is in use.", "info")
        self._over()

    def _copy(self, run):
        """A multi-boot is updated in place, so that is done to a copy.  The machine's own file stays."""
        from .core import big_download, sparse_card
        svc, card = self._svc(), run.row["card"]
        label = "".join("-" if c in '<>:"/\\|?*' else c for c in run.row["newer"])
        stem = os.path.join(os.path.dirname(card), "%s (%s)" % (card_stem(card), label))
        if run.row.get("shared_move"):                  # the machine's updater knows the file by its name
            folder = unused_folder(stem)
            run.copy = dst = os.path.join(folder, os.path.basename(card))
            run.record["partial"].append(folder)
        else:
            run.copy = dst = unused(stem + ".multi.raw", ".multi.raw")
            run.record["partial"] += [dst, self._media(dst)]
        self.save()
        cancel, post = svc._sg_cancel, self.app.window.ctx.loop.post
        svc._sg_set(step="copy", pct=0, words="Copying the %s, so the one the machine has stays as it is…"
                    % ((run.row.get("noun") or "card") if run.row.get("shared_move") else "card"))

        class Stop(Exception):
            pass

        def check():
            if cancel.is_set():
                raise Stop

        said = [0.0]

        def progress(done, total):
            if time.monotonic() - said[0] >= 1:
                said[0] = time.monotonic()
                post(lambda: run.over or svc._sg_set(pct=int(done * 100 / total) if total else 0))

        def work():
            why, stop = "", False
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                sparse_card.sparse_copy(card, dst, progress=progress, cancel=check)
            except Stop:
                stop = True
            except (OSError, big_download.NoRoom) as e:
                why = "%s could not be copied: %s" % (os.path.basename(card), e)
            except Exception as e:                      # noqa: BLE001
                log.exception("copy of %s", card)
                why = "%s could not be copied: %s" % (os.path.basename(card), e)
            post(copied, why, stop)

        def copied(why, stop):
            if why or stop:
                run.fail(why, canceled=stop)
                return
            svc._sg_set(step="done")
            if self.free():
                self._drive(run)
            else:
                self._put_off(run)
        threading.Thread(target=work, name="overnight-copy", daemon=True).start()

    @staticmethod
    def _media(card):
        from .webui.multiboot_core import loaded_media_dir
        return loaded_media_dir(card)

    def _drive(self, run):
        """Open the machine's project and press Update to."""
        self._clear_get()
        started = False
        try:
            with compat.unattended(run.answers):
                started = self._start(run)
        except UpdateRefused as e:
            run.fail(str(e), refused=True)
        except Exception as e:                          # noqa: BLE001 - the next machine still gets its turn
            log.exception("overnight update of %s", run.record["name"])
            run.fail("%s: %s" % (type(e).__name__, e))
        if not started and not run.over:
            _title, text = run.answers.asked or (run.answers.said or [("", "")])[-1]
            run.fail(text or "The update did not start")

    def _start(self, run):
        from .core import project_file
        from .core.registry import get_manufacturer
        from .core import executor
        app, win, row = self.app, self.app.window, run.row
        executor.asks_nobody = True                     # a password prompt would wait until morning
        store = win.ctx.store
        self._shell = (store.get("shell", "view"), store.get("shell", "tab"))
        self.home.leave()
        mfr, project, card = get_manufacturer(row["mfr"]), row["project"], row["card"]
        data = None
        if run.copy:
            panel = getattr(win, "_multiboot_panel", None)
            if panel is not None:
                panel.asks_nobody = True
            card = run.copy
        elif project_file.has_anchor(project):
            data = project_file.load_anchor(project)
            if data.get("archived"):
                raise UpdateRefused("Its project is archived. Open it to extract it again, then update it")
        if data is not None:
            app._apply_project_folder(project, data)
        else:
            app._close_active_project(quiet=True)
            if app._current_mfr is not mfr:
                win.pick_manufacturer(mfr.key)
            if not run.copy:
                win.extract_output_var.set(project)
        # parity: dispatch, only Stern cards have eras, each with its own pipeline
        self.home.era(mfr, "" if mfr.key != "stern" else "spike3" if row.get("spike3")
                      else "spike1" if row.get("spike1") else "spike2")
        return app._start_machine_update(row["id"], project, card, on_multi=run.multi_ended, raw=run.raw, quiet=run)

    def finished(self, success, summary, canceled):
        """The window's run was this one's and ended: the app's usual clean-up, with nobody to show it to.  What came
        of it follows (``Run.ended``)."""
        run, app = self.current, self.app
        self.own_run = False
        try:
            with compat.unattended(build_queue.Answers()):
                app._on_done(success, summary)
        except Exception:                               # noqa: BLE001
            log.exception("the end of an overnight update")
            app.window.set_running(False, mode="write")
        if run is None or run.over:
            return
        run.canceled, run.waits = bool(canceled), True
        app.root.after(RESULTS_MS, lambda: run.fail(summary, canceled=run.canceled) if run.waits else None)

    # the end ----------------------------------------------------------------
    def _built(self, run, build):
        row, t = run.row, run.record
        self._home_again()
        # the copy, when a fresh card was built from it
        spare = [] if not run.copy or self._same(run.copy, build) else [run.copy, self._media(run.copy)]
        machines.set_ready(self.app._settings, row["id"], {
            "build": build, "workspaces": [w for w in t["made"] if os.path.isdir(w)], "raw": run.raw,
            "words": row["newer"], "when": self.now(), "left": run.left_out(), "multi": bool(run.copy),
            "note": run.note})
        self.app._save_settings()
        rules.built(self.state, row["id"])
        line = rules.ready_line(row.get("name") or t["name"], row["newer"])
        rules.add_notice(self.state, line, True, self.now())
        self.app.window.append_log("%s Nothing has been sent to the machine: %s" % (line, build), "success")
        self._over(spare)

    @staticmethod
    def _same(a, b):
        return bool(a and b) and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))

    def _end(self, run, outcome, note):
        mid, t = run.row["id"], run.record
        self._home_again()
        # a new project nothing could be moved onto is of no use; one that failed later saves the next night its extract
        spare = list(t["partial"]) + (run.new if outcome == rules.REFUSED else [])
        if outcome == rules.REFUSED:
            t["made"] = [w for w in t["made"] if w not in run.new]
        tell = rules.end(self.state, mid, outcome, note, self.now())
        line = rules.failed_line(t) if outcome != rules.CANCELED else "The overnight update was canceled."
        if tell:
            rules.add_notice(self.state, line, False, self.now())
        self.app.window.append_log(line, "warning")
        self._over(spare)

    def _home_again(self):
        from .core import executor
        executor.asks_nobody = False
        panel = getattr(self.app.window, "_multiboot_panel", None)
        if panel is not None:
            panel.asks_nobody = False
        self.own_run = False
        if not self.home.driving:
            return
        self.home.back()
        view, tab = self._shell or ("", "")
        win = self.app.window
        try:
            if tab and tab != win.ctx.store.get("shell", "tab"):
                win.select_tab(tab)
            if view and view != win.ctx.store.get("shell", "view"):
                win.show_picker() if view == "picker" else win.show_mfr_view()
        except Exception:                               # noqa: BLE001 - only which tab shows
            log.exception("the tab from before the overnight update")

    def _clear_get(self):
        svc = self._svc()
        if not svc._sg_busy():
            svc.machines_get_close()

    def _over(self, spare=()):
        self.current = None
        self.save()
        self._clear_get()
        self.waiting = False                            # the next look says
        self.app.jobs.settle()
        self._svc()._machines_refresh()
        if spare:
            threading.Thread(target=remove, args=(list(spare),), name="overnight-tidy", daemon=True).start()
        self.app.root.after(1000, self.tick)

    def close(self):
        """The app is closing.  A run that is on stays "running" in the record, so the next start says so."""
        if self.active:
            self.save()


__all__ = ["OvernightRunner", "Run"]
