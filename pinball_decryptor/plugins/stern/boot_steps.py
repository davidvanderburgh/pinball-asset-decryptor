"""PAD-2348: a Stern Spike 2 start, read as steps for ``core/boot_steps.py``.

Two sources, because neither is enough alone:

* what the run prints.  ``warmstart.py`` says within half a second of the game
  process whether this is a full boot or the saved one (PAD-2281);
* ``status.sh``, asked over and over: booting, techalerts, attract.

A saved boot BEGINS as a full one: the game is started, dropped, and the saved
one loaded in its place.  So the status says booting, node boards, nothing at
all and then attract, while what happens is one thing, the load.  Its status is
therefore only read for the end.
"""

import re
import time

from ...core.boot_steps import Boot, Step

BOOT = Step("boot", "Boot", "Booting the game…", 55)
NODES = Step("nodes", "Node boards", "Bringing up node boards…", 80)
ALERTS = Step("alerts", "Tech Alerts", "Passing Tech Alerts…", 95)
SAVED = Step("saved", "Saved boot", "Loading the saved boot…", 70)

FULL = "Full boot"
FROM_SAVED = "From the saved boot"

_SAVED_RE = re.compile(r"^\[watch\] Starting from the saved boot\b")
_FULL_RE = re.compile(r"^\[watch\] Booting: ")
_KEPT_RE = re.compile(r"^\[watch\] Restart game: .*left running")

#: bootprog.py: the Service Back press that leaves Tech Alerts has been made
PCT_PRESSED = 95
#: ...and the boards have answered, for a run nobody presses it on
PCT_PROBED = 92


def offered(mfr):
    """Does *mfr*'s Emulate tab show its start as steps?"""
    return mfr.key == "stern" and mfr.current_era == "spike2"  # parity: PAD-2348 shipped here first, the others need a reader of their own rig


class Spike2Boot(Boot):
    """*restart*: a Restart game is about to end the game that is up, and what
    the status says about that one is not about this start."""

    def __init__(self, serial=0, restart=False, clock=time.monotonic):
        super().__init__(serial)
        self.restart, self._clock, self._t0 = restart, clock, clock()

    def line(self, text):
        """One line the run printed.  True when it changed what is shown."""
        was = self.page()
        if _SAVED_RE.match(text):
            self.plan(FROM_SAVED, [SAVED])
        elif _FULL_RE.match(text):
            self.plan(FULL, [BOOT, NODES, ALERTS])
        elif _KEPT_RE.match(text):
            self.restart = False
            self.ready()
        return self.page() != was

    def new_game(self, info):
        """Is *info* about the game of this start?"""
        if info.get("running") != "1":
            return False
        if not self.restart:
            return True
        try:                            # older than the restart: the old one
            return float(info["game_age"]) < self._clock() - self._t0
        except (KeyError, ValueError):  # gone while it was asked about
            return False

    def status(self, info, stuck=""):
        """``status.sh``'s answer; *stuck* is the tab's own word when the rig
        says it will get no further.  True when it changed what is shown."""
        was, was_pct = self.page(), self.pct
        if self.new_game(info):
            self._status(info, stuck)
        return self.page() != was or self.pct != was_pct

    def _status(self, info, stuck):
        state = info.get("state")
        if state in ("attract", "running"):
            self.ready()
            return
        if self.kind == FROM_SAVED or state not in ("booting", "techalerts"):
            return
        if not self.kind:               # saved boots are off for this run
            self.plan(FULL, [BOOT, NODES, ALERTS])
        if stuck:
            self.stop_at(stuck, "alerts")
            return
        try:
            pct = int(info.get("boot_pct", ""))
        except ValueError:
            pct = None
        if state == "booting":
            self.go("boot", "", pct)
        elif pct is not None and pct >= PCT_PRESSED:
            self.go("alerts", "", pct)
        elif (pct or 0) >= PCT_PROBED and info.get("auto") == "0":
            self.go("alerts", "At Tech Alerts: press a switch in the game window to carry on.", pct)
        else:
            self.go("nodes", info.get("boot_words", ""), pct)
