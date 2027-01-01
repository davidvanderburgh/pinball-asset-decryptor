"""Rewind for a pinHeck game (PAD-2735): a picture of the whole machine every
few seconds of play, and going back to one of them.

The emulator is one Python object tree around a Unicorn CPU, so a picture is
the CPU's registers, its RAM, and a copy of what every model (ports, timers,
EEPROM, balls, lamps, the display chip, the sound channels) holds. All of it
is taken and put back by the CPU thread between two emulated slices.

The objects themselves stay: their contents are put back INTO them, so the
hooks, closures and bound methods that point at them go on working. What the
player holds down stays as it is now (``Machine.rewind``).
"""
import collections
import types

STEP_MS = 5000          # one picture every so much emulated time
KEEP = 13               # a minute of them
BACK_MS = 10000         # one press of Rewind
LEAST_MS = 1000         # nothing younger than this is worth going back to
RAM_SIZE = 0x20000

#: Logs that only grow: their length is the picture, going back cuts them.
LOGS = {"packets", "played", "uart", "levels", "fired"}
#: What a picture leaves alone: wiring, file caches, and the player's volume.
SKIP = {"on_lat", "on_ms", "_watch", "_cache", "files", "_lock", "mu", "prg",
        "master", "hits", "i2c_devices"}
_PLAIN = (int, float, str, bytes, bool, type(None))


def _copy(v, memo):
    """``v`` with every container and every moving part (a playing clip, a
    display layer) copied; recordings, videos and code are shared."""
    if isinstance(v, _PLAIN):
        return v
    got = memo.get(id(v))
    if got is not None:
        return got[1]
    if isinstance(v, bytearray):
        new = bytearray(v)
    elif isinstance(v, collections.deque):
        new = collections.deque((_copy(x, memo) for x in v), v.maxlen)
    elif isinstance(v, list):
        new = [_copy(x, memo) for x in v]
    elif isinstance(v, tuple):
        new = tuple(_copy(x, memo) for x in v)
    elif isinstance(v, set):
        new = set(v)
    elif isinstance(v, dict):
        new = v.copy()                  # keeps a defaultdict or Counter one
        for k in new:
            new[k] = _copy(new[k], memo)
    elif type(v).__name__ in ("Clip", "Layer"):
        new = object.__new__(type(v))
        for k in getattr(v, "__slots__", None) or v.__dict__:
            setattr(new, k, _copy(getattr(v, k), memo))
    else:
        new = v
    memo[id(v)] = (v, new)              # v kept, so its id stays its own
    return new


def _put(obj, name, new):
    """``new`` into ``obj.name``, in place where something may hold on to it."""
    old = getattr(obj, name, None)
    if type(old) is type(new) and old is not new:
        if isinstance(old, (bytearray, list)):
            old[:] = new
            return
        if isinstance(old, (dict, set)):
            old.clear()
            old.update(new)
            return
        if isinstance(old, collections.deque):
            old.clear()
            old.extend(new)
            return
    setattr(obj, name, new)


class Picture:
    def __init__(self, machine):
        pic = machine.pic
        self.ms = machine._now()
        self.cpu = pic.mu.context_save()
        self.ram = bytes(pic.mu.mem_read(0, RAM_SIZE))
        memo, self.parts = {}, []
        for o in parts(machine):
            state, cut = {}, {}
            for k, v in o.__dict__.items():
                if k in SKIP or isinstance(v, (types.FunctionType, types.MethodType)):
                    continue
                if k in LOGS:
                    cut[k] = len(v)
                else:
                    state[k] = _copy(v, memo)
            self.parts.append((o, state, cut))

    def put_back(self, machine):
        mu = machine.pic.mu
        mu.mem_write(0, self.ram)
        mu.context_restore(self.cpu)
        prop = machine.av and machine.av.prop
        version = prop.version if prop else 0
        memo = {}                       # the picture stays whole: it can be used twice
        for o, state, cut in self.parts:
            for k, v in state.items():
                _put(o, k, _copy(v, memo))
            for k, n in cut.items():
                del getattr(o, k)[n:]
        if prop:
            prop.version = version + 1  # or the window keeps showing the last frame


def parts(machine):
    """The objects that hold the machine's state."""
    av = machine.av
    return [o for o in (machine.pic, *machine.pic.i2c_devices.values(), machine.link,
                        machine.board, machine.balls, av, av and av.prop, machine.sound,
                        machine.lamps, machine.outputs) if o is not None]


class History:
    """The last minute of one machine. CPU thread only, except ``ready``."""

    def __init__(self, machine):
        self.machine = machine
        self.pictures = collections.deque(maxlen=KEEP)

    def _locked(self, f):
        m = self.machine
        if m.av is None:
            return f()
        with m.av._lock, m.sound._lock:     # the window's and the sound card's threads
            return f()

    def tick(self):
        """A picture when one is due."""
        now = self.machine._now()
        if now and (not self.pictures or now - self.pictures[-1].ms >= STEP_MS):
            self.pictures.append(self._locked(lambda: Picture(self.machine)))

    def ready(self):
        try:
            return self.machine._now() - self.pictures[0].ms >= LEAST_MS
        except IndexError:
            return False

    def back(self, ms=BACK_MS):
        """Go back about ``ms``; how far it went, 0 with nothing to go back to."""
        now = self.machine._now()
        old = [p for p in self.pictures if now - p.ms >= LEAST_MS]
        if not old:
            return 0
        pick = min(old, key=lambda p: abs(now - p.ms - ms))
        while self.pictures[-1] is not pick:
            self.pictures.pop()
        self._locked(lambda: pick.put_back(self.machine))
        return now - pick.ms
