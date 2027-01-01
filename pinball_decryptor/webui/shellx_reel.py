"""Retheme map > Share reel: the window's half on the ``shellx`` service (a mixin of it, PAD-2342).

The choosing and drawing is :mod:`..core.share_reel`, which writes nothing into the project; the window is
``ReelDialog`` in ``static/js/shellx_reel.js``.

Two jobs (PAD-2724): choosing the clips fills the film strip of the window (``strip``), and drawing makes the video of
what is still on it.  ``step`` of the state is "" (nothing chosen), "choose", "ready" or "draw"; ``out`` holds the
clips the user took off the strip.
"""

import logging
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor

from . import compat
from .rpc import rpc
from .shellx_common import open_in_default_app_or_warn

log = logging.getLogger(__name__)

TITLE = "Share reel"
#: the card image last picked for each maker, kept in the app's settings
SETTING = "share_reel_card"


def _folders(settings, key):
    """The folders of every card image and card folder used with the maker *key*."""
    paths = [((settings.get(SETTING) or {}) if isinstance(settings.get(SETTING), dict) else {}).get(key)]
    now = (settings.get("manufacturers") or {}).get(key)
    history = (settings.get("path_history") or {}).get(key)
    for values in (now, history):
        for v in (values.values() if isinstance(values, dict) else ()):
            paths += v if isinstance(v, list) else [v]
    out = []
    for p in paths:
        if isinstance(p, str) and os.path.isabs(p) and not p.startswith(("\\\\.\\", "/dev/")):
            out.append(p if os.path.isdir(p) else os.path.dirname(p))
    return list(dict.fromkeys(out))[:40]


class _Strip:
    """The strip while it is filled: ``show(reel)`` with the reel so far makes the pictures of its new clips beside the
    choosing, and *post* hears the parts each time there is more to see.  A clip comes with its picture."""

    def __init__(self, post):
        self.post, self.reel, self.pics, self.folder = post, None, {}, ""
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="reel-pic")

    def show(self, reel):
        with self.lock:
            self.reel, self.folder = reel, reel.scratch
            for c in reel.clips:
                if c.rel not in self.pics:
                    self.pics[c.rel] = None             # being made
                    self.pool.submit(self._picture, c, os.path.join(self.folder, "strip%d.jpg" % len(self.pics)))
            self.post(self.parts())

    def _picture(self, clip, out):
        from ..core import share_reel
        try:
            made = share_reel.still(clip, out)
        except Exception:                               # noqa: BLE001 - the strip shows the clip without a picture
            log.exception("picture of %s", clip.rel)
            made = False
        with self.lock:
            self.pics[clip.rel] = out if made else ""
            self.post(self.parts())

    def parts(self):
        from ..core import share_reel
        return [dict(p, pic=self.pics.get(p["key"]) or "") for p in share_reel.parts(self.reel)
                if self.pics.get(p["key"], "") is not None]


class ReelMixin:
    """Mixed into the ``shellx`` service beside ProjectsMixin (its ``_start_job``)."""

    _reel_run = 0           # one for each window and each choice: what an older one started is not shown in a newer one
    _reel_window = None
    _reel_plan = None       # the core's Reel while the strip is filled, all its clips in it

    @rpc
    def reel_open(self):
        """What the window starts with: the project's name, and the card its original clips can come from."""
        from ..core import share_reel
        folder, mfr = self._active_folder() or "", self.mfr
        if not os.path.isdir(folder) or not share_reel.offered(mfr):
            return False
        self._reel_drop()
        window = self._reel_window = object()
        self.set(reel={"project": folder, "title": os.path.basename(os.path.normpath(folder)), "card": "",
                       "cards": False, "finding": True, "step": "", "strip": [], "out": [], "full": share_reel.TOTAL})
        settings = self._settings()

        def find():
            card = None
            try:
                card = mfr.find_stock_card(folder, _folders(settings, mfr.key))
            except Exception:                           # noqa: BLE001 - the card can still be picked by hand
                log.exception("stock card of %s", folder)
                card = ""
            self.ctx.loop.post(landed, card)

        def landed(card):
            st = self.get("reel")
            if st and window is self._reel_window:
                self.set(reel=dict(st, cards=card is not None, card=st["card"] or card or "", finding=False))

        threading.Thread(target=find, name="reel-card", daemon=True).start()
        return True

    @rpc
    def reel_browse(self):
        st = self.get("reel")
        if not st:
            return False
        path = compat.filedialog.askopenfilename(
            title="Original clips from", initialdir=os.path.dirname(st["card"]) if st["card"] else None,
            filetypes=[("Card image", "*.raw *.img"), ("All files", "*.*")])
        return self.reel_card(path) if path else False

    @rpc
    def reel_card(self, path):
        st = self.get("reel")
        if not st or st["step"] in ("choose", "draw"):
            return False
        path = (path or "").strip().strip('"')
        path = os.path.normpath(path) if path else ""
        if path != st["card"]:                          # the clips would be shown beside others
            self._reel_drop()
            st = dict(st, step="", strip=[], out=[])
        self.set(reel=dict(st, card=path))
        return True

    def _reel_drop(self):
        """Forget the choice, and delete the clips read off the card for it."""
        self._reel_run += 1
        plan, self._reel_plan = self._reel_plan, None
        if plan is not None:
            plan.close()

    @rpc
    def reel_choose(self, title):
        """Choose clips: fills the strip while it goes."""
        from ..core import share_reel
        st = self.get("reel")
        if not st or st["finding"] or st["step"] in ("choose", "draw") or self.get("job"):
            return False
        project, mfr, card = st["project"], self.mfr, st["card"]
        if card and not os.path.isfile(card):
            compat.messagebox.showwarning(TITLE, "This card image is not there any more:\n%s" % card)
            return False
        if card:
            settings = self._settings()
            kept = settings.get(SETTING)
            settings[SETTING] = dict(kept if isinstance(kept, dict) else {}, **{mfr.key: card})
            save = getattr(self.app, "_save_settings", None)
            if save is not None:
                save()
        self._flush_tabs()                              # picks made a moment ago are in the project's file
        self._reel_drop()
        run = self._reel_run
        self.set(reel=dict(st, step="choose", strip=[], out=[]))

        def mine():
            st = self.get("reel")
            return st if st and run == self._reel_run else None

        def filled(strip):
            st = mine()
            if st and st["step"] == "choose":
                self.set(reel=dict(st, strip=strip))

        def work(progress, cancel):
            strip, reel = _Strip(lambda parts: self.ctx.loop.post(filled, parts)), None
            try:
                reel = share_reel.plan(project, mfr, title, card, cancel=cancel, chosen=strip.show,
                                       progress=lambda f, text: progress(f, 1, text))
                strip.show(reel)
                strip.pool.shutdown()                   # every picture is made
                return reel, strip.parts()
            except share_reel.Cancelled:
                return None
            finally:
                strip.pool.shutdown(cancel_futures=True)
                if reel is None and strip.folder:       # a picture still being made can hold it open when plan deletes it
                    shutil.rmtree(strip.folder, ignore_errors=True)

        def done(got, error):
            st = mine()
            if st is None:                              # the window was closed meanwhile
                if got:
                    got[0].close()
                return
            if got:
                self._reel_plan = got[0]
                self.set(reel=dict(st, step="ready", strip=got[1]))
                return
            self.set(reel=dict(st, step="", strip=[]))
            if error is not None:
                compat.messagebox.showerror(TITLE, "The video could not be made:\n%s" % error)

        self._start_job(TITLE, "Choosing clips...", work, done, reel="choose")
        return True

    @rpc
    def reel_leave_out(self, rel):
        """Take a clip off the strip.  The last one stays."""
        st = self.get("reel")
        if not st or st["step"] != "ready":
            return False
        left = [p["key"] for p in st["strip"] if p["kind"] == "clip" and p["key"] not in st["out"]]
        if rel not in left or len(left) < 2:
            return False
        self.set(reel=dict(st, out=st["out"] + [rel]))
        return True

    @rpc
    def reel_put_back(self):
        st = self.get("reel")
        if not st or st["step"] != "ready":
            return False
        self.set(reel=dict(st, out=[]))
        return True

    @rpc
    def reel_make(self, title):
        """Make video: ask where to, then draw what is on the strip."""
        from ..core import share_reel
        st, plan = self.get("reel"), self._reel_plan
        if not st or plan is None or st["step"] != "ready" or self.get("job"):
            return False
        project, run = st["project"], self._reel_run
        title = " ".join((title or "").split())[:120] or os.path.basename(project)
        name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title).split()).strip(" .") or "Share"
        path = compat.filedialog.asksaveasfilename(
            title="Save the video", defaultextension=".mp4", initialdir=os.path.dirname(os.path.normpath(project)),
            initialfile="%s reel.mp4" % name, filetypes=[("MP4 video", "*.mp4")])
        st = self.get("reel")
        if not path or not st or run != self._reel_run or st["step"] != "ready" or self.get("job"):
            return False
        reel = share_reel.without(plan, st["out"], title)
        self._reel_plan = None                          # the drawing's until it ends, whatever becomes of the window
        self.set(reel=dict(st, step="draw"))

        def work(progress, cancel):
            try:
                return share_reel.render(reel, path, cancel=cancel, progress=lambda f, text: progress(f, 1, text))
            except share_reel.Cancelled:
                return None

        def done(drawn, error):
            st = self.get("reel")
            if st and run == self._reel_run:            # another version can be made of the same clips
                self._reel_plan = plan
                self.set(reel=dict(st, step="ready"))
            else:
                plan.close()
            if error is not None:
                compat.messagebox.showerror(TITLE, "The video could not be made:\n%s" % error)
                return
            if drawn is None:
                return
            self.window.append_log("Made the share reel: %s" % path, "success")
            alone = ""
            if reel.no_original:
                alone = "\n\n%d of its %d clips are shown without the original, which was not found." % (
                    reel.no_original, len(reel.clips))
            if compat.messagebox.askyesno(TITLE, "The video is saved:\n%s%s\n\nOpen it now?" % (path, alone)):
                open_in_default_app_or_warn(path)

        self._start_job(TITLE, "Making the video...", work, done, reel="draw")
        return True

    @rpc
    def reel_close(self):
        """The window went.  A choice being made stops; a drawing goes on behind the job window."""
        job = self.get("job")
        if job and job.get("reel") == "choose":
            self.job_cancel(job["id"])
        self._reel_drop()
        self._reel_window = None
        self.set(reel=None)
        return True
