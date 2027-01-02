"""Reading a game controller for the emulators (PAD-2464).

Shared by every maker: nothing in here knows a game.  It turns whatever pad is plugged in into the
same sixteen named controls, says when one goes down or up, and mixes the rumble.  What a control
DOES is the maker's (``webui/gamepad_card.py`` and, for Stern Spike 2, ``tools/spike2_emu/padjoy.py``).

WHY THE APP READS IT and not the page: while a game is played its own window has the focus, and a
browser page without the focus is given no controller.  These calls work whichever window is in front.

Three readers, all plain ctypes / files, so nothing new ships with the app:

  XInput   Windows, Xbox controllers and everything that acts as one.  Rumbles.
  WinMM    Windows, any other pad (PlayStation, Switch, older USB ones).  No rumble: this Windows
           interface has none.  Only asked when XInput has no pad, because an Xbox pad is on both.
  Evdev    Linux, ``/dev/input/event*``.  Rumbles when the pad's driver can.

macOS has no reader here, so the card is not offered there.

``PAD_XINPUT_DLL`` names another XInput library (the tests and the proof use a stand-in).
"""
import ctypes
import os
import struct
import sys
import threading
import time

#: The controls, in the order the card lists them: (id, what it is called).
CONTROLS = (
    ("lt", "Left trigger"), ("rt", "Right trigger"),
    ("lb", "Left bumper"), ("rb", "Right bumper"),
    ("a", "A (Cross)"), ("b", "B (Circle)"), ("x", "X (Square)"), ("y", "Y (Triangle)"),
    ("start", "Start (Options)"), ("back", "Back (Share)"),
    ("up", "D-pad up"), ("down", "D-pad down"), ("left", "D-pad left"), ("right", "D-pad right"),
    ("ls", "Left stick click"), ("rs", "Right stick click"),
)
NAMES = dict(CONTROLS)

#: A trigger counts as pressed past PRESS and as let go below RELEASE; the gap keeps a finger
#: resting on the edge from flapping the flipper.
PRESS, RELEASE = 0.35, 0.25

POLL_S = 0.004          # a pad is there
PROBE_S = 2.0           # none is: asking an empty XInput slot is slow, so ask seldom
RUMBLE_MIN_S = 0.08     # shorter than this and the motor never gets going


#: (maker, era) whose emulator a controller plays: all with an Emulate tab (webui/emulate_tabs.py)
PLAYS = frozenset({
    ("stern", "spike2"), ("stern", "spike3"), ("stern", "spike1"), ("stern", "sam"),
    ("stern", "whitestar"), ("sega", ""), ("data_east", ""), ("jjp", ""), ("spooky", ""), ("pb", ""),
    ("bof", ""), ("ap", ""), ("dp", ""), ("cgc", ""), ("pedretti", ""),
    ("pinball2000", ""),
})


def offered(mfr):
    """Whether *mfr*'s Emulate tab can be played with a controller here."""
    if sys.platform not in ("win32", "linux"):
        return False
    return supports(mfr)


def supports(mfr):
    """The platform half of :func:`offered`: this maker's emulator takes a controller's presses."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    era = getattr(mfr, "current_era", "") or getattr(mfr, "_era", "")
    return (key, era if key == "stern" else "") in PLAYS    # parity: dispatch, only Stern has eras


class Trigger:
    """A trigger's travel (0..1) as a button, with the gap above."""

    def __init__(self):
        self.on = False

    def feed(self, v):
        self.on = v > (RELEASE if self.on else PRESS)
        return self.on


# ------------------------------------------------------------------ XInput
class _XGamepad(ctypes.Structure):
    _fields_ = [("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class _XState(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_uint32), ("Gamepad", _XGamepad)]


class _XVibration(ctypes.Structure):
    _fields_ = [("low", ctypes.c_ushort), ("high", ctypes.c_ushort)]


XBITS = (("up", 0x0001), ("down", 0x0002), ("left", 0x0004), ("right", 0x0008), ("start", 0x0010), ("back", 0x0020),
         ("ls", 0x0040), ("rs", 0x0080), ("lb", 0x0100), ("rb", 0x0200),
         ("a", 0x1000), ("b", 0x2000), ("x", 0x4000), ("y", 0x8000))


class XInput:
    """The first Xbox-style controller of the four Windows lists."""
    rumbles = True

    def __init__(self, dll=None):
        self.dll = dll or self._load()
        self.slot = None
        self.name = ""
        self._lt, self._rt = Trigger(), Trigger()

    @staticmethod
    def _load():
        want = os.environ.get("PAD_XINPUT_DLL")
        for name in ([want] if want else ["xinput1_4", "xinput9_1_0", "xinput1_3"]):
            try:
                return ctypes.WinDLL(name)
            except OSError:
                continue
        raise OSError("no XInput library")

    def _state(self, slot):
        st = _XState()
        return st.Gamepad if self.dll.XInputGetState(ctypes.c_uint32(slot), ctypes.byref(st)) == 0 else None

    def open(self):
        for slot in range(4):
            if self._state(slot) is not None:
                self.slot = slot
                self.name = "Xbox controller"
                self._lt, self._rt = Trigger(), Trigger()
                return True
        return False

    def read(self):
        """The controls held down now, or None once the pad is gone."""
        g = self._state(self.slot)
        if g is None:
            return None
        held = {name for name, bit in XBITS if g.wButtons & bit}
        if self._lt.feed(g.bLeftTrigger / 255.0):
            held.add("lt")
        if self._rt.feed(g.bRightTrigger / 255.0):
            held.add("rt")
        return held

    def rumble(self, low, high):
        v = _XVibration(int(low * 65535), int(high * 65535))
        self.dll.XInputSetState(ctypes.c_uint32(self.slot), ctypes.byref(v))

    def close(self):
        self.slot = None


# ------------------------------------------------------------------- WinMM
class _JoyInfoEx(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in (
        "dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos", "dwButtons",
        "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]


class _JoyCapsW(ctypes.Structure):
    _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("szPname", ctypes.c_wchar * 32)] + \
               [(n, ctypes.c_uint32) for n in (
                   "wXmin", "wXmax", "wYmin", "wYmax", "wZmin", "wZmax", "wNumButtons", "wPeriodMin", "wPeriodMax",
                   "wRmin", "wRmax", "wUmin", "wUmax", "wVmin", "wVmax", "wCaps", "wMaxAxes", "wNumAxes",
                   "wMaxButtons")] + \
               [("szRegKey", ctypes.c_wchar * 32), ("szOEMVxD", ctypes.c_wchar * 260)]


JOY_RETURNBUTTONS, JOY_RETURNPOV = 0x80, 0x40

#: Button number -> control.  PlayStation pads and nearly every plain USB pad number them this way:
#: the four face buttons from the left one round, bumpers, triggers, the two middle ones, the sticks.
PLAIN_BUTTONS = ("x", "a", "b", "y", "lb", "rb", "lt", "rt", "back", "start", "ls", "rs")
#: Nintendo's order; by position, so the bottom button is A here as on every other pad.
SWITCH_BUTTONS = ("a", "b", "x", "y", "lb", "rb", "lt", "rt", "back", "start", "ls", "rs")
SONY, NINTENDO, MICROSOFT = 0x054C, 0x057E, 0x045E


class WinMM:
    """Any other pad Windows knows, through the old joystick calls (they need no window)."""
    rumbles = False

    def __init__(self, dll=None):
        self.dll = dll or ctypes.WinDLL("winmm")
        self.id = None
        self.name = ""
        self.buttons = PLAIN_BUTTONS

    def _info(self, i):
        j = _JoyInfoEx()
        j.dwSize = ctypes.sizeof(j)
        j.dwFlags = JOY_RETURNBUTTONS | JOY_RETURNPOV
        return j if self.dll.joyGetPosEx(ctypes.c_uint32(i), ctypes.byref(j)) == 0 else None

    def open(self):
        for i in range(min(16, self.dll.joyGetNumDevs())):
            if self._info(i) is None:
                continue
            caps = _JoyCapsW()
            if self.dll.joyGetDevCapsW(ctypes.c_size_t(i), ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
                continue
            if caps.wNumButtons < 8:        # a pedal set, a throttle: nothing to flip with
                continue
            if caps.wMid == MICROSOFT:      # XInput's, a moment before XInput lists it
                continue
            self.id = i
            self.buttons = SWITCH_BUTTONS if caps.wMid == NINTENDO else PLAIN_BUTTONS
            self.name = {SONY: "PlayStation controller", NINTENDO: "Switch controller"}.get(
                caps.wMid, "Game controller")
            return True
        return False

    def read(self):
        j = self._info(self.id)
        if j is None:
            return None
        held = {name for n, name in enumerate(self.buttons) if j.dwButtons >> n & 1}
        pov = j.dwPOV & 0xFFFF
        if pov < 36000:                     # hundredths of a degree from up; 65535 is centred
            if pov > 29250 or pov < 6750:
                held.add("up")
            if 2250 < pov < 15750:
                held.add("right")
            if 11250 < pov < 24750:
                held.add("down")
            if 20250 < pov < 33750:
                held.add("left")
        return held

    def rumble(self, low, high):
        pass

    def close(self):
        self.id = None


# ------------------------------------------------------------------- Evdev
EV_KEY, EV_ABS, EV_FF, FF_RUMBLE = 0x01, 0x03, 0x15, 0x50
BTN_GAMEPAD, BTN_NORTH, BTN_WEST = 0x130, 0x133, 0x134
ABS_Z, ABS_RX, ABS_RZ, ABS_GAS, ABS_BRAKE, ABS_HAT0X, ABS_HAT0Y = 0x02, 0x03, 0x05, 0x09, 0x0A, 0x10, 0x11
EVENT = struct.Struct("@llHHi")
EV_KEYS = {0x130: "a", 0x131: "b", 0x136: "lb", 0x137: "rb", 0x138: "lt", 0x139: "rt", 0x13A: "back", 0x13B: "start",
           0x13D: "ls", 0x13E: "rs", 0x220: "up", 0x221: "down", 0x222: "left", 0x223: "right"}
#: struct ff_effect: type, id, direction, trigger x2, replay x2, (pad), then strong / weak in the union
FF_HEAD = struct.Struct("@HhHHHHH")
FF_SIZE = 48 if struct.calcsize("P") == 8 else 44
FF_REFRESH_S = 1.0


def _ioc(way, nr, size):
    return (way << 30) | (size << 16) | (ord("E") << 8) | nr


def _bits(raw):
    return {i * 8 + b for i, byte in enumerate(raw) for b in range(8) if byte >> b & 1}


class Evdev:
    """The first pad Linux lists under /dev/input."""

    def __init__(self, folder="/dev/input"):
        import fcntl
        self._ioctl = fcntl.ioctl
        self.folder = folder
        self.fd = None
        self.name = ""
        self.rumbles = False
        self._effect = -1

    def _nodes(self):
        try:
            names = [n for n in os.listdir(self.folder) if n.startswith("event") and n[5:].isdigit()]
        except OSError:
            return []
        return [os.path.join(self.folder, n) for n in sorted(names, key=lambda n: int(n[5:]))]

    def _get(self, fd, nr, size):
        buf = bytearray(size)
        try:
            self._ioctl(fd, _ioc(2, nr, size), buf)
        except OSError:
            return bytes(size)
        return bytes(buf)

    def open(self):
        for path in self._nodes():
            for flags in (os.O_RDWR, os.O_RDONLY):      # rumble needs writing; reading alone still plays
                try:
                    fd = os.open(path, flags | os.O_NONBLOCK)
                except OSError:
                    continue
                if self._take(fd, flags == os.O_RDWR):
                    return True
                os.close(fd)
                break
        return False

    def _take(self, fd, writable):
        if BTN_GAMEPAD not in _bits(self._get(fd, 0x20 + EV_KEY, 96)):
            return False
        axes = _bits(self._get(fd, 0x20 + EV_ABS, 8))
        vendor = struct.unpack("@4H", self._get(fd, 0x02, 8))[1]
        self.fd = fd
        self.name = self._get(fd, 0x06, 128).split(b"\0")[0].decode("utf-8", "replace") or "Game controller"
        self.rumbles = writable and FF_RUMBLE in _bits(self._get(fd, 0x20 + EV_FF, 16))
        self._effect, self._level, self._sent = -1, (0, 0), 0.0
        # Sony's and Nintendo's drivers name the face buttons by place; the Xbox one by its letters,
        # which are the other way round for these two
        place = vendor in (SONY, NINTENDO)
        self.keys = dict(EV_KEYS)
        self.keys[BTN_NORTH], self.keys[BTN_WEST] = ("y", "x") if place else ("x", "y")
        # Z / RZ are the triggers only when the right stick is somewhere else
        trig = {ABS_BRAKE: "lt", ABS_GAS: "rt"}
        if ABS_RX in axes:
            trig.update({ABS_Z: "lt", ABS_RZ: "rt"})
        self.trig, self.held = {}, set()
        for code, name in trig.items():
            if code in axes:
                val, lo, hi = struct.unpack("@3i", self._get(fd, 0x40 + code, 24)[:12])
                self.trig[code] = (name, lo, max(1, hi - lo), Trigger())
                self._event(EV_ABS, code, val)
        for code in _bits(self._get(fd, 0x18, 96)):      # what is held as it is opened
            self._event(EV_KEY, code, 1)
        return True

    def _set(self, name, on):
        (self.held.add if on else self.held.discard)(name)

    def _event(self, kind, code, val):
        if kind == EV_KEY and code in self.keys:
            # a pad with travel on its triggers sends a click for them too; the travel decides
            name = self.keys[code]
            if not any(t[0] == name for t in self.trig.values()):
                self._set(name, val)
        elif kind == EV_ABS and code in self.trig:
            name, lo, span, trigger = self.trig[code]
            self._set(name, trigger.feed((val - lo) / span))
        elif kind == EV_ABS and code in (ABS_HAT0X, ABS_HAT0Y):
            less, more = ("left", "right") if code == ABS_HAT0X else ("up", "down")
            self._set(less, val < 0)
            self._set(more, val > 0)

    def read(self):
        while True:
            try:
                raw = os.read(self.fd, EVENT.size * 64)
            except BlockingIOError:
                break
            except OSError:
                return None
            if not raw:
                return None
            for _s, _us, kind, code, val in EVENT.iter_unpack(raw):
                self._event(kind, code, val)
            if len(raw) < EVENT.size * 64:
                break
        return set(self.held)

    def rumble(self, low, high):
        if not self.rumbles:
            return
        level = (int(low * 65535), int(high * 65535))
        buf = bytearray(FF_SIZE)
        FF_HEAD.pack_into(buf, 0, FF_RUMBLE, self._effect, 0, 0, 0, 5000, 0)
        struct.pack_into("@HH", buf, 16, *level)
        try:
            self._ioctl(self.fd, _ioc(1, 0x80, FF_SIZE), buf)
            self._effect = struct.unpack_from("@h", buf, 2)[0]
            os.write(self.fd, EVENT.pack(0, 0, EV_FF, self._effect, 1 if any(level) else 0))
        except OSError:
            pass

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None


def backends():
    """The readers this computer has, best first."""
    out = []
    for make in {"win32": (XInput, WinMM), "linux": (Evdev,)}.get(sys.platform, ()):
        try:
            out.append(make())
        except (OSError, AttributeError, ImportError):
            pass
    return out


# ------------------------------------------------------------------ rumble
class Rumble:
    """Everything shaking the pad now, as one level per motor: (low, high), each 0..1.  The low
    motor is the heavy one.  Overlapping hits take the strongest, so two at once is not a scream."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.pulses = []
        self.steady = (0.0, 0.0)

    def pulse(self, low, high, ms):
        with self.lock:
            self.pulses.append((self.clock() + max(RUMBLE_MIN_S, ms / 1000.0), low, high))

    def hold(self, low, high):
        """A motor the game keeps running (the shaker); (0, 0) lets go."""
        with self.lock:
            self.steady = (low, high)

    def clear(self):
        with self.lock:
            self.pulses, self.steady = [], (0.0, 0.0)

    def level(self):
        with self.lock:
            now = self.clock()
            self.pulses = [p for p in self.pulses if p[0] > now]
            on = [self.steady] + [p[1:] for p in self.pulses]
        return tuple(min(1.0, max(0.0, max(p[k] for p in on))) for k in (0, 1))


# ------------------------------------------------------------------ reader
class Reader:
    """A thread that watches for a pad and reads it.

    ``on_edge(control, level)`` and ``on_pad(name, rumbles)`` (name "" when it is gone) are called on
    that thread.  A pad that goes away lets go of everything it held first, so no flipper sticks."""

    def __init__(self, on_edge, on_pad=None, found=None, clock=time.monotonic, wait=None):
        self.on_edge, self.on_pad = on_edge, on_pad or (lambda name, rumbles: None)
        self._found = found             # the backends; None: this computer's, made on the thread
        self.clock = clock
        self.mix = Rumble(clock)
        self.pad = None
        self.held = set()
        self._stop = threading.Event()
        self._wait = wait or self._nap
        self._thread = None
        self._sent, self._sent_at = (0.0, 0.0), 0.0

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="gamepad", daemon=True)
            self._thread.start()

    def stop(self, wait=1.0):
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(wait)

    def _nap(self, s):
        # time.sleep keeps to a few ms on Windows; waiting on the event is rounded up to 16
        if s < 0.05:
            time.sleep(s)
        else:
            self._stop.wait(s)

    def _run(self):
        if self._found is None:
            self._found = backends()
        try:
            while not self._stop.is_set():
                self._wait(self.step())
        finally:
            self._lose()

    def step(self):
        """One look; how long to wait before the next."""
        if self.pad is None:
            for b in self._found:
                if b.open():
                    self.pad = b
                    self.mix.clear()
                    self.on_pad(b.name, b.rumbles)
                    break
            else:
                return PROBE_S
        now = self.pad.read()
        if now is None:
            self._lose()
            return PROBE_S
        # let go before pressing: a thumb rolling from one side of the d-pad to the other
        for c in sorted(self.held - now):
            self.on_edge(c, 0)
        for c in sorted(now - self.held):
            self.on_edge(c, 1)
        self.held = now
        self._shake()
        return POLL_S

    def _shake(self):
        level, now = self.mix.level(), self.clock()
        # said again each second while it runs: a pad (or its driver) stops by itself after a few
        if level != self._sent or (any(level) and now - self._sent_at >= FF_REFRESH_S):
            self._sent, self._sent_at = level, now
            self.pad.rumble(*level)

    def _lose(self):
        for c in sorted(self.held):
            self.on_edge(c, 0)
        self.held = set()
        pad, self.pad = self.pad, None
        self.mix.clear()
        if pad is not None:
            if any(self._sent):
                pad.rumble(0.0, 0.0)
            pad.close()
            self.on_pad("", False)
        self._sent = (0.0, 0.0)


# ------------------------------------------------------------------ the map
class Mapper:
    """Controls to actions.  Two controls may do one action (either left button flips): it is
    pressed while any of them is held."""

    def __init__(self, bindings=None):
        self.bindings = dict(bindings or {})
        self.down = {}                  # control -> the action it pressed

    def edge(self, control, level):
        """What this edge does: [(action, level)]."""
        if level:
            action = self.bindings.get(control)
            if not action or control in self.down:
                return []
            already = action in self.down.values()
            self.down[control] = action
            return [] if already else [(action, 1)]
        action = self.down.pop(control, None)
        return [(action, 0)] if action and action not in self.down.values() else []

    def rebind(self, bindings):
        """New bindings at once; what the old ones held is let go."""
        out = self.release()
        self.bindings = dict(bindings)
        return out

    def release(self):
        out = [(a, 0) for a in dict.fromkeys(self.down.values())]
        self.down = {}
        return out


def clean(saved, defaults):
    """The saved bindings over the defaults, without anything that is no control."""
    out = dict(defaults)
    if isinstance(saved, dict):
        out.update({c: a for c, a in saved.items() if c in NAMES and isinstance(a, str)})
    return out
