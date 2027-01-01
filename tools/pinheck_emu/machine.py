"""A pinHeck game running in real time, for a window to drive (PAD-320).

``Machine`` boots a game (``run.boot`` with its balls, screen and sound) and
runs it on a thread of its own, paced to the wall clock. Everything the
player does - switches, buttons, balls, pause - is queued and applied by
that thread between emulated milliseconds, so the CPU is never touched from
two threads. ``frame()`` and ``status()`` are safe from any thread.

A game comes as its update zip (``Jetsons_Code.zip``, ``DOM_v6.zip``,
``rzupdate_V26.zip``: a PRG and the SD card's DMD/ and SFX/) or as the PRG
in an unpacked card folder. A zip is unpacked once into ``cache_dir``.
"""
import collections
import os
import queue
import threading
import time
import zipfile

from tools.pinheck_emu.games import coil_pins, game_of
from tools.pinheck_emu.rewind import History
from tools.pinheck_emu.run import boot

TAP_MS = 150


def cache_root():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    return os.path.join(base, "PinballAssetDecryptor", "pinheck")


def find_prg(folder):
    """The game program in an unpacked card: ``<GAME>_Vnnn.PRG``."""
    for root, _dirs, files in os.walk(folder):
        for f in sorted(files):
            if f.upper().endswith(".PRG"):
                return os.path.join(root, f)
    return None


def unpack(path, cache_dir=None, on_unpack=None, project=None):
    """(prg path, card folder) for a zip, a PRG, or a card folder; raises
    ValueError when there is no game program in it.  *project* (PAD-2770): the folder the app made with the open
    project's changes; the card is then a copy of the unpacked one, out of links, with those in it."""
    if os.path.isdir(path):
        prg = find_prg(path)
    elif path.lower().endswith(".zip"):
        stem = os.path.splitext(os.path.basename(path))[0]
        dest = os.path.join(cache_dir or cache_root(), stem)
        stamp = os.path.join(dest, ".unpacked")
        st = os.stat(path)
        size = "%d %d" % (st.st_size, st.st_mtime_ns)
        with zipfile.ZipFile(path) as z:
            if not (os.path.isfile(stamp) and open(stamp).read() == size):
                if on_unpack:
                    on_unpack()
                os.makedirs(dest, exist_ok=True)
                z.extractall(dest)
                with open(stamp, "w") as f:
                    f.write(size)
            else:
                # the program always from this zip: a modes update PAD built has the stock
                # one's name and the same card, and shares its unpacked folder (PAD-1422)
                for n in z.namelist():
                    if n.upper().endswith(".PRG"):
                        z.extract(n, dest)
        if project:
            from tools.xbox_emu.lay_over import lay_over
            dest = lay_over(dest, project)
        prg = find_prg(dest)
    else:
        prg = path
    if not prg or not os.path.isfile(prg):
        raise ValueError("no pinHeck game program (<GAME>_Vnnn.PRG) in %s" % path)
    card = os.path.dirname(prg)
    if not os.path.isdir(os.path.join(card, "DMD")):        # PRG in a subfolder
        up = os.path.dirname(card)
        card = up if os.path.isdir(os.path.join(up, "DMD")) else card
    return prg, card


class Machine:
    def __init__(self, path, nvram=None, mute=False, cache_dir=None, prg=None, balls=True,
                 on_unpack=None, project=None):
        """*prg* (PAD-1422, the Modes tab's Try it): run this program instead of the update's
        own, on the update's card (a modes PRG PAD built from the stock one). *balls*
        False (PAD-2242): no balls are moved for the game - ``balls`` is None and
        ``plunge``/``drain`` do nothing; the caller drives the trough and shooter switches."""
        self.prg_path, self.card = unpack(path, cache_dir, on_unpack, project)
        if prg:
            self.prg_path = prg
        self.game = game_of(self.prg_path) or {}
        self.title = self.game.get("title") or os.path.basename(self.prg_path)
        self.nvram = nvram or os.path.join(cache_dir or cache_root(), "nvram",
                                           os.path.basename(self.prg_path).split("_")[0])
        self.mute = mute
        self._q = queue.Queue()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.paused = False
        self.error = None
        self.fired = []                     # (millis, coil name), newest last
        self.hits = collections.deque(maxlen=40)    # the same names, for whoever takes them (window.py)
        self.held = set()
        self._started_at = None
        self.speed = 0.0
        link_box = []
        self.pic, self.link = boot(open(self.prg_path, "rb").read(), 0, card=self.card,
                                   nvram=self.nvram, link_box=link_box,
                                   game=self.game or None, balls=balls)
        self.board, self.balls, self.av, self.sound = (
            self.link.board, self.link.balls, self.link.av, self.link.sound)
        from tools.pinheck_emu.board import Lamps, Outputs
        self.lamps = Lamps(self.pic)
        self.outputs = Outputs(self.pic, self.game)
        # the lamp driver only multiplexes lamps nobody sees here: every 8th
        # interrupt is enough, and the game is otherwise unchanged (same
        # packets and videos as a full run, PAD-320 pass 8)
        self.pic.timer_divide[2] = 8
        if mute:
            self.sound.master = 0.0
        by_port = {}
        for name, (port, mask) in (coil_pins(self.game).items() if self.game else ()):
            by_port.setdefault(port, []).append((mask, name))
        masks = {port: sum(m for m, _ in v) for port, v in by_port.items()}

        def lat(port, old, new):
            rose = new & ~old & masks[port]
            if rose:
                for m, n in by_port[port]:
                    if rose & m:
                        self.fired.append((self.pic.millis, n))
                        self.hits.append(n)
                del self.fired[:-40]
        self.pic.watch(by_port, lat)
        # Rewind (PAD-2735). ``rewinds`` counts them, ``rewound_ms`` is how far the last one went.
        self.history = None if os.environ.get("PAD_REWIND") == "0" else History(self)
        self.rewinds = self.rewound_ms = 0
        self.thread = threading.Thread(target=self._run, name="pinheck-cpu", daemon=True)

    # ---- the CPU thread ----------------------------------------------------
    def start(self):
        self.thread.start()

    def _apply(self, now):
        while True:
            try:
                what, arg = self._q.get_nowait()
            except queue.Empty:
                return
            if what == "press":
                self.board.set(arg, True)
                self.held.add(arg)
            elif what == "release":
                self.board.set(arg, False)
                self.held.discard(arg)
            elif what == "plunge" and self.balls:
                self.balls.plunge()
            elif what == "drain" and self.balls:
                self.balls.drain()
            elif what == "rewind":
                self._rewind()
            elif what == "serial":
                self.pic.serial_in(arg)
            elif callable(what):
                what(*arg)

    def _rewind(self):
        if self.history is None:
            return
        self.rewound_ms = self.history.back()
        self.rewinds += 1
        if self.rewound_ms:
            # the player's hands stay where they are now, not where they were
            names, balls = self.board.names, self.balls
            own = set(balls.trough) | {balls.shooter_sw} if balls else set()
            now = {h if isinstance(h, int) else names.get(h) for h in self.held}
            for sw in set(self.board.matrix) - own:
                if sw not in self.held:
                    self.board.set(sw, False)
            for name in names:
                if name not in ("door", "ready") and names[name] not in now:
                    self.board.set(name, False)
            for h in self.held:
                self.board.set(h, True)

    def _run(self):
        """Keep emulated time on the wall clock: run what is due (up to 50
        ms at a time), sleep only when ahead. When the PC cannot keep up the
        game runs slow rather than skipping (``speed`` says by how much)."""
        try:
            wall0, emu0 = time.monotonic(), self._now()
            last = (wall0, emu0)
            while not self._stop.is_set():
                if self.paused:
                    with self._lock:
                        self._apply(self._now())        # Rewind works on a paused game too
                    time.sleep(0.05)
                    wall0, emu0 = time.monotonic(), self._now()
                    continue
                due = int((time.monotonic() - wall0) * 1000) - (self._now() - emu0)
                if due <= 0:
                    time.sleep(0.004)
                    continue
                with self._lock:
                    at = self._now()
                    self._apply(at)
                    if self._now() < at:            # a rewind: the clock went back
                        wall0, emu0 = time.monotonic(), self._now()
                        last = (wall0, emu0)
                        continue
                    self.pic.run_ms(min(due, 50))
                    if self.history is not None:
                        self.history.tick()
                if due > 1000:                     # far behind (a slow PC): don't chase
                    wall0, emu0 = time.monotonic(), self._now()
                t = time.monotonic()
                if t - last[0] >= 1:
                    self.speed = (self._now() - last[1]) / 1000 / (t - last[0])
                    last = (t, self._now())
        except Exception as e:                       # noqa: BLE001
            self.error = "%s: %s" % (type(e).__name__, e)
        finally:
            self._save()

    def _now(self):
        return self.pic.millis if self.pic.millis_addr else 0

    def _save(self):
        from tools.pinheck_emu.run import NVRAM
        try:
            os.makedirs(self.nvram, exist_ok=True)
            for (name, _), data in zip(NVRAM, (self.pic.i2c_devices[0x50].data, self.link.eeprom)):
                with open(os.path.join(self.nvram, name), "wb") as f:
                    f.write(data)
        except OSError:
            pass

    def stop(self):
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(5)

    # ---- what the window calls -------------------------------------------
    def press(self, switch):
        self._q.put(("press", switch))

    def release(self, switch):
        self._q.put(("release", switch))

    def tap(self, switch, ms=TAP_MS):
        self.press(switch)
        threading.Timer(ms / 1000, self.release, (switch,)).start()

    def plunge(self):
        self._q.put(("plunge", None))

    def drain(self):
        self._q.put(("drain", None))

    def rewind(self):
        """About 10 seconds back (rewind.py)."""
        self._q.put(("rewind", None))

    def serial(self, text):
        self._q.put(("serial", text.encode("latin1")))

    def frame(self):
        # no CPU lock (PAD-2242): Av.frame is safe from any thread on its own,
        # so a picture never waits for an emulated millisecond to finish
        return self.av.frame(self.pic.millis if self.pic.millis_addr else 0)

    def status(self):
        b = self.balls
        ms = self.pic.millis if self.pic.millis_addr else 0
        return {
            "title": self.title, "seconds": ms / 1000, "speed": round(self.speed, 2),
            "paused": self.paused, "error": self.error,
            "rewind": self.history and {"ready": self.history.ready(), "n": self.rewinds,
                                        "ms": self.rewound_ms},
            "trough": b.in_trough if b else None, "shooter": b.in_shooter if b else None,
            "in_play": b.in_play if b else None,
            "coils": [n for t, n in self.fired if ms - t < 1500][-6:],
            "playing": [c.name for c in list(self.sound.channels.values())],
            "closed": sorted(self.board.matrix),
            "lamps": self.lamps.levels(),
            **self.outputs.levels(),
            "scores": {str(k): v for k, v in sorted(self.av.scores.items())},
            "held": sorted(str(h) for h in self.held),
            "uart": self.pic.uart[-600:].decode("latin1", "replace"),
        }
