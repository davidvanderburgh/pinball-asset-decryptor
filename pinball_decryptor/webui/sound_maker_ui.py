"""The Replace Audio tab's "Make a sound" window (PAD-2710).

One go runs at a time.  It belongs to the project and the sound it was started
on, not to the window: closing the window leaves it running, and the button
opens it again with what it made.  :mod:`core.sound_maker` does the work."""

import os
import random
import shutil
import tempfile
import threading

from . import compat
from ..core import audio, pad_temp
from .job_dock import NOT_HERE, dock_of
from .picture_maker_ui import _left
from .rpc import rpc

_CLOSED = {"open": False}
TITLE = "Make a sound"


class SoundMakerMixin:
    """State: the ``mksnd`` key.  ``state`` is ask, work or error; ``takes``
    are the sounds made for the slot so far."""

    _ms_job = None              # {"stop", "thread", "had"} while one runs
    _ms_now = None              # {"rel", "name", "project", "takes"}
    _ms_dir = None              # where the offered sounds are

    def _ms_set(self, **kw):
        self.set(mksnd=dict(self.get("mksnd") or _CLOSED, **kw))
        if self._ms_job:
            st = self.get("mksnd")
            dock_of(self).run("mksnd", TITLE, "audio", name=self._ms_now["name"], pct=st.get("pct"), text=st.get("said", ""),
                              reopen=self._ms_again)

    def _ms_again(self):
        """The dock's chip: the window again."""
        if not self._ms_now or not dock_of(self).show("audio"):
            return NOT_HERE
        self._ms_set(open=True)
        return ""

    def _ms_same(self, now):
        """Whether the open project is still the one *now* is for."""
        return self._norm(self._assets() or "") == self._norm(now["project"])

    @staticmethod
    def _ms_facts():
        """What the window says before a go: what each kind still has to
        download, and how long three takes need, ``at + each * seconds``."""
        from ..core import sound_maker as maker
        size = {}
        for kind in maker.KINDS:
            n = maker.download_size(kind)
            size[kind] = "%.1f GB" % (n / 1e9) if n >= 1e8 \
                else "%d MB" % max(1, round(n / 1e6)) if n else ""
        at = maker.estimate(0)
        return {"size": size, "at": at,
                "each": (maker.estimate(100) - at) / 100}

    @rpc
    def ms_open(self, rel):
        from ..core import sound_maker as maker
        now = self._ms_now
        if self._ms_job:
            self._ms_set(open=True)         # the one at work, whoever asks
            return True
        if not rel or rel not in self._by_rel:
            return False
        if now and now["rel"] == rel and self._ms_same(now):
            self._ms_set(open=True, **self._ms_facts())
            return True
        if self._is_waiting(rel):           # PAD-2280: half a file or none
            compat.messagebox.showinfo(
                TITLE, "Extract has not reached this sound yet. Try again "
                "once its row fills in.")
            return False
        self._ms_clear()
        slot = self._by_rel[rel]
        own = float(slot.duration or 0)
        if not own:                         # the list is still being measured
            try:
                info = audio.detect_audio_info(slot.abs_path)   # a .wav needs no ffprobe
                own = float((info and info.duration)
                            or audio.probe_duration(slot.abs_path) or 0)
            except Exception:
                own = 0.0
        why = maker.problem()
        self._ms_now = {"rel": rel, "name": os.path.basename(rel),
                        "project": self._assets(), "takes": []}
        self.set(mksnd={
            "open": True, "state": "error" if why else "ask", "error": why,
            "blocked": bool(why), "name": os.path.basename(rel),
            "own": round(own, 2), "text": "",
            "kind": maker.MUSIC if own >= maker.MUSIC_FROM else maker.EFFECT,
            "seconds": maker.clamp(own or 3), "least": maker.SHORTEST,
            "most": maker.LONGEST, "count": maker.TAKES, **self._ms_facts(),
            "said": "", "left": "", "pct": 0, "stopping": False, "takes": [],
            "coming": 0})
        return True

    @rpc
    def ms_start(self, text, kind, seconds):
        """Download what is missing, then make *kind* from *text*."""
        from ..core import sound_maker as maker
        now = self._ms_now
        text = " ".join(str(text or "").split())[:400]
        if self._ms_job or not now or kind not in maker.KINDS \
                or (self.get("mksnd") or {}).get("blocked"):
            return False
        try:
            seconds = maker.clamp(seconds)
        except (TypeError, ValueError):
            seconds = None
        why = "Describe the sound first." if not text else \
            "Type the length in seconds." if seconds is None \
            else maker.refusal(text)
        if why:
            self._ms_set(state="error", error=why, text=text, kind=kind)
            return False
        job = self._ms_job = {"stop": threading.Event(),
                              "had": len(now["takes"])}
        self._ms_set(state="work", error="", text=text, kind=kind,
                     seconds=seconds, pct=0, left="", stopping=False,
                     said="Getting ready…", coming=maker.TAKES)
        self.log("Making %d sounds for %s: %s"
                 % (maker.TAKES, now["name"], text), "info")

        def _say(said, share, left=""):
            pct = max(0, min(100, int(share * 100)))
            if job.get("said") != (said, pct, left):
                job["said"] = (said, pct, left)
                self.ctx.loop.post(lambda: self._ms_job is job and self._ms_set(
                    said=said, pct=pct, left=left))

        def _fetched(done, total):
            _say("Downloading the sound maker: %.1f of %.1f GB"
                 % (done / 1e9, total / 1e9), done / total)

        def _take(n, path):
            job["made"] = n + 1
            self.ctx.loop.post(lambda: self._ms_add(job, now, path, text,
                                                    seconds))

        def _making(share, left):
            _say("Making take %d of %d"
                 % (min(maker.TAKES, job.get("made", 0) + 1), maker.TAKES),
                 share, _left(left))

        def _work():
            err = None
            try:
                files = maker.ensure(kind, _fetched, job["stop"].is_set,
                                     self._ms_log)
                _say("Opening the sound maker…", 0)
                if self._ms_dir is None:
                    self._ms_dir = pad_temp.mkdtemp(prefix="pad-sounds-made-")
                maker.make(text, seconds, tempfile.mkdtemp(dir=self._ms_dir),
                           files, random.randrange(1 << 30), on_take=_take,
                           progress=_making, cancel=job["stop"].is_set,
                           kind=kind)
            except maker.Cancelled:
                pass
            except Exception as e:          # noqa: BLE001 - said in the window
                err = str(e) or type(e).__name__
            self.ctx.loop.post(lambda: self._ms_end(job, now, err))
        job["thread"] = threading.Thread(target=_work, daemon=True,
                                         name="pad-make-sound")
        job["thread"].start()
        return True

    def _ms_log(self, text, level="info"):
        self.ctx.loop.post(lambda: self.log(text, level))

    def _ms_add(self, job, now, path, text, seconds):
        if self._ms_job is not job:
            return
        now["takes"].append({"path": path, "text": text, "seconds": seconds})
        self._ms_set(takes=[dict(t, used=False) for t in now["takes"]],
                     coming=max(0, self.get("mksnd")["coming"] - 1))

    def _ms_end(self, job, now, err):
        if self._ms_job is not job:
            return
        self._ms_job = None
        self._ms_set(state="error" if err else "ask", error=err or "",
                     coming=0, stopping=False, pct=0, said="", left="",
                     **self._ms_facts())
        dock_of(self).end("mksnd", failed=bool(err), stopped=job["stop"].is_set())
        name, made = now["name"], len(now["takes"]) - job["had"]
        if err:
            self.log("Making sounds for %s: %s" % (name, err), "error")
        elif job["stop"].is_set():
            self.log("Stopped making sounds for %s." % name, "info")
        else:
            self.log("Made %d sounds for %s. Pick one in the Make a sound "
                     "window." % (made, name), "success")

    @rpc
    def ms_cancel(self):
        if not self._ms_job:
            return False
        self._ms_job["stop"].set()
        self._ms_set(stopping=True)
        return True

    @rpc
    def ms_close(self):
        """The window closes; a go at work carries on, and what was made is
        there when it opens again."""
        self._ms_set(open=False)
        return True

    @rpc
    def ms_license(self):
        from ..core import sound_maker as maker
        self.window.open_link_checked(maker.LICENCE_URL, "the license")
        return True

    @rpc
    def ms_use(self, index):
        """Make take *index* the replacement of the sound the window is
        for."""
        from ..core import sound_maker as maker
        now = self._ms_now
        if not now or not isinstance(index, int) \
                or not 0 <= index < len(now["takes"]):
            return False
        if not self._ms_same(now) or now["rel"] not in self._by_rel:
            compat.messagebox.showinfo(
                TITLE, "The project this sound was made for is no longer "
                "open. Open it again to use the sound.")
            return False
        if self._running() or self._scanning:
            compat.messagebox.showinfo(
                TITLE, "PAD is busy with this project. Try again when it is "
                "done.")
            return False
        take = now["takes"][index]
        try:
            path = maker.keep(take["path"], now["project"], take["text"])
        except OSError as e:
            compat.messagebox.showerror(
                TITLE, "The sound could not be saved: %s" % e)
            return False
        self.stop_all_preview_playback()
        self._assign_file(now["rel"], path)
        self._ms_set(open=False)
        return True

    def _ms_clear(self):
        """The offered sounds go."""
        dock_of(self).gone("mksnd")
        self._ms_now = None
        folder, self._ms_dir = self._ms_dir, None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def _ms_quit(self):
        job = self._ms_job
        if job:
            job["stop"].set()
            job["thread"].join(3)
        self._ms_clear()
