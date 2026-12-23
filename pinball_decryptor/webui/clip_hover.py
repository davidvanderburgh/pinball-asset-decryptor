"""What a Video row shows while the pointer moves over it (PAD-2345): the page's half is ``js/core/clipscrub.js``.

The page asks :meth:`ClipHoverMixin.hover` which files a row stands for, the ones its two players would show, and gets
the pictures themselves from ``/clip``.  For the rows in view they are also made ahead, one clip at a time.
"""

import os
import threading

from ..core import clip_strip
from .rpc import rpc

MOST = 80                       # rows in one question: a tall screen's list
WORKERS = 3                     # first frames made ahead at once; sheets go one at a time


class ClipHoverMixin:
    """For ``VideoTab``: uses its ``_orig_file``, ``_rep_file`` and ``_hover_looks``."""

    _hv_lock = threading.Lock()
    _hv_todo = ()               # [(strip?, path, w, h, dur)], the next one first
    _hv_workers = 0
    _hv_sheet = False           # a sheet is being made
    _running = False

    @rpc
    def hover(self, rels, w=240, h=136, ahead=False, near=()):
        """``{rel: {side: {"path", "ver", "dur", "look"}}}`` for the rows *rels*: the Original, and the Replacement
        where the row has one.  A row with nothing to show is an empty dict.  *ahead*: these are the rows in view, so
        make their pictures now, and the first frames of the rows *near* them (a short scroll away), which are in the
        answer too; a later list takes the place of this one."""
        w, h = (max(16, min(512, int(x))) for x in (w, h))
        out, firsts, sheets = {}, [], []
        rels, near = list(rels or ())[:MOST], list(near or ())[:MOST]
        for rel in rels + near:
            try:
                out[rel] = self._hover_row(rel)
            except Exception:                               # noqa: BLE001 - one odd row must not cost the others
                out[rel] = {}
            for p in out[rel].values():
                firsts.append((False, p["path"], w, h, p["dur"]))
                if rel in rels:
                    sheets.append((True,) + firsts[-1][1:])
        if ahead and not self._running:
            seen = len(sheets)
            self._hover_make(firsts[:seen] + sheets + firsts[seen:])
        return out

    def _hover_row(self, rel):
        slot = self._by_rel.get(rel)
        if slot is None or self._is_waiting(rel):
            return {}
        files = {"orig": self._orig_file(rel)[0], "rep": self._rep_file(rel)[0]}
        looks, row = None, {}
        for side, path in files.items():
            if not path:
                continue
            try:
                ver = clip_strip.stamp(os.stat(path))
            except OSError:
                continue
            if looks is None:
                looks = self._hover_looks(rel)
            row[side] = {"path": path, "ver": ver, "look": looks.get(side) or [],
                         "dur": float(slot.duration or 0.0) if path == slot.abs_path else 0.0}
        return row

    def _hover_make(self, todo):
        with self._hv_lock:
            self._hv_todo = list(todo)
            more = min(WORKERS - self._hv_workers, len(self._hv_todo))
            self._hv_workers += more
        for _ in range(more):
            threading.Thread(target=self._hover_work, daemon=True, name="clip-ahead").start()

    def _hover_stop(self):
        """Another tab, a build, a new list: nothing more is made ahead."""
        self._hover_make(())

    def _hover_work(self):
        while True:
            with self._hv_lock:
                at = next((i for i, job in enumerate(self._hv_todo) if not (job[0] and self._hv_sheet)), None)
                if at is None:
                    self._hv_workers -= 1
                    return
                sheet, path, w, h, dur = self._hv_todo.pop(at)
                self._hv_sheet = self._hv_sheet or sheet
            if sheet:
                clip_strip.strip(path, w, h, dur, ahead=True)
                self._hv_sheet = False
            else:
                clip_strip.first(path, w, h)
