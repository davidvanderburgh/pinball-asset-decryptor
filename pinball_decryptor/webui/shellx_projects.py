"""The Project menu's windows on the page: New project, Save project as
(fork), Project properties, Change history, Projects (the manager),
Relink moved files, and (PAD-1015) Export replacement files / Import
replacements.

A port of ``gui/projects_ui.py`` and ``MainWindow._open_change_history``: the
same ``core.project_file`` / ``project_ops`` / ``project_registry`` /
``relink`` calls, the same questions and wording.  The windows themselves are
page dialogs (``static/js/shellx_dialogs.js``); what they show and what their
buttons do lives here, on the ``shellx`` service (a mixin of it).
"""

import itertools
import logging
import os
import shutil
import threading
import time

from . import compat
from .rpc import rpc
from .shellx_common import (human_size, off_loop, open_in_text_viewer,
                            reveal, reveal_menu_label, reveal_picked, same_path)

log = logging.getLogger(__name__)

# PAD-2073: the reporter's name for it, a full backup of the project that Import puts back in full
EXPORT_TITLE = "Export replacements / backup modpack"
IMPORT_TITLE = "Import replacements / backup modpack"

_BAD_NAME_CHARS = '<>:"/\\|?*'

MANAGER_NOTE = (
    "Remove from list never touches the folder.  Archive shrinks a dormant "
    "project to its unique bytes (edits, backups, notes); opening it later "
    "re-extracts to hydrate.  This list is only folders the app has opened "
    "or anchored — it never scans your disks.")


def _mb():
    return compat.messagebox


def _fd():
    return compat.filedialog


class ProjectsMixin:
    """Mixed into the ``shellx`` service (needs ``self.app``, ``self.window``,
    ``self.ctx``, ``self.set``, ``self.get``)."""

    def _projects_init(self):
        self._job_ids = itertools.count(1)
        self._jobs = {}
        self._relink = None
        self._export = None
        self._files = None
        self._pm_token = 0
        self._props_token = 0
        self.set(job=None, relink=None, export=None, files=None, pm_rows=[], pm_sizes={},
                 props=None)

    # ------------------------------------------------------------------
    # shared
    # ------------------------------------------------------------------
    def _running(self):
        try:
            return bool(self.window._is_running())
        except Exception:                               # noqa: BLE001
            return False

    def _active_folder(self):
        try:
            return self.app._project_folder() or ""
        except Exception:                               # noqa: BLE001
            return ""

    def _settings(self):
        return getattr(self.app, "_settings", {}) or {}

    def _start_job(self, title, text, fn, on_done, **more):
        """projects_ui._ProgressDialog: ``fn(progress, cancel)`` on a worker,
        a progress window on the page (``shellx.job``) with Cancel, and
        ``on_done(result, error)`` back on the loop once it ends.  *more* goes
        into the job's state: ``point`` and ``step`` of a going back, which
        Change history shows itself while it is open."""
        jid = next(self._job_ids)
        st = {"cancel": False, "last": 0.0, "frac": -1.0}
        self._jobs[jid] = st
        self.set(job={"id": jid, "title": title, "text": text,
                      "frac": 0.0, "detail": "", "cancelling": False, **more})

        def progress(cur, total, text_=""):
            now = time.monotonic()
            frac = (cur / max(1, total)) if total else st["frac"]
            if (now - st["last"] < 0.1 and abs(frac - st["frac"]) < 0.01):
                return
            st["last"], st["frac"] = now, frac
            self.ctx.loop.post(self._job_progress, jid, frac, text_)

        def run():
            try:
                result, err = fn(progress, lambda: st["cancel"]), None
            except Exception as e:                      # noqa: BLE001
                log.exception("%s failed", title)
                result, err = None, e
            self.ctx.loop.post(self._job_done, jid, result, err, on_done)

        threading.Thread(target=run, name="pad-shellx-job",
                         daemon=True).start()
        return jid

    def _job_progress(self, jid, frac, text):
        job = self.get("job")
        if not job or job.get("id") != jid:
            return
        job = dict(job)
        if frac is not None and frac >= 0:
            job["frac"] = round(float(frac), 3)
        if text:
            job["detail"] = str(text)
        self.set(job=job)

    def _job_done(self, jid, result, err, on_done):
        self._jobs.pop(jid, None)
        job = self.get("job")
        if job and job.get("id") == jid:
            self.set(job=None)
        try:
            on_done(result, err)
        except Exception:                               # noqa: BLE001
            log.exception("job %s on_done", jid)
            self.window.append_log(
                "Internal error after %s; the details are in the session log."
                % (job or {}).get("title", "a project task"), "error")

    @rpc(loop=False)
    def job_cancel(self, jid):
        st = self._jobs.get(jid)
        if st is not None:
            st["cancel"] = True
            self.ctx.loop.post(self._job_cancelling, jid)
        return True

    def _job_cancelling(self, jid):
        job = self.get("job")
        if job and job.get("id") == jid:
            self.set(job=dict(job, cancelling=True))

    # ------------------------------------------------------------------
    # New project (projects_ui.new_project_dialog)
    # ------------------------------------------------------------------
    @rpc
    def project_form(self):
        """What the New project / Save as windows start from."""
        mfrs = []
        for m in getattr(self.app, "_manufacturers", ()) or ():
            exts = tuple(getattr(getattr(m, "input_spec", None),
                                 "extensions", ()) or ())
            mfrs.append({"key": m.key, "display": m.display,
                         "exts": list(exts)})
        cur = getattr(self.app, "_current_mfr", None)
        return {"parent": self._settings().get("project_dir") or "",
                "mfrs": mfrs,
                "mfr": cur.key if cur else (mfrs[0]["key"] if mfrs else ""),
                "running": self._running(),
                "sep": os.sep}

    @rpc
    def browse_location(self, current=""):
        p = _fd().askdirectory(
            title="Select the location the project folder will be created "
                  "in", initialdir=current or None)
        return os.path.normpath(p) if p else ""

    @rpc
    def browse_project_folder(self, parent="", name=""):
        """New project's Browse by Folder name (PAD-1319): pick the project folder
        itself, one made beforehand or a new one made in the picker.  Returns
        {"parent", "name"} for the two fields, or {} when cancelled."""
        start = os.path.join(parent, name) if parent and name else parent
        if not (start and os.path.isdir(start)):
            start = parent if parent and os.path.isdir(parent) else None
        p = _fd().askdirectory(
            title="Select (or make) the project folder", initialdir=start)
        if not p:
            return {}
        p = os.path.normpath(p)
        head, tail = os.path.split(p)
        if not tail:                        # a drive root is a location, not a name
            return {"parent": p, "name": name or ""}
        return {"parent": head, "name": tail}

    @rpc
    def browse_stock(self, mfr_key="", current=""):
        mfr = self._mfr_by_key(mfr_key)
        filetypes = [("All files", "*.*")]
        exts = tuple(getattr(getattr(mfr, "input_spec", None),
                             "extensions", ()) or ()) if mfr else ()
        if exts:
            filetypes.insert(0, ("%s image" % mfr.display,
                                 " ".join("*" + e for e in exts)))
        p = _fd().askopenfilename(
            title="Select the stock image (kept OUTSIDE the project — "
                  "shared, referenced)", filetypes=filetypes,
            initialdir=(os.path.dirname(current) if current else None))
        return os.path.normpath(p) if p else ""

    def _mfr_by_key(self, key):
        for m in getattr(self.app, "_manufacturers", ()) or ():
            if m.key == key:
                return m
        return None

    @rpc
    def project_new_create(self, parent, name, mfr_key, stock=""):
        """New project's Create: the checks and the clean slate of
        projects_ui.new_project_dialog.ok().  Returns {"ok": True} or
        {"error": text} (shown in the window, which stays open)."""
        from ..core import project_file
        if self._running():
            return {"error": "Wait for the running job to finish first."}
        parent = (parent or "").strip()
        name = (name or "").strip()
        stock = (stock or "").strip()
        mfr = self._mfr_by_key(mfr_key)
        if not parent or not os.path.isdir(parent):
            return {"error": "Pick a location that exists."}
        if not name or any(ch in name for ch in _BAD_NAME_CHARS):
            return {"error": "Enter a usable folder name."}
        if mfr is None:
            return {"error": "Pick a game."}
        if stock and not os.path.isfile(stock):
            return {"error": "The stock image doesn't exist:\n%s" % stock}
        folder = os.path.normpath(os.path.join(parent, name))
        if project_file.has_anchor(folder):
            return {"error": "That folder already contains a project — use "
                             "Open instead:\n%s" % folder}
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            return {"error": "Couldn't create the folder:\n%s" % e}
        app, win = self.app, self.window
        # The Multi-boot form is the project's too: the one on screen is
        # saved to the project it belongs to, and the new project starts with
        # an empty one rather than a copy (David, 2026-09-26: a new project
        # came up holding the last one's three images).
        try:
            app.save_project_state(app._project_path or "")
        except Exception:                               # noqa: BLE001
            pass
        if app._current_mfr is not mfr:
            app._on_manufacturer_change(mfr)
            win.show_mfr_view()
        # AFTER the manufacturer switch, which restores that manufacturer's
        # last folder's form and would put it back
        panel = getattr(win, "_multiboot_panel", None)
        if panel is not None:
            try:
                panel.restore_state({})
            except Exception:                           # noqa: BLE001
                pass
        # ...and so does every other per-project field (the Emulate card,
        # the Compare pair, the Mod Pack transfer...): the defaults, never a
        # copy of the project on screen.
        app.apply_project_fields({})
        win.set_extract_options({})
        win.extract_input_var.set(stock)
        win.extract_output_var.set(folder)
        app._adopt_project_write(folder, {})
        app._settings["project_dir"] = parent
        app._materialize_anchor(folder)
        app._save_settings()
        win.append_log("New project created: %s" % folder, "success")
        return {"ok": True, "folder": folder}

    # ------------------------------------------------------------------
    # Save project as (fork) (projects_ui.save_project_as)
    # ------------------------------------------------------------------
    @rpc
    def fork_form(self, folder=None):
        if self._running():
            return None
        src = os.path.normpath(folder or self._active_folder() or "")
        if not src or src == "." or not os.path.isdir(src):
            return None
        return {"src": src,
                "hint": os.path.basename(src.rstrip("\\/")) + " fork",
                "parent": self._settings().get("project_dir") or "",
                "sep": os.sep}

    @rpc
    def fork_start(self, src, parent, name):
        """Save as (fork) OK: the destination checks of _ask_new_folder, the
        size confirm, then the copy behind a progress window."""
        from ..core import project_file, project_ops
        if self._running():
            return {"error": "Wait for the running job to finish first."}
        parent = (parent or "").strip()
        name = (name or "").strip()
        if not parent or not os.path.isdir(parent):
            return {"error": "Pick a location that exists."}
        if not name or any(ch in name for ch in _BAD_NAME_CHARS):
            return {"error": "Enter a usable folder name."}
        dest = os.path.normpath(os.path.join(parent, name))
        if os.path.isdir(dest) and os.listdir(dest):
            return {"error": "That folder already exists and isn't empty:\n%s"
                             % dest}
        src = os.path.normpath(src or "")
        if not src or not os.path.isdir(src) or same_path(dest, src):
            return {"ok": True}
        build_dir = project_file.project_build_dir(src)
        size = off_loop(self.ctx, project_ops.fork_size, src, build_dir)
        if not _mb().askyesno(
                "Save project as",
                "This copies the project's current state (%s) to:\n%s\n\n"
                "The build output isn't copied — the fork rebuilds its own.\n"
                "Continue?" % (human_size(size), dest)):
            return {"ok": True, "cancelled": True}

        def work(progress, cancel):
            return project_ops.fork_copy(src, dest, build_dir=build_dir,
                                         progress=progress, cancel=cancel)

        def done(result, error):
            app, win = self.app, self.window
            if error is not None:
                shutil.rmtree(dest, ignore_errors=True)
                _mb().showerror("Save project as",
                                "The copy failed:\n%s" % error)
                return
            copied, nbytes, cancelled = result
            if cancelled:
                shutil.rmtree(dest, ignore_errors=True)
                win.append_log("Fork canceled — nothing kept.", "info")
                return
            project_file.update_anchor(dest, build_dir="")
            win.append_log("Project forked: %d file(s), %s → %s"
                           % (copied, human_size(nbytes), dest), "success")
            app._registry_touch(dest)
            app._save_settings()
            self._projects_changed()
            app._open_project_folder_checked(dest)

        self._start_job("Save project as", "Copying project to %s…" % dest,
                        work, done)
        return {"ok": True, "started": True}

    # ------------------------------------------------------------------
    # Project properties (projects_ui.open_properties)
    # ------------------------------------------------------------------
    @rpc
    def properties_state(self, folder=None):
        from ..core import project_file
        from ..core.registry import get_manufacturer
        target = os.path.normpath(folder or self._active_folder() or "")
        if not target or target == "." or not os.path.isdir(target):
            return None
        anchored = project_file.has_anchor(target)
        data = {}
        if anchored:
            try:
                data = project_file.load_anchor(target)
            except (OSError, ValueError):
                data = {}
        is_active = same_path(target, self._active_folder())
        mfr = get_manufacturer(data.get("manufacturer", "")) if data else None
        cur = getattr(self.app, "_current_mfr", None)
        game = (mfr.display if mfr else
                (cur.display if is_active and cur else "—"))
        stock = data.get("stock_image") or (
            self.window.extract_input_var.get().strip() if is_active else "—")
        build_dir = project_file.project_build_dir(target, data or None)
        self._props_token += 1
        token = self._props_token
        self.set(props={"folder": target, "sizes": "Measuring sizes…"})

        def fill_sizes():
            from ..core import project_ops
            try:
                sizes = project_ops.project_sizes(target, build_dir=build_dir)
                text = ("Extraction %s   ·   Build %s   ·   Mod backups %s"
                        % (human_size(sizes["assets"]),
                           human_size(sizes["build"]),
                           human_size(sizes["mods"])))
            except Exception as e:                      # noqa: BLE001
                text = "Couldn't measure the sizes: %s" % e
            self.ctx.loop.post(self._props_sizes, token, target, text)

        threading.Thread(target=fill_sizes, name="pad-shellx-sizes",
                         daemon=True).start()
        return {"folder": target, "anchored": anchored, "game": game,
                "stock": stock or "—", "build_dir": build_dir,
                "saved_with": data.get("saved_with") or "—",
                "notes": data.get("notes") or "",
                "archived": bool(data.get("archived")),
                "is_active": is_active}

    def _props_sizes(self, token, target, text):
        if token == self._props_token:
            self.set(props={"folder": target, "sizes": text})

    @rpc
    def open_folder_link(self, folder):
        """A path shown as a link: open it in the file browser, or say it
        does not exist yet."""
        if folder and os.path.isdir(folder):
            reveal(folder)
        else:
            _mb().showinfo("Open folder",
                           "This folder doesn't exist yet:\n%s" % folder)
        return True

    @rpc
    def properties_delete_build(self, folder):
        from ..core import project_file, project_ops
        build_dir = project_file.project_build_dir(folder)
        if not os.path.isdir(build_dir):
            _mb().showinfo("Delete build", "No build output to delete.")
            return False
        freed = off_loop(self.ctx, project_ops.dir_size, build_dir)
        if _mb().askyesno(
                "Delete build",
                "Delete the build output (%s)?  A build is always "
                "regenerable from the project + stock image."
                % human_size(freed)):
            shutil.rmtree(build_dir, ignore_errors=True)
            self.window.append_log("Build deleted: %s freed (%s)"
                                   % (human_size(freed), build_dir),
                                   "success")
            return True
        return False

    @rpc
    def properties_change_build(self, folder):
        from ..core import project_file
        p = _fd().askdirectory(title="Select build output folder")
        if not p:
            return False
        p = os.path.normpath(p)
        default = os.path.normpath(os.path.join(folder, "build"))
        project_file.update_anchor(folder,
                                   build_dir=("" if p == default else p))
        if same_path(folder, self._active_folder()):
            self.window.write_output_var.set(p)
        return True

    @rpc
    def properties_save_notes(self, folder, notes):
        """Close: keep the notes typed (anchored projects only)."""
        from ..core import project_file
        if not folder or not project_file.has_anchor(folder):
            return False
        try:
            data = project_file.load_anchor(folder)
        except (OSError, ValueError):
            data = {}
        new_notes = (notes or "").rstrip("\n")
        if new_notes != (data.get("notes") or ""):
            project_file.update_anchor(folder, notes=new_notes)
            return True
        return False

    # ------------------------------------------------------------------
    # Archive (projects_ui._archive_flow)
    # ------------------------------------------------------------------
    @rpc
    def project_archive(self, target):
        """Confirm, then archive behind a progress window.  Returns True when
        the archive started."""
        from ..core import project_file, project_ops
        if self._running() or not target:
            return False
        is_active = same_path(target, self._active_folder())
        msg = ("Archiving deletes the extracted files that still match the "
               "stock baseline, plus the build output.  Your edited files, "
               "revert backups and notes stay.\n\nOpening the project later "
               "re-extracts to hydrate it.")
        if is_active:
            msg += ("\n\nThis project is currently open, so archiving also "
                    "closes it — the tabs empty until you open or extract "
                    "another project.")
        if not _mb().askyesno("Archive project", msg + "\n\nContinue?"):
            return False
        build_dir = project_file.project_build_dir(target)

        def work(progress, cancel):
            return project_ops.archive(target, build_dir=build_dir,
                                       progress=progress, cancel=cancel)

        def done(result, error):
            if error is not None:
                _mb().showerror("Archive project",
                                "Archiving failed:\n%s" % error)
                return
            deleted, freed, cancelled = result
            self.window.append_log(
                "Project archived%s: %d file(s) removed, %s freed — %s"
                % (" (canceled part-way; still safe)" if cancelled else "",
                   deleted, human_size(freed), target),
                "info" if cancelled else "success")
            if is_active:
                self.app._close_active_project()
            self._projects_changed()

        self._start_job("Archive project",
                        "Verifying + removing pristine files…", work, done)
        return True

    # ------------------------------------------------------------------
    # Change history (MainWindow._open_change_history)
    # ------------------------------------------------------------------
    @rpc
    def change_history(self):
        """Project ▾ → Change history…: the folder's .history.log in a window
        (with the OS viewer one click away) with the states it can go back to
        (PAD-2343), or why there is none yet."""
        from ..core import history_log, time_machine
        assets_dir = self._active_folder()
        if not assets_dir:
            return False
        path = history_log.path_for(assets_dir)
        if not os.path.isfile(path) and not self._tm_on(assets_dir) and not time_machine.points(assets_dir):
            _mb().showinfo(
                "Change history",
                "Nothing recorded for this folder yet.\n\nFrom now on, every "
                "replacement pick (with what it replaced), text edit, staged "
                "default, build and revert is appended with a timestamp "
                "to:\n\n%s" % path)
            return False
        self.ctx.bus.publish("open_dialog", name="project_history",
                             props={"path": path})
        return True

    @rpc(loop=False)
    def read_text_tail(self, path, max_lines=4000):
        """The last lines of a log file for an in-page viewer."""
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError as e:
            return {"error": "Couldn't open %s:\n%s" % (path, e), "lines": []}
        total = len(lines)
        return {"lines": lines[-int(max_lines):], "total": total,
                "path": path}

    @rpc
    def open_in_viewer(self, path):
        open_in_text_viewer(path)
        return True

    # ------------------------------------------------------------------
    # Projects… manager (projects_ui.open_manager)
    # ------------------------------------------------------------------
    def _projects_changed(self):
        self.ctx.bus.publish("shellx_projects_changed")

    @rpc
    def manager_refresh(self):
        from ..core import project_file, project_registry
        from ..core.registry import get_manufacturer
        rows = []
        for ent in project_registry.entries(self._settings()):
            folder = ent["folder"]
            missing = not os.path.isdir(folder)
            anchored = (not missing) and project_file.has_anchor(folder)
            archived = False
            game = ent.get("manufacturer", "")
            if anchored:
                try:
                    data = project_file.load_anchor(folder)
                    archived = bool(data.get("archived"))
                    game = data.get("manufacturer") or game
                except (OSError, ValueError):
                    pass
            mfr = get_manufacturer(game)
            state = ("missing" if missing else "archived" if archived
                     else "" if anchored else "no anchor")
            rows.append({"folder": folder,
                         "game": mfr.display if mfr else game,
                         "size": "…" if not missing else "—",
                         "opened": ent.get("last_opened", ""),
                         "state": state, "missing": missing,
                         "anchored": anchored, "archived": archived})
        self._pm_token += 1
        token = self._pm_token
        self.set(pm_rows=rows, pm_sizes={}, pm_note=MANAGER_NOTE)

        def fill_sizes():
            from ..core import project_ops
            for r in rows:
                if r["missing"] or token != self._pm_token:
                    continue
                folder = r["folder"]
                try:
                    sizes = project_ops.project_sizes(
                        folder,
                        build_dir=project_file.project_build_dir(folder))
                    total = sizes["assets"] + sizes["build"] + sizes["mods"]
                    text = human_size(total)
                except Exception:                       # noqa: BLE001
                    text = "?"
                self.ctx.loop.post(self._pm_size, token, folder, text)

        threading.Thread(target=fill_sizes, name="pad-shellx-pmsizes",
                         daemon=True).start()
        return rows

    def _pm_size(self, token, folder, text):
        if token != self._pm_token:
            return
        sizes = dict(self.get("pm_sizes") or {})
        sizes[folder] = text
        self.set(pm_sizes=sizes)

    def _pm_row(self, folder):
        for r in self.get("pm_rows") or []:
            if r["folder"] == folder:
                return r
        return None

    @rpc
    def manager_open(self, folder):
        ent = self._pm_row(folder)
        if not ent or ent["missing"]:
            return False
        if ent["anchored"]:
            self.app._open_project_folder_checked(ent["folder"])
        else:
            self.window.extract_output_var.set(ent["folder"])
            self.window.append_log(
                "Folder set as project folder: %s" % ent["folder"], "info")
        return True

    @rpc
    def manager_reveal(self, folder):
        ent = self._pm_row(folder)
        if ent and not ent["missing"]:
            reveal(ent["folder"])
        return True

    @rpc
    def manager_remove(self, folder):
        from ..core import project_registry
        if not self._pm_row(folder):
            return False
        project_registry.remove(self.app._settings, folder)
        self.app._save_settings()
        self.manager_refresh()
        self._refresh_recents()
        return True

    @rpc
    def manager_locate(self, folder):
        from ..core import project_registry
        if not self._pm_row(folder):
            return False
        p = _fd().askdirectory(title="Where did this project move to?")
        if not p:
            return False
        project_registry.relocate(self.app._settings, folder,
                                  os.path.normpath(p))
        self.app._save_settings()
        self.manager_refresh()
        self._refresh_recents()
        return True

    def _refresh_recents(self):
        fn = getattr(self.app, "_publish_project", None)
        if fn is not None:
            try:
                fn()
            except Exception:                           # noqa: BLE001
                log.exception("publish project")

    # ------------------------------------------------------------------
    # File locations (PAD-2430): where every file of the project is stored
    # ------------------------------------------------------------------
    @rpc
    def files_open(self, slot=None):
        """Read the open project's files into ``files``; *slot* narrows the
        window to the ones of that game file.  None with no project."""
        from ..core import file_locations
        target = os.path.normpath(self._active_folder() or "")
        if target == "." or not os.path.isdir(target):
            return None
        token = self._files = {"paths": set()}
        self.set(files={"target": target, "slot": slot or "", "busy": True, "rows": [],
                        "reveal": reveal_menu_label()})
        modes = self.window.service("modes")
        dirs = []
        try:
            dirs = modes.mode_folders() if modes is not None else []
        except Exception:                               # noqa: BLE001
            log.exception("file locations: mode folders")
        multi = self.app.multiboot_state()
        rows = off_loop(self.ctx, lambda: file_locations.locations(
            target, mode_dirs=dirs, multiboot=multi))
        if self._files is not token:                    # closed, or opened again
            return True
        token["paths"] = {r["path"] for r in rows}
        self.set(files=dict(self.get("files") or {}, busy=False,
                            rows=[dict(r, id=i) for i, r in enumerate(rows)]))
        return True

    @rpc
    def files_reveal(self, path):
        """Show one listed file in the file browser."""
        if self._files is None or path not in self._files["paths"]:
            return False
        return reveal_picked(self.ctx, path)

    @rpc
    def files_all(self):
        """Every file again, after a look at one game file's."""
        self.set(files=dict(self.get("files") or {}, slot=""))
        return True

    @rpc
    def files_close(self):
        self._files = None
        self.set(files=None)
        return True

    # ------------------------------------------------------------------
    # Relink moved files (projects_ui.open_relink)
    # ------------------------------------------------------------------
    @rpc
    def relink_open(self, folder=None):
        """The window's first look: None (and an info box) when the project
        records no replacements, else the state it shows."""
        from ..core import relink, staged_changes
        target = os.path.normpath(folder or self._active_folder() or "")
        if not target or target == "." or not os.path.isdir(target):
            return None
        if not relink.recorded_sources(staged_changes.load(target)):
            _mb().showinfo(
                "Relink moved files",
                "This project has no recorded replacements yet, so there is "
                "nothing to re-point.\n\n%s" % target)
            return None
        self._relink = {"target": target, "missing": {}, "result": None,
                        "cancel": False, "busy": False}
        self._relink_refresh_missing()
        return self.get("relink")

    def _relink_publish(self, **kw):
        cur = dict(self.get("relink") or {})
        cur.update(kw)
        self.set(relink=cur)

    def _relink_refresh_missing(self):
        from ..core import relink, staged_changes
        st = self._relink
        target = st["target"]
        data = staged_changes.load(target)
        st["missing"] = relink.missing_sources(data)
        st["result"] = None
        n_all = len(relink.recorded_sources(data))
        n_gone = len(st["missing"])
        rows = []
        root_now = (self.get("relink") or {}).get("root") or ""
        if not n_gone:
            self.set(relink={
                "target": target, "busy": False, "rows": [],
                "head": ("All %d replacement file(s) this project records "
                         "are reachable on this PC. Nothing to re-point."
                         % n_all),
                "status": target, "root": root_now, "can_apply": False,
                "apply_label": "Relink", "done": True})
            return
        root = relink.common_root(list(st["missing"]))
        head = ("%d of this project's %d replacement file(s) are not on "
                "this PC, so they can't be applied. Pick the folder that "
                "holds them now: every slot using them is re-pointed in "
                "one pass, matched on the recorded file names. Nothing is "
                "copied, and a replacement still sitting where the project "
                "expects it is left alone." % (n_gone, n_all))
        status = (("Last seen in:  %s" % root) if root else
                  "These came from more than one drive, so do one folder at "
                  "a time. Whatever isn't found stays listed.")
        for path, slots in st["missing"].items():
            rows.append({"file": relink.file_name(path), "slots": len(slots),
                         "found": path, "path": path, "hit": False})
        if root and not root_now.strip():
            root_now = root
        self.set(relink={"target": target, "busy": False, "rows": rows,
                         "head": head, "status": status, "root": root_now,
                         "can_apply": False, "apply_label": "Relink",
                         "done": False})

    @rpc
    def relink_set_root(self, root):
        if self._relink is not None:
            self._relink_publish(root=root or "")
        return True

    @rpc
    def relink_browse(self):
        if self._relink is None:
            return ""
        p = _fd().askdirectory(
            title="The folder that holds these files now")
        if p:
            self._relink_publish(root=os.path.normpath(p))
            return os.path.normpath(p)
        return ""

    @rpc
    def relink_search(self, root=None):
        """Search (or Stop while a search runs)."""
        from ..core import relink, staged_changes
        st = self._relink
        if st is None:
            return False
        if st["busy"]:
            st["cancel"] = True
            self._relink_publish(status="Stopping...")
            return True
        if root is not None:
            self._relink_publish(root=root)
        root = ((self.get("relink") or {}).get("root") or "").strip()
        if not os.path.isdir(root):
            _mb().showwarning(
                "Relink moved files",
                "Pick the folder that holds the replacement files now.")
            return False
        st["cancel"] = False
        st["busy"] = True
        self._relink_publish(busy=True, can_apply=False,
                             status="Searching %s ..." % root)
        target = st["target"]

        def tick(seen, seen_in):
            if self._relink is not st:
                st["cancel"] = True
                return
            self.ctx.loop.post(
                self._relink_tick,
                st, "Searching %s ...  (%d file(s) seen)" % (seen_in, seen))

        def work():
            try:
                res = relink.plan(staged_changes.load(target), root,
                                  cancel=lambda: st["cancel"], progress=tick)
            except Exception as e:                      # noqa: BLE001
                res = e
            self.ctx.loop.post(self._relink_done, st, res)

        threading.Thread(target=work, name="pad-shellx-relink",
                         daemon=True).start()
        return True

    def _relink_tick(self, st, text):
        if self._relink is st and st["busy"] and not st["cancel"]:
            self._relink_publish(status=text)

    def _relink_done(self, st, res):
        from ..core import relink
        if self._relink is not st:
            return
        st["busy"] = False
        if isinstance(res, Exception):
            self._relink_publish(busy=False,
                                 status="The search failed: %s" % res)
            return
        st["result"] = res
        found, amb = res["found"], res["ambiguous"]
        rows = []
        for path, slots in st["missing"].items():
            new = found.get(path)
            extra = ""
            if new and path in amb:
                extra = ("   (%d files carry this name; the closest match)"
                         % amb[path])
            rows.append({"file": relink.file_name(path), "slots": len(slots),
                         "found": (new + extra) if new
                         else "not found under that folder",
                         "path": path, "hit": bool(new)})
        n_slots = sum(len(st["missing"][p]) for p in found)
        status = ("Found %d of %d file(s)%s, covering %d slot(s).%s"
                  % (len(found), len(st["missing"]),
                     " (search stopped early)" if res["cancelled"] else "",
                     n_slots,
                     "  Nothing is written until you click Relink."
                     if found else
                     "  Try the folder one level up, or the folder these "
                     "files were copied into."))
        self._relink_publish(
            busy=False, rows=rows, status=status, can_apply=bool(found),
            apply_label=("Relink %d file(s)" % len(found)) if found
            else "Relink")

    @rpc
    def relink_apply(self):
        from ..core import history_log, relink, staged_changes
        st = self._relink
        if st is None:
            return False
        res = st["result"]
        if not res or not res["found"]:
            return False
        target = st["target"]
        data = staged_changes.load(target)
        data, n_slots, _n_files = relink.apply_plan(data, res["found"])
        staged_changes.save(target, data)
        # PAD-2022: a moved file is still the one the last Write encoded
        from ..core import source_alias
        source_alias.remember(res["found"])
        line = relink.summary_line(res, n_slots)
        history_log.record(target, [line])
        self.window.append_log(line, "success")
        if same_path(target, self._active_folder()):
            self.window.reload_assets_tabs()
        _mb().showinfo("Relink moved files", line)
        if self._relink is st:
            self._relink_refresh_missing()
        return True

    @rpc(loop=False)
    def relink_close(self):
        st = self._relink
        if st is not None:
            st["cancel"] = True
        self._relink = None
        self.ctx.loop.post(lambda: self.set(relink=None))
        return True

    # ------------------------------------------------------------------
    # Export replacement files / Import replacements (PAD-1015)
    # ------------------------------------------------------------------
    @rpc
    def export_open(self, folder=None):
        """The window's first look: None (and an info box) when the project
        has nothing of the user's to export, else the state it shows."""
        from ..core import replacement_export as rx, staged_changes
        target = os.path.normpath(folder or self._active_folder() or "")
        if not target or target == "." or not os.path.isdir(target):
            return None
        data = staged_changes.load(target)
        if not rx.recorded_files(data) and not rx.carried_keys(data) \
                and not self._export_preview(target) \
                and not off_loop(self.ctx, rx.changed_files, target):
            _mb().showinfo(
                EXPORT_TITLE,
                "This project has no changes of its own yet, so there is "
                "nothing to export.\n\n%s" % target)
            return None
        self._export = {"target": target, "plan": None}
        # PAD-2022: a project exported before starts at that export's folder,
        # so exporting again updates it
        dest = rx.last_export_folder(staged_changes.load(target)) or os.path.join(
            os.path.dirname(target), os.path.basename(target.rstrip("\\/")) + " files")
        self.set(export=None)
        self._export_refresh(dest)
        return self.get("export")

    def _export_refresh(self, dest):
        from ..core import replacement_export as rx, staged_changes
        st = self._export
        target = st["target"]
        dest = os.path.normpath(dest.strip()) if (dest or "").strip() else ""
        repoint = (self.get("export") or {}).get("repoint", True)
        data = staged_changes.load(target)
        res = off_loop(self.ctx, rx.plan, data, dest or target, target)
        st["plan"] = res if dest else None
        rows = []
        for f in res["files"]:
            rows.append({"file": os.path.basename(f["src"]), "path": f["src"],
                         "kind": rx.KIND_DIRS[f["kind"]], "uses": f["uses"],
                         "to": rx._rel(f["to"], dest) if dest else "",
                         "state": {"copy": "to copy", "rename": "to rename"}.get(
                             f["state"], "already there")})
        rest = rx.rest_summary(dict(self._export_preview(target), records={
            k: data[k] for k in rx.carried_keys(data)}))
        # PAD-2073: a backup of the whole project, put back in full on a fresh extract
        head = ("Copies this whole project into one folder, so Import can rebuild "
                "it on a fresh extract of the same game. It holds every setting, "
                "feature and mode, with %s, every file of the extract changed in "
                "place, and \"%s\" to put it all back.%s"
                % ("the %s of your own" % rx.words(res["counts"]) if res["files"]
                   else "no videos, sounds or pictures of your own",
                   rx.RECORD_NAME,
                   (" This project has " + ", ".join(rest) + ".") if rest else ""))
        status = ""
        if dest:
            n_copy = sum(1 for f in res["files"] if f["state"] in rx._COPIES)
            status = "%d file(s) to copy (%s)%s." % (
                n_copy, human_size(res["bytes"]),
                ", %d already there" % (len(res["files"]) - n_copy)
                if len(res["files"]) > n_copy else "")
            if res.get("update"):
                # PAD-2022: say what exporting into an earlier export does
                status = ("This folder has an earlier export. Export updates it: "
                          "it copies only new and changed files and rewrites %s. "
                          "Clips and sounds the last Write encoded are not encoded "
                          "again. %s" % (rx.RECORD_NAME, status))
                if res.get("unused"):
                    status += ("  %d older file(s) in the folder are not used by "
                               "the project any more. They are left as they are."
                               % len(res["unused"]))
        else:
            status = "Pick the folder to export them into."
        if res["gone"]:
            status += ("  %d file(s) the project names are not on this PC and "
                       "are left out: Relink moved files finds them first."
                       % len(res["gone"]))
        self.set(export={"target": target, "dest": dest, "rows": rows,
                         "head": head, "status": status,
                         "can_export": bool(dest),
                         "repoint": repoint})

    def _export_preview(self, target):
        """:func:`_rest_preview`, with the modes kept outside the project (PAD-2363). Finding their
        title may read the card, so that part is off the UI loop."""
        from ..core import title_modes
        out = _rest_preview(target)
        mfr, card = self._modes_of()
        if not title_modes.staged_modes.capability(mfr):
            return out

        def names():
            home = title_modes.title_of(mfr, target, card)
            files = title_modes.files_of(home) if home else []
            return None if not files else [n for f, n in title_modes.staged_modes.staged(home.mod, home.label) if f in files]
        got = off_loop(self.ctx, names)
        if got is not None:
            out["title_modes"] = {"names": got}
        return out

    @rpc
    def export_set_dest(self, dest):
        if self._export is not None:
            self._export_refresh(dest or "")
        return True

    @rpc
    def export_set_repoint(self, on):
        cur = self.get("export")
        if cur is not None:
            self.set(export=dict(cur, repoint=bool(on)))
        return True

    @rpc
    def export_browse(self):
        if self._export is None:
            return ""
        p = _fd().askdirectory(title="The folder to export the files into")
        if p:
            self._export_refresh(p)
            return os.path.normpath(p)
        return ""

    @rpc
    def export_run(self):
        """Export: the copy and the rest of the project behind a progress
        window, then the record, then (with "Use the copies in this project")
        the project re-pointed."""
        from ..core import replacement_export as rx, staged_changes
        title = EXPORT_TITLE
        st = self._export
        if st is None or not st.get("plan"):
            return False
        if self._running():
            _mb().showwarning(title, "Wait for the running job to finish first.")
            return False
        res = st["plan"]
        dest, target = res["dest"], st["target"]
        repoint = bool((self.get("export") or {}).get("repoint", True))
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as e:
            _mb().showerror(title, "Couldn't make the folder:\n%s" % e)
            return False
        game = getattr(self.app, "_detected_caption", None) or ""
        mfr, card = self._modes_of()
        # the tabs that keep edits in memory write them out first
        self._flush_tabs()

        def work(progress, cancel):
            out = rx.export(staged_changes.load(target), res,
                            progress=progress, cancel=cancel,
                            move_there=repoint)
            if not out["cancelled"]:
                out["rest"] = rx.export_rest(target, dest, progress=progress,
                                             cancel=cancel, mfr=mfr, source=card)
                out["cancelled"] = bool(out["rest"].pop("cancelled", False))
            return out

        def done(out, error):
            from ..core import history_log
            win = self.window
            if error is not None:
                _mb().showerror(title, "The export failed:\n%s" % error)
                return
            if out["cancelled"]:
                win.append_log("Export of the replacement files stopped after "
                               "%d file(s); the project is as it was."
                               % out["copied"], "info")
                if self._export is st:
                    self._export_refresh(dest)
                return
            data = staged_changes.load(target)
            rest = out.get("rest") or {}
            rx.write_record(dest, rx.make_record(data, out["mapping"], dest,
                                                 game=game, rest=rest))
            line = ("Exported %d replacement file(s) to %s (%d copied, %s)"
                    % (len(out["mapping"]), dest, out["copied"],
                       human_size(out["bytes"])))
            more = rx.rest_summary(rest)
            if more:
                line += ", with " + ", ".join(more)
            if repoint:
                data, n_refs = rx.repoint(data, out["mapping"])
                if n_refs:
                    staged_changes.save(target, data)
                line += "; this project uses the copies now"
            line += "."
            history_log.record(target, [line])
            win.append_log(line, "success")
            if repoint and same_path(target, self._active_folder()):
                win.reload_assets_tabs()
            if self._export is st:
                self._export_refresh(dest)
            _mb().showinfo(
                title, line + "\n\nTo rebuild the project on a fresh extract of "
                "this game, pick \"%s\" in that folder with Project > %s."
                % (rx.RECORD_NAME, IMPORT_TITLE))

        self._start_job(title, "Copying the replacement files to %s..." % dest,
                        work, done)
        return True

    def _flush_tabs(self):
        """The Images tab keeps its picks in memory and the Modes tab its open
        mode's edits: write them first, so the export is what they show."""
        for name, fn in (("images", "_save_staged_changes"),
                         ("modes", "_save_if_edited")):
            svc = self.window.service(name)
            call = getattr(svc, fn, None) if svc is not None else None
            if call is not None:
                try:
                    call()
                except Exception:                       # noqa: BLE001
                    log.exception("flush %s before export", name)

    @rpc(loop=False)
    def export_close(self):
        self._export = None
        self.ctx.loop.post(lambda: self.set(export=None))
        return True

    @rpc
    def import_replacements(self, path=None):
        """Project > Import replacements: a ``replacements.json`` an export
        left, its files found beside it, put on this project: the slots' files
        and settings, then each other part the way its own tab loads it."""
        from ..core import history_log, replacement_export as rx, staged_changes
        title = IMPORT_TITLE
        target = os.path.normpath(self._active_folder() or "")
        if not target or target == "." or not os.path.isdir(target):
            return False
        if self._running():
            _mb().showwarning(title, "Wait for the running job to finish first.")
            return False
        if not path:
            path = _fd().askopenfilename(
                title="The %s an export left" % rx.RECORD_NAME,
                filetypes=[("Replacements", rx.RECORD_NAME), ("JSON", "*.json")])
        if not path:
            return False
        try:
            rec, records, missing = rx.read_record(path)
        except ValueError as e:
            _mb().showerror(title, "%s\n\n%s" % (e, path))
            return False
        except OSError as e:
            _mb().showerror(title, "PAD could not open this file: %s\n\n%s"
                            % (e.strerror or e, path))
            return False
        counts = rx.counts_of(records)
        scenes = rx.scenes_file(path, rec)
        modes = rx.modes_file(path, rec)
        more = rx.rest_summary(dict(rec, scenes=rec.get("scenes") if scenes else None,
                                    modes=rec.get("modes") if modes else None, records=records))
        msg = ("Put %s from\n%s\non this project's slots, with the random "
               "clips, music modes and loudness they had%s?\n\nWhat this "
               "project already changed the same way takes the file's (a "
               "slot's file, a scene's edits, a line of text, a mode of the "
               "same name); everything else of it stays."
               % (rx.words(counts), os.path.dirname(os.path.abspath(path)),
                  (", and " + ", ".join(more)) if more else ""))
        if rec.get("game"):
            msg += "\n\nExported from: %s" % rec["game"]
        if missing:
            msg += ("\n\n%d file(s) it names are not there and stay unapplied "
                    "until Relink moved files finds them." % len(missing))
        if not _mb().askyesno(title, msg):
            return False
        self._flush_tabs()
        if not self._tm_keep(target):
            return False
        data, n_slots = rx.import_record(staged_changes.load(target), records)
        staged_changes.save(target, data)
        bits = ["%s on %d slot(s)" % (rx.words(counts), n_slots)]
        if rx.themes_words(records):
            bits.append(rx.themes_words(records).split(" (", 1)[0])        # Simon, 2026-11-20
        notes = []

        def part(label, fn):
            try:
                return fn()
            except Exception as e:                      # noqa: BLE001
                log.exception("import %s", label)
                notes.append("%s could not be loaded: %s" % (label, e))
                return None

        own = [r for r in rec.get("project_files") or () if isinstance(r, str)]
        own_done, own_gone = [], []

        def own_files(rels):
            got = part("The project's own files", lambda: rx.import_project_files(target, path, rels)) if rels else None
            if got:
                own_done.extend(got[0])
                own_gone.extend(got[1])

        # PAD-2073: before the Scenes edits and modes, which find their files here; a mode's build output and
        # history after the modes, so the mode import finds no half folder in its way
        own_files([r for r in own if not rx.in_mode_folder(r)])
        feats = rx.features_words(records)
        if feats:
            bits.append(feats)
        if isinstance(rec.get("defaults"), dict) and rec["defaults"]:
            from ..core import modpack
            got = part("The Defaults", lambda: modpack.apply_extras(target, rec["defaults"]))
            if got:
                bits.append("the Defaults")
        if scenes:
            got = part("The Scenes edits", lambda: rx.import_scenes(target, scenes))
            if got and got[0]:
                bits.append("the Scenes edits of %d scene%s" % (got[0], "" if got[0] == 1 else "s"))
                self._scenes_reload(target)
            if got and got[1]:
                notes.append("%d scene%s of the file %s not on this card."
                             % (len(got[1]), "" if len(got[1]) == 1 else "s",
                                "is" if len(got[1]) == 1 else "are"))
        if rec.get("text"):
            got = part("The text edits", lambda: self._import_text(target, rec["text"]))
            if got:
                n, gone, long_ = got
                if n:
                    bits.append("%d text edit%s" % (n, "" if n == 1 else "s"))
                if gone:
                    notes.append("%d text edit%s found no such line on this card."
                                 % (gone, "" if gone == 1 else "s"))
                if long_:
                    notes.append("%d text edit%s too long for the line here, left out."
                                 % (long_, "" if long_ == 1 else "s"))
        if rec.get("text_colors"):
            n = part("The text colors", lambda: rx.import_text_colors(target, rec["text_colors"]))
            if n:
                bits.append("%d text color%s" % (n, "" if n == 1 else "s"))
        if modes:
            report = part("The modes", lambda: rx.import_modes(target, modes))
            if report is not None:
                got = [m for m in report.modes if m.new_slug]
                if got:
                    bits.append("%d mode%s" % (len(got), "" if len(got) == 1 else "s"))
                notes.extend(report.lines())
                svc = self.window.service("modes")
                if svc is not None and getattr(svc, "refresh", None):
                    try:
                        svc.refresh()
                    except Exception:                   # noqa: BLE001
                        log.exception("modes refresh after import")
        if isinstance(rec.get("title_modes"), dict):    # PAD-2363
            mfr, card = self._modes_of()
            notes.extend(part("The modes", lambda: rx.import_title_modes(
                target, path, rec["title_modes"], mfr, card)) or [])
            svc = self.window.service("modes")
            if svc is not None and getattr(svc, "refresh", None):
                try:
                    svc.refresh()
                except Exception:                       # noqa: BLE001
                    log.exception("modes refresh after import")
        own_files([r for r in own if rx.in_mode_folder(r)])
        if own_done:
            bits.append("%d other file%s of the project" % (len(own_done), "" if len(own_done) == 1 else "s"))
        if own_gone:
            notes.append("%d other file%s of the project %s not in the export folder."
                         % (len(own_gone), "" if len(own_gone) == 1 else "s", "is" if len(own_gone) == 1 else "are"))
        if rec.get("changed"):
            got = part("The changed files", lambda: rx.import_changed(target, path, rec["changed"]))
            if got:
                done, gone = got
                if done:
                    bits.append("%d changed file%s of the extract (font letters, sounds or pictures changed on disk)"
                                % (len(done), "" if len(done) == 1 else "s"))
                if gone:
                    notes.append("%d changed file%s of the export %s not in this extract."
                                 % (len(gone), "" if len(gone) == 1 else "s",
                                    "is" if len(gone) == 1 else "are"))
        line = "Imported from %s: %s." % (path, ", ".join(bits))
        history_log.record(target, [line] + notes)
        self.window.append_log(line, "success")
        for n in notes:
            self.window.append_log("  " + n, "info")
        if same_path(target, self._active_folder()):
            self.window.reload_assets_tabs()
        _mb().showinfo(title, "\n\n".join([line] + notes))
        return True

    def _import_text(self, target, edits):
        """The record's Text tab edits on this card's lines, through the Text
        tab when it holds this project (its list and history stay in step).
        Returns ``(put on, found no line, too long)``."""
        from ..core import tab_settings, text_manifest
        from ..plugins.stern import scene_share
        from . import text_rules as R
        svc = self.window.service("text")
        rows = getattr(svc, "_text_rows", None) if svc is not None else None
        tab = svc if rows and same_path(getattr(svc, "_text_scan_dir", ""), target) else None
        if tab is None:
            rows = text_manifest.load(target)
        pairs, missing = tab_settings.match_text({"edits": edits}, rows)
        fits = [(r, new) for r, new in pairs if R.row_len(r, new) <= R.row_budget(r)]
        if tab is not None:
            tab._set_replacements([(r, "" if new == r["original"] else new) for r, new in fits])
        else:
            scene_share.import_text(target, rows, fits)
        return len(fits), len(missing), len(pairs) - len(fits)

    def _scenes_reload(self, target):
        """The Scenes tab shows the edits an import loaded, when it has this
        project open."""
        svc = self.window.service("text_scenes")
        if svc is None or not same_path(getattr(svc, "assets_dir", ""), target):
            return
        try:
            svc._trees = None
            svc.reload()
        except Exception:                               # noqa: BLE001
            log.exception("scenes reload after import")


def _rest_preview(project):
    """The parts of *project* besides its files, for the window (the changed
    files are found on Export: that reads every file)."""
    from ..core import replacement_export as rx
    out = {}
    try:
        from ..plugins.stern import scene_edit
        n = scene_edit.count(project) and len(scene_edit.load(project))
        if n:
            out["scenes"], out["scenes_n"] = rx.SCENES_NAME, n
    except Exception:                                   # noqa: BLE001
        pass
    try:
        from ..plugins.stern import code_modes as CM, mode_project as MP
        n = len(MP.list_modes(project)[0]) + len(CM.code_slugs(project))
        if n:
            out["modes"], out["modes_n"] = rx.MODES_NAME, n
    except Exception:                                   # noqa: BLE001
        pass
    edits, colours = rx.text_edits(project)
    if edits:
        out["text"] = edits
    if colours:
        out["text_colors"] = colours
    try:
        if rx.defaults_of(project):
            out["defaults"] = True
    except Exception:                                   # noqa: BLE001
        pass
    try:
        own = rx.project_files(project, modes="modes" in out, scenes="scenes" in out)
        if own:
            out["project_files"] = own
    except Exception:                                   # noqa: BLE001
        pass
    return out
