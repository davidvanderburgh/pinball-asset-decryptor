"""Project > Compare projects: the window's half on the ``shellx`` service (a mixin of it).

Simon (2026-12-22): "The compare function could be inserted into the project menu - perhaps be
called compare projects?"  The comparing is :mod:`..core.project_compare`, which writes nothing
into either project; the window is ``CompareDialog`` in ``static/js/shellx_compare.js``.
"""

import logging
import os
import threading

from . import compat
from .rpc import rpc
from .shellx_common import off_loop, open_in_default_app_or_warn

log = logging.getLogger(__name__)

TITLE = "Compare projects"
#: the folders last compared with, kept in the app's settings
SETTING = "compare_projects"

#: the window's fields -> what the folder picker is called
FIELDS = {"there": "Project To Compare (B)",
          "stock_here": "Reference For (A)",
          "stock_there": "Reference For (B)"}


def _labels(folder):
    """``{card path of a scene: the Scenes tab's name for it}``."""
    from .text_scenes import _collect_scenes
    try:
        return {d.rstrip("/"): sc.get("label") or d for d, sc in _collect_scenes(folder).items()}
    except Exception:                                   # noqa: BLE001 - only the names are lost
        log.exception("scene names of %s", folder)
        return {}


class CompareMixin:
    """Mixed into the ``shellx`` service beside ProjectsMixin (its ``_start_job``)."""

    _cmp = None
    _cmp_open = False

    def _cmp_init(self):
        self._cmp_lock = threading.Lock()
        self.set(compare=None)

    def _cmp_folders(self):
        from ..core import project_registry
        return [e["folder"] for e in project_registry.entries(self._settings())
                if os.path.isdir(os.path.join(e["folder"], "images"))]

    @rpc
    def compare_open(self):
        """The window's first look; None (and a box saying why) without a project."""
        from ..core import project_compare as pc
        here = os.path.normpath(self._active_folder() or "")
        if here == "." or not os.path.isdir(os.path.join(here, "images")):
            compat.messagebox.showinfo(TITLE, "This project has no extracted pictures or scenes to compare.")
            return None
        last = self._settings().get(SETTING)
        last = last if isinstance(last, dict) else {}
        folders = off_loop(self.ctx, self._cmp_folders)
        there = last.get("there") or ""
        if not os.path.isdir(there) or os.path.normcase(there) == os.path.normcase(here):
            there = ""
        self._cmp, self._cmp_open = None, True
        self.set(compare={
            "here": here, "there": there, "stock_here": "", "stock_there": "",
            "recent": [f for f in folders if os.path.normcase(f) != os.path.normcase(here)][:12],
            "kinds": [{"key": k, "label": label, "ready": ready} for k, label, ready in pc.KINDS],
            "result": None})
        self._cmp_stock(("here", "there"))
        return self.get("compare")

    def _cmp_put(self, **kw):
        st = self.get("compare")
        if st is not None:
            self.set(compare=dict(st, **kw))

    def _cmp_stock(self, sides=()):
        """The versions and warnings beside the folders.  The references of *sides* are filled in
        first: what was picked for that version before, else a project the app knows that came off
        the maker's own card.  (B)'s stays empty where (A)'s does for both."""
        from ..core import project_compare as pc
        st = self.get("compare")
        kept = (self._settings().get(SETTING) or {}).get("stock")
        kept = kept if isinstance(kept, dict) else {}

        def find():
            folders = self._cmp_folders()
            out = {}
            one = bool(st["there"]) and pc.same_game(st["here"], st["there"])
            for side in ("here", "there"):
                f = st[side]
                ver = pc.version_of(f) if f else ""
                out["version_" + side] = ver
                if side not in sides:
                    continue
                if side == "there" and one:
                    out["stock_there"] = ""
                    continue
                old = kept.get("%s %s" % (pc._title(f), ver)) if ver else ""
                out["stock_" + side] = (old if old and os.path.isdir(old)
                                        else pc.find_stock(f, [c for c in folders if c != f]) if f else "")
            for side, name in (("here", "A"), ("there", "B")):
                ref = out.get("stock_" + side, st["stock_" + side])
                out["version_stock_" + side] = pc.version_of(ref) if ref else ""
                out["note_" + side] = pc.reference_note(ref, st["here"], st["there"], name)
            return dict(out, one=one)
        self._cmp_put(**off_loop(self.ctx, find))

    @rpc
    def compare_browse(self, field):
        if field not in FIELDS or self.get("compare") is None:
            return False
        p = compat.filedialog.askdirectory(title=FIELDS[field])
        return self.compare_set(field, p) if p else False

    @rpc
    def compare_set(self, field, folder):
        """A folder typed or picked: what was compared before no longer stands."""
        st = self.get("compare")
        if field not in FIELDS or st is None:
            return False
        folder = os.path.normpath(folder.strip().strip('"')) if (folder or "").strip() else ""
        if folder == st.get(field):
            return True
        self._cmp = None
        self._cmp_put(**{field: folder, "result": None})
        self._cmp_stock(("there",) if field == "there" else ())
        return True

    def _cmp_keep(self, st):
        from ..core import project_compare as pc
        settings = self._settings()
        was = settings.get(SETTING)
        was = dict(was) if isinstance(was, dict) else {}
        stock = dict(was.get("stock") or {})
        for side in ("here", "there"):
            # a reference picked for a special use is not offered again as that version's own
            if (st["stock_" + side] and st.get("version_" + side) and not st.get("note_" + side)
                    and not (side == "there" and st.get("one"))):
                stock["%s %s" % (pc._title(st[side]), st["version_" + side])] = st["stock_" + side]
        settings[SETTING] = {"there": st["there"], "stock": stock}
        save = getattr(self.app, "_save_settings", None)
        if save is not None:
            save()

    @rpc
    def compare_run(self, kinds):
        from ..core import project_compare as pc
        st = self.get("compare")
        if st is None or self.get("job"):
            return False
        if self._running():
            compat.messagebox.showwarning(TITLE, "Wait for the running job to finish first.")
            return False
        self._flush_tabs()                              # what the tabs hold and have not saved yet
        self._cmp = None
        self._cmp_put(result=None)
        kinds = [str(k) for k in kinds or ()]

        def work(progress, cancel):
            pc.check(st["here"], st["there"])
            names = _labels(st["here"])
            theirs = _labels(st["there"])

            def label(card):
                d = card.rsplit("/", 1)[0]
                return names.get(d) or theirs.get(d) or pc._short(card)
            try:
                return pc.Comparison(st["here"], st["there"], st["stock_here"], st["stock_there"], kinds,
                                     label, progress, cancel)
            except pc.Cancelled:
                return None

        def done(res, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, str(error) if isinstance(error, pc.CompareError)
                                            else "The projects could not be compared:\n%s" % error)
                return
            now = self.get("compare")
            if res is None or not self._cmp_open or now is None or now["there"] != st["there"]:
                return
            self._cmp = res
            self._cmp_keep(st)
            self._cmp_put(result=self._cmp_result(res))

        self._start_job(TITLE, "Comparing the two projects...", work, done)
        return True

    @staticmethod
    def _cmp_result(res):
        """What the page lists of a comparison."""
        from ..core import project_compare as pc
        parts = {}
        if res.pictures:
            parts["pictures"] = {"same": res.pictures["same"], "unread": res.pictures["unread"], "rows": [
                {"id": r["id"], "name": r["name"], "what": pc.what_words(r), "kind": r["what"], "who": r["who"],
                 "scenes": r["scenes"], "size_a": r["size_a"], "size_b": r["size_b"]}
                for r in res.pictures["rows"]]}
        if res.scenes:
            parts["scenes"] = {"same": res.scenes["same"], "rows": [
                {"id": r["id"], "name": r["name"], "who": r["who"],
                 "what": "%d difference%s" % (len(r["details"]), "" if len(r["details"]) == 1 else "s"),
                 "details": r["details"], "sides": [bool(r["a"]), bool(r["b"])]}
                for r in res.scenes["rows"]]}
        return {"parts": parts, "names": [res.a.name, res.b.name], "versions": list(res.versions),
                "who": pc.WHO, "stock": bool(any(res.stock))}

    @rpc(loop=False)
    def compare_pair(self, rid, w=700, h=520):
        """Both sides of one row as pictures (data: URLs, "" where a side has none)."""
        from ..core import project_compare as pc
        res = self._cmp
        if res is None:
            return None
        out = []
        with self._cmp_lock:                            # a quick walk down the list draws one row at a time
            for side in ("a", "b"):
                try:
                    img = res.draw(rid, side, max(64, min(1400, int(w))), max(64, min(1000, int(h))))
                except Exception:                       # noqa: BLE001
                    log.exception("compare picture %s", rid)
                    img = None
                out.append(pc.data_url(img, "PNG") if img is not None else "")
        return out

    @rpc
    def compare_report(self, ids=None):
        """Save report: the whole comparison, or the rows the window shows (*ids*), as one web page."""
        from ..core import project_compare as pc
        res = self._cmp
        if res is None or self.get("job"):
            return False
        path = compat.filedialog.asksaveasfilename(
            title="Save the comparison report", defaultextension=".html",
            initialdir=os.path.dirname(res.a.folder), initialfile="Project comparison.html",
            filetypes=[("Web page", "*.html")])
        if not path:
            return False

        def work(progress, cancel):
            try:
                return pc.write_report(res, path, set(ids) if ids is not None else None, progress, cancel)
            except pc.Cancelled:
                return None

        def done(n, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, "The report could not be saved:\n%s" % error)
                return
            if n is None:
                return
            self.window.append_log("Saved the project comparison report: %s" % path, "success")
            if compat.messagebox.askyesno(TITLE, "The report is saved:\n%s\n\nOpen it now?" % path):
                open_in_default_app_or_warn(path)

        self._start_job(TITLE, "Writing the report...", work, done)
        return True

    @rpc(loop=False)
    def compare_close(self):
        self._cmp, self._cmp_open = None, False
        self.ctx.loop.post(lambda: self.set(compare=None))
        return True
