"""The tip under the progress bar while a card is built or written (PAD-2347): Windows can show card images with their own
icon and offer Compact, Move and Copy on a right-click, but the switch for it sits deep in the gear menu.

``shell.card_tip`` is what the page (static/js/core/cardtip.js) shows: ``""`` nothing, ``"offer"`` the tip with its Turn on,
``"busy"`` / ``"asking"`` while Windows is being set up, ``"on"`` what a right-click now does.  It is worked out when a run
starts, so nothing appears half way through one, and it goes with the run."""

import sys
import threading

HIDE_SETTING = "card_tip_hidden"                        # the tip's x: never offered again


class CardTipMixin:
    #: one change to Windows' file associations at a time
    _card_images_lock = threading.Lock()

    def _card_tip_wanted(self):
        """Only where the gear's switch works, is off, and the user has not closed the tip."""
        if sys.platform != "win32" or self.card_images_var.get():
            return False
        if (getattr(self.app, "_settings", None) or {}).get(HIDE_SETTING, False):
            return False
        from . import open_image
        return open_image.install_dir() is not None

    def _card_tip_run(self, running):
        self.ctx.store.set("shell", card_tip="offer" if running and self._card_tip_wanted() else "")

    def _card_tip_set(self, state):
        """Move a tip that is showing on to *state*; the gear's switch does not bring one up."""
        if self.ctx.store.get("shell", "card_tip"):
            self.ctx.store.set("shell", card_tip=state)

    def _card_tip_on(self):
        if not self.card_images_var.get():
            self._toggle_card_images()
        return True

    def _card_tip_off(self):
        self._gs_store(HIDE_SETTING, True)
        self._card_tip_set("")
        return True
