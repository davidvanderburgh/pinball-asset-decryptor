"""PAD-2348: the Emulate tab's start, shown as steps.

A mixin for a tab service.  The steps are ``core/boot_steps.py``'s, moved by
the tab with what its rig says; this publishes them (``boot`` in the tab's
namespace, drawn by ``static/js/core/bootsteps.js``) and gives the footer the
same row.  A tab gives :attr:`BOOT_PHASES`, its footer row otherwise.
"""

import logging
import time

log = logging.getLogger(__name__)


class BootShowMixin:
    #: how often the rig is asked while a start is under way, on show
    POLL_BOOT_MS = 700
    #: a start still under way after this long is asked at the normal pace
    BOOT_LONG_S = 300
    BOOT_PHASES = ()

    _boot = None
    _boot_serial = 0
    _boot_t0 = 0.0

    # -- the start itself ----------------------------------------------------
    def _boot_begin(self, make):
        """A new start: *make* is given its number and returns the steps."""
        self._boot_serial += 1
        self._boot = make(self._boot_serial)
        self._boot_t0 = time.monotonic()
        self._boot_paint()

    def _boot_clear(self):
        if self._boot is None:
            return
        self._boot = None
        self.set(boot=None)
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
        if self._boot_under_way() and self._boot.POLLED and self._tab_visible() \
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
        info = getattr(self, "_last_info", None) or {}
        return b is not None and not b.failed and (
            not b.done or info.get("state", "attract") in ("attract", "running")
            or not b.new_game(info))

    def _boot_phases(self):
        if self._tab_visible():          # the footer row is every tab's
            self._show_phases()

    def _show_phases(self):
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
        kind = "run" if b.done else "copy" if b.ahead else "boot"
        try:
            self.window.set_emulate_progress(kind, b.pct, b.words, tab=self.key,
                                             index=len(b.steps) if b.done else b.index)
        except Exception:                                # noqa: BLE001
            log.exception("set_emulate_progress")
        return True


__all__ = ["BootShowMixin"]
