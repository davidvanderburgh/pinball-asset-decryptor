"""The Replace Audio tab's "Split vocals and music" window (PAD-2286).

One split runs at a time.  It belongs to the project and the sound it was
started on, not to the window: closing the window leaves it running, and the
menu opens it again.  :mod:`core.stem_split` does the work."""

import os
import threading

from . import compat
from .job_dock import NOT_HERE, dock_of
from .rpc import rpc

_CLOSED = {"open": False}


class SplitSongMixin:
    """State: the ``split`` key.  ``state`` is ask (say what will happen),
    work, done or error."""

    _split_job = None           # {"rel", "project", "src", "cancel"} while one runs
    _split_now = None           # what the window shows: {"rel", "project", "src"}
    _split_fresh = None         # the vocals of a split no window has shown the result of yet (PAD-2479)

    def _split_source(self, rel):
        """The file a split of *rel* reads: its replacement, else its own."""
        return self._open_target(rel, "rep") or self._open_target(rel, "orig")

    def _split_set(self, **kw):
        self.set(split=dict(self.get("split") or _CLOSED, **kw))
        if self._split_job:
            st = self.get("split")
            dock_of(self).run("split", "Split vocals and music", "music", name=os.path.basename(self._split_job["src"]),
                              pct=st.get("pct"), text=st.get("text", ""), reopen=self._split_again)

    def _split_again(self):
        """The dock's chip: the window again."""
        if not dock_of(self).show("audio"):
            return NOT_HERE
        self._split_set(open=True)
        return ""

    def _split_open(self, rel):
        from ..core import stem_split
        if self._split_job:
            self._split_set(open=True)          # the one at work, whoever asks
            return True
        if self._is_waiting(rel) and not self._open_target(rel, "rep"):
            compat.messagebox.showinfo(          # PAD-2280: half a file or none
                "Split vocals and music", "Extract has not reached this sound "
                "yet. Try again once its row fills in.")
            return False
        src = self._split_source(rel)
        if not src or not os.path.isfile(src):
            compat.messagebox.showinfo(
                "Split vocals and music", "This sound's file is not there.")
            return False
        project = self._assets()
        self._split_now = {"rel": rel, "project": project, "src": src}
        base = {"open": True, "name": os.path.basename(src), "pct": 0,
                "text": "", "error": "", "stopping": False, "parts": None,
                "size": 0, "source": src, "fresh": False}
        parts = stem_split.find_parts(project, src)
        if parts:
            self._split_done(parts, base)
            return True
        why = stem_split.problem()
        self.set(split=dict(
            base, state="error" if why else "ask", error=why, retry=False,
            size=0 if why else round(stem_split.download_size() / 1e6)))
        return True

    def _split_done(self, parts, base=None):
        now = self._split_now
        self._split_parts = parts
        used = self._assign.get(now["rel"])
        same = [k for k in ("vocals", "instrumental")
                if used and self._norm(used) == self._norm(parts[k])]
        self.set(split=dict(
            base or self.get("split") or {}, state="done", pct=100,
            name=os.path.basename(parts["source"]),
            slot=os.path.basename(now["rel"]),
            parts={k: parts[k] for k in ("vocals", "instrumental")},
            used=same[0] if same else "", quiet=parts["quiet"],
            fresh=parts["vocals"] == self._split_fresh,
            reveal=self._reveal_label()))

    @rpc
    def split_start(self):
        """Download what is missing, then split the window's sound."""
        now = self._split_now
        if self._split_job or not now:
            return False
        from ..core import stem_split
        job = self._split_job = dict(now, stop=threading.Event())
        name = os.path.basename(job["src"])
        self._split_set(state="work", pct=0, error="", stopping=False,
                        text="Getting ready…")
        self.log("Splitting %s into vocals and music..." % name, "info")

        def _say(text, share):
            pct = max(0, min(100, int(share * 100)))
            if job.get("said") != (text, pct):
                job["said"] = (text, pct)
                self._post(lambda: self._split_job is job
                           and self._split_set(text=text, pct=pct))

        def _fetched(done, total):
            if total > 1:
                _say("Downloading the song splitter: %d of %d MB"
                     % (done / 1e6, total / 1e6), done / total)

        def _work():
            parts, err = None, None
            try:
                lib, model = stem_split.ensure(
                    _fetched, job["stop"].is_set, self._split_log)
                _say("Getting ready…", 0)
                parts = stem_split.split(
                    job["src"], job["project"], lib, model,
                    lambda f: _say("Splitting the song…", f),
                    job["stop"].is_set, self._split_log)
            except stem_split.Cancelled:
                pass
            except Exception as e:                      # noqa: BLE001 - said in the window
                err = str(e) or type(e).__name__
            self._post(lambda: self._split_end(job, parts, err))
        job["thread"] = threading.Thread(target=_work, daemon=True,
                                         name="pad-split-song")
        job["thread"].start()
        return True

    def _split_log(self, text, level="info"):
        self._post(lambda: self.log(text, level))

    def _split_end(self, job, parts, err):
        name = os.path.basename(job["src"])
        self._split_job = None
        if parts:
            self.log("Split %s: %s and %s are in the project's %s folder."
                     % (name, os.path.basename(parts["vocals"]),
                        os.path.basename(parts["instrumental"]),
                        os.path.basename(os.path.dirname(parts["vocals"]))),
                     "success")
            self._split_fresh = parts["vocals"]
            self._split_done(parts)
            dock_of(self).end("split")
        elif err:
            self.log("Splitting %s: %s" % (name, err), "error")
            self._split_set(state="error", error=err, retry=True)
            dock_of(self).end("split", failed=True)
        else:
            self.log("Stopped splitting %s." % name, "info")
            self.set(split=dict(_CLOSED))
            dock_of(self).gone("split")

    def _split_stop(self):
        if self._split_job:
            self._split_job["stop"].set()
            return True
        return False

    def _split_quit(self):
        """The app closes: give a split the moment it needs to clear up."""
        job = self._split_job
        if self._split_stop():
            job["thread"].join(3)

    @rpc
    def split_cancel(self):
        if not self._split_stop():
            return False
        self._split_set(stopping=True)
        return True

    @rpc
    def split_close(self):
        """The window closes; a split at work carries on."""
        self._split_set(open=False)
        return True

    @rpc
    def split_seen(self):
        """The window shows the finished split: its parting has had its turn."""
        self._split_fresh = None
        self._split_set(fresh=False)
        return True

    @rpc
    def split_use(self, part):
        """Make *part* the replacement of the sound the window is for."""
        now, parts = self._split_now, getattr(self, "_split_parts", None)
        if part not in ("vocals", "instrumental") or not now or not parts:
            return False
        if now["rel"] not in self._by_rel \
                or self._norm(self._assets()) != self._norm(now["project"]):
            compat.messagebox.showinfo(
                "Split vocals and music", "The project this sound belongs to "
                "is no longer open. The two parts are saved in it.")
            return False
        if not os.path.isfile(parts[part]):
            compat.messagebox.showinfo(
                "Split vocals and music",
                "That file is gone. Split the song again to get it back.")
            return False
        self.stop_all_preview_playback()
        self._assign_file(now["rel"], parts[part])
        self._split_done(parts)
        return True

    @rpc
    def split_reveal(self):
        parts = getattr(self, "_split_parts", None)
        if parts:
            self._reveal(parts["vocals"])
        return bool(parts)
