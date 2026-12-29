"""Lists opened from the Retheme map, and the marks shown in them (PAD-2288).

A number on the Retheme map opens the tab its assets are on, listing exactly those assets: a *pick*, a fixed set of
keys (a file's path below the project, or a text line's key).  It stays the same while its rows are worked through, so
a row marked Checked doesn't vanish from under the mouse.  The tab's own filters are put to All as it opens, so the
rows are as many as the number said, and come back when the list is closed.

The Audio, Video, Images and Text tabs mix this in and call :meth:`ListPickMixin._pick_gate` where they work out
their list.
"""
import logging
import os

from ..core import asset_marks
from .tabs.base import rpc

log = logging.getLogger(__name__)


def _norm(path):
    return os.path.normcase(os.path.normpath(path)) if path else ""


class ListPickMixin:
    #: (attribute, the value that hides nothing) of each filter the tab has
    PICK_VARS = ()

    _lpick = None           # {"label", "keys", "dir"}
    _pick_old = None        # the filters as they were before the pick, once it is applied
    _pick_busy = False      # the filters are being set: no refresh for each
    _mk_memo = (None, {})

    # -- what a tab may say otherwise ----------------------------------------------------------------------------------
    def _pick_folder(self):
        return self._scan_dir

    def _pick_refresh(self):
        self._refresh_list()

    def _pick_extra(self, back=None):
        """Put a filter that is no Var to plain and return what it was; *back* gives it back."""

    def _pick_landed(self):
        """The list of the pick is up: select its first row."""

    def _mark_keys(self, ids):
        """The keys of the rows the page names."""
        return [i for i in ids if i in self._by_rel]

    # -- the pick ------------------------------------------------------------------------------------------------------
    def show_pick(self, label, keys, folder):
        """List exactly *keys* of the project *folder*, named *label* (now, or as the tab's scan lands)."""
        self.clear_pick()
        self.window.select_tab(self.ns)
        self._lpick = {"label": label, "keys": frozenset(keys), "dir": _norm(folder)}
        self.set(pick={"label": label, "n": len(self._lpick["keys"])})
        if not self.get("scanning"):
            self._pick_refresh()
        return True

    @rpc
    def clear_pick(self):
        """Close the list: every row again, with the filters as they were."""
        if self._lpick is None:
            return False
        self._pick_drop()
        if not self.get("scanning"):
            self._pick_refresh()
        return True

    def _pick_drop(self):
        old, self._lpick, self._pick_old = self._pick_old, None, None
        self.set(pick=None)
        if old is None:
            return
        self._pick_busy = True
        try:
            for name, value in old["vars"].items():
                getattr(self, name).set(value)
            self._pick_extra(old)
        finally:
            self._pick_busy = False

    def _pick_reveal(self, key=None):
        """A jump to the row *key* from elsewhere in the app: a list it isn't in makes way."""
        if self._lpick is not None and key not in self._lpick["keys"]:
            self.clear_pick()

    def _pick_gate(self):
        """Called first by the tab's list: True when it should not work now (the filters are being set)."""
        if self._pick_busy:
            return True
        pick = self._lpick
        if pick is not None and not self.get("scanning"):
            if pick["dir"] != _norm(self._pick_folder()):
                if self._pick_old is not None or pick["dir"] != _norm(self.window.write_assets_var.get().strip()):
                    self._pick_drop()                   # another project's list; else its scan is still to come
            elif self._pick_old is None:
                self._pick_busy = True
                try:
                    self._vg_pick = None            # the Audio tab's voice filter (PAD-2335)
                    self._like = None               # its "Sounds like" list (PAD-2653)
                    old = {name: getattr(self, name).get() for name, _plain in self.PICK_VARS}
                    self._pick_old = {"vars": old, "extra": self._pick_extra()}
                    for name, plain in self.PICK_VARS:
                        getattr(self, name).set(plain)
                finally:
                    self._pick_busy = False
                self.ctx.loop.post(self._pick_first, pick)
        self._marks_read()
        return False

    def _pick_first(self, pick):
        if self._lpick is pick:
            self._pick_landed()

    def _pick_ok(self, key):
        return self._lpick is None or self._pick_old is None or key in self._lpick["keys"]

    # -- the marks -----------------------------------------------------------------------------------------------------
    def _marks_read(self):
        """The project's marks, read again when their file changed."""
        folder = self._pick_folder()
        stamp = None
        if folder:
            try:
                st = os.stat(asset_marks.path_of(folder))
                stamp = (folder, st.st_mtime_ns, st.st_size)
            except OSError:
                pass
        if stamp != self._mk_memo[0]:
            self._mk_memo = (stamp, asset_marks.load(folder) if stamp else {})
        self.set(marks_on=bool(self._mk_memo[1]))
        return self._mk_memo[1]

    def _mark_of(self, key):
        return self._mk_memo[1].get(key, "")

    #: Mark column's order: Needs work, To do, Checked
    _MARK_ORDER = {asset_marks.NEEDS: 0, "": 1, asset_marks.CHECKED: 2}

    def _mark_sort(self, key):
        return self._MARK_ORDER.get(self._mark_of(key), 1)

    @rpc
    def set_mark(self, ids, mark):
        """Mark as > To do / Checked / Needs work, for the rows *ids*."""
        folder = self._pick_folder()
        keys = self._mark_keys(list(ids or []))
        if not folder or not keys or mark not in asset_marks.MARKS:
            return False
        try:
            asset_marks.set_marks(folder, keys, mark)
        except OSError as e:
            from . import compat
            compat.messagebox.showerror("Couldn't save the mark", "The mark could not be saved:\n%s" % e)
            return False
        self._pick_refresh()
        tell = self.window.service("retheme")
        if tell is not None:
            tell.marks_changed()
        return True

    def marks_reread(self):
        """The marks were changed elsewhere (a reset, Revert all)."""
        if not self.get("scanning"):
            self._pick_refresh()
