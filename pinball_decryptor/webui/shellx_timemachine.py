"""PAD-2343: Project > Change history with the project's earlier states (core/time_machine.py), and going back to one.

The dialog's state is ``shellx.tm``: the points newest first with what changed at each, the size of the copies and
their limit.  Going back closes the project on screen first, so no tab writes what it holds over the restored files,
swaps the files on a worker, and opens the project again.
"""
import logging
import os
import re
import threading
import time

from ..core.image_info import human_size
from . import compat
from .rpc import rpc
from .time_keeper import mode_roots, modes_maker

log = logging.getLogger(__name__)

TITLE = "Change history"
LINES_SHOWN = 40            # history lines sent for one point
_FOLDERS = re.compile(r'(?:(?<=\s)|^)(?:[A-Za-z]:[\\/]|\\\\|/)(?:[^\\/:*?"<>|]+[\\/])+')
#: kind of core.time_machine.KINDS -> (one, several)
WORDS = {"sounds": ("sound", "sounds"), "videos": ("video", "videos"), "images": ("image", "images"),
         "text": ("line of text", "lines of text"), "fonts": ("font", "fonts"), "scenes": ("scene", "scenes"),
         "colours": ("color setting", "color settings"), "modes": ("mode", "modes"),
         "settings": ("setting", "settings")}


def in_words(changes):
    """``["3 sounds", "1 scene"]`` of ``{kind: how many}``."""
    return ["%d %s" % (n, WORDS.get(k, (k, k))[0 if n == 1 else 1]) for k, n in changes.items() if n]


_CHANGES = {}               # {(folder, id, id): {kind: how many}}; a kept state never changes


def changes_between(folder, a, b):
    """``time_machine.changes`` of two kept points, remembered."""
    from ..core import time_machine as TM
    key = (folder, a["id"], b["id"])
    got = _CHANGES.get(key)
    if got is None:
        if len(_CHANGES) >= 4000:
            _CHANGES.clear()
        got = _CHANGES[key] = TM.changes(folder, a, b)
    return got


def when_words(t, now=None):
    """``(day, time)`` of a point: "Today", "Yesterday", else the date."""
    at, now = time.localtime(t), now or time.time()
    day = time.strftime("%Y-%m-%d", at)
    if day == time.strftime("%Y-%m-%d", time.localtime(now)):
        name = "Today"
    elif day == time.strftime("%Y-%m-%d", time.localtime(now - 86400)):
        name = "Yesterday"
    else:
        name = "%s %d %s" % (time.strftime("%A", at), at.tm_mday, time.strftime("%B %Y", at))
    return name, time.strftime("%H:%M", at)


def history_lines(path):
    """``[(time, text)]`` of the project's history file, oldest first."""
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    t = time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S"))
                except ValueError:
                    continue
                # a file by its name alone: the text file has the whole path
                out.append((t, " ".join(_FOLDERS.sub("", line[19:]).split())))
    except OSError:
        pass
    return out


class TimeMachineMixin:
    """Mixed into the ``shellx`` service."""

    def _tm_init(self):
        self._tm_token = 0
        self._tm_busy = False
        self._tm_went = None            # how the last going back ended: {"job", "ok"}
        self.set(tm=None)

    def _tm_on(self, folder=None):
        """Whether changes to *folder* (the open project) can be taken back from Change history."""
        from ..core import time_machine as TM
        folder = folder or self._active_folder()
        try:
            return bool(folder and getattr(self.app, "_keeper", None) is not None and TM.limit_gb(folder))
        except Exception:                                   # noqa: BLE001
            return False

    # -- the list -------------------------------------------------------------
    @rpc
    def tm_open(self):
        """The dialog opened, or something in it changed: keep how the project is now, then list the points."""
        folder = self._active_folder()
        self._tm_token += 1
        token = self._tm_token
        if not folder or not os.path.isdir(folder):
            self.set(tm=None)
            return False
        had = self.get("tm") or {}
        self.set(tm=dict(had, busy=True) if had.get("folder") == folder else
                 {"folder": folder, "busy": True, "points": [], "limit": 0, "size": "", "note": ""})
        keep = not self._running() and not self.get("job")
        if keep:
            self._tm_flush(folder)
        key, card = modes_maker(self.window)

        def work():
            try:
                got = self._tm_read(folder, key, card, keep)
            except Exception:                               # noqa: BLE001
                log.exception("the project's points")
                got = {"folder": folder, "busy": False, "points": [], "limit": 0, "size": "",
                       "note": "PAD could not read the kept states of this project."}
            self.ctx.loop.post(self._tm_show, token, got)

        threading.Thread(target=work, name="pad-shellx-tm", daemon=True).start()
        return True

    @rpc
    def tm_close(self):
        self._tm_token += 1
        self._tm_went = None
        self.set(tm=None)
        return True

    def _tm_show(self, token, got):
        if token == self._tm_token:
            self.set(tm=dict(got, went=self._tm_went))

    def _tm_read(self, folder, key, card, keep):
        from ..core import history_log, time_machine as TM
        note, current = "", ""
        limit = TM.limit_gb(folder)
        if keep and limit:
            try:
                TM.take(folder, "", mode_roots(key, card))
                newest = next(iter(TM.points(folder)), None)
                current = newest["id"] if newest else ""
            except TM.TimeMachineError as e:
                note = str(e)
        pts = TM.points(folder)
        lines = history_lines(history_log.path_for(folder))
        here = next((p for p in pts if p["id"] == current), None)
        rows, back, moved = [], "", False
        for i, p in enumerate(pts):
            older = pts[i + 1] if i + 1 < len(pts) else None
            day, at = when_words(p["time"])
            marks = [p["why"]] if p.get("why") else []
            marks += [m["why"] for m in p.get("marks") or () if m.get("why") and m["why"] not in marks]
            said = [s for t, s in lines if (older["time"] if older else 0) < t <= p["time"]] if older else []
            kinds = changes_between(folder, older, p) if older else {}
            # what going back to it would change
            away = in_words(changes_between(folder, p, here)) if here and p is not here else []
            if away:
                moved = True
            elif moved and not back and here:
                back = p["id"]          # the project went away from this state and is the same again
            rows.append({"id": p["id"], "day": day, "at": at, "marks": marks, "safety": bool(p.get("safety")),
                         "now": p["id"] == current, "what": in_words(kinds) if older else ["The first state kept"],
                         "kinds": [[k, n] for k, n in kinds.items() if n], "away": away, "t": p["time"],
                         "lines": said[-LINES_SHOWN:],
                         "more": max(0, len(said) - LINES_SHOWN), "why_not": TM.why_not(folder, p)})
        path = history_log.path_for(folder)
        return {"folder": folder, "busy": False, "points": rows, "limit": limit, "back": back,
                "limits": list(TM.LIMITS_GB), "size": human_size(TM.usage(folder)), "note": note,
                "path": path, "log": os.path.isfile(path), "old_lines": self._tm_before(lines, pts)}

    @staticmethod
    def _tm_before(lines, pts):
        """What the history says from before the first point: nothing to go back to, still worth reading."""
        first = pts[-1]["time"] if pts else float("inf")
        return ["%s  %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(t)), s)
                for t, s in lines if t <= first][-400:]

    # -- the limit ------------------------------------------------------------
    @rpc
    def tm_limit(self, gb):
        """The most the copies may take; 0 keeps none."""
        from ..core import time_machine as TM
        folder, gb = self._active_folder(), int(gb)
        if not folder or self._running() or gb == TM.limit_gb(folder):
            return False
        pts = TM.points(folder)
        if not gb:
            if pts and not compat.messagebox.askyesno(
                    TITLE, "Stop keeping earlier states of this project?\n\nThis deletes the copies kept so far (%s). "
                    "You can't go back to an earlier state after that." % human_size(TM.usage(folder))):
                return False
        else:
            gone = TM.prune(folder, gb * TM.GB, dry=True)
            if gone and not compat.messagebox.askyesno(
                    TITLE, "Keep at most %d GB?\n\nThis deletes the %s." % (
                        gb, "oldest state kept" if len(gone) == 1 else "%d oldest states kept" % len(gone))):
                return False

        def work(_progress, _cancel):
            with self._tm_pause():
                TM.set_limit_gb(folder, gb)
                if gb:
                    TM.prune(folder)

        def done(_r, err):
            if err is not None:
                compat.messagebox.showerror(TITLE, "PAD could not change this: %s" % err)
            self.tm_open()

        self._start_job(TITLE, "Making room" if gb else "Deleting the copies", work, done)
        return True

    # -- keeping one first ------------------------------------------------------
    def _tm_pause(self):
        import contextlib
        keeper = getattr(self.app, "_keeper", None)
        return keeper.pause() if keeper is not None else contextlib.nullcontext()

    def _tm_flush(self, folder):
        """What the tabs hold and have not written yet, into the project."""
        self._flush_tabs()
        svc = self.window.service("defaults")
        if svc is not None and getattr(svc, "_stage_job", None) is not None:
            try:
                svc._cancel(svc._stage_job)
                svc._stage_job = None
                svc._autostage()
            except Exception:                               # noqa: BLE001
                log.exception("flush the default settings")
        try:
            self.app.save_project_state(folder)
        except Exception:                                   # noqa: BLE001
            log.exception("flush the project's fields")

    def _tm_keep(self, folder):
        keep = getattr(self.app, "_keep_first", None)
        return keep(folder) if keep is not None else True

    def tm_first(self, folder):
        """Keep how *folder* is now, before something replaces a lot of it.  On the loop, which goes on turning; a
        progress window shows when it takes a moment.  False when the user pressed Cancel there: do nothing then."""
        keeper = getattr(self.app, "_keeper", None)
        self._tm_point = ""
        if keeper is None or not folder or not os.path.isdir(folder):
            return True
        if self._tm_busy:       # pressed twice: the first press goes on
            return False
        if self.get("job"):
            compat.messagebox.showwarning(TITLE, "Wait for the running job to finish first.")
            return False
        same = os.path.normcase(os.path.normpath(folder)) == os.path.normcase(
            os.path.normpath(self._active_folder() or "."))
        if same:
            self._tm_flush(folder)
        key, card = modes_maker(self.window) if same else ("", "")
        ended, out = threading.Event(), {}

        def work():
            from ..core import time_machine as TM
            try:
                out["id"] = keeper.first(folder, key, card, cancel=lambda: out.get("stop"),
                                         progress=lambda _text, cur=0, total=0:
                                         self.ctx.loop.post(self._tm_first_progress, cur, total))
            except TM.Cancelled:
                out["cancelled"] = True
            except Exception:                               # noqa: BLE001
                log.exception("a point before a job")
            finally:
                ended.set()
                self.ctx.loop.notify()

        self._tm_busy = True
        jid = next(self._job_ids)

        def show():
            if not ended.is_set() and not self.get("job"):
                self._jobs[jid] = _Stops(out)
                self.set(job={"id": jid, "title": TITLE, "frac": 0.0, "detail": "", "cancelling": False,
                              "text": "Keeping a copy of how the project is now, so you can go back to it..."})
        timer = self.ctx.loop.after(400, show)
        self._tm_first_job = jid
        threading.Thread(target=work, name="pad-shellx-tm-first", daemon=True).start()
        try:
            self.ctx.loop.pump_until(ended)
        finally:
            self._tm_busy = False
            self.ctx.loop.after_cancel(timer)
            self._jobs.pop(jid, None)
            if (self.get("job") or {}).get("id") == jid:
                self.set(job=None)
        self._tm_point = out.get("id") or ""
        return not out.get("cancelled")

    def _tm_first_progress(self, cur, total):
        if total:
            self._job_progress(self._tm_first_job, cur / total, "")

    # -- going back -------------------------------------------------------------
    @rpc
    def tm_go(self, pid):
        """"Go back to this point": look at what it changes, ask, do it."""
        from ..core import time_machine as TM
        folder = self._active_folder()
        if not folder or not os.path.isdir(folder):
            return False
        if self._running() or self.get("job") or self._tm_busy:
            compat.messagebox.showwarning(TITLE, "Wait for the running job to finish first.")
            return False
        if TM.point(folder, pid) is None:
            compat.messagebox.showinfo(TITLE, "This state is not kept any more.")
            self.tm_open()
            return False
        self._tm_flush(folder)
        key, card = modes_maker(self.window)

        def work(_progress, cancel):
            roots = mode_roots(key, card)
            with self._tm_pause():
                p = TM.point(folder, pid)
                if p is None:
                    raise TM.TimeMachineError("This state is not kept any more.")
                return p, roots, TM.plan(folder, p, roots, cancel=cancel)

        def done(got, err):
            if err is not None:
                if not isinstance(err, TM.Cancelled):
                    compat.messagebox.showerror(TITLE, "PAD could not look at that state: %s" % err)
                return
            self._tm_ask(folder, *got)

        self._start_job(TITLE, "Looking at what changes", work, done, point=pid, step="look")
        return True

    def _tm_ask(self, folder, p, roots, plan):
        day, at = when_words(p["time"])
        if plan.reason:
            compat.messagebox.showinfo(TITLE, plan.reason)
            return
        if plan.missing:
            compat.messagebox.showerror(
                TITLE, "PAD can't go back to this state: %d file(s) of it are not there any more.\n\n%s" % (
                    len(plan.missing), "\n".join("  •  %s: %s" % m for m in plan.missing[:8])))
            return
        revert = None
        if plan.need_card:
            revert = self._tm_revert_source()
            if revert is None:
                compat.messagebox.showwarning(
                    TITLE, "%d extracted file(s) have to be read from the card again for this. Select the original "
                    "card on the Write tab, then try again." % len(plan.need_card))
                return
        if not plan.puts and not plan.removes and not plan.need_card:
            compat.messagebox.showinfo(TITLE, "The project is already the way it was then.")
            return
        words = in_words(plan.changes) or ["the project's own notes and settings"]
        text = "Go back to %s, %s?\n\nThis changes:\n%s\n\nHow the project is now is kept, so you can return to it " \
               "from this list. Files of your own that you picked from elsewhere stay as they are." % (
                   day.lower() if day in ("Today", "Yesterday") else day, at, "\n".join("  •  " + w for w in words))
        if any((key in roots) for key, _rel in list(plan.puts) + list(plan.removes) if key):
            text += "\n\nThis game's modes are shared by all your projects of this game, so they go back in those too."
        if plan.restored:
            text += "\n\n%d file(s) you had picked have changed or moved since. PAD puts its own copies in the " \
                    "project's Restored files folder and uses those." % len(plan.restored)
        if not compat.messagebox.askyesno(TITLE, text):
            return
        if self._running() or self.get("job") or os.path.normcase(folder) != os.path.normcase(
                self._active_folder() or ""):
            return
        self._tm_start(folder, p["id"], roots, revert, "%s, %s" % (day, at))

    def _tm_revert_source(self):
        """What reads extracted files off the card again: ``fn(folder, rels, progress, cancel)``, or None."""
        app = self.app
        make = getattr(getattr(app, "_current_mfr", None), "make_revert_pipeline", None)
        source, is_device, override = app._revert_source()
        if make is None or not source:
            return None

        def run(folder, rels, progress, cancel):
            from ..core import time_machine as TM
            out = {}
            pipe = make(source, folder, rels, lambda text, level="info": self.window.append_log(text, level),
                        lambda _i: None, lambda c, t, d="": progress(c, t, d),
                        lambda ok, summary="": out.update(ok=ok, summary=summary),
                        is_device=is_device, partition_override=override)
            stop = threading.Event()

            def watch():
                while not stop.wait(0.3):
                    if cancel():
                        pipe.cancel()
                        return
            threading.Thread(target=watch, daemon=True).start()
            try:
                pipe.run()
            finally:
                stop.set()
            if cancel():
                raise TM.Cancelled("Canceled.")
            if not out.get("ok"):
                raise TM.TimeMachineError(out.get("summary") or "The card could not be read.")
        return run

    def _tm_start(self, folder, pid, roots, revert, when):
        tab = self.ctx.store.get("shell", "tab")
        self._tm_flush(folder)
        # nothing on screen may hold the project while its files change under it
        self.app._close_active_project(quiet=True)
        self.window._fan("forget_project")
        self.window.finder.project_changed()
        self.ctx.loop.post(self._tm_swap, folder, pid, roots, revert, when, tab)

    def _tm_swap(self, folder, pid, roots, revert, when, tab):
        from ..core import time_machine as TM

        def work(progress, cancel):
            def say(text, cur=0, total=0):
                progress(cur, total, text)
            with self._tm_pause(), self.app._early_paused():
                p = TM.point(folder, pid)
                if p is None:
                    raise TM.TimeMachineError("This state is not kept any more.")
                plan = TM.plan(folder, p, roots, cancel=cancel)
                left = True
                if plan.need_card and plan.ok:
                    say("Keeping how the project is now")
                    left = TM.take(folder, "Before going back", roots, cancel=cancel, safety=True)
                    TM.keep_files(folder, plan.need_card, cancel)
                    try:
                        revert(folder, plan.need_card, progress, cancel)
                        return TM.go_back(folder, p, roots, cancel=cancel, progress=say, safety=left)
                    except Exception:
                        TM.go_back(folder, left, roots, safety=False)
                        raise
                return TM.go_back(folder, p, roots, cancel=cancel, progress=say)

        def done(got, err):
            tm = self.get("tm")
            if tm:                      # the open timeline lands on the point, or runs back to now
                self._tm_went = {"job": jid, "ok": err is None}
                self.set(tm=dict(tm, went=self._tm_went))
            self._tm_reopen(folder, tab)
            if err is None:
                self._tm_said(folder, got[0], when)
            elif isinstance(err, TM.Cancelled):
                self.window.append_log("Going back was canceled. The project is as it was.", "info")
            else:
                self.window.append_log("Going back failed: %s" % err, "error")
                compat.messagebox.showerror(
                    TITLE, "PAD could not go back to that state:\n%s\n\nThe project is as it was." % err)
            self.tm_open()

        jid = self._start_job(TITLE, "Going back to %s" % when, work, done, point=pid, step="go")

    def _tm_reopen(self, folder, tab):
        from ..core import project_file, staged_changes, time_machine as TM
        if not TM.recover(folder):
            self.window.append_log("Some files of the project are in use by another program. Close it and open the "
                                   "project again.", "error")
        try:
            os.remove(os.path.join(folder, ".hashcache.json"))
        except OSError:
            pass
        staged_changes.look_again()
        try:
            data = project_file.load_anchor(folder) if project_file.has_anchor(folder) else None
        except (OSError, ValueError):
            data = None
        if data:
            self.app._apply_project_folder(folder, data)
        else:                                   # a folder that never was saved as a project
            self.window.extract_output_var.set(folder)
            self.window.invalidate_asset_scans()
        if tab:
            def show():
                try:
                    self.window.select_tab(tab)
                    svc = self.window.service(tab)
                    if svc is not None and hasattr(svc, "on_show"):
                        svc.on_show()           # what is not of the project's folder too: a maker's modes, the settings
                except Exception:                           # noqa: BLE001
                    log.exception("back to the tab")
            self.ctx.loop.post(show)

    def _tm_said(self, folder, plan, when):
        from ..core import history_log
        words = ", ".join(in_words(plan.changes))
        history_log.record(folder, "time machine  went back to %s%s" % (when, "  (%s)" % words if words else ""))
        self.window.append_log(
            "The project is back to how it was %s%s. To return, open Project > Change history and pick \"Before "
            "going back\"." % (when, " (%s)" % words if words else ""), "success")
        for old, new in list(plan.restored.items())[:20]:
            self.window.append_log("  %s has changed or moved since, so the project uses its own copy: %s"
                                   % (old, new), "info")


class _Stops(dict):
    """A job's state whose ``cancel`` also tells the point being taken to stop."""

    def __init__(self, out):
        super().__init__(cancel=False)
        self._out = out

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        if key == "cancel" and value:
            self._out["stop"] = True
