"""PAD-2348: the Emulate tab's start, shown: the steps and the game's screen.

A mixin for a tab service.  The steps are ``core/boot_steps.py``'s, moved by
the tab with what its rig says; this publishes them (``boot`` in the tab's
namespace, drawn by ``static/js/core/bootsteps.js``), gives the footer the same
row, and fetches the game's screen now and then (``boot_pic``).

A tab gives :meth:`_boot_shot_cmd` (a command that writes a PNG of the game's
screen to standard output) and :attr:`BOOT_PHASES` (its footer row otherwise).
"""

import base64
import io
import logging
import subprocess
import time

log = logging.getLogger(__name__)

#: a picture this wide is sharp in the panel and small on the wire
PIC_WIDTH = 640
#: a frame whose lightest and darkest grey are closer than this shows nothing
BLANK_SPREAD = 24


def screen_jpeg(png):
    """The page's picture of a screen, or None for a frame with nothing on it
    (the renderer answers before the game has drawn)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGB")
    im.thumbnail((PIC_WIDTH, PIC_WIDTH))
    low, high = im.convert("L").getextrema()
    if high - low <= BLANK_SPREAD:
        return None
    out = io.BytesIO()
    im.save(out, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


class BootShowMixin:
    #: how often the rig is asked while a start is under way, on show
    POLL_BOOT_MS = 700
    #: a start still under way after this long is asked at the normal pace
    BOOT_LONG_S = 300
    #: seconds between two pictures: while it boots, and once it runs
    BOOT_PIC_S, READY_PIC_S = 0.6, 5.0
    #: the renderer gave no answer this many times running: no more pictures
    BOOT_PIC_TRIES = 6
    BOOT_PHASES = ()

    _boot = None
    _boot_serial = 0
    _boot_t0 = 0.0
    _boot_pic_busy = False
    _boot_pic_at = 0.0
    _boot_pic_misses = 0

    # -- the start itself ----------------------------------------------------
    def _boot_begin(self, make):
        """A new start: *make* is given its number and returns the steps."""
        self._boot_serial += 1
        self._boot = make(self._boot_serial)
        self._boot_t0 = time.monotonic()
        self._boot_pic_at, self._boot_pic_misses = 0.0, 0
        self.set(boot_pic="")
        self._boot_paint()

    def _boot_clear(self):
        if self._boot is None:
            return
        self._boot = None
        self.set(boot=None, boot_pic="")
        self._boot_phases()

    def _boot_fail(self, words):
        """The start ended before the game ran."""
        if self._boot is not None and self._boot.under_way:
            self._boot.stop_at(words)
            self._boot_paint()

    def _boot_under_way(self):
        return self._boot is not None and self._boot.under_way

    def _boot_poll_ms(self):
        """The poll's pace while a start is on show, or None for the usual."""
        if self._boot_under_way() and self._tab_visible() \
                and time.monotonic() - self._boot_t0 < self.BOOT_LONG_S:
            return self.POLL_BOOT_MS
        return None

    # -- on the page ----------------------------------------------------------
    def _boot_paint(self):
        self.set(boot=self._boot.page())
        self._boot_phases()
        if not self._boot_footer():
            self._paint_footer()

    def _boot_in_footer(self):
        """A start that stopped, or a game that left its attract mode for Tech
        Alerts later on, is the tab's own footer's to say."""
        b = self._boot
        state = (self._last_info or {}).get("state", "attract")
        return b is not None and not b.failed and (
            not b.done or state in ("attract", "running") or not b.new_game(self._last_info))

    def _boot_phases(self):
        """The footer's row: this start's own steps, or the tab's."""
        b = self._boot if self._boot_in_footer() else None
        try:
            self.window.set_emulate_phases([s.label for s in b.steps] if b else self.BOOT_PHASES)
        except Exception:                                # noqa: BLE001
            log.exception("set_emulate_phases")

    def _boot_footer(self):
        """The footer says what the panel says.  False with no start to show."""
        b = self._boot
        if not self._boot_in_footer():
            return False
        kind = "run" if b.done else "copy" if b.key in ("edits", "copy") else "boot"
        try:
            self.window.set_emulate_progress(kind, b.pct, b.words, tab=self.key,
                                             index=len(b.steps) if b.done else b.index)
        except Exception:                                # noqa: BLE001
            log.exception("set_emulate_progress")
        return True

    # -- the game's own screen ------------------------------------------------
    def _boot_shot_cmd(self):
        raise NotImplementedError

    def _boot_wants_pic(self, info):
        """Is what the game shows now worth a look?  Not the screen of a game
        that is about to be replaced, and not for a tab nobody sees."""
        b = self._boot
        return b is not None and not b.failed and b.new_game(info) \
            and (b.done or b.key not in ("start", "saved", "edits", "copy"))

    def _boot_picture(self, info):
        """After a poll: fetch the screen on a thread of its own, one at a
        time, so a renderer that is slow to answer holds up nothing."""
        if self._boot_pic_busy or not self._boot_wants_pic(info) or not self._tab_visible() \
                or self._boot_pic_misses >= self.BOOT_PIC_TRIES:
            return
        every = self.READY_PIC_S if self._boot.done and self.get("boot_pic") else self.BOOT_PIC_S
        now = time.monotonic()
        if now - self._boot_pic_at < every:
            return
        self._boot_pic_at, self._boot_pic_busy = now, True
        serial = self._boot.serial

        def run():
            pic, answered = None, False
            try:
                out = self._run(self._boot_shot_cmd(), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=12)
                if out.returncode == 0 and out.stdout:
                    pic, answered = screen_jpeg(out.stdout), True
            except Exception as exc:                     # noqa: BLE001
                log.debug("boot picture: %s", exc)
            self._post(self._boot_pic_done, serial, pic, answered)

        self._thread(run)

    def _boot_pic_done(self, serial, pic, answered):
        self._boot_pic_busy = False
        if self._boot is None or self._boot.serial != serial:
            return
        self._boot_pic_misses = 0 if answered else self._boot_pic_misses + 1
        if pic:
            self.set(boot_pic=pic)


__all__ = ["BootShowMixin", "screen_jpeg"]
