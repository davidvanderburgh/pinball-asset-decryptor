"""PAD-2348: a Stern start, read as steps for ``core/boot_steps.py``.  Each era
has its own rig, so its own reader: :class:`Spike2Boot`, and (PAD-2414)
:class:`Spike3Boot` and :class:`Spike1Boot`.

Spike 2 has two sources, because neither is enough alone:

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

from ...core.boot_steps import COPY, SETUP, START, UNPACK, Boot, LineBoot, Step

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
    return mfr.current_era in ("spike2", "spike3", "spike1")  # parity: the eras with an emulator, each has its own reader below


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


MENU = Step("menu", "Boot menu", "At the boot menu: pick a game in its window.", 50)
GUIDED = Step("guided", "Guided Setup", "Guided Setup is waiting for you.", 97)
FROM_STATE = "From the save state"

#: s3prog.py's two percents for Guided Setup: being cleared, waiting for the user
_GUIDED_PCTS = (97, 98)


class Spike3Boot(Boot):
    """A Spike 3 start.  ``s3launch.sh`` says the work ahead of it and
    ``s3prog.py`` how the boot goes, so the lines are enough; ``status.sh`` is
    the Spike 2 rig's and knows nothing of this game."""

    POLLED = False

    def __init__(self, serial=0):
        super().__init__(serial)
        self.why = ""                   # why the run ended, once it has said
        self._state = self._menu = False

    def new_game(self, info):
        return False

    def status(self, info, stuck=""):
        return False

    def line(self, text, words="", pct=None):
        """One line the run printed; *words* and *pct* are the tab's own for a
        line that says how far the card copy is."""
        was = self.page(), self.pct
        self._line(text, words, pct)
        return (self.page(), self.pct) != was

    def _line(self, text, words, pct):
        launch = re.match(r"s3launch: (.*)", text)
        if launch:
            self._launch(launch.group(1), words, pct)
            return
        m = re.match(r"\[s3run\] progress (\w+) (\d+) (.*)", text)
        if m:
            self._progress(m.group(1), int(m.group(2)), m.group(3))
        elif text.startswith("[s3run] multi-boot card: the menu runs first"):
            self._menu = True
            self.plan(FULL, [MENU, BOOT, NODES])
        elif text.startswith("[s3run] Starting from the saved boot"):
            self.plan(FROM_SAVED, [SAVED])          # PAD-2381, s3warm.py
        elif text.startswith("[s3run] Booting: ") and self.kind == FROM_SAVED:
            self.plan(FULL, [BOOT, NODES])          # that boot would not load
        elif text.startswith("[s3run] the game is back from the save state"):
            self.ready()
        elif text.startswith("[s3run] the load failed, so this run is over"):
            self.why = "The save state could not be loaded%s" % text[44:]
        else:
            m = re.match(r"\[s3run\]   (\d+) = (DISPATCH TIMEOUT|FATAL ERROR)", text)
            if m:
                self.why = "The game stopped during its boot (%s)." % m.group(2).lower()

    def _launch(self, text, words, pct):
        if text.startswith("failed - "):
            self.why = "The game did not start: %s." % text[9:].rstrip(".")
        elif text.startswith("decrypting the card") or "[s3store] progress" in text:
            self.before(COPY, words or "Preparing the card (only once)…", pct)
        elif text.startswith(("installing ", "building ")):
            self.before(SETUP)
        elif text.startswith("unpacking save state"):
            self._state = True
            self.before_over()
            self.go(START, "Unpacking the save state…")
        elif text.startswith("starting slot"):
            self.before_over()
            if self._state:
                self.plan(FROM_STATE, [Step("saved", "Save state", "Loading the save state…", 70)])
            else:
                self.plan(FULL, [BOOT, NODES])

    def _progress(self, kind, pct, words):
        if kind == "run":
            self.ready()
        elif self._state:
            pass                        # the load is one step
        elif kind == "boot":
            if not self._menu:          # no board answers while the menu waits
                self.go("boot", words, pct)
        elif pct in _GUIDED_PCTS:
            if GUIDED not in self.steps:
                self.steps.insert(-1, GUIDED)
            self.go("guided", words, pct)
        else:
            self.go("nodes", words, pct)


class Spike1Boot(LineBoot):
    """A Spike 1 start: ``start.sh``'s lines, then ``status.sh``, because the
    script says READY seconds after the launch, with the game still booting."""

    MIDDLE = (BOOT, NODES)
    RULES = ((r"Setup: ", SETUP, "Building the emulator (only once, a few minutes)…"),
             (r"Extracting the game", UNPACK, "Extracting the game from the card (only once)…"),
             (r"Using the cached extraction", START, ""),
             (r"Game starting under the emulator", "boot", ""))
    WAITS = True

    def up(self, info):
        return (info.get("game_procs") or "0") != "0"

    def status(self, info):
        if self.ended(self.up(info)):
            return
        if info.get("nodes_registered") == "1":
            self.ready()
        elif (info.get("dmd_frames") or "0") != "0":
            self.go("nodes")            # its picture is up, the boards are not yet
        else:
            self.go("boot")
