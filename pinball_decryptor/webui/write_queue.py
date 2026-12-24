"""The Write tab's Build queue window (PAD-2291).  The list is ``core/build_queue.py``'s, the running of it
``pinball_decryptor/unattended.py``'s; this adds to it, shows it and passes the buttons on."""

import os
import time

from ..core import build_queue
from . import compat
from .tabs.base import rpc

LABELS = {build_queue.WAITING: "Waiting", build_queue.BUILDING: "Building", build_queue.DONE: "Built",
          build_queue.FAILED: "Not built", build_queue.NEEDS_YOU: "Needs you", build_queue.CANCELED: "Canceled"}
KINDS = {build_queue.BUILDING: "acc", build_queue.DONE: "ok", build_queue.FAILED: "err",
         build_queue.NEEDS_YOU: "warn"}


def took(seconds):
    if seconds is None:
        return ""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "%d s" % max(1, int(seconds))
    return "%d min" % minutes if minutes < 60 else "%d h %02d min" % divmod(minutes, 60)


class QueueMixin:
    """Mixed into the Write tab.  ``self.set("queue", ...)`` is all the page sees."""

    _queue_open = _queue_picking = False

    def _builds(self):
        return getattr(self.app, "builds", None)

    def _init_queue(self):
        builds = self._builds()
        if builds is not None:
            builds.changed = self._publish_queue
        self._publish_queue()

    def _publish_queue(self):
        builds = self._builds()
        if builds is None:
            self.set(queue=None)
            return
        rows = [{
            "id": r["id"], "name": r["name"], "maker": self._maker_name(r["mfr"]), "state": r["state"],
            "label": LABELS.get(r["state"], r["state"]), "kind": KINDS.get(r["state"], ""),
            "output": r["output"] or r["output_dir"], "note": "\n".join(s for s in r["note"].splitlines() if s.strip()),
            "warned": bool(r["state"] == build_queue.DONE and r["note"]),
            "can_agree": bool(r["question"]) and r["state"] == build_queue.NEEDS_YOU,
            "took": took(r["finished"] - r["started"]) if r["finished"] and r["started"] else "",
        } for r in builds.queue.rows]
        at, of = builds.position() if builds.active else (0, 0)
        state = {"open": self._queue_open, "rows": rows, "active": builds.active, "stopping": builds.stop_after,
                 "waiting": len(builds.queue.waiting()), "at": at, "of": of,
                 "held": bool(builds.active and builds.current is None and self.window._is_running()),
                 "ended": any(r["state"] in build_queue.ENDED for r in builds.queue.rows)}
        if self._queue_open:
            state["here"] = self._queue_here()
            state["picking"] = self._queue_picking
            state["projects"] = self._queue_projects() if self._queue_picking else []
            state["notices_off"] = self._notices_off()
        self.set(queue=state)

    @staticmethod
    def _maker_name(key):
        from ..core.registry import get_manufacturer
        return getattr(get_manufacturer(key), "display", "") or key

    def _notices_off(self):
        from ..core import desktop_notice
        return bool((getattr(self.app, "_settings", None) or {}).get("job_notice", True)
                    and desktop_notice.blocked())

    def _queue_here(self):
        """The open project's name, when it can be added from here."""
        builds, folder = self._builds(), (getattr(self.app, "_project_path", "") or "")
        if builds.driving or not folder or not self.get("write_cap"):
            return ""
        return os.path.basename(folder.rstrip("\\/"))

    def _queue_projects(self):
        from ..core import project_file, project_registry
        from ..core.registry import get_manufacturer
        out = []
        for e in project_registry.entries(self.app._settings):
            folder, mfr = e["folder"], get_manufacturer(e.get("manufacturer") or "")
            if (mfr is None or not mfr.capabilities.write or not os.path.isdir(folder)
                    or not project_file.has_anchor(folder)):
                continue
            out.append({"folder": folder, "name": os.path.basename(folder.rstrip("\\/")),
                        "maker": self._maker_name(mfr.key),
                        "queued": any(r["state"] in (build_queue.WAITING, build_queue.BUILDING)
                                      and build_queue.same_path(r["folder"], folder)
                                      for r in self._builds().queue.rows)})
        return out

    # the window -------------------------------------------------------------
    @rpc
    def queue_open(self):
        self._queue_open, self._queue_picking = True, False
        self._publish_queue()
        return True

    @rpc
    def queue_close(self):
        self._queue_open = False
        self._publish_queue()
        return True

    @rpc
    def queue_pick(self, on):
        self._queue_picking = bool(on)
        self._publish_queue()
        return True

    # what is in it ----------------------------------------------------------
    @rpc
    def queue_add(self, folder=""):
        """Add the project in *folder*, or the open one."""
        builds, app = self._builds(), self.app
        if builds is None:
            return False
        mine = getattr(app, "_project_path", "") or ""
        folder = str(folder or "") or mine
        if not folder:
            return False
        here = not builds.driving and bool(mine) and build_queue.same_path(folder, mine)
        row = self._queue_row(folder, here)
        if isinstance(row, str):
            compat.messagebox.showwarning("Can't add this project", row)
            return False
        if here and not self._has_pending_write_changes() and not compat.messagebox.askyesno(
                "Nothing modified", "No modified files were detected, so this will build a copy of the original image "
                "with no changes.\n\nAdd it anyway?", icon="warning"):
            return False
        if builds.queue.clash(folder, row["output"]) is not None:
            compat.messagebox.showwarning(
                "Already in the queue", "A build in the queue already makes this file:\n\n%s\n\nGive one of them "
                "another File Name on the Write tab first." % (row["output"] or folder))
            return False
        if row["output"] and os.path.exists(row["output"]):
            if not compat.messagebox.askyesno(
                    build_queue.EXISTS_TITLE, "%s\n\nalready exists in\n%s\n\nThe build will update or replace it. "
                    "Add it to the queue?" % (os.path.basename(row["output"]), os.path.dirname(row["output"])),
                    icon="warning"):
                return False
            row["agreed"] = [build_queue.EXISTS_TITLE]
        builds.queue.add(**row)
        self._publish_queue()
        return True

    def _queue_row(self, folder, here):
        """A new row's fields, or why the project can't be queued."""
        from ..core import project_file
        from ..core.registry import get_manufacturer
        if here:
            if self.write_input_source_var.get() == "ssd":
                return "The queue builds image files. Set the destination to an image file first."
            self.app._materialize_anchor(folder)
        try:
            data = project_file.load_anchor(folder)
        except (OSError, ValueError):
            return "This folder is not a project any more:\n\n%s" % folder
        if data.get("archived"):
            return "This project is archived. Open it to extract it again, then add it."
        mfr = get_manufacturer(data.get("manufacturer") or "")
        if mfr is None or not mfr.capabilities.write:
            return "This project can't be built by this version of the app."
        options = self._queue_options()
        if here:
            original = self.write_upd_var.get().strip()
            out, name = self.write_output_var.get().strip(), self.write_filename_var.get().strip()
            target = self._target_write_path()
        else:
            original = str(data.get("stock_image") or "").strip()
            out = os.path.normpath(project_file.project_build_dir(folder))
            name = str(data.get("write_filename") or "").strip()
            # The saved name first: the maker's own fix goes by the generation (Spike 2, SAM...) last opened in the app.
            made = [os.path.join(out, mfr.write_name_for(original, n))
                    for n in (name, mfr.force_write_ext(name)) if name and os.path.splitext(n)[1]]
            target = next((t for t in made if os.path.exists(t)), made[0] if made else "")
            options.update(version_auto=True, version_date="")
        if not original or not os.path.isfile(original):
            return "The original file is missing:\n\n%s" % (original or "(none chosen)")
        return {"folder": folder, "name": os.path.basename(folder.rstrip("\\/")), "mfr": mfr.key,
                "original": original, "output_dir": out, "filename": name, "output": target, "options": options}

    def _queue_options(self):
        """The Write tab's options as the user left them, also while the queue has the tab."""
        from ..unattended import OPTION_FIELDS
        kept = (getattr(self._builds(), "_home", None) or {}).get("values") or {}
        return {key: kept[name] if name in kept else getattr(self, name).get()
                for key, name in OPTION_FIELDS.items()}

    @rpc
    def queue_remove(self, row_id):
        return self._queue_did(self._builds().queue.remove(row_id))

    @rpc
    def queue_move(self, row_id, step):
        return self._queue_did(self._builds().queue.move(row_id, -1 if int(step) < 0 else 1))

    @rpc
    def queue_place(self, row_id, by_id, after=False):
        """Dropped beside another waiting build."""
        return self._queue_did(self._builds().queue.place(row_id, by_id, bool(after)))

    @rpc
    def queue_again(self, row_id, agree=False):
        """Back to waiting; *agree*: and yes to what it asked."""
        return self._queue_did(self._builds().queue.again(row_id, bool(agree)))

    @rpc
    def queue_clear(self):
        self._builds().queue.clear_ended()
        return self._queue_did(True)

    def _queue_did(self, done):
        self._publish_queue()
        return bool(done)

    # running it -------------------------------------------------------------
    @rpc
    def queue_start(self):
        return self._queue_did(self._builds().start())

    @rpc
    def queue_stop_after(self, on=True):
        self._builds().stop(bool(on))
        return True

    @rpc
    def queue_show(self, row_id):
        """Open the folder a build is in."""
        from ..core import desktop
        row = self._builds().queue.get(row_id)
        folder = os.path.dirname(row["output"]) if row and row["output"] else ""
        if not os.path.isdir(folder):
            return False
        desktop.open_path(folder)
        return True

    @rpc
    def queue_notice_settings(self):
        from ..core import desktop_notice
        desktop_notice.open_settings()
        return True
