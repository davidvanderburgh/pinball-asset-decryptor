"""The Emulate tab's Game controller card (PAD-2464), for every maker whose emulator has a key map.

The app reads the controller (``core/gamepad.py``), because the game's own window has the focus while
you play and a page without it is given no controller. Each press goes down the stdin of one helper that
runs beside the game for the whole run (``PAD_HELPER``) and knows that maker's switches; the helper says
back what to rumble. What each control does is one app-wide set, kept in settings.json.

A maker's tab mixes this in, calls ``_pad_init`` when it is built, ``_pad_sync`` when its run goes up or
down or the tab is shown or hidden, and ``_pad_stop`` as the app closes. It needs the Emulate tabs' own
``_popen``, ``_cmd``, ``_post``, ``_after`` and ``_last_up``.

State: the ``pad`` key of the tab's namespace, one dict (None: not for this maker).
"""
import json
import subprocess
import threading

from ..core import gamepad as GP
from .emulate_tabs import TABS, era_of
from .tabs.base import rpc

#: a helper that ended while the game still runs is started again after this
AGAIN_MS = 4000

NOTHING = "Nothing"
#: action -> what the list calls it, in the list's order
ACTIONS = (
    ("left", "Left flipper"), ("right", "Right flipper"),
    ("upleft", "Upper left flipper only"), ("upright", "Upper right flipper only"),
    ("launch", "Launch the ball"), ("start", "Start"), ("action", "Action button"), ("coin", "Insert coin"),
    ("lsling", "Left slingshot"), ("rsling", "Right slingshot"), ("pop", "Pop bumper"), ("drain", "Drain the ball"),
    ("tilt", "Tilt"), ("pause", "Pause"),
    ("select", "Service: Select"), ("plus", "Service: +"), ("minus", "Service: -"), ("back", "Service: Back"),
)
DEFAULTS = {
    "lt": "left", "lb": "left", "rt": "right", "rb": "right", "a": "launch", "x": "action", "start": "start",
    "back": "coin", "left": "lsling", "right": "rsling", "up": "pop", "down": "drain",
    "b": "", "y": "", "ls": "", "rs": "",
}

TEXT_NONE = "No controller found. Plug one in, or turn on a Bluetooth one."
TEXT_FOUND = "Start the emulator to play with it."
TEXT_WAIT = "Waiting for the game to start…"
TEXT_LIVE = "Ready to play."
TEXT_NO_RUMBLE = "Windows gives rumble to Xbox controllers only, so this one plays without it."
TEXT_STILL = "This game's emulator doesn't say when a coil fires, so nothing rumbles here."
TEXT_MAC = "Playing with a controller works on Windows and Linux, not on a Mac yet."


class GamepadCardMixin:
    #: the maker's script beside the game (tools/<rig>/)
    PAD_HELPER = "padjoy.sh"

    # -- set up and take down ------------------------------------------
    def _pad_init(self):
        self._pad_reader = None
        self._pad_proc = None           # the helper
        self._pad_live = False          # ...and it has the game's switches
        self._pad_name, self._pad_rumbles = "", False
        self._pad_held = set()
        self._pad_taps = {}             # control -> presses so far: a quick tap comes and goes between two redraws
        self._pad_said = ""
        self._pad_extra, self._pad_missing, self._pad_still = [], [], False
        self._pad_lock = threading.RLock()
        self._pad_closed = False
        self._pad_again = None
        self._pad_map = GP.Mapper(GP.clean(self._pref("gamepad_map", dict), DEFAULTS))
        self._pad_paint()

    def _pad_on(self):
        return self._pref("gamepad_on", bool) is not False

    def _pad_rumble_on(self):
        return self._pref("gamepad_rumble", bool) is not False

    def _pad_here(self):
        """Is the maker on screen this tab's own?  Every tab exists at once, and there is one controller."""
        mfr = self.mfr
        tab = TABS.get((mfr.key, era_of(mfr.key, getattr(mfr, "current_era", "")))) if mfr is not None else None
        return tab is not None and tab[0] == self.ns and GP.supports(mfr)

    def _pad_quiet(self):
        """True where no controller is read and nothing is started (tests, captures)."""
        import os
        return any(os.environ.get(k, "") not in ("", "0") for k in ("PAD_UI_NO_RIG", "PAD_UI_CAPTURE"))

    def _pad_sync(self):
        """Read the controller, and run the helper, exactly while there is something to do with them."""
        ok = self._pad_on() and self._pad_here() and GP.offered(self.mfr) and not self._pad_quiet() and not self._pad_closed
        up = bool(getattr(self, "_last_up", False))
        if ok and (up or self.shown()):
            if self._pad_reader is None:
                want = GP.clean(self._pref("gamepad_map", dict), DEFAULTS)
                if want != self._pad_map.bindings:      # changed on another maker's tab
                    self._pad_map = GP.Mapper(want)
                self._pad_reader = GP.Reader(self._pad_edge, self._pad_found)
                self._pad_reader.start()
        elif self._pad_reader is not None:
            reader, self._pad_reader = self._pad_reader, None
            reader.stop()
        # only once there is a controller: most people have none, and it is a process beside the game.  Then it
        # stays for the game: a pad that slept or came unplugged plays again the moment it is back
        if ok and up and (self._pad_name or self._pad_proc is not None):
            self._pad_connect()
        else:
            self._pad_disconnect()
        self._pad_paint()

    def _pad_stop(self):
        """The app closes: the motors stop and the switches are let go."""
        self._pad_closed = True
        reader, self._pad_reader = self._pad_reader, None
        if reader is not None:
            reader.stop()
        self._pad_disconnect()

    # -- the helper beside the game ------------------------------------
    def _pad_connect(self):
        if self._pad_proc is not None or self._pad_again is not None:
            return
        try:
            proc = self._pad_open()
        except OSError as e:
            self._pad_said = str(e)
            return
        with self._pad_lock:
            self._pad_proc = proc
        threading.Thread(target=self._pad_listen, args=(proc,), daemon=True, name="gamepad-helper").start()

    def _pad_cmd(self):
        return self._cmd(self.PAD_HELPER)

    def _pad_open(self):
        """The helper: a process, or anything with its pipes (a game that runs inside the app has one)."""
        return self._popen(self._pad_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, bufsize=0)

    def _pad_disconnect(self):
        if self._pad_again is not None:
            self.ctx.loop.after_cancel(self._pad_again)
            self._pad_again = None
        with self._pad_lock:
            proc, self._pad_proc, self._pad_live = self._pad_proc, None, False
            self._pad_map.release()
        if proc is not None:
            try:
                proc.stdin.close()          # it lets go of every switch on that
            except OSError:
                pass
            threading.Thread(target=self._pad_reap, args=(proc,), daemon=True).start()
        if self._pad_reader is not None:
            self._pad_reader.mix.clear()

    @staticmethod
    def _pad_reap(proc):
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _pad_listen(self, proc):
        """The helper's lines (its own thread)."""
        try:
            for raw in iter(proc.stdout.readline, b""):
                self._pad_line(proc, raw.decode("utf-8", "replace").strip())
        except (OSError, ValueError):
            pass
        self._post(self._pad_gone, proc)

    def _pad_line(self, proc, line):
        word, _sp, rest = line.partition(" ")
        if word in ("R", "S"):              # straight to the motors, on this thread
            reader = self._pad_reader
            if reader is None or proc is not self._pad_proc or not self._pad_rumble_on():
                return
            try:
                if word == "R":
                    _kind, low, high, ms = rest.split()
                    reader.mix.pulse(float(low), float(high), float(ms))
                else:
                    v = float(rest)
                    v = max(0.3, v) if v > 0 else 0.0      # weaker than that and the motor stands still
                    reader.mix.hold(v, v * 0.6)
            except ValueError:
                pass
            return
        self._post(self._pad_told, proc, word, rest)

    def _pad_told(self, proc, word, rest):
        if proc is not self._pad_proc:
            return
        if word == "HELLO":
            self._pad_live, self._pad_said = True, ""
        elif word == "ACTIONS":
            try:
                got = json.loads(rest)
                self._pad_extra = [(str(a), str(t)) for a, t in got.get("extra", [])]
                self._pad_missing = [str(a) for a in got.get("missing", [])]
                self._pad_still = bool(got.get("still"))
            except (ValueError, TypeError, AttributeError):
                return
        elif word == "SAY":
            self._pad_said = rest[:1].upper() + rest[1:]
        elif word == "ERR":
            self.log("[emulate] game controller: " + rest)
        else:
            return
        self._pad_paint()

    def _pad_gone(self, proc):
        if proc is not self._pad_proc:
            return
        self._pad_disconnect()
        if not self._pad_closed:
            self._pad_again = self._after(AGAIN_MS, self._pad_retry)
        self._pad_paint()

    def _pad_retry(self):
        self._pad_again = None
        self._pad_sync()

    def _pad_send(self, moves):
        """Actions down the helper's pipe (any thread, under the lock)."""
        if not moves or not self._pad_live or self._pad_proc is None:
            return
        try:
            self._pad_proc.stdin.write("".join("do %s %d\n" % m for m in moves).encode("utf-8"))
        except (OSError, ValueError):
            pass                            # it ended; _pad_gone follows

    # -- the controller (the reader's thread) --------------------------
    def _pad_edge(self, control, level):
        with self._pad_lock:
            self._pad_send(self._pad_map.edge(control, level))
        self._post(self._pad_light, control, level)

    def _pad_found(self, name, rumbles):
        self._post(self._pad_seen, name, rumbles)

    def _pad_seen(self, name, rumbles):
        if name and self._pad_reader is None:
            return                          # it was switched off meanwhile
        self._pad_name, self._pad_rumbles = name, rumbles
        if not name:
            self._pad_held.clear()
            self._pad_taps.clear()
        self._pad_sync()

    def _pad_light(self, control, level):
        (self._pad_held.add if level else self._pad_held.discard)(control)
        if level:
            self._pad_taps[control] = self._pad_taps.get(control, 0) + 1
            self._pad_said = ""
        self._pad_paint()

    # -- the card -------------------------------------------------------
    def _pad_options(self):
        """[{value, label}] a control can be set to, this title's other shots last."""
        out = [{"value": "", "label": NOTHING}]
        known = set()
        for a, label in list(ACTIONS) + list(self._pad_extra):
            known.add(a)
            out.append({"value": a, "label": label + (" (not on this game)" if a in self._pad_missing else "")})
        # one picked on another title: shown for what it is, and kept
        for a in sorted(set(self._pad_map.bindings.values()) - known - {""}):
            label = a[4:] if a.startswith("key:") else a
            out.append({"value": a, "label": label + (" (not on this game)" if self._pad_extra else "")})
        return out

    def _pad_text(self):
        if not self._pad_name:
            return TEXT_NONE
        if self._pad_said:
            return self._pad_said
        if self._pad_live:
            return TEXT_LIVE
        return TEXT_WAIT if getattr(self, "_last_up", False) else TEXT_FOUND

    def _pad_paint(self):
        if not self._pad_here():
            self.set(pad=None)
            return
        if not GP.offered(self.mfr):
            self.set(pad={"off_text": TEXT_MAC})
            return
        b = self._pad_map.bindings
        self.set(pad={
            "on": self._pad_on(), "rumble": self._pad_rumble_on(), "name": self._pad_name,
            "live": self._pad_live, "text": self._pad_text(),
            "note": "" if not self._pad_name else TEXT_NO_RUMBLE if not self._pad_rumbles else
                    TEXT_STILL if self._pad_live and self._pad_still else "",
            "rows": [{"id": c, "label": label, "action": b.get(c, ""), "held": c in self._pad_held,
                      "taps": self._pad_taps.get(c, 0)}
                     for c, label in GP.CONTROLS],
            "options": self._pad_options(),
            "changed": b != DEFAULTS,
        })

    # -- the clicks ------------------------------------------------------
    @rpc
    def pad_enable(self, on):
        """Play with a game controller, or leave it alone."""
        self._remember_pref("gamepad_on", bool(on))
        if not on:
            self._pad_name = ""
            self._pad_held.clear()
            self._pad_taps.clear()
        self._pad_sync()

    @rpc
    def pad_rumble(self, on):
        """Rumble, or not."""
        self._remember_pref("gamepad_rumble", bool(on))
        if not on and self._pad_reader is not None:
            self._pad_reader.mix.clear()
        self._pad_paint()

    @rpc
    def pad_bind(self, control, action):
        """Make *control* do *action* ("" for nothing), at once."""
        if control not in GP.NAMES or action not in [o["value"] for o in self._pad_options()]:
            return False
        self._pad_rebind(dict(self._pad_map.bindings, **{control: action}))
        return True

    @rpc
    def pad_reset(self):
        """Every control back to what it did at first."""
        self._pad_rebind(dict(DEFAULTS))

    def _pad_rebind(self, bindings):
        with self._pad_lock:
            self._pad_send(self._pad_map.rebind(bindings))
        self._remember_pref("gamepad_map", bindings)
        self._pad_paint()
