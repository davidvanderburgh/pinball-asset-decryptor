"""Retheme map > Share reel: the window's half on the ``shellx`` service (a mixin of it, PAD-2342).

The choosing and drawing is :mod:`..core.share_reel`, which writes nothing into the project; the window is
``ReelDialog`` in ``static/js/shellx_reel.js``.
"""

import logging
import os
import re
import threading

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


class ReelMixin:
    """Mixed into the ``shellx`` service beside ProjectsMixin (its ``_start_job``)."""

    _reel_run = 0

    @rpc
    def reel_open(self):
        """What the window starts with: the project's name, and the card its original clips can come from."""
        from ..core import share_reel
        folder, mfr = self._active_folder() or "", self.mfr
        if not os.path.isdir(folder) or not share_reel.offered(mfr):
            return False
        self._reel_run += 1
        run = self._reel_run
        self.set(reel={"project": folder, "title": os.path.basename(os.path.normpath(folder)), "card": "",
                       "cards": False, "finding": True})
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
            if st and run == self._reel_run:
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
        if not st:
            return False
        path = (path or "").strip().strip('"')
        self.set(reel=dict(st, card=os.path.normpath(path) if path else ""))
        return True

    @rpc
    def reel_make(self, title):
        """Make video: ask where to, then draw it behind the job window."""
        from ..core import share_reel
        st = self.get("reel")
        if not st or self.get("job"):
            return False
        project, mfr, card = st["project"], self.mfr, st["card"]
        if card and not os.path.isfile(card):
            compat.messagebox.showwarning(TITLE, "This card image is not there any more:\n%s" % card)
            return False
        title = " ".join((title or "").split())[:120] or os.path.basename(project)
        name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title).split()).strip(" .") or "Share"
        path = compat.filedialog.asksaveasfilename(
            title="Save the video", defaultextension=".mp4", initialdir=os.path.dirname(os.path.normpath(project)),
            initialfile="%s reel.mp4" % name, filetypes=[("MP4 video", "*.mp4")])
        if not path:
            return False
        if card:
            settings = self._settings()
            kept = settings.get(SETTING)
            settings[SETTING] = dict(kept if isinstance(kept, dict) else {}, **{mfr.key: card})
            save = getattr(self.app, "_save_settings", None)
            if save is not None:
                save()
        self._flush_tabs()                              # picks made a moment ago are in the project's file

        def work(progress, cancel):
            try:
                return share_reel.make(project, mfr, path, title, card, cancel=cancel,
                                       progress=lambda f, text: progress(f, 1, text))
            except share_reel.Cancelled:
                return None

        def done(reel, error):
            if error is not None:
                compat.messagebox.showerror(TITLE, "The video could not be made:\n%s" % error)
                return
            if reel is None:
                return
            self.window.append_log("Made the share reel: %s" % path, "success")
            alone = ""
            if reel.no_original:
                alone = "\n\n%d of its %d clips are shown without the original, which was not found." % (
                    reel.no_original, len(reel.clips))
            if compat.messagebox.askyesno(TITLE, "The video is saved:\n%s%s\n\nOpen it now?" % (path, alone)):
                open_in_default_app_or_warn(path)

        self._start_job(TITLE, "Making the video...", work, done)
        return True

    @rpc
    def reel_close(self):
        self._reel_run += 1
        self.set(reel=None)
        return True
