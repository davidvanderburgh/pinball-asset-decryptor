"""The Retheme map tab (PAD-2288): how much of the game a project has replaced, and what is left.

David: "A retheme is thousands of assets, and nothing says how far along it is."  The counting is
:mod:`pinball_decryptor.core.retheme_map` (every maker); this tab reads the project off the UI thread each time it
comes on screen, keeps the last numbers up meanwhile, and opens the list behind a number on the tab its assets are on
(:mod:`..list_pick`).  The marks are set on those tabs' rows; a change of one is counted here at once.
"""
import logging
import os
import threading
import time

from ...core import asset_marks, retheme_map as RM, share_reel
from .base import TabService, rpc

log = logging.getLogger(__name__)

#: a number's words in the name of the list it opens
WHAT_WORDS = {RM.TOTAL: "All", RM.REPLACED: "Replaced", RM.LEFT: "Left to do", RM.CHECKED: "Checked",
              RM.NEEDS: "Needs work", RM.UNUSED: "Never used"}
#: the kind -> the kind of file asset_origin answers for
_ORIGIN_OF = {"audio": "audio", "video": "video", "images": "images", "text": "text"}
_EMPTY = {"all": None, "kinds": [], "modes": [], "blind": [], "mode_note": "", "reel": False}


def _same(a, b):
    return os.path.normcase(os.path.normpath(a or ".")) == os.path.normcase(os.path.normpath(b or "."))


class RethemeService(TabService):
    ns = "retheme"
    key = "Retheme Map"
    label = "Retheme map"

    def __init__(self, window):
        super().__init__(window)
        self._data = None               # gather()'s answer
        self._dir = ""                  # the project it is of
        self._run = 0                   # the reading under way; a newer one stops the older
        self.set(project="", busy=False, pct=0, error="", counting=None, **_EMPTY)

    # -- the project ---------------------------------------------------------------------------------------------------
    def _project(self):
        return (self.window.write_assets_var.get() or "").strip()

    def _on_screen(self):
        return self.store.get("shell", "tab") == self.ns

    def on_show(self):
        self._read()

    def on_hide(self):
        self._stop()

    def on_project(self, folder):
        self._forget()
        if self._on_screen():
            self._read()

    def on_manufacturer(self, mfr):
        self._forget()
        if self._on_screen():
            self._read()

    def _stop(self):
        self._run += 1
        self.set(busy=False, pct=0)

    def _forget(self):
        self._stop()
        self._data, self._dir = None, ""
        self.set(project="", error="", **_EMPTY)

    # -- reading it ----------------------------------------------------------------------------------------------------
    @rpc
    def refresh(self):
        self._read()

    def _read(self):
        folder, mfr = self._project(), self.mfr
        if not _same(folder, self._dir):
            self._forget()
        self._run += 1
        run = self._run
        if not folder or mfr is None or not os.path.isdir(folder):
            self.set(busy=False)
            return
        # what the page can show before the numbers are there (PAD-2582)
        self.set(busy=True, pct=0, error="", counting={
            "kinds": [RM.LABELS[k] for k in RM.kinds_of(mfr)], "modes": RM.tells_modes(mfr),
            "reel": share_reel.offered(mfr)})
        said = [0.0]

        def progress(done, total):
            now = time.monotonic()
            if total and now - said[0] > 0.2:
                said[0] = now
                self.ctx.loop.post(self._progress, run, int(100 * done / total))

        def work():
            data, error = None, ""
            try:
                data = RM.gather(folder, mfr, cancel=lambda: self._run != run, progress=progress)
            except RM.Cancelled:
                return
            except Exception as e:                      # noqa: BLE001
                log.exception("retheme map: %s", folder)
                error = "The project could not be read: %s" % e
            self.ctx.loop.post(self._landed, run, folder, data, error)

        threading.Thread(target=work, daemon=True, name="retheme-map").start()

    def _progress(self, run, pct):
        if run == self._run:
            self.set(pct=pct)

    def _landed(self, run, folder, data, error):
        if run != self._run:
            return
        self.set(busy=False, pct=0, error=error)
        if data is None:
            return
        self._data, self._dir = data, folder
        # a mark set while the project was being read
        self._data["assets"] = RM.with_marks(data["assets"], asset_marks.load(folder))
        self._publish()

    def _publish(self):
        d = self._data
        s = RM.summary(d["assets"], d["labels"])
        known = {_ORIGIN_OF.get(k, k) for k in d["known"]}
        # the kinds whose files the card's own changes could not be told for: only this project's are counted
        blind = [] if d["official"] else [k["label"] for k in s["kinds"] if RM.TAB_OF[k["kind"]] not in known]
        self.set(project=self._dir, all=s["all"], kinds=s["kinds"], modes=s["modes"], blind=blind,
                 mode_note=d["mode_note"], reel=share_reel.offered(self.mfr))

    def marks_changed(self):
        """A mark was set on one of the lists: count again, nothing read but the marks."""
        if self._data is None:
            return
        self._data["assets"] = RM.with_marks(self._data["assets"], asset_marks.load(self._dir))
        self._publish()

    # -- a number opens its list ---------------------------------------------------------------------------------------
    @rpc
    def open(self, kind, what, mode=None):
        """List the assets a number counted, on the tab they are on."""
        if self._data is None or kind not in RM.TAB_OF or what not in WHAT_WORDS:
            return False
        keys = RM.pick(self._data["assets"], what, kind, mode)
        if not keys:
            return False
        words = [RM.LABELS[kind], WHAT_WORDS[what]]
        if mode is not None:
            words.append(self._data["labels"].get(mode, mode) if mode else "Mode not known")
        return self.window.service(RM.TAB_OF[kind]).show_pick(" · ".join(words), keys, self._dir)


TAB = RethemeService
