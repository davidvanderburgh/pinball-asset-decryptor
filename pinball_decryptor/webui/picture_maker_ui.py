"""The Replace Images tab's "Make a picture" window (PAD-2463).

One go runs at a time.  It belongs to the project and the slot it was started
on, not to the window: closing the window leaves it running, and the button
opens it again with what it made.  Another window can ask for a picture of its
own (:meth:`PictureMakerMixin.mp_open_for`, the Apron cards window, PAD-2656).
Its sibling Repaint changes the picture that is there, or a set of them
(:mod:`webui.repaint_ui`, PAD-2666), as the same one go.
:mod:`core.picture_maker` does the work."""

import os
import random
import shutil
import tempfile
import threading

from . import compat
from ..core import pad_temp
from .job_dock import NOT_HERE, dock_of
from .repaint_ui import RepaintMixin
from .rpc import rpc
from .shellx_common import open_dialog

_CLOSED = {"open": False}
TITLE = "Make a picture"
#: what a window that is not a slot's is called in a sentence
TARGETS = {"apron": "the apron cards", "translite": "the translite"}


def _left(seconds):
    if seconds is None:
        return ""
    if seconds < 50:
        return "less than a minute left"
    return "about %d min left" % max(1, round(seconds / 60))


class PictureMakerMixin(RepaintMixin):
    """State: the ``mkpic`` key.  ``state`` is ask, work or error; ``pics``
    are the pictures made for the slot so far, ``forming`` the one being
    painted as it is after its latest step."""

    _mp_job = None              # {"stop", "thread"} while one runs
    # what the window is for: {"rel", "name", "project", "size", "orig", "pics"}, and
    # with "use" the function another window takes the picked picture with (rel is None)
    _mp_now = None
    _mp_dir = None              # where the offered pictures are

    def _mp_set(self, **kw):
        self.set(mkpic=dict(self.get("mkpic") or _CLOSED, **kw))
        if self._mp_job:
            st, paint = self.get("mkpic"), self._mp_now.get("repaint")
            dock_of(self).run("mkpic", "Repaint" if paint else TITLE, "brush" if paint else "image", name=self._mp_now["name"],
                              pct=st.get("pct"), text=st.get("said", ""), reopen=self._mp_again)

    def _mp_again(self):
        """The dock's chip: the window again, in the window it is part of when it is not a slot's."""
        target = (self._mp_now or {}).get("target")
        if target:
            self._mp_set(open=True)
            open_dialog(self.ctx, {"apron": "apron_cards"}.get(target, target))
            return ""
        if not self._mp_now or not dock_of(self).show("images"):
            return NOT_HERE
        self._mp_set(open=True)
        return ""

    def _mp_offered(self, rel):
        """Whether *rel* is one picture whose size is known."""
        slot = self._by_rel.get(rel) if rel else None
        if slot is None or isinstance(self._assignments.get(rel),
                                      (list, tuple, dict)):
            return False
        return not slot.probed or bool(slot.info and slot.info.width)

    def _mp_same(self, now, rel):
        return bool(now) and now["rel"] is not None and now["rel"] == rel \
            and self._norm_dir(now["project"]) == self._norm_dir(self._scan_dir)

    @staticmethod
    def _norm_dir(path):
        return os.path.normcase(os.path.abspath(path)) if path else ""

    @rpc
    def mp_open(self, rel):
        from ..core import picture_maker
        from ..core.image import open_picture
        now = self._mp_now
        if self._mp_busy_for(None):
            return False
        if self._mp_job or self._mp_same(now, rel) and not now.get("repaint"):
            if not self._mp_job:
                self._mp_set(**self._mp_engine())
            self._mp_set(open=True)         # the one at work, whoever asks
            return True
        if not self._mp_offered(rel):
            return False
        if self._is_waiting(rel):           # PAD-2280: half a file or none
            compat.messagebox.showinfo(
                TITLE, "Extract has not reached this picture yet. Try again "
                "once its row fills in.")
            return False
        if not self._set_takes(rel, self._image_set()):
            return False
        orig = self._pixel_orig_path(rel)
        try:
            with open_picture(orig) as im:
                size = im.size
        except Exception as e:                      # noqa: BLE001 - said to the user
            compat.messagebox.showinfo(
                TITLE, "This slot's own picture could not be read: %s" % e)
            return False
        self._mp_clear()
        cut = picture_maker.see_through(orig)
        self._mp_now = {"rel": rel, "name": os.path.basename(rel),
                        "project": self._scan_dir, "size": size,
                        "orig": orig if cut else None, "pics": []}
        self._mp_ask(cut)
        return True

    def _mp_ask(self, cut, target=""):
        """The window on what :attr:`_mp_now` is for, with nothing made yet."""
        from ..core import picture_maker
        now, why = self._mp_now, picture_maker.problem()
        self.set(mkpic={
            "open": True, "state": "error" if why else "ask", "error": why,
            "blocked": bool(why), "name": now["name"], "target": target,
            "w": now["size"][0], "h": now["size"][1], "cut": cut, "text": "",
            **self._mp_engine(),
            "said": "", "left": "", "pct": 0, "stopping": False, "pics": [],
            "coming": 0, "forming": None})

    def _mp_busy_for(self, target):
        """Whether pictures are being made for something else than *target* (None: a slot); says so."""
        now = self._mp_now
        if not self._mp_job or now.get("target") == target:
            return False
        compat.messagebox.showinfo(
            TITLE, "Pictures are being made for %s. Wait until they are done, or stop them there first."
            % (TARGETS.get(now.get("target")) or now["name"]))
        return True

    def mp_open_for(self, target, name, project, size, use):
        """The window for something that is not a slot: the page shows it where *target* says.  ``use(path)`` gets the
        picked picture, kept in *project*; it returns False when it could not take it."""
        now = self._mp_now
        if self._mp_busy_for(target):
            return False
        if now and now.get("target") == target and now["project"] == project \
                and (self._mp_job or now["size"] == size):
            now["use"], now["name"] = use, name
            if not self._mp_job:
                self._mp_set(**self._mp_engine())
            self._mp_set(open=True, name=name)
            return True
        if self._mp_job:                    # the same window's, for another project
            compat.messagebox.showinfo(
                TITLE, "Pictures are still being made for another project. Wait until they are done.")
            return False
        self._mp_clear()
        self._mp_now = {"rel": None, "name": name, "project": project, "size": size,
                        "orig": None, "pics": [], "target": target, "use": use}
        self._mp_ask(False, target)
        return True

    @classmethod
    def _mp_engine(cls):
        """What does the work: the graphics card or the processor, how many
        pictures it makes, and what there is to download first."""
        from ..core import picture_maker
        how = picture_maker.engine()
        return {"card": how is picture_maker.CARD, "count": how.count,
                "given_up": picture_maker.card_given_up(),
                "size": cls._mp_download()}

    @rpc
    def mp_card_again(self):
        """Give a card that failed before another try."""
        from ..core import picture_maker
        if self._mp_job or not self._mp_now:
            return False
        picture_maker.try_card_again()
        self._mp_set(state="ask", error="", **self._mp_engine())
        return True

    @staticmethod
    def _mp_download(how=None):
        from ..core import picture_maker
        n = picture_maker.download_size(*([how] if how else []))
        return "%.1f GB" % (n / 1e9) if n >= 1e9 \
            else "%d MB" % max(1, round(n / 1e6)) if n else ""

    @rpc
    def mp_start(self, text):
        """Download what is missing, then paint the description *text*."""
        from ..core import picture_maker as maker
        now = self._mp_now
        text = " ".join(str(text or "").split())
        if self._mp_job or not now or now.get("repaint") or (self.get("mkpic") or {}).get("blocked"):
            return False
        why = maker.refusal(text) if text else "Describe the picture first."
        if why:
            self._mp_set(state="error", error=why, text=text)
            return False
        self._mp_go(now, text, maker.engine().count, lambda files, folder, **kw:
                    maker.make(text, now["size"], folder, files,
                               random.randrange(1 << 31), outline=now["orig"], **kw))
        return True

    def _mp_go(self, now, text, count, paint, how=None):
        """Start the one go: download what *how* (None: what this PC paints with) needs, then ``paint(files, folder,
        **callbacks)`` makes *count* pictures."""
        from ..core import picture_maker as maker
        job = self._mp_job = {"stop": threading.Event(), "had": len(now["pics"])}
        name = now["name"]
        job["count"] = count
        self._mp_set(state="work", error="", text=text, pct=0, left="",
                     stopping=False, said="Getting ready…",
                     coming=job["count"], forming=None)
        self.log("Repainting %s: %s" % (name, text) if now.get("repaint") else
                 "Making %d pictures for %s: %s" % (job["count"], name, text),
                 "info")

        def _say(said, share, left=""):
            pct = max(0, min(100, int(share * 100)))
            if job.get("said") != (said, pct, left):
                job["said"] = (said, pct, left)
                self.ctx.loop.post(lambda: self._mp_job is job and self._mp_set(
                    said=said, pct=pct, left=left))

        def _fetched(done, total):
            _say("Downloading the picture maker: %.1f of %.1f GB"
                 % (done / 1e9, total / 1e9), done / total)

        def _picture(n, path, cut):
            self.ctx.loop.post(lambda: self._mp_add(job, now, path, cut, n))
            job["made"] = job.get("made", 0) + 1

        def _forming(n, _k, path, cut):
            self.ctx.loop.post(lambda: self._mp_job is job and self._mp_set(
                forming={"path": path, "cut": cut or "", "n": n}))

        def _painting(share, left):
            _say("Painting picture %d of %d"
                 % (min(job["count"], job.get("made", 0) + now.get("failed", 0) + 1), job["count"])
                 if share or left is not None else "Getting ready…",
                 share, _left(left))

        def _work():
            err = None
            try:
                files = maker.ensure(_fetched, job["stop"].is_set,
                                     self._mp_log, **({"how": how} if how else {}))
                can = maker.CARD if files.card else maker.PROCESSOR
                if not how and can.count != job["count"]:   # the card cannot do it
                    job["count"] = can.count
                    self.ctx.loop.post(lambda: self._mp_job is job
                                       and self._mp_set(coming=can.count))
                _say("Opening the picture maker…", 0)
                self._mp_log("The %s paints."
                             % ("graphics card, %s," % files.card[1]
                                if files.card else "processor"))
                if self._mp_dir is None:
                    self._mp_dir = pad_temp.mkdtemp(prefix="pad-made-")
                folder = tempfile.mkdtemp(dir=self._mp_dir)
                paint(files, folder, on_picture=_picture, progress=_painting,
                      cancel=job["stop"].is_set, on_step=_forming)
            except maker.Cancelled:
                pass
            except Exception as e:                  # noqa: BLE001 - said in the window
                err = str(e) or type(e).__name__
            self.ctx.loop.post(lambda: self._mp_end(job, now, err))
        job["thread"] = threading.Thread(target=_work, daemon=True,
                                         name="pad-make-picture")
        job["thread"].start()

    def _mp_log(self, text, level="info"):
        self.ctx.loop.post(lambda: self.log(text, level))

    def _mp_add(self, job, now, path, cut, n=0):
        if self._mp_job is not job:
            return
        if now.get("repaint") and now["many"]:
            self._rp_add(now, path, n)
            return
        text = (self.get("mkpic") or {}).get("text") or ""
        now["pics"].append({"path": path, "cut": cut, "text": text})
        self._mp_set(pics=[{"path": p["path"], "cut": p["cut"] or ""}
                           for p in now["pics"]],
                     coming=max(0, self.get("mkpic")["coming"] - 1),
                     forming=None)

    def _mp_end(self, job, now, err):
        if self._mp_job is not job:
            return
        self._mp_job = None
        name = now["name"]
        if now.get("repaint"):
            self._rp_end(job, now, err)
            return
        made = len(now["pics"]) - job["had"]
        self._mp_set(state="error" if err else "ask", error=err or "",
                     coming=0, forming=None, stopping=False, pct=0, said="",
                     left="",
                     **self._mp_engine())
        dock_of(self).end("mkpic", failed=bool(err), stopped=job["stop"].is_set())
        if err:
            self.log("Making pictures for %s: %s" % (name, err), "error")
        elif job["stop"].is_set():
            self.log("Stopped making pictures for %s." % name, "info")
        else:
            self.log("Made %d pictures for %s. Pick one in the Make a picture "
                     "window." % (made, name), "success")

    @rpc
    def mp_cancel(self):
        if not self._mp_job:
            return False
        self._mp_job["stop"].set()
        self._mp_set(stopping=True)
        return True

    @rpc
    def mp_close(self):
        """The window closes; a go at work carries on, and what was made is
        there when it opens again."""
        self._mp_set(open=False)
        return True

    @rpc
    def mp_use(self, index, cut=False):
        """Make picture *index* the replacement of the slot the window is
        for; *cut* takes the one with the original's outline."""
        from ..core import picture_maker
        now = self._mp_now
        if not now or not isinstance(index, int) \
                or not 0 <= index < len(now["pics"]):
            return False
        rel, pic = now["rel"], now["pics"][index]
        if now.get("use"):
            try:
                path = picture_maker.keep(pic["path"], now["project"], pic["text"])
            except OSError as e:
                compat.messagebox.showerror(TITLE, "The picture could not be saved: %s" % e)
                return False
            if now["use"](path) is False:
                return False
            self._mp_set(open=False)
            return True
        if not self._mp_same(now, rel) or rel not in self._by_rel:
            compat.messagebox.showinfo(
                TITLE, "The project this picture was made for is no longer "
                "open. Open it again to use the picture.")
            return False
        n = self._image_set()
        if not self._set_takes(rel, n):
            return False
        try:
            path = picture_maker.keep((cut and pic["cut"]) or pic["path"],
                                      now["project"], pic["text"])
        except OSError as e:
            compat.messagebox.showerror(
                TITLE, "The picture could not be saved: %s" % e)
            return False
        self.assign(rel, path)
        self._mp_set(open=False)
        return True

    def _mp_clear(self):
        """The offered pictures go."""
        dock_of(self).gone("mkpic")
        self._mp_now = None
        folder, self._mp_dir = self._mp_dir, None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def _mp_quit(self):
        job = self._mp_job
        if job:
            job["stop"].set()
            job["thread"].join(3)
        self._mp_clear()
