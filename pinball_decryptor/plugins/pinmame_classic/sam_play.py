"""Plays one Stern SAM, Sega or Stern Whitestar, or Data East game in PinMAME, in a process of its own
(PAD-2512, PAD-2809, PAD-2812).

The Emulate tab starts this as ``--sam-play <game file> --dir <folder>`` and talks to
it over its pipes, one JSON object a line.  A process of its own because libpinmame
runs one game per process (a capture may be running in the app) and a crash in it
must not take the app along.

In (stdin): ``{"do": "key", "key": "start", "down": true}`` for the buttons PinMAME
reads itself (:data:`KEYS`, :data:`WHITESTAR_KEYS`, :data:`DE_KEYS`), ``{"do": "switch", "n": 84, "down": true}`` for any other
switch, ``{"do": "launch"}``, ``{"do": "drain"}``, ``{"do": "quit"}``.  A closed stdin
quits too, so an app that dies leaves no game running.

Out (stdout): ``ready`` (the title, its version and switch names), ``frame`` (the
display, one brightness byte a dot, base64), ``state`` (closed switches and where the
balls are), ``coil``, ``level`` (how loud the game and the speakers were), ``say`` (a
line for the log), ``play`` (a line of the Sound and video log, asked for with
``--play-log``) and ``error``.
"""

import argparse
import array
import base64
import collections
import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

from .sam_switches import BallPath

#: the buttons PinMAME's SAM driver reads from the keyboard on every tick (so setting
#: their switches does nothing), as PinMAME key codes: src/wpc/sam.c, SAM_COMPORTS
KEYS = {
    "start": 27, "tournament": 28, "coin": 29, "coin2": 30, "coin3": 31, "coin4": 32,
    "back": 33, "minus": 34, "plus": 35, "select": 26,
    "door": 78, "tilt": 75, "slam": 77,
}
#: the same on a Whitestar board: src/wpc/se.h, SE_COMPORTS.  Its coin door has a red, a
#: green and a black button (they step back, step on and pick) and no switch for the door
WHITESTAR_KEYS = {
    "start": 27, "coin": 31, "coin2": 32, "coin3": 29,
    "minus": 34, "plus": 35, "select": 26, "slam": 75, "tilt": 77,
}
#: the switches it sets from those on every tick, whatever the game has there: on
#: Terminator 3 number 55 is the gun's trigger
WHITESTAR_BUTTONS = {4: "coin3", 5: "coin", 6: "coin2", 54: "start", 55: "slam", 56: "tilt"}
#: the same on a Data East board: src/wpc/s11.h, DE_COMPORTS.  Its coin door has a black and a
#: green button
DE_KEYS = {
    "start": 27, "coin": 31, "coin2": 32, "coin3": 29, "coin4": 28,
    "plus": 33, "select": 34, "tilt": 75, "slam": 77,
}
DE_BUTTONS = {1: "tilt", 2: "coin4", 3: "start", 4: "coin", 5: "coin2", 6: "coin3", 7: "slam"}
LEFT_FLIPPER, RIGHT_FLIPPER = 84, 82

COILS = 32

#: a press shorter than this can fall between two of the game's looks at its switches
MIN_HOLD = 0.12

#: The Avengers checks its mechanisms for about 40 s after power-up, and Indiana Jones
#: loads its Ark for about 12: both ignore Start until then, so an early press is
#: pressed again
START_AGAIN = 4.0
START_UNTIL = 75.0
#: a Data East game that takes Start kicks its ball up to 5 s later, and a press before that
#: would add a player.  It ignores Start for its first 5 to 10 s, and the coins too: the ones
#: put in that early (DE_COINS) are pressed again with it.  Jurassic Park ignores them for 20
#: to 26 s and then takes 12 to kick, so a press that late (DE_LATE) is given longer
DE_COINS = 30.0
DE_START_AGAIN = 8.0
DE_LATE, DE_LATE_AGAIN = 15.0, 14.0
#: a Start the game takes kicks a ball in under a second; later than this it is waiting
START_SLOW = 2.0


class Balls:
    """Where the balls are.  *put(switch, closed)* sets a switch in the game.

    *behind* is how many more wait behind a full trough, where no switch sees them.
    *catch()* may take a kicked ball before it reaches the lane (see :class:`Ark`).
    *release* is the switch one ball is let onto before the kicker takes it, and *outhole*
    the one a drained ball lands on (see :class:`.sam_switches.BallPath`)."""

    def __init__(self, trough, lane, put, now=time.monotonic, behind=0, catch=None, release=0, outhole=0):
        self.trough, self.lane, self._put, self._now = tuple(trough), lane, put, now
        self.behind, self._catch = behind, catch
        self.home = len(self.trough)        # balls on the trough's switches
        self.in_lane = False
        self.in_play = 0
        self._lane_at = None                # when the kicked ball reaches the lane
        self.release, self.outhole = release, outhole
        self.released = self._rolling = False       # a ball is on *release*, or on its way there
        self.out = self._back = 0           # balls in the outhole, and on their way from it
        self._at = None                     # when the rolling or returning one arrives

    def fill(self):
        for n in self.trough:
            self._put(n, 1)

    def kick(self):
        """The trough's kicker fired: a ball goes to the shooter lane."""
        if self.in_lane or self._lane_at is not None:
            return False
        if self.release:
            if not self.released:
                return False
            self.released = False
            self._put(self.release, 0)
        elif not self._leave():
            return False
        self._lane_at = self._now() + 0.2
        return True

    def _leave(self):
        """A ball leaves the trough at the kicker's end."""
        if not self.home:
            return False
        if self.behind:
            self.behind -= 1                # rolls into the gap: every switch stays closed
        else:
            self.home -= 1
            # the ones behind roll down to the kicker, so the far switch opens
            self._put(self.trough[self.home], 0)
        return True

    def lock_out(self):
        """The lock-out fired: one ball rolls to where the kicker takes it."""
        if not self.release or self.released or self._rolling or not self._leave():
            return False
        self._rolling, self._at = True, self._now() + 0.2
        return True

    def outhole_kick(self):
        """The outhole's coil fired: a ball goes from it into the trough."""
        if not self.out or self._back:
            return False
        self.out, self._back, self._at = self.out - 1, 1, self._now() + 0.2
        self._put(self.outhole, 0)
        return True

    def _arrive(self):
        self._at = None
        if self._rolling:
            self._rolling, self.released = False, True
            self._put(self.release, 1)
        elif self._back:
            self._back = 0
            self._return()
            if self.out:                    # the next one rolls in
                self._put(self.outhole, 1)

    def tick(self):
        if self._at is not None and self._now() >= self._at:
            self._arrive()
        if self._lane_at is not None and self._now() >= self._lane_at:
            self._lane_at = None
            if self._catch is not None and self._catch():
                return
            self.in_lane = True
            self._put(self.lane, 1)

    def launch(self):
        if not self.in_lane:
            return False
        self.in_lane = False
        self._put(self.lane, 0)
        self.in_play += 1
        return True

    def drain(self):
        if not self.in_play:
            return False
        self.in_play -= 1
        if self.outhole:
            self.out += 1
            if not self._back:
                self._put(self.outhole, 1)
        else:
            self._return()
        return True

    def _return(self):
        """A ball rolls into the trough."""
        if self.home == len(self.trough):
            self.behind += 1
            return
        self._put(self.trough[self.home], 1)
        self.home += 1

    def as_dict(self):
        home = self.home + self.behind + self.released + self._rolling + self.out + self._back
        return {"home": home, "lane": self.in_lane, "play": self.in_play}


class Motor:
    """A toy that goes round while its coil is on, closing a switch at each end."""

    TURN = 2.0                              # seconds for once round

    def __init__(self, first, second, put):
        self.ends, self._put = (first, second), put
        self._at = 0.0                      # 0 and 1 are the first end, 0.5 the second
        self._closed = None

    def tick(self, on, seconds):
        """Move on; True when it has just come to its first end."""
        if on:
            self._at = (self._at + seconds / self.TURN) % 1.0
        end = (self.ends[0] if self._at < 0.35 or self._at > 0.95
               else self.ends[1] if 0.45 < self._at < 0.85 else None)
        if end == self._closed:
            return False
        was, self._closed = self._closed, end
        if was is not None:
            self._put(was, 0)
        if end is not None:
            self._put(end, 1)
        return on and end == self.ends[0]


class Ark:
    """Indiana Jones' Ark, which holds four of its eight balls.

    At power-up the game lowers the Ark and kicks four balls up into it, opening a
    diverter with each kick.  It takes no Start before it has counted them past the
    Ark's opto, and gives up on them if its motors never reach their switches.  The
    balls come out when the Ark goes up."""

    HOLDS = 4
    COIL_DIVERTER, COIL_ARK = 7, 27
    #: coil -> its two end switches
    MOTORS = {COIL_ARK: ("ARK MOTOR (UP)", "ARK MOTOR (DN)"),
              6: ("TEMPLE MOTOR (UP)", "TEMPLE MOTOR (DN)"),
              30: ("SWORDSMAN-BACK", "SWORDSMAN-FORWARD")}
    OPTO = "ARK ENTER (OPTO)"

    @classmethod
    def of(cls, names, put, now=time.monotonic):
        """The Ark of a game with these switch names, or None for any other game."""
        n = {name: number for number, name in names.items()}
        if all(x in n for x in (cls.OPTO, *(e for ends in cls.MOTORS.values() for e in ends))):
            return cls(n, put, now)
        return None

    def __init__(self, n, put, now):
        self._put, self._now = put, now
        self.opto = n[self.OPTO]
        self.motors = {c: Motor(n[a], n[b], put) for c, (a, b) in self.MOTORS.items()}
        self.held = 0
        self._diverted = self._passed = None
        self._last = now()

    def diverter(self):
        self._diverted = self._now()

    def catch(self):
        """A kicked ball comes by: True when the open diverter sends it into the Ark."""
        if self._diverted is None or self._now() - self._diverted > 0.6 or self.held >= self.HOLDS:
            return False
        self.held += 1
        self._put(self.opto, 1)
        self._passed = self._now() + 0.25
        return True

    def tick(self, coils):
        """Move with the *coils* that are on; how many balls came out."""
        now = self._now()
        seconds, self._last = now - self._last, now
        if self._passed is not None and now >= self._passed:
            self._passed = None
            self._put(self.opto, 0)
        out = 0
        for coil, motor in self.motors.items():
            if motor.tick(coil in coils, seconds) and coil == self.COIL_ARK:
                out, self.held = self.held, 0
        return out


class Held:
    """Buttons held down, each for at least :data:`MIN_HOLD`.  *put(what, down)*."""

    def __init__(self, put, now=time.monotonic):
        self._put, self._now = put, now
        self._since = {}
        self._due = {}

    def press(self, what):
        self._due.pop(what, None)
        if what not in self._since:
            self._since[what] = self._now()
            self._put(what, 1)

    def release(self, what):
        if what in self._since:
            self._due[what] = max(self._now(), self._since[what] + MIN_HOLD)

    def tick(self):
        now = self._now()
        for what in [w for w, at in self._due.items() if now >= at]:
            del self._due[what], self._since[what]
            self._put(what, 0)


class Sound:
    """The game's PCM to the speakers, at the app's Volume and Mute.

    The speakers are only opened while the sound is on.  ``peaks()`` says how loud the
    game was and how loud what went out was, so a muted run can still show that the
    game has sound."""

    BEHIND = 0.25                           # seconds queued before the oldest is dropped
    CUSHION = 0.09

    def __init__(self, ctl="", muted=False, say=lambda text: None):
        self.ctl, self.never, self.say = ctl, muted, say
        self.rate, self.channels = 48000, 2
        self.gain, self.muted = 1.0, True
        self._seen = None
        self._queue = bytearray()
        self._lock = threading.Lock()
        self._stream = self._pipe = None
        self._playing = False
        self._failed = False
        self._game = self._out = 0

    # -- what the app's knob says
    def poll(self):
        """Read Volume and Mute, and open or close the speakers to match."""
        if self.never:
            return
        gain, muted = self.gain, self.muted
        try:
            seen = os.stat(self.ctl).st_mtime_ns if self.ctl else 0
        except OSError:
            seen = 0
        if seen != self._seen:
            self._seen = seen
            gain, muted = 1.0, False
            if seen:
                try:
                    with open(self.ctl, encoding="utf-8") as f:
                        d = json.load(f)
                    gain = max(0.0, min(1.0, float(d.get("gain", 1.0))))
                    muted = bool(d.get("muted"))
                except (OSError, ValueError, TypeError, AttributeError):
                    self._seen = None       # caught mid-write: read it again
                    gain, muted = self.gain, self.muted
        self.gain, self.muted = gain, muted
        if muted or gain <= 0:
            self.close()
        elif not self._on() and not self._failed:
            self._open()

    def _on(self):
        return self._stream is not None or self._pipe is not None

    def _open(self):
        try:
            import sounddevice as sd
            device = None
            for api in sd.query_hostapis():
                if "WASAPI" in api["name"] and api["default_output_device"] >= 0:
                    device = api["default_output_device"]
            extra = sd.WasapiSettings(auto_convert=True) if device is not None else None
            stream = sd.RawOutputStream(samplerate=self.rate, channels=self.channels, dtype="int16",
                                        device=device, latency=0.06, extra_settings=extra,
                                        callback=self._fill)
            stream.start()
            self._stream = stream
            return
        except Exception as e:              # noqa: BLE001 - no module, no device: try the next way
            why = e
        for cmd in (["pacat", "--raw", "--format=s16le", "--latency-msec=80",
                     "--rate=%d" % self.rate, "--channels=%d" % self.channels],
                    ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(self.rate),
                     "-c", str(self.channels), "-"]):
            if sys.platform.startswith("linux") and shutil.which(cmd[0]):
                try:
                    self._pipe = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                                  stderr=subprocess.DEVNULL)
                    threading.Thread(target=self._feed_pipe, args=(self._pipe,), daemon=True).start()
                    return
                except OSError as e:
                    why = e
        self._failed = True
        self.say("No sound: the speakers couldn't be opened (%s)." % why)

    def close(self):
        stream, self._stream = self._stream, None
        pipe, self._pipe = self._pipe, None
        self._playing = False
        with self._lock:
            self._queue.clear()
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:               # noqa: BLE001 - an unplugged device
                pass
        if pipe is not None:
            pipe.kill()
            pipe.wait()

    # -- the PCM
    def _bytes(self, seconds):
        return int(self.rate * seconds) * self.channels * 2

    def add(self, pcm):
        """One buffer from the game (signed 16-bit)."""
        a = array.array("h", pcm)
        top = max(max(a), -min(a)) if a else 0
        self._game = max(self._game, top)
        if not self._on():
            return
        if self.gain < 1.0:
            g = self.gain
            pcm = array.array("h", [int(x * g) for x in a]).tobytes()
            top = int(top * g)
        self._out = max(self._out, top)
        with self._lock:
            self._queue += pcm
            if len(self._queue) > self._bytes(self.BEHIND):     # late sound stays late: catch up
                del self._queue[:len(self._queue) - self._bytes(self.CUSHION)]

    def _take(self, n):
        with self._lock:
            if not self._playing and len(self._queue) < self._bytes(self.CUSHION):
                return b""
            chunk = bytes(self._queue[:n])
            del self._queue[:n]
        self._playing = len(chunk) == n     # ran dry: gather a cushion again
        return chunk

    def _fill(self, out, frames, _time, _status):
        chunk = self._take(len(out))
        out[:len(chunk)] = chunk
        out[len(chunk):] = b"\0" * (len(out) - len(chunk))

    def _feed_pipe(self, pipe):
        try:
            while self._pipe is pipe:
                chunk = self._take(self._bytes(0.02))
                if chunk:
                    pipe.stdin.write(chunk)
                    pipe.stdin.flush()
                else:
                    time.sleep(0.005)
        except (OSError, ValueError):
            pass

    def peaks(self):
        got = self._game, self._out
        self._game = self._out = 0
        return got


class Game:
    """One running game: PinMAME, the ball model and the buttons."""

    def __init__(self, lib, switches, send, sound, now=time.monotonic, keymap=None, path=BallPath(), flippers=None):
        self.lib, self.send, self.sound, self._now = lib, send, sound, now
        self.path, self.flippers = path, flippers or {}
        self.keymap = keymap or KEYS
        self.map = switches
        self.keys = set()                   # PinMAME key codes held now
        self.wanted = {}                    # switch -> closed, as last set
        self.ark = Ark.of(switches.names, self._switch, now)
        self.balls = Balls(switches.trough, switches.lane, self._switch, now,
                           *((Ark.HOLDS, self.ark.catch) if self.ark else ()),
                           release=path.release, outhole=path.outhole)
        self.held = Held(self._hold, now)
        self.coils = collections.deque()    # fired, not handled yet (PinMAME's thread adds)
        self.frame = None
        self._sent = self._sent_state = None
        self.began = now()
        self.kicked = False
        self._start_at = None               # a Start press waiting for the game to take it
        self._start_first = 0.0             # when it was first pressed
        self._coins = collections.deque(maxlen=4)   # coins a starting Data East game may miss
        self._again = collections.deque()   # (when, key, down) still to press again
        self._t = {}

    def _switch(self, n, closed):
        self.wanted[n] = closed
        self.lib.PinmameSetSwitch(n, closed)

    def _keep_switches(self):
        """PinMAME opens every switch while it starts, which on a busy computer can come
        after the balls were put in the trough: the game would then look for them."""
        for n, closed in self.wanted.items():
            if n <= 64 and bool(self.lib.PinmameGetSwitch(n)) != bool(closed):
                self.lib.PinmameSetSwitch(n, closed)

    def _hold(self, what, down):
        kind, n = what
        if kind == "switch":
            self._switch(n, down)
        elif down:
            self.keys.add(n)
        else:
            self.keys.discard(n)

    def _every(self, what, seconds):
        now = self._now()
        if now - self._t.get(what, -1e9) < seconds:
            return False
        self._t[what] = now
        return True

    def command(self, d):
        """One line from the app; False means quit."""
        do = d.get("do")
        if do == "quit":
            return False
        if do == "key" and d.get("key") in self.keymap:
            what = ("key", self.keymap[d["key"]])
            (self.held.press if d.get("down") else self.held.release)(what)
            if (self.path.game_on and d["key"].startswith("coin") and d.get("down")
                    and not self.kicked and self._now() - self.began < DE_COINS):
                self._coins.append(d["key"])
            if d["key"] == "start" and d.get("down") and not self.kicked:
                if self._start_at is None:
                    self._start_first = self._now()
                self._start_at = self._now()
        elif do == "switch":
            n = int(d.get("n") or 0)
            what = ("switch", self.flippers.get(n, n))
            if 0 < what[1] < 100:
                (self.held.press if d.get("down") else self.held.release)(what)
        elif do == "launch":
            self.balls.launch()
        elif do == "drain":
            self.balls.drain()
        return True

    def _patience(self):
        """How long to wait for the ball before Start is pressed again."""
        if not self.path.game_on:
            return START_AGAIN
        return DE_START_AGAIN if self._start_at - self.began < DE_LATE else DE_LATE_AGAIN

    def _start_again(self):
        """Press an early Start again until the game takes it (see START_AGAIN)."""
        while self._again and self._now() >= self._again[0][0]:
            _when, key, down = self._again.popleft()
            (self.held.press if down else self.held.release)(("key", self.keymap[key]))
        if self._start_at is None:
            return
        now = self._now()
        if self.kicked or now - self.began > START_UNTIL:
            self._start_at = None
        elif now - self._start_at >= self._patience():
            self._start_at = now
            for i, key in enumerate([*self._coins, "start"]):
                self._again += (now + i * 0.3, key, True), (now + i * 0.3 + 0.15, key, False)

    def step(self):
        # PinMAME only reports a coil's change to someone who asks for its state
        on = {n for n in range(1, COILS + 1) if self.lib.PinmameGetSolenoid(n)}
        while self.coils:
            n = self.coils.popleft()
            self.send({"t": "coil", "n": n})
            if n == self.path.kicker:
                # a kick with no Start just before it is the game looking for a ball
                if self._start_at is not None and (
                        self.path.game_on or self._now() - self._start_at < START_SLOW):
                    self.kicked = True
                self.balls.kick()
            elif n == self.path.game_on:
                self.kicked = True
            elif n == self.path.launch:
                self.balls.launch()
            elif n == self.path.lock_out:
                self.balls.lock_out()
            elif n == self.path.outhole_kick:
                self.balls.outhole_kick()
            elif self.ark and n == Ark.COIL_DIVERTER:
                self.ark.diverter()
        if self.ark:
            self.balls.in_play += self.ark.tick(on)
        self.balls.tick()
        if self._every("switches", 0.1):
            self._keep_switches()
        self._start_again()
        self.held.tick()
        if self.frame is not None and self.frame != self._sent and self._every("frame", 0.025):
            w, h, dots = self._sent = self.frame
            self.send({"t": "frame", "w": w, "h": h, "dots": base64.b64encode(dots).decode("ascii")})
        if self._every("state", 0.05):
            state = {"t": "state",
                     "closed": [n for n in range(1, 65) if self.lib.PinmameGetSwitch(n)]
                     # PinMAME takes the flipper switches but never reports them
                     + [n for n in (RIGHT_FLIPPER, LEFT_FLIPPER) if self.wanted.get(n)],
                     "balls": dict(self.balls.as_dict(), held=self.ark.held if self.ark else 0),
                     "waiting": self._start_at is not None and self._now() - self._start_first > START_SLOW}
            if state != self._sent_state:
                self._sent_state = state
                self.send(state)
        if self._every("sound", 0.25):
            self.sound.poll()
        if self._every("level", 1.0):
            game, out = self.sound.peaks()
            self.send({"t": "level", "game": game, "out": out})


#: a display of 4 shades, in the 16 the app draws
SHADES = bytes(min(3, i) * 5 for i in range(256))


def _callbacks(P, game, sound, state, port=None):
    """PinMAME's callbacks.  They run on its own thread; keep them short."""
    def shown(_index, data, layout, _u):
        lay = layout.contents
        # The Wheel of Fortune, and some Whitestar games, have smaller displays too: the big one is the game's
        if data and lay.width >= 128:
            dots = ctypes.string_at(data, lay.width * lay.height)
            game.frame = lay.width, lay.height, dots if lay.depth >= 4 else dots.translate(SHADES)

    def audio(info, _u):
        sound.rate, sound.channels = int(round(info.contents.sampleRate)), info.contents.channels
        return info.contents.samplesPerFrame

    def pcm(buf, frames, _u):
        sound.add(ctypes.string_at(buf, frames * sound.channels * 2))
        return frames

    def sent(data, n, _u):                              # out of the serial port: the sound log's (sam_play_log.py)
        if port is not None and n > 0:
            port.append(ctypes.string_at(data, n))

    def coil(s, _u):
        if s.contents.state:
            game.coils.append(s.contents.solNo)

    return {
        "cb_OnStateUpdated": P.PinmameOnStateUpdatedCallback(lambda s, _u: state.append(s)),
        "cb_OnDisplayAvailable": P.PinmameOnDisplayAvailableCallback(lambda *_a: None),
        "cb_OnDisplayUpdated": P.PinmameOnDisplayUpdatedCallback(shown),
        "cb_OnAudioAvailable": P.PinmameOnAudioAvailableCallback(audio),
        "cb_OnAudioUpdated": P.PinmameOnAudioUpdatedCallback(pcm),
        "cb_OnMechAvailable": P.PinmameOnMechAvailableCallback(lambda *_a: None),
        "cb_OnMechUpdated": P.PinmameOnMechUpdatedCallback(lambda *_a: None),
        "cb_OnSolenoidUpdated": P.PinmameOnSolenoidUpdatedCallback(coil),
        "cb_OnConsoleDataUpdated": P.PinmameOnConsoleDataUpdatedCallback(sent),
        "fn_IsKeyPressed": P.PinmameIsKeyPressedFunction(lambda k, _u: 1 if k in game.keys else 0),
        "cb_OnLogMessage": P.PinmameOnLogMessageCallback(lambda *_a: None),
        "cb_OnSoundCommand": P.PinmameOnSoundCommandCallback(lambda *_a: None),
    }


def _own_pipes():
    """(lines in, lines out) on copies of stdin and stdout, with the originals pointed at
    nothing: PinMAME prints to stdout, and on Windows a DLL that looks at stdin while
    another thread waits on it hangs."""
    src, dst = os.dup(0), os.dup(1)
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(null, 1)
    return os.fdopen(src, "r", encoding="utf-8"), os.fdopen(dst, "w", encoding="utf-8", newline="\n")


def _commands(lines, q):
    try:
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                q.put(d)
    except (OSError, ValueError):
        pass
    q.put({"do": "quit"})


def _listen(staged, say):
    """Put the sound log's listener into the copy PinMAME plays: a :class:`.sam_play_log.Heard`, or None when this
    game can't be listened to. The game plays all the same."""
    import zipfile
    try:
        from . import sam_play_log
        with zipfile.ZipFile(staged) as zf:
            name = zf.namelist()[0]
            image = bytearray(zf.read(name))
        heard = sam_play_log.Heard(image)
        sam_play_log.patch(image)
        with zipfile.ZipFile(staged + ".new", "w", zipfile.ZIP_STORED) as zf:
            zf.writestr(name, bytes(image))
        os.replace(staged + ".new", staged)
    except Exception as e:                              # noqa: BLE001 - whatever it is, the game can still be played
        say({"log": "off", "why": "This game's sounds can't be listed: %s." % str(e).rstrip(".")})
        return None
    say({"log": "on"})
    return heard


class SamGame:
    """What :func:`play` needs to know of a SAM game file."""

    board, keymap, buttons, flippers = "sam", KEYS, {}, {}

    def __init__(self, path, match):
        self.path, self.match, self.romset = path, match, match.romset
        self.why = "" if match.runnable else "PinMAME can't run this version of %s." % match.title

    def stage(self, folder):
        import zipfile
        from . import sam, sam_switches
        self.staged = sam.stage(self.path, self.match, folder)
        with zipfile.ZipFile(self.staged) as zf:
            return sam_switches.read(zf.read(zf.namelist()[0]))

    def listen(self, say):
        """Ready the sound log: True when the game's serial port has to be read for it."""
        self.heard = _listen(self.staged, say)
        return self.heard is not None

    def sounds(self, lib, port):
        """The sound log's new lines."""
        while port:
            yield from self.heard.feed(port.popleft())


class WhitestarGame:
    """The same of a Sega or Stern Whitestar ROM zip."""

    board, keymap, buttons = "whitestar", WHITESTAR_KEYS, WHITESTAR_BUTTONS
    flippers = {}                                       # a game's own flipper switches -> PinMAME's

    def __init__(self, path, match):
        self.path, self.match, self.romset = path, match, match.romset
        self.why = "" if match.runnable else (
            "This zip of %s is missing %s. Use a zip with every ROM of the game in it."
            % (match.title, ", ".join(match.missing)))
        self.heard = self._commands = None

    def stage(self, folder):
        from . import whitestar, whitestar_switches
        whitestar.stage(self.path, self.match, folder)
        switches = whitestar_switches.read(whitestar.chip(self.path, self.match, 1))
        switches.names.pop(7, None)                     # the fifth coin slot: PinMAME holds it open
        return switches

    def listen(self, say):
        try:
            from . import whitestar_play_log
            self.heard = whitestar_play_log.Heard(self.path, one_table=self.board == "de")
        except Exception as e:                          # noqa: BLE001 - the game can still be played
            say({"log": "off", "why": "This game's sounds can't be listed: %s." % str(e).rstrip(".")})
            return False
        say({"log": "on"})
        return False

    def sounds(self, lib, _port):
        if self._commands is None:
            from . import whitestar_play_log
            self._commands = whitestar_play_log.Commands(lib)
        return self.heard.feed(self._commands.read())


class DataEastGame(WhitestarGame):
    """The same of a ROM zip from Data East's board, Sega's first four games with it."""

    board, keymap, buttons = "de", DE_KEYS, DE_BUTTONS

    def stage(self, folder):
        from . import data_east, de_switches, whitestar
        whitestar.stage(self.path, self.match, folder)
        rows, program = data_east.display(self.path, self.match)
        switches = de_switches.read(program, rows)
        self.flippers = de_switches.flippers(switches.names)
        return switches


def open_game(path):
    """The :class:`SamGame`, :class:`WhitestarGame` or :class:`DataEastGame` in *path*, or None."""
    from . import data_east, sam, whitestar
    match = sam.identify(path)
    if match is not None:
        return SamGame(path, match)
    match = whitestar.identify(path)
    if match is not None:
        return WhitestarGame(path, match)
    match = data_east.identify(path)
    return DataEastGame(path, match) if match is not None else None


def play(path, folder, ctl, muted, lines, out, play_log=False):
    from ..williams import pinmame_capture as P

    def send(d):
        out.write(json.dumps(d) + "\n")
        out.flush()

    def fail(text):
        send({"t": "error", "text": text})
        return 1

    what = open_game(path)
    if what is None:
        return fail("This isn't a game the app can play here. It plays a Stern SAM code file, or the ROM zip of a "
                    "Stern Whitestar game, a Sega game or a Data East game with a dot matrix display.")
    if what.why:
        return fail(what.why)
    if not P.has_libpinmame():
        return fail("PinMAME isn't installed.")
    for d in ("roms", "nvram", "cfg"):
        os.makedirs(os.path.join(folder, d), exist_ok=True)
    switches = what.stage(os.path.join(folder, "roms"))
    what.heard, port, serial = None, collections.deque(), False
    if play_log:
        run, count = "%d.%.3f" % (os.getpid(), time.time()), [0]

        def played(ev):
            count[0] += 1
            send({"t": "play", "ev": dict(ev, run=run, n=count[0], ago=0)})
        serial = what.listen(played)

    cap = P.PinmameCapture()
    cap._load()
    lib = cap._lib
    for name in ("PinmameGetSolenoid", "PinmameGetSwitch"):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = [ctypes.c_int], ctypes.c_int
    sound = Sound(ctl, muted, lambda text: send({"t": "say", "text": text}))
    game = Game(lib, switches, send, sound, keymap=what.keymap, path=switches.path, flippers=what.flippers)
    states = []
    cfg = P.PinmameConfig()
    cfg.audioFormat, cfg.sampleRate = 0, 48000
    cfg.vpmPath = os.path.join(folder, "").encode("utf-8")
    calls = _callbacks(P, game, sound, states, port if serial else None)          # kept: PinMAME calls into them
    for name, cb in calls.items():
        setattr(cfg, name, cb)
    cap._apply_config(cfg)
    rc = lib.PinmameRun(what.romset.encode("ascii"))
    if rc:
        return fail("PinMAME wouldn't start the game (code %d)." % rc)
    send({"t": "ready", "title": what.match.title, "exact": what.match.exact, "board": what.board,
          "buttons": {str(n): key for n, key in what.buttons.items()},
          "names": {str(n): name for n, name in switches.names.items()},
          "trough": [n for n in (*switches.trough, switches.path.release, switches.path.outhole) if n], "lane": switches.lane, "read": switches.read,
          "kicks": [n for n in (switches.path.kicker, switches.path.launch) if n]})
    q = queue.Queue()
    threading.Thread(target=_commands, args=(lines, q), daemon=True).start()
    time.sleep(0.3)
    game.began = time.monotonic()
    game.balls.fill()
    try:
        while True:
            while True:
                try:
                    d = q.get_nowait()
                except queue.Empty:
                    break
                if not game.command(d):
                    return 0
            if states and states[-1] == 0:
                return fail("The game stopped by itself.")
            game.step()
            if what.heard:
                for ev in what.sounds(lib, port):
                    played(ev)
            time.sleep(0.004)
    except OSError:                                     # the app went away
        return 0
    finally:
        sound.close()
        # saves the machine's settings and scores; it can hang, so not for ever
        end = threading.Thread(target=lib.PinmameStop, daemon=True)
        end.start()
        end.join(4)


def main(argv):
    ap = argparse.ArgumentParser(prog="--sam-play")
    ap.add_argument("game")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--ctl", default="")
    ap.add_argument("--muted", action="store_true")
    ap.add_argument("--play-log", action="store_true")
    a = ap.parse_args(argv)
    lines, out = _own_pipes()
    rc = 1
    try:
        rc = play(a.game, a.dir, a.ctl, a.muted, lines, out, a.play_log)
    except Exception as e:                              # noqa: BLE001
        try:
            out.write(json.dumps({"t": "error", "text": "The game couldn't start: %s" % e}) + "\n")
            out.flush()
        except (OSError, ValueError):
            pass
    os._exit(rc)                                        # PinMAME's threads outlive its Stop
