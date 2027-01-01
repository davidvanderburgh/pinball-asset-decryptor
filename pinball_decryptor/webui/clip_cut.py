"""PAD-2344: the Replace Video tab's "Use part of a clip" window.

The user keeps a stretch of a clip and a piece of its picture, in the shape of the slot, and that is the slot's
replacement (``core/clip_cut.py``).  The clip itself is never changed.

The window is the tab's ``clip_cut`` key, open while that is set.
"""

import os
import threading
import time

from ..core import clip_cut, video
from ..core.video_slots import LENGTH_FULL, LENGTH_LOOP, LENGTH_STRETCH, length_seconds, pristine_slot
from . import video_helpers as vh
from .tabs.base import rpc
from .video_undo import undoable


class ClipCutMixin:
    _cc = None                          # the open window's things, or None

    def _cc_show(self, **values):
        got = dict(self.get("clip_cut") or {})
        got.update(values)
        self.set(clip_cut=got)

    def _cc_project(self):
        return self._scan_dir or self._assets_path()

    def _cc_there(self, cut):
        """Whether the slot of *cut* is still one of the list's."""
        return cut["rel"] in self._by_rel and vh.same_dir(cut["project"], self._cc_project())

    def _cc_offered(self):
        """Whether a row of this tab can have a part of a clip.  With theme 2 or later picked, a pick is a theme's."""
        return clip_cut.offered(self.mfr) and self._video_theme() <= 1

    def _cc_ask(self, rel):
        path = self.window.ask_open("video_replacement", "Choose a clip for %s" % rel, vh.PICK_FILETYPES)
        return os.path.normpath(path) if path else ""

    def _cc_fit(self, rel, stock):
        """What the build does with a clip that is not as long as the slot's: ``{"how", "seconds"}``."""
        choice = self._length.get(rel)
        if self._asis_for(rel) or not self._trim_for(rel):
            return {"how": LENGTH_FULL, "seconds": 0}
        how = choice if choice in (LENGTH_LOOP, LENGTH_STRETCH) else "hold"
        return {"how": how, "seconds": length_seconds(choice) or stock}

    def _cc_read(self, path):
        """Read what the clip *path* is on a thread, and show it with the handles and the box where they start."""
        cut = self._cc
        was = clip_cut.find(cut["project"], path)
        source = was["source"] if was else path
        cut["n"] += 1
        n = cut["n"]
        self._cc_show(busy=True, error="", name=os.path.basename(source), clip=None)

        def _run():
            out = {"error": "", "clip": None}
            try:
                got = clip_cut.read(source)
                size, slot, total = (got["w"], got["h"]), cut["slot"], got["seconds"]
                start, end = (min(was["start"], total - clip_cut.SHORTEST), min(total, was["end"])) if was else (
                    0.0, min(total, cut["stock"] or total))
                box = clip_cut.largest_box(size, slot)
                whole = bool(was and was["box"] is None)
                if was and was["box"] and clip_cut.fits(was["box"], size, slot):
                    box = was["box"]                # one made for a slot of another shape starts over
                st = os.stat(source)
                out["clip"] = {"id": n, "path": source, "ver": "%d-%d" % (st.st_size, st.st_mtime_ns), **got,
                               "facts": vh.media_facts(source)[1], "start": start, "end": end,
                               "box": list(box), "whole": whole, "proxy": None, "proxy_err": "", "proxy_busy": False}
            except Exception as exc:                            # noqa: BLE001
                out["error"] = str(exc) or exc.__class__.__name__

            def _done():
                if self._cc is not cut:
                    return
                cut["source"] = source if out["clip"] else ""
                self._cc_show(busy=False, **out)
            self.ctx.loop.post(_done)
        threading.Thread(target=_run, daemon=True, name="pad-clip-cut-read").start()

    @rpc
    def clipcut_open(self, rel):
        """The window for the slot *rel*, on its replacement or else on a file the user picks: True when it opened."""
        if not rel or rel not in self._by_rel or not self._cc_offered():
            return False
        self.clipcut_close()
        if rel != self._current:
            self._load_track(rel)
        self.stop_all_preview_playback()
        path = self._open_target(rel, "rep") or self._cc_ask(rel)
        if not path or rel not in self._by_rel:
            return False
        return self._cc_start(rel, path)

    def _cc_slot(self, rel):
        """``((width, height), seconds, has see-through parts)`` of the slot *rel*'s own clip."""
        slot = pristine_slot(self._by_rel[rel], self._stock_path(rel))
        info = slot.info or video.detect_video_info(slot.abs_path)          # the scan may not have come to it yet
        size = (int(info.width or 0), int(info.height or 0)) if info is not None else (0, 0)
        return size, float(getattr(info, "duration", 0) or 0), bool(info is not None and info.has_alpha)

    def _cc_start(self, rel, path, own="", note=""):
        """Open the window on the clip *path*.  *own* is a recording made for it (PAD-2602): deleted if the window
        closes without using it.  *note* is a sentence to show with it."""
        size, stock, alpha = self._cc_slot(rel)
        self._cc = {"rel": rel, "project": self._cc_project(), "slot": size, "stock": stock, "n": 0, "source": "",
                    "alpha": alpha, "saving": False, "own": own}
        self.set(clip_cut={"rel": rel, "slot": os.path.splitext(os.path.basename(rel))[0], "stock": stock,
                           "sw": size[0], "sh": size[1], "fit": self._cc_fit(rel, stock), "busy": False, "error": "",
                           "name": "", "clip": None, "saving": False, "pct": 0, "note": note})
        self._cc_read(path)
        return True

    @rpc
    def clipcut_pick(self):
        """Another clip, picked from inside the window."""
        cut, shown = self._cc, self.get("clip_cut") or {}
        if cut is None or "film" in cut or shown.get("busy") or cut["saving"]:
            return False
        path = self._cc_ask(cut["rel"])
        if not path or self._cc is not cut:
            return False
        self._cc_read(path)
        return True

    @rpc
    def clipcut_proxy(self, clip_id, fmt="mp4"):
        """The page cannot play the clip as it is: make it a copy to look at."""
        clip = (self.get("clip_cut") or {}).get("clip")
        if not clip or clip["id"] != clip_id or clip["proxy"] or clip["proxy_busy"]:
            return False

        def _put(fields):
            now = (self.get("clip_cut") or {}).get("clip")
            if now and now["path"] == clip["path"]:
                self._cc_show(clip={**now, **fields})
        _put({"proxy_busy": True, "proxy_err": ""})
        self._proxy_async(clip["path"], fmt, lambda fields: self.ctx.loop.post(_put, fields))
        return True

    @rpc
    def clipcut_use(self, start, end, box):
        """Save the part *start* to *end* (seconds) and *box* (None: the whole picture) of the clip, and make it the
        slot's replacement: True when the saving started, or why not."""
        cut = self._cc
        if not cut or not cut["source"] or not self._cc_there(cut):
            return "That clip is not in the list any more. Close this and pick it again."
        if "film" in cut:                       # a part of the movie, for "Draft from a movie"
            return self._fd_changed(cut, start, end, box)
        if cut["saving"]:
            return True
        cut["saving"] = True
        self._cc_show(saving=True, pct=0, error="")
        told = [0.0]

        def _progress(part):
            now = time.monotonic()
            if now - told[0] >= 0.2:
                told[0] = now
                self.ctx.loop.post(lambda: self._cc is cut and self._cc_show(pct=round(100 * part)))

        def _run():
            path, why = None, ""
            try:
                path = clip_cut.save(cut["source"], start, end, box, cut["slot"], cut["project"], cut["alpha"],
                                     cancelled=lambda: self._cc is not cut, progress=_progress)
            except OSError as exc:
                why = "The part could not be saved in the project folder: %s" % (exc.strerror or exc)
            except Exception as exc:                            # noqa: BLE001
                why = str(exc) or exc.__class__.__name__

            def _done():
                if self._cc is not cut:
                    if path:                                    # closed as it finished: nothing uses it
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                    return
                cut["saving"] = False
                if not path or not self._cc_there(cut):
                    self._cc_show(saving=False, error=why or "That clip is not in the list any more.")
                    return
                if cut["own"] and vh.same_dir(cut["source"], cut["own"]):
                    cut["own"] = ""                             # its part is used: kept, so that the part can be changed
                self.clipcut_close()
                self._cc_land(cut["rel"], path)
            self.ctx.loop.post(_done)
        threading.Thread(target=_run, daemon=True, name="pad-clip-cut-save").start()
        return True

    def _cc_land(self, rel, path):
        """Make *path* the replacement of *rel* and tell the page, which flies the clip to its row (PAD-2727).  The window
        it was made in is closed by now."""
        self._notice_wait = 1.6                 # seconds: the notice about its size would cover the landing
        try:
            self._cc_assign(rel, path)
        finally:
            self._notice_wait = 0
        if self._assign.get(rel) == path:
            self.ctx.bus.publish("clip_kept", rel=rel)

    @undoable("the pick for %s")
    def _cc_assign(self, rel, path):
        if rel != self._current:
            self._load_track(rel)
        self._assign_path(rel, path)

    @rpc
    def clipcut_close(self):
        """The window closed: whatever it was doing stops."""
        cut, self._cc = self._cc, None
        if cut is not None:
            self.set(clip_cut=None)
            if cut.get("own"):
                self._cc_drop(cut["own"])
        return True

    @staticmethod
    def _cc_drop(path):
        """Delete a recording nothing uses.  The page may still be reading it, so it is tried for a while."""
        def gone():
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError:
                return False
            return True

        def _run():
            for _ in range(60):
                time.sleep(0.5)
                if gone():
                    return
        if not gone():
            threading.Thread(target=_run, daemon=True, name="pad-clip-cut-drop").start()
