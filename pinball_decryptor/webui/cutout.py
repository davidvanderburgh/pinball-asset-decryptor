"""PAD-2462: the "Cut out the subject" window of the Images and Video tabs.

Everything but the person or thing in a picture becomes see-through (:mod:`core.cutout` finds it, on this PC), the user
fixes the edge with a brush, and the result is the slot's replacement.  A clip is cut frame by frame, after one frame
of it was shown.

The window is the tab's ``cutout`` key, open while that says so.  ``state``: ask (a download is needed), work, edit (the
picture, with the brush), try (one frame of the clip), clip (cutting it), save, error.
"""

import base64
import io
import os
import shutil
import threading

from ..core import cutout, pad_temp, video
from ..core.video_slots import pristine_slot
from . import compat
from . import video_helpers as vh
from .job_dock import NOT_HERE, dock_of
from .rpc import rpc
from .video_undo import undoable

TITLE = "Cut out the subject"
_CLOSED = {"open": False}
#: PAD-2721: the most frames of a clip the window's strip shows, and how wide they are saved for it
STRIP, STRIP_W = 10, 200
_COLOURS = {"black": (0, 0, 0), "white": (255, 255, 255)}

#: the one window that has the cutter at work, of all tabs: each takes about 6 GB of memory
_at_work = {"job": None}


def claim_cutter(job):
    """The cutter for *job* (its ``stop`` Event, its ``source`` file), or the name of the file that has it."""
    other = _at_work["job"]
    if other is not None and other is not job and not other["stop"].is_set():
        return os.path.basename(other["source"])
    _at_work["job"] = job
    return ""


def free_cutter(job):
    if _at_work["job"] is job:
        _at_work["job"] = None


def behind_colour(behind):
    """The ``(r, g, b)`` of the page's *behind* ("black", "white" or "#rrggbb"), or None for see-through."""
    if behind in _COLOURS:
        return _COLOURS[behind]
    if isinstance(behind, str) and len(behind) == 7 and behind[0] == "#":
        return tuple(int(behind[i:i + 2], 16) for i in (1, 3, 5))
    return None


def strip_frames(frames):
    """Which of a clip's *frames* the strip shows: up to STRIP of them, the first and the last included."""
    n = min(STRIP, max(1, frames))
    return [round(i * (frames - 1) / (n - 1)) for i in range(n)] if n > 1 else [0]


def mask_of(data, size):
    """The mask (0 to 1) in the page's PNG *data* (base64): its see-through part, at *size*."""
    import numpy as np
    from PIL import Image
    with Image.open(io.BytesIO(base64.b64decode(data or ""))) as im:
        if im.format != "PNG" or im.size != tuple(size):
            raise ValueError("The edge sent does not fit the picture.")
        return np.asarray(im.convert("RGBA").getchannel("A"), np.float32) / 255


class CutoutMixin:
    """What both tabs share.  A tab says what is offered (:meth:`_cut_offered`), what a slot has (:meth:`_cut_target`)
    and takes the result (:meth:`_cut_take`)."""

    _cut = None                         # the window's job, or None

    def _cut_show(self, **kw):
        self.set(cutout=dict(self.get("cutout") or _CLOSED, **kw))
        st = self.get("cutout")
        if st.get("state") == "clip" and self._cut:
            dock_of(self).run("cutout", TITLE, "scissors", name=st.get("name", ""), pct=st.get("pct"),
                              text=st.get("text", ""), reopen=self._cut_again)

    def _cut_again(self):
        """The dock's chip: the window again."""
        if not self._cut or not dock_of(self).show(self.ns):
            return NOT_HERE
        self._cut_show(open=True)
        return ""

    def _cut_post(self, job, fn):
        """Run *fn* on the app's loop, unless *job* is over by then."""
        self.ctx.loop.post(lambda: self._cut is job and fn())

    def _cut_there(self, job):
        """Whether the slot of *job* is still one of the list's."""
        return job["rel"] in self._by_rel and vh.same_dir(job["project"], self._cut_project())

    # ---------------------------------------------------------------- open and close
    @rpc
    def cutout_open(self, rel):
        """The window for the slot *rel*: True when it opened."""
        if self._cut and self._cut["kind"] == "clip" and self._cut["thread"]:
            self._cut_show(open=True)               # the clip at work, whoever asks
            return True
        if not rel or rel not in self._by_rel or not self._cut_offered(rel):
            return False
        self._cut_end()
        target = self._cut_target(rel)
        if not target:
            return False
        source = target["source"]
        job = self._cut = dict(target, rel=rel, project=self._cut_project(), stop=threading.Event(), thread=None,
                               dir=None, plan=None, im=None)
        self.set(cutout={"open": True, "state": "ask", "kind": job["kind"], "rel": rel, "name": os.path.basename(source),
                         "slot": rel.rsplit("/", 1)[-1], "clear": job["clear"], "size": 0, "text": "", "pct": 0,
                         "busy": False, "error": "", "retry": False, "stopping": False, "pic": None, "clip": None,
                         "strip": None})
        why = cutout.problem()
        if why:
            self._cut_show(state="error", error=why)
            return True
        size = cutout.download_size()
        if size:
            self._cut_show(size=max(1, round(size / 1e6)))
        else:
            self.cutout_start()
        return True

    def _cut_end(self):
        """Whatever the window was doing stops, and its files go."""
        job, self._cut = self._cut, None
        if job:
            if job["kind"] == "clip":
                dock_of(self).gone("cutout")
            job["stop"].set()
            if not job["thread"]:
                self._cut_clean(job)                # else the thread does it as it ends
            self.set(cutout=dict(_CLOSED))

    @staticmethod
    def _cut_clean(job):
        folder, job["dir"] = job["dir"], None
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def _cut_quit(self):
        """The app closes: give the work the moment it needs to clear up."""
        thread = self._cut and self._cut["thread"]
        self._cut_end()
        if thread:
            thread.join(5)

    @rpc
    def cutout_close(self):
        """The window closed.  A clip being cut carries on; anything else stops."""
        job = self._cut
        if job and job["thread"] and (self.get("cutout") or {}).get("state") == "clip":
            self._cut_show(open=False)
        else:
            self._cut_end()
        return True

    @rpc
    def cutout_cancel(self):
        """Stop the work.  The window closes once it has stopped."""
        job = self._cut
        if not job or not job["thread"]:
            return False
        job["stop"].set()
        self._cut_show(stopping=True)
        return True

    # ---------------------------------------------------------------- the work
    def _cut_run(self, job, work, done, back=None):
        """Run ``work()`` on a thread and ``done(what it returned)`` on the loop.  *back*: the state an error goes back
        to (else the error is all the window shows)."""
        def _run():
            got, why, ok = None, "", False
            try:
                got = work()
                ok = True
            except cutout.Cancelled:
                pass
            except OSError as e:
                why = "The file could not be written: %s" % (e.strerror or e)
            except Exception as e:                          # noqa: BLE001 - said in the window
                why = str(e) or type(e).__name__

            def _over():
                job["thread"] = None
                free_cutter(job)
                if self._cut is not job:
                    self._cut_clean(job)
                    if ok and isinstance(got, str):         # closed as it was saved: nothing uses the file
                        cutout.drop(got)
                elif ok:
                    done(got)
                elif why:
                    self.log("%s: %s: %s" % (TITLE, os.path.basename(job["source"]), why), "error")
                    self._cut_show(state=back or "error", error=why, retry=not back)     # closed: the dock's chip is red
                    dock_of(self).end("cutout", failed=True)
                else:
                    self.log("Stopped cutting out %s." % os.path.basename(job["source"]), "info")
                    self._cut_end()
            self.ctx.loop.post(_over)
        job["thread"] = threading.Thread(target=_run, daemon=True, name="pad-cutout")
        job["thread"].start()

    def _cut_log(self, text, level="info"):
        self.ctx.loop.post(lambda: self.log(text, level))

    def _cut_claim(self, job):
        """Whether *job* may run the cutter now: only one does at a time."""
        other = claim_cutter(job)
        if other:
            self._cut_show(state="error", retry=True, error="%s is being cut out right now. Try again when it is done."
                           % other)
        return not other

    @rpc
    def cutout_start(self):
        """Download what is missing, then find the subject: in the picture, or in one frame of the clip."""
        job = self._cut
        if not job or job["thread"] or not self._cut_claim(job):
            return False
        self._cut_show(state="work", busy=True, pct=0, text="Getting ready…", error="")

        def _fetched(done, total):
            if total > 1:
                pct = min(100, int(100 * done / total))
                text = "Downloading: %d of %d MB" % (done / 1e6, total / 1e6)
                if job.get("said") != text:
                    job["said"] = text
                    self._cut_post(job, lambda: self._cut_show(busy=False, pct=pct, text=text))

        def _work():
            files = job["files"] = cutout.ensure(_fetched, job["stop"].is_set, self._cut_log)
            self._cut_post(job, lambda: self._cut_show(busy=True, text="Finding the subject…"))
            if job["kind"] == "clip":
                job["plan"] = cutout.plan_clip(job["source"], job["size"], job["fps"])
                im = cutout.clip_frame(job["source"], job["plan"])
            else:
                im = cutout.open_upright(job["source"])
            job["im"] = im
            with cutout.Running(files, job["stop"].is_set, self._cut_log) as helper:
                small = helper.small(im)
                mask = cutout.settled(cutout.grown(small, im.size))
                took = cutout.each_frame(helper, im, small) if job["kind"] == "clip" else 0
            return self._cut_pictures(job, im, mask), took

        def _done(got):
            pic, took = got
            if job["kind"] == "clip":
                n = job["plan"]["frames"]
                self._cut_show(state="try", pic=pic, clip={"frames": n, "minutes": max(1, round(n * took / 60)),
                                                           "w": job["plan"]["w"], "h": job["plan"]["h"]})
            else:
                self._cut_show(state="edit", pic=pic)
        self._cut_run(job, _work, _done)
        return True

    @staticmethod
    def _cut_pictures(job, im, mask):
        """What the page draws: the picture, the same with the background off its soft edges, and the mask."""
        import numpy as np
        from PIL import Image
        CutoutMixin._cut_clean(job)                         # the try before this one
        folder = job["dir"] = pad_temp.mkdtemp(prefix="pad-cutout-")
        front = cutout.cleaned(im, mask).convert("RGBA")
        front.putalpha(im.getchannel("A"))
        level = Image.fromarray(np.rint(mask * 255).astype(np.uint8))
        out = {"w": im.size[0], "h": im.size[1], "empty": bool(mask.mean() < 0.001)}
        for name, one in (("before", im), ("front", front),
                          ("mask", Image.merge("LA", (Image.new("L", im.size, 255), level)))):
            out[name] = os.path.join(folder, name + ".png")
            one.save(out[name], "PNG", compress_level=1)
        return out

    # ---------------------------------------------------------------- use it
    @rpc
    def cutout_use(self, mask, behind=""):
        """Save the picture with the page's *mask* (a PNG, base64), on *behind* ("" for see-through, "black", "white" or
        "#rrggbb"), and make it the slot's replacement: True when the saving started."""
        job = self._cut
        if not job or job["thread"] or job["kind"] != "picture" or job["im"] is None:
            return False
        if not self._cut_there(job):
            self._cut_show(error="That picture is not in the list any more. Close this and pick it again.")
            return False
        colour = behind_colour(behind)
        if colour is None and not job["clear"]:
            colour = _COLOURS["black"]
        self._cut_show(state="save", error="")

        def _work():
            im = job["im"]
            return cutout.save(cutout.matte(im, mask_of(mask, im.size), colour), job["project"], job["source"])
        self._cut_run(job, _work, lambda path: self._cut_finish(job, path), back="edit")
        return True

    @rpc
    def cutout_clip(self):
        """Cut the subject out of every frame of the clip, then make that the slot's replacement."""
        job = self._cut
        if not job or job["thread"] or job["kind"] != "clip" or not job["plan"] or not self._cut_claim(job):
            return False
        frames, name = job["plan"]["frames"], os.path.basename(job["source"])
        plan, folder, want = job["plan"], job["dir"], strip_frames(frames)
        self._cut_show(state="clip", busy=True, pct=0, text="Getting ready…", error="",
                       strip={"w": plan["w"], "h": plan["h"], "want": want, "got": [""] * len(want), "at": 0})
        self.log("Cutting the subject out of %s, %d frames..." % (name, frames), "info")

        def _progress(n, each):
            left = max(0, frames - n) * each
            at = min(n, frames), frames
            say = "Frame %d of %d, about %d minutes left" % (at + (round(left / 60),)) if left >= 90 \
                else "Frame %d of %d, about a minute left" % at if left >= 45 \
                else "Frame %d of %d, less than a minute left" % at
            self._cut_post(job, lambda: self._cut_show(busy=False, pct=min(100, 100 * n // frames), text=say,
                                                       strip=dict(self.get("cutout")["strip"], at=n)))

        def _seen(n, raw):
            """Frame *n* is cut: the strip gets it, small, if it is one of those shown."""
            if n not in want:
                return
            from PIL import Image
            im = Image.frombytes("RGBA", (plan["w"], plan["h"]), raw)
            im.thumbnail((STRIP_W, STRIP_W * 2))
            path = os.path.join(folder, "strip%d.png" % n)
            im.save(path, "PNG")

            def _show():
                strip = self.get("cutout")["strip"]
                self._cut_show(strip=dict(strip, got=[path if at == n else p for at, p in zip(want, strip["got"])]))
            self._cut_post(job, _show)

        def _work():
            return cutout.cut_clip(job["source"], job["project"], job["plan"], job["files"], _progress,
                                   job["stop"].is_set, self._cut_log, _seen)
        self._cut_run(job, _work, lambda path: self._cut_finish(job, path))
        return True

    def _cut_finish(self, job, path):
        name = os.path.basename(path)
        if self._cut_there(job):
            at = self.get("cutout") or {}
            self._cut_end()
            self._cut_take(job["rel"], path)
            if job["kind"] == "clip" and not at.get("open"):            # no window is left: the chip leads to the slot with its new clip
                dock = dock_of(self)
                dock.run("cutout", TITLE, "scissors", name=at.get("name", ""))
                dock.end("cutout", reopen=lambda: self._cut_reveal(job))
        else:
            self._cut_end()
            self.log("%s: %s is saved in the project's %s folder. Its slot is not in the list any more."
                     % (TITLE, name, os.path.basename(os.path.dirname(path))), "info")


    def _cut_reveal(self, job):
        """The chip of a finished clip: its slot in the list."""
        if not self._cut_there(job) or not dock_of(self).show(self.ns):
            return NOT_HERE
        self.reveal_video_slot(job["rel"])
        dock_of(self).gone("cutout")
        return ""


class PictureCutoutMixin(CutoutMixin):
    """The Images tab's side."""

    def _cut_project(self):
        return self._scan_dir or self._assets_dir()

    def _cut_offered(self, rel):
        """Whether *rel* can have its subject cut out: any one picture of this tab."""
        if not rel or rel not in self._by_rel or not cutout.offered(self.mfr) or self._image_set() > 1:
            return False                                    # theme 2 or later picked: a pick is the theme's
        return not isinstance(self._assignments.get(rel), (list, tuple, dict))

    def _cut_target(self, rel):
        source = self._open_target(rel, "rep")
        if not source and self._is_waiting(rel):            # PAD-2280: half a file or none
            compat.messagebox.showinfo(TITLE, "Extract has not reached this picture yet. Try again once its row "
                                       "fills in.")
            return None
        source = source or self._pixel_orig_path(rel)
        if not source or not os.path.isfile(source):
            compat.messagebox.showinfo(TITLE, "This picture's file is not there.")
            return None
        return {"kind": "picture", "source": source, "clear": cutout.holds_clear(rel)}

    def _cut_take(self, rel, path):
        self._assignments[rel] = path
        self._keep_grown([rel])
        self._save_staged_changes()
        self.log("Replace Images: %s ← %s" % (rel, os.path.basename(path)), "info")
        self._refresh_image_list()
        self._focus([rel], rel)
        self._render_preview(rel)


class ClipCutoutMixin(CutoutMixin):
    """The Video tab's side."""

    def _cut_project(self):
        return self._scan_dir or self._assets_path()

    def _cut_info(self, rel):
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        slot = pristine_slot(slot, self._stock_path(rel))
        return slot.info if slot.probed else video.detect_video_info(slot.abs_path)     # the scan has not come to it

    def _cut_offered(self, rel):
        """Whether *rel*'s replacement can have its subject cut out: the game must play see-through video there."""
        if not rel or rel not in self._by_rel or not cutout.clips_offered(self.mfr) or self._video_theme() > 1:
            return False
        if not self._open_target(rel, "rep") or video.backend_for(self._by_rel[rel].abs_path) is not None:
            return False
        info = self._cut_info(rel)
        return bool(info is not None and info.has_alpha)

    def _cut_target(self, rel):
        info = self._cut_info(rel)
        self.stop_all_preview_playback()
        return {"kind": "clip", "source": self._open_target(rel, "rep"), "clear": True,
                "size": (int(info.width or 0), int(info.height or 0)), "fps": float(getattr(info, "fps", 0) or 0)}

    @undoable("the pick for %s")
    def _cut_take(self, rel, path):
        if rel != self._current:
            self._load_track(rel)
        self._assign_path(rel, path)
