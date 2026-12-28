"""Captions > Check the words: the screen beside the list, on which a callout's words come up as they are said. Stern's
Play options (tabs/modes.py) and every other maker's (tabs/titleopts.py) share it (PAD-2565, PAD-2578).

A tab says which callout a row is (:meth:`_cap_row`), where its project is (``project()``) and the look picked
(:meth:`_cap_picked`)."""

import os
import threading

from .tabs.base import rpc


class CaptionTimerMixin:
    #: times the words of the callouts the dialog plays, while it is open
    _cap_timer = None
    _cap_lock = threading.Lock()

    def _cap_row(self, idx):
        """``{"rel", "ms", "text"}`` of the callout on row *idx*, or None."""
        raise NotImplementedError

    def _cap_picked(self):
        """The look's choice numbers, ``{"words", "size", "place", "color", "back"}``."""
        raise NotImplementedError

    @staticmethod
    def _cap_looks():
        """PAD-2410: the choices for how the captions look, with what the picture of them needs."""
        from ..core import accessibility as AC
        return [{"key": k, "name": v["name"], "choices": [{"name": n, "data": d} for n, d in v["choices"]]}
                for k, v in AC.CAPTION_LOOK.items()]

    @rpc(loop=False)
    def caption_play(self, idx, text):
        """How the machine shows the words *text* of callout *idx* while it plays: ``{"pages", "get", "why"}``, the pages
        of :func:`captions.pages`, *get* the MB of the word timer still to download (the words show whole until then),
        *why* the callout gets no caption."""
        from ..core import accessibility as AC
        from ..core import captions
        from ..core import word_times as WT
        from ..plugins.stern.captions import pages
        was = self._cap_row(idx)
        if was is None:
            return None
        text = captions.clean(text)
        why = ("This sound has no words, so it gets no caption." if not text else
               "These are too many words for so short a sound, so it gets no caption."
               if captions.impossible(was["ms"], text) else "")
        if why:
            return {"pages": [], "get": 0, "why": why}
        get = 0 if WT.problem() else WT.download_size()
        times = [] if get or WT.problem() else self._word_timer().ask(self._cap_path(was), text)
        n = self._cap_picked()["size"]
        size = AC.CAPTION_LOOK["size"]["choices"][n][1][0]
        return {"pages": pages(text, was["ms"], times, size, big=n >= 2), "get": round(get / 1e6), "why": ""}

    def _cap_path(self, row):
        return os.path.join(self.project(), *row["rel"].split("/"))

    @rpc(loop=False)
    def caption_ahead(self, idxs):
        """The callouts in sight, timed before they are played (never downloads)."""
        from ..core import captions
        from ..core import word_times as WT
        if not self.project() or WT.problem() or WT.download_size():
            return False
        got = [r for r in map(self._cap_row, idxs or ()) if r]
        self._word_timer().later([(self._cap_path(r), captions.clean(r["text"])) for r in got])
        return True

    @rpc(loop=False)
    def caption_timer_get(self):
        """Download the word timer; ``""`` or why it could not be."""
        from ..core import word_times as WT
        self._cap_get = {"done": 0, "of": 0}
        try:
            WT.ensure(progress=lambda n, of: self._cap_get.update(done=n, of=of))
        except (WT.WordTimesError, WT.Cancelled, OSError) as e:
            return str(e) or "The download did not finish."
        finally:
            self._cap_get = None
        return ""

    @rpc(loop=False)
    def caption_timer_progress(self):
        got = getattr(self, "_cap_get", None)
        return int(100 * got["done"] / got["of"]) if got and got["of"] else 0

    @rpc(loop=False)
    def caption_close(self):
        """The dialog closed: end the helper that timed its words."""
        with self._cap_lock:
            timer, self._cap_timer = self._cap_timer, None
        if timer is not None:
            timer.close()
        return True

    def _word_timer(self):
        from ..core import word_times as WT
        with self._cap_lock:
            if self._cap_timer is None:
                self._cap_timer = WT.Ahead()
            return self._cap_timer
