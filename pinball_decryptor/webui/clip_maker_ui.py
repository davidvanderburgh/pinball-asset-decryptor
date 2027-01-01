"""PAD-2719: the Replace Video tab's "Make a clip" window.

Words, or a picture and words, become a clip of 3 to 5 seconds on this PC (:mod:`core.clip_maker`); the one the user takes is
the slot's replacement.  One go runs at a time.  It belongs to the project and the slot it was started on, not to the
window: closing the window leaves it running, and the menu opens it again with what it made.

The window is the tab's ``mkclip`` key: ``state`` is ask, work or error, and ``clips`` are the clips made for the slot so
far.
"""

import os
import random
import shutil
import tempfile
import threading

from ..core import clip_maker as maker
from ..core import pad_temp, still_clip, video
from ..core.video_slots import pristine_slot
from . import compat
from . import video_helpers as vh
from .job_dock import NOT_HERE, dock_of
from .picture_maker_ui import _left
from .tabs.base import rpc

_CLOSED = {"open": False}
TITLE = "Make a clip"
_GONE = "The project this clip was made for is no longer open. Open it again to use the clip."
_SAID = {"read": "Reading your words…", "make": "Making the clip…", "finish": "Turning it into a video…"}


class ClipMakerMixin:
    _mc_job = None              # {"stop", "thread"} while one runs
    _mc_now = None              # what the window is for: the slot, its project and theme, and the clips made
    _mc_dir = None              # where the offered clips are

    def _mc_set(self, **kw):
        self.set(mkclip=dict(self.get("mkclip") or _CLOSED, **kw))
        if self._mc_job:
            st = self.get("mkclip")
            dock_of(self).run("mkclip", TITLE, "video", name=self._mc_now["name"], pct=st.get("pct"), text=st.get("said", ""),
                              reopen=self._mc_again)

    def _mc_again(self):
        """The dock's chip: the window again."""
        if not self._mc_now or not dock_of(self).show("video"):
            return NOT_HERE
        self._mc_set(open=True)
        return ""

    def _mc_post(self, now, fn):
        self.ctx.loop.post(lambda: self._mc_now is now and fn())

    # ---------------------------------------------------------------- open and close
    @rpc
    def mc_open(self, rel):
        """The window for the slot *rel*, or the one that is at work, whoever asks."""
        if not rel or rel not in self._by_rel or not maker.offered(self.mfr):
            return False
        self.stop_all_preview_playback()
        now = self._mc_now
        if self._mc_job or now and now["rel"] == rel and now["theme"] == self._video_theme() \
                and vh.same_dir(now["project"], self._cc_project()):
            if not self._mc_job:
                self._mc_set(size=self._mc_download(), free=maker.free_short())
            self._mc_set(open=True)
            return True
        if rel != self._current:
            self._load_track(rel)
        self._mc_clear()
        slot = pristine_slot(self._by_rel[rel], self._stock_path(rel))
        info = slot.info or video.detect_video_info(slot.abs_path)          # the scan may not have come to it yet
        own = slot.stock_path or slot.abs_path
        other = video.backend_for(own) is not None
        stock = float(getattr(info, "duration", 0) or 0)
        now = self._mc_now = {
            "rel": rel, "name": os.path.splitext(os.path.basename(rel))[0], "project": self._cc_project(),
            "theme": self._video_theme(), "slot": (int(info.width or 0), int(info.height or 0)) if info else (0, 0),
            "fps": float(getattr(info, "fps", 0) or 0) or (video.base_fps(own) if info and not other else 0),
            "sound": own if info is not None and info.has_audio and not other else "", "still": "", "clips": []}
        why = maker.problem()
        fit = self._cc_fit(rel, stock)
        most = fit["seconds"] or stock
        lengths = sorted({3.0, 4.0, 5.0} | ({round(most, 2)} if maker.SHORTEST < most < maker.LONGEST else set()))
        self.set(mkclip={
            "open": True, "state": "error" if why else "ask", "error": why, "blocked": bool(why), "name": now["name"],
            "w": now["slot"][0], "h": now["slot"][1], "own": round(stock, 1), "fit": fit, "text": "", "lengths": lengths,
            "seconds": min(lengths, key=lambda n: abs(n - most)) if most else 4.0, "times": None,
            "has_sound": bool(now["sound"]), "still": None, "size": self._mc_download(), "free": maker.free_short(),
            "said": "", "left": "", "pct": 0, "stopping": False, "saving": False, "clips": []})
        if not why:
            self._mc_time(now, lengths)
        return True

    def _mc_time(self, now, lengths):
        """How long each length takes on this PC, worked out on a thread: a PC that made no clip yet is tried with a sum."""
        def _work():
            try:
                times = [max(1, round(maker.estimate(now["slot"], n) / 60)) for n in lengths]
            except Exception:                               # noqa: BLE001 - the window goes without
                return
            self._mc_post(now, lambda: self._mc_set(times=times))
        threading.Thread(target=_work, daemon=True, name="pad-clip-time").start()

    @staticmethod
    def _mc_download():
        n = maker.download_size()
        return "%.1f GB" % (n / 1e9) if n >= 1e9 else "%d MB" % max(1, round(n / 1e6)) if n else ""

    @rpc
    def mc_close(self):
        """The window closes; a go at work carries on, and what was made is there when it opens again."""
        self._mc_set(open=False)
        return True

    def _mc_clear(self):
        """The offered clips go."""
        dock_of(self).gone("mkclip")
        self._mc_now = None
        folder, self._mc_dir = self._mc_dir, None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def _mc_quit(self):
        job = self._mc_job
        if job:
            job["stop"].set()
            job["thread"].join(3)
        self._mc_clear()

    # ---------------------------------------------------------------- the picture it starts from
    @rpc
    def mc_pick(self):
        """Pick the picture the clip starts from."""
        now = self._mc_now
        if not now or self._mc_job:
            return False
        path = self.window.ask_open("video_replacement", "Choose a picture to start from", vh.PICTURE_FILETYPES)
        if not path or self._mc_now is not now or self._mc_job:
            return False
        path = os.path.normpath(path)
        if not still_clip.is_picture(path):
            self._mc_set(state="error", error="%s is not a picture." % os.path.basename(path))
            return False
        now["still"] = path
        self._mc_set(state="ask", error="", still={"path": path, "name": os.path.basename(path)})
        return True

    @rpc
    def mc_unpick(self):
        """Start from words alone again."""
        if not self._mc_now or self._mc_job:
            return False
        self._mc_now["still"] = ""
        self._mc_set(still=None)
        return True

    # ---------------------------------------------------------------- the work
    @rpc
    def mc_start(self, text, seconds):
        """Download what is missing, then make a clip of *text*, *seconds* long."""
        now, shown = self._mc_now, self.get("mkclip") or {}
        text = " ".join(str(text or "").split())
        if self._mc_job or not now or shown.get("blocked") or shown.get("saving"):
            return False
        try:
            seconds = maker.clamp(seconds)
        except (TypeError, ValueError):
            return False
        why = maker.refusal(text, bool(now["still"])) if text else "Describe the clip first."
        if why:
            self._mc_set(state="error", error=why, text=text)
            return False
        job = self._mc_job = {"stop": threading.Event()}
        self._mc_set(state="work", error="", text=text, seconds=seconds, pct=0, left="", stopping=False,
                     said="Getting ready…")
        self.log("Making a clip for %s: %s" % (now["name"], text), "info")

        def _say(said, share, left=""):
            pct = max(0, min(100, int(share * 100)))
            if job.get("said") != (said, pct, left):
                job["said"] = (said, pct, left)
                self.ctx.loop.post(lambda: self._mc_job is job and self._mc_set(said=said, pct=pct, left=left))

        def _fetched(done, total):
            _say("Downloading the clip maker: %.1f of %.1f GB" % (done / 1e9, total / 1e9), done / total)

        def _work():
            err = path = None
            try:
                files = maker.ensure(_fetched, job["stop"].is_set,
                                     lambda text, level="info": self.ctx.loop.post(lambda: self.log(text, level)))
                if self._mc_dir is None:
                    self._mc_dir = pad_temp.mkdtemp(prefix="pad-clips-made-")
                path = maker.make(text, now["slot"], now["fps"], seconds, tempfile.mkdtemp(dir=self._mc_dir), files,
                                  random.randrange(1 << 31), now["still"],
                                  lambda share, left, what: _say(_SAID[what], share, _left(left)), job["stop"].is_set)
            except maker.Cancelled:
                pass
            except Exception as e:                          # noqa: BLE001 - said in the window
                err = str(e) or type(e).__name__
            self.ctx.loop.post(lambda: self._mc_end(job, now, text, seconds, path, err))
        job["thread"] = threading.Thread(target=_work, daemon=True, name="pad-make-clip")
        job["thread"].start()
        return True

    def _mc_end(self, job, now, text, seconds, path, err):
        if self._mc_job is not job:
            return
        self._mc_job = None
        if path:
            now["clips"].append({"path": path, "text": text, "seconds": seconds, "proxy": None, "proxy_busy": False,
                                 "proxy_err": ""})
        self._mc_set(state="error" if err else "ask", error=err or "", stopping=False, pct=0, said="", left="",
                     size=self._mc_download(), free=maker.free_short(), clips=[dict(c) for c in now["clips"]])
        dock_of(self).end("mkclip", failed=bool(err), stopped=not path)
        if err:
            self.log("Making a clip for %s: %s" % (now["name"], err), "error")
        elif path:
            self._mc_time(now, (self.get("mkclip") or {}).get("lengths") or [])
            self.log("Made a clip for %s. Play it in the Make a clip window." % now["name"], "success")
        else:
            self.log("Stopped making a clip for %s." % now["name"], "info")

    @rpc
    def mc_cancel(self):
        if not self._mc_job:
            return False
        self._mc_job["stop"].set()
        self._mc_set(stopping=True)
        return True

    # ---------------------------------------------------------------- what was made
    def _mc_clip(self, index):
        now = self._mc_now
        return now["clips"][index] if now and isinstance(index, int) and 0 <= index < len(now["clips"]) else None

    @rpc
    def mc_proxy(self, index, fmt="webm"):
        """Make a copy of clip *index* that the page's engine can play."""
        now, clip = self._mc_now, self._mc_clip(index)
        if not clip or clip["proxy"] or clip["proxy_busy"]:
            return False

        def _put(fields):
            clip.update(fields)
            self._mc_set(clips=[dict(c) for c in now["clips"]])
        _put({"proxy_busy": True, "proxy_err": ""})
        self._proxy_async(clip["path"], fmt, lambda fields: self._mc_post(now, lambda: _put(fields)))
        return True

    @rpc
    def mc_use(self, index, sound=True):
        """Make clip *index* the slot's replacement.  *sound*: with the sound of the slot's own clip."""
        now, clip = self._mc_now, self._mc_clip(index)
        if not clip or (self.get("mkclip") or {}).get("saving"):
            return False
        if now["rel"] not in self._by_rel or not vh.same_dir(now["project"], self._cc_project()):
            compat.messagebox.showinfo(TITLE, _GONE)
            return False
        self._mc_set(saving=True, error="")

        def _work():
            path, why = None, ""
            try:
                path = maker.keep(clip["path"], now["project"], clip["text"], now["sound"] if sound else None)
            except Exception as e:                          # noqa: BLE001 - said in the window
                why = str(e) or type(e).__name__
            self._mc_post(now, lambda: _done(path, why))

        def _done(path, why):
            if path and now["rel"] in self._by_rel and vh.same_dir(now["project"], self._cc_project()):
                self._mc_set(saving=False, open=False)
                self._still_assign(now["rel"], path, now["theme"])
                return
            self._mc_set(saving=False, state="error", error=why or _GONE)
        threading.Thread(target=_work, daemon=True, name="pad-clip-keep").start()
        return True
