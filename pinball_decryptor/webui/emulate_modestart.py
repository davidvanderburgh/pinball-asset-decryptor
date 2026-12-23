"""The Emulate tab's Start a mode card (PAD-1988).

Pick one of the game's own modes and start it in the running emulator at once, without playing up
to it: to see and hear what a project's replaced clips and sounds do in that mode.

The list is the card's build's (``plugins/stern/game_mode_start.py`` reads the port), worked out
off the loop each time the card field changes. Start writes the request through ``modes/tryit.sh
startmode`` and reads the runtime's answer back from mode.log (``tryit.sh modelog``). When no game
is in play the runtime holds the request and says so; the card then puts a game in play (``tryit.sh
game``: a coin, Start, the ball plunged) and the mode starts with the ball.

Every Emulate tab run arms it (``modes/soundlog.sh`` writes ``/dump/startmode.on``), a stock card
included: the sound log's stage puts the runtime in the game for it.

State: the ``gms`` key of the tab's namespace, one dict (None: nothing to show).
"""
import re
import threading
import time

from ..plugins.stern import game_mode_start as GMS
from .tabs.base import rpc

# PAD-2289: what tryit.sh says while the rig saves its boot or loads a saved one, and the longest to wait for that
BUSY = "@@busy"
BUSY_S = 420.0

#: how long Start waits for the runtime's first answer, and for a game to be put in play
FIRST_ANSWER_S = 6.0
GAME_ANSWER_S = 45.0

#: what the card says, by state
TEXT_IDLE = "Pick a mode, then press Start mode while the emulator runs."
TEXT_NOT_RUNNING = "Start the emulator first, then press Start mode."
TEXT_NO_PORT = "This game version has no mode list, so its modes cannot be started from here."
TEXT_NO_MODES = "This game version names none of its modes, so they cannot be started from here."
TEXT_READING = "Reading the card's modes…"
TEXT_NOT_SPIKE2 = "Only for Spike 2 cards."


class EmulateModeStartMixin:
    """Mixed into the Emulate tab service (tabs/emulate.py)."""

    def _gms_init(self):
        self._gms_token = 0
        self._gms_modes = []
        self._gms_sel = ""
        self._gms_busy = False
        self._gms_text = ""
        self._gms_paint(show=False)

    # -- the list -----------------------------------------------------
    def _gms_kick(self):
        """The card changed: read its build's modes off the loop."""
        self._gms_token += 1
        token = self._gms_token
        card = self._card()
        if not card:
            self._gms_modes, self._gms_text = [], ""
            self._gms_paint(show=False)
            return
        self._gms_text = TEXT_READING
        self._gms_paint()

        def run():
            from ..plugins.stern import mode_runtime as MR
            from ..plugins.stern import mode_tryit as MT
            try:
                game_dir, version, _part = MT.card_title(card)
                port = MR.port_file(game_dir, version)
            except Exception:                            # noqa: BLE001
                self._post(self._gms_apply, token, None, "")
                return
            if not port:
                self._post(self._gms_apply, token, [], TEXT_NO_PORT)
                return
            found = GMS.modes_for_port(port)
            self._post(self._gms_apply, token, found, "" if found else TEXT_NO_MODES)

        self._thread(run)

    def _gms_apply(self, token, found, text):
        if token != self._gms_token:
            return
        if found is None:                 # not a Spike 2 card this tab can read: no card at all
            self._gms_modes, self._gms_text = [], ""
            self._gms_paint(show=False)
            return
        self._gms_modes = found
        values = [m["value"] for m in found]
        if self._gms_sel not in values:
            self._gms_sel = values[0] if values else ""
        self._gms_text = text or TEXT_IDLE
        self._gms_paint()

    def _gms_paint(self, show=True):
        if not show:
            self.set(gms=None)
            return
        self.set(gms={
            "modes": [{"value": m["value"], "label": m["label"]} for m in self._gms_modes],
            "sel": self._gms_sel,
            "text": self._gms_text,
            "busy": self._gms_busy,
            "running": bool(getattr(self, "_last_up", False)),
        })

    def _gms_running_changed(self):
        """The run went up or down: the button follows."""
        if self.get("gms") is not None:
            self._gms_paint()

    # -- the clicks ---------------------------------------------------
    @rpc
    def gms_pick(self, value):
        """Pick a mode, by its value (``"rule 7"``) or its label (``"Planet X Multiball"``)."""
        value = str(value or "")
        for m in self._gms_modes:
            if value in (m["value"], m["label"]):
                self._gms_sel = m["value"]
                break
        self._gms_paint()
        return self._gms_sel

    @rpc
    def gms_start(self):
        """Start the picked mode in the running game."""
        mode = next((m for m in self._gms_modes if m["value"] == self._gms_sel), None)
        if mode is None or self._gms_busy:
            return False
        if not getattr(self, "_last_up", False):
            self._gms_say(TEXT_NOT_RUNNING)
            return False
        self._gms_busy = True
        self._gms_say("Starting %s…" % mode["label"])
        threading.Thread(target=self._gms_work, args=(mode,), daemon=True, name="emulate-startmode").start()
        return True

    def _gms_say(self, text):
        self._gms_text = text
        self._gms_paint()

    def _gms_tryit(self, *args, timeout=60):
        """``(ok, output)`` of one ``modes/tryit.sh`` command on the rig."""
        try:
            r = self._run(self._cmd("modes/tryit.sh", *args), capture_output=True, text=True, timeout=timeout)
        except Exception as exc:                         # noqa: BLE001
            return False, str(exc)
        return r.returncode == 0, ((r.stdout or "") + (r.stderr or "")).strip()

    def _gms_answer(self, since, wait_s, want=("started", "refused", "waiting")):
        """Poll mode.log from byte *since* until the runtime answers: ``(state, line)``."""
        end = time.monotonic() + wait_s
        while True:
            ok, out = self._gms_tryit("modelog", str(since), timeout=30)
            if ok:
                state, line = GMS.outcome(GMS.answers(out))
                if state in want:
                    return state, line
            if time.monotonic() >= end:
                return "", ""
            time.sleep(0.7)

    def _gms_work(self, mode):
        label = mode["label"]
        try:
            end = time.monotonic() + BUSY_S
            while True:
                ok, out = self._gms_tryit("startmode", mode["route"], str(mode["n"]))
                if BUSY not in out or time.monotonic() > end or not (self._last_up or self._launched()):
                    break
                self._post(self._gms_say, "Waiting for the game to start up…")
                time.sleep(2.0)
            if not ok:
                self._log("[emulate] Start a mode: could not reach the emulator: %s" % out[-300:])
                self._post(self._gms_say, "Could not reach the emulator: %s" % (out.splitlines() or [""])[-1])
                return
            m = re.search(r"@@modelog (\d+)", out)
            since = int(m.group(1)) if m else 0
            self._log("[emulate] Start a mode: asked the game to start %s (%s)" % (label, mode["value"]))
            state, line = self._gms_answer(since, FIRST_ANSWER_S)
            if state == "waiting":
                self._log("[emulate] Start a mode: no game in play, so one is put in play first")
                self._post(self._gms_say, "No game in play: putting one in play first…")
                ok, out = self._gms_tryit("game", timeout=120)
                if not ok:
                    self._log("[emulate] Start a mode: a game could not be put in play: %s" % out[-300:])
                state, line = self._gms_answer(since, GAME_ANSWER_S, want=("started", "refused"))
            if line:
                self._log("[emulate] %s" % line)
            if state == "started":
                self._post(self._gms_say, "%s started." % label)
            elif state == "refused":
                why = line.split(" not started - ", 1)[-1] if " not started - " in line else line
                self._post(self._gms_say, "%s did not start: %s." % (label, why.rstrip(".")))
            else:
                self._post(self._gms_say,
                           "The game did not answer. Restart the emulator (the mode starter is put in at Start) "
                           "and try again.")
        finally:
            self._gms_busy = False
            self._post(self._gms_paint)
