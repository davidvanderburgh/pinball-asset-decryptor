"""PAD-2551: the Replace Video tab's "Bring a picture to life" window.

A picture picked for a clip becomes a clip: the user picks a move, sees it run, and the clip that is made, as long and as
large as the slot's own, is the slot's replacement (``core/still_clip.py``).  The picture itself is never changed.

The window is the tab's ``still_clip`` key, open while that is set.  Its ``depth`` says how far the move that needs the
subject cut out is: "" (not asked for), ask (a download is needed), work, ready or error.
"""

import os
import shutil
import threading
import time

from ..core import cutout, pad_temp, still_clip, video
from ..core.video_slots import pristine_slot
from . import cutout as cut_window
from . import video_helpers as vh
from .tabs.base import rpc
from .video_undo import undoable

TITLE = "Bring a picture to life"
PREVIEW = 1600                          # pixels, the longer side of what the page draws
_GONE = "That clip is not in the list any more. Close this and pick it again."
_NO_DEPTH = {"state": "", "mb": 0, "pct": 0, "busy": False, "text": "", "error": "", "retry": False,
             "pics": None}


class StillClipMixin:
    _st = None                          # the open window's job, or None

    def _st_show(self, **values):
        self.set(still_clip=dict(self.get("still_clip") or {}, **values))

    def _st_depth(self, **values):
        self._st_show(depth=dict((self.get("still_clip") or {}).get("depth") or _NO_DEPTH, **values))

    def _st_post(self, job, fn):
        """Run *fn* on the app's loop, unless the window of *job* has closed by then."""
        self.ctx.loop.post(lambda: self._st is job and fn())

    def _st_there(self, job):
        """Whether the slot of *job* is still one of the list's."""
        return job["rel"] in self._by_rel and vh.same_dir(job["project"], self._cc_project())

    def _st_ask(self, rel):
        path = self.window.ask_open("video_replacement", "Choose a picture for %s" % rel, vh.PICTURE_FILETYPES)
        return os.path.normpath(path) if path else ""

    def _st_rep(self, rel):
        """The file picked for *rel* in the theme on show, or ""."""
        n = self._video_theme()
        return (self._theme_clips(n) if n > 1 else self._assign).get(rel) or ""

    def _st_made(self, rel):
        """What the replacement of *rel* was made from, when this window made it, or None."""
        path = rel and self._st_rep(rel)
        return still_clip.find(self._cc_project(), path) if path else None

    # ---------------------------------------------------------------- open and close
    def _still_take(self, rel, path):
        """Whether the file *path* that was picked for *rel* is a picture: the window opens on it then."""
        return bool(still_clip.offered(self.mfr) and still_clip.is_picture(path) and self._st_open(rel, path, None))

    @rpc
    def still_open(self, rel):
        """The window for the slot *rel*, on the picture its replacement was made from or else on one the user picks:
        True when it opened."""
        if not rel or rel not in self._by_rel or not still_clip.offered(self.mfr):
            return False
        self.still_close()
        if rel != self._current:
            self._load_track(rel)
        self.stop_all_preview_playback()
        was, rep = self._st_made(rel), self._st_rep(rel)
        if was:
            return self._st_open(rel, was["source"], was["still"])
        path = rep if rep and still_clip.is_picture(rep) and os.path.isfile(rep) else self._st_ask(rel)
        return bool(path) and rel in self._by_rel and self._st_open(rel, path, None)

    def _st_open(self, rel, path, spec):
        self.still_close()
        slot = pristine_slot(self._by_rel[rel], self._stock_path(rel))
        info = slot.info or video.detect_video_info(slot.abs_path)          # the scan may not have come to it yet
        stock = float(getattr(info, "duration", 0) or 0)
        size = (int(info.width or 0), int(info.height or 0)) if info is not None else (0, 0)
        own = slot.stock_path or slot.abs_path
        fps = float(getattr(info, "fps", 0) or 0) or (video.base_fps(own) if info and not video.backend_for(own) else 0)
        self._st = {"rel": rel, "project": self._cc_project(), "theme": self._video_theme(), "slot": size, "n": 0,
                    "fps": fps, "stop": threading.Event(), "threads": [], "dir": None,
                    "seconds": self._cc_fit(rel, stock)["seconds"] or stock or still_clip.DEFAULT_SECONDS,
                    "alpha": bool(info is not None and info.has_alpha), "source": "", "im": None, "layers": None,
                    "sound": own if info is not None and info.has_audio and video.backend_for(own) is None else "",
                    "saving": False}
        self.set(still_clip={"rel": rel, "slot": os.path.splitext(os.path.basename(rel))[0], "sw": size[0], "sh": size[1],
                             "seconds": self._st["seconds"], "clear": self._st["alpha"], "has_sound": bool(self._st["sound"]),
                             "sound": True, "busy": False, "error": "", "name": "", "pic": None, "spec": None,
                             "depth": dict(_NO_DEPTH), "saving": False, "pct": 0})
        self._st_read(path, spec)
        return True

    @rpc
    def still_pick(self):
        """Another picture, picked from inside the window."""
        job, shown = self._st, self.get("still_clip") or {}
        if job is None or shown.get("busy") or job["saving"]:
            return False
        path = self._st_ask(job["rel"])
        if not path or self._st is not job:
            return False
        if not still_clip.is_picture(path):
            self._st_show(error="%s is not a picture." % os.path.basename(path))
            return False
        self._st_read(path, None)
        return True

    @rpc
    def still_close(self):
        """The window closed: whatever it was doing stops, and its files go."""
        job, self._st = self._st, None
        if job is not None:
            job["stop"].set()
            self.set(still_clip=None)
            if not job["threads"]:
                self._st_clean(job)                 # else the last thread does it as it ends
        return True

    def _still_quit(self):
        """The app closes: give the work the moment it needs to clear up."""
        threads = list(self._st["threads"]) if self._st else []
        self.still_close()
        for thread in threads:
            thread.join(5)

    @staticmethod
    def _st_clean(job):
        folder, job["dir"] = job["dir"], None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def _st_run(self, job, name, work, done):
        """Run ``work()`` on a thread and ``done(what it returned, what went wrong)`` on the loop."""
        def _run():
            got, why = None, ""
            try:
                got = work()
            except cutout.Cancelled:
                pass
            except OSError as e:
                why = "The file could not be written: %s" % (e.strerror or e)
            except MemoryError:
                why = "This PC is short of memory for that picture."
            except Exception as e:                          # noqa: BLE001 - said in the window
                why = str(e) or type(e).__name__
            finally:
                cut_window.free_cutter(job)
                job["threads"].remove(threading.current_thread())
                if self._st is not job and not job["threads"]:
                    self._st_clean(job)
            self.ctx.loop.post(lambda: done(got, why))
        thread = threading.Thread(target=_run, daemon=True, name=name)
        job["threads"].append(thread)
        thread.start()

    # ---------------------------------------------------------------- the picture
    def _st_picture(self, job, im, name):
        """*im* as a file the page draws: ``{"path", "w", "h"}``."""
        from PIL import Image
        if not job["dir"]:
            job["dir"] = pad_temp.mkdtemp(prefix="pad-still-clip-")
        k = min(1.0, PREVIEW / max(im.size))
        small = im.resize(tuple(max(1, round(n * k)) for n in im.size), Image.LANCZOS) if k < 1 else im
        path = os.path.join(job["dir"], name + ".png")
        small.save(path, "PNG", compress_level=1)
        return {"path": path, "w": im.size[0], "h": im.size[1]}

    def _st_read(self, path, spec):
        job = self._st
        job["n"] += 1
        n = job["n"]
        job["source"], job["im"], job["layers"] = "", None, None
        self._st_show(busy=True, error="", name=os.path.basename(path), pic=None, spec=None, depth=dict(_NO_DEPTH))

        def _work():
            im = still_clip.read(path)
            return im, dict(self._st_picture(job, im, "picture-%d" % n), id=n)

        def _done(got, why):
            if self._st is not job or job["n"] != n:
                return
            if not got:
                self._st_show(busy=False, error=why or "The picture could not be read.")
                return
            job["source"], (job["im"], pic) = path, got
            clean = still_clip.clean(spec, job["im"].size, job["slot"])
            self._st_show(busy=False, pic=pic, spec=clean, sound=bool((spec or {}).get("sound", True)))
            if clean["move"] == "depth":
                self.still_depth()
        self._st_run(job, "pad-still-clip-read", _work, _done)

    # ---------------------------------------------------------------- the subject, for the depth move
    @rpc
    def still_depth(self, download=False):
        """Find the subject, which the depth move needs.  *download*: the user said yes to downloading what finds it."""
        job, now = self._st, ((self.get("still_clip") or {}).get("depth") or {}).get("state")
        if not job or job["im"] is None or now in ("work", "ready"):
            return False
        why = cutout.problem()
        if why:
            self._st_depth(state="error", error=why, retry=False)
            return False
        size = cutout.download_size()
        if size and not download:
            self._st_depth(state="ask", mb=max(1, round(size / 1e6)), error="")
            return False
        other = cut_window.claim_cutter(job)
        if other:
            self._st_depth(state="error", retry=True, error="%s is being cut out right now. Try again when it is done." % other)
            return False
        n, told = job["n"], [""]
        self._st_depth(state="work", busy=True, pct=0, text="Getting ready…", error="")

        def _fetched(done, total):
            text = "Downloading: %d of %d MB" % (done / 1e6, total / 1e6)
            if total > 1 and text != told[0]:
                told[0] = text
                pct = min(100, int(100 * done / total))
                self._st_post(job, lambda: self._st_depth(busy=False, pct=pct, text=text))

        def _work():
            from PIL import Image
            files = cutout.ensure(_fetched, job["stop"].is_set, lambda text, level="info": self.ctx.loop.post(
                lambda: self.log(text, level)))
            self._st_post(job, lambda: self._st_depth(busy=True, text="Finding the subject…"))
            im = job["im"]
            k = min(1.0, cutout.MAX_SIDE / max(im.size))
            if k < 1:
                im = im.resize(tuple(max(1, round(v * k)) for v in im.size), Image.LANCZOS)
            with cutout.Running(files, job["stop"].is_set) as helper:
                mask = cutout.settled(helper.mask(im))
            layers = still_clip.layers(im, mask)
            return layers, [self._st_picture(job, one, "%s-%d" % (name, n))["path"]
                            for one, name in zip(layers, ("behind", "subject"))]

        def _done(got, why):
            if self._st is not job or job["n"] != n:
                return
            if got:
                job["layers"], pics = got
                self._st_depth(state="ready", pics=pics)
            else:
                self._st_depth(state="error" if why else "", error=why, retry=why != still_clip.NO_SUBJECT)
        self._st_run(job, "pad-still-clip-depth", _work, _done)
        return True

    # ---------------------------------------------------------------- use it
    @rpc
    def still_use(self, spec=None, sound=None):
        """Make the clip of *spec* (as the page has it; None: as the window opened) and put it in the slot: True when the
        making started, or why not.  *sound*: keep the sound of the slot's own clip."""
        job, shown = self._st, self.get("still_clip") or {}
        if not job or not job["source"] or not self._st_there(job):
            return _GONE
        if job["saving"]:
            return True
        spec = still_clip.clean(spec or shown.get("spec"), job["im"].size, job["slot"])
        if spec["move"] == "depth" and not job["layers"]:
            return "PAD has not found the subject of this picture yet."
        pics = job["layers"] if spec["move"] == "depth" else [job["im"]]
        keep = job["sound"] if (shown.get("sound") if sound is None else sound) else ""
        job["saving"] = True
        self._st_show(saving=True, pct=0, error="")
        told = [0.0]

        def _progress(part):
            now = time.monotonic()
            if now - told[0] >= 0.2:
                told[0] = now
                self._st_post(job, lambda: self._st_show(pct=round(100 * part)))

        def _work():
            return still_clip.save(job["source"], pics, spec, job["slot"], job["fps"], job["seconds"], job["project"],
                                   job["alpha"], sound=keep or None, cancelled=job["stop"].is_set, progress=_progress)

        def _done(path, why):
            if self._st is not job or not self._st_there(job):
                if path:                                    # closed as it finished: nothing uses it
                    cutout.drop(path)
                if self._st is job:
                    job["saving"] = False
                    self._st_show(saving=False, error=_GONE)
                return
            job["saving"] = False
            if not path:
                self._st_show(saving=False, error=why or "The clip could not be made.")
                return
            self.still_close()
            self._still_assign(job["rel"], path, job["theme"])
        self._st_run(job, "pad-still-clip-save", _work, _done)
        return True

    @undoable("the pick for %s")
    def _still_assign(self, rel, path, theme):
        if theme > 1:
            self._theme_put(rel, theme, path)
            return
        if rel != self._current:
            self._load_track(rel)
        self._assign_path(rel, path)
