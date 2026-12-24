"""blockwatch.py - the Modes tab watches a Blocks mode run on a pinHeck game (PAD-2392).

The other machines' mode runtimes keep a small file that a helper reads (tools/blkwatch_core.py). A pinHeck game has no
files, but this emulator runs every instruction itself: a watched Try it's program calls ``pad_blk_at(mode, block)``
before each block (tools/spooky_emu/modes/pinheck/padblocks.c), and :class:`Blocks` hooks that call. Block counts are
kept here, variables and timers are read from the game's RAM where the program says they are (``pad_blk_layout``), and
Pause and Step stop the emulated processor, so the game's own clock stands still with it.

``<PRG>.watch.json`` beside the program says what is watched. The Modes tab talks to this process over a socket on this
computer only, with the same lines as a helper's; ``<PRG>.watch.port`` says where.
"""
import importlib.util
import json
import os
import socket
import struct
import threading
import time

from unicorn import UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_4, UC_MIPS_REG_5

HERE = os.path.dirname(os.path.abspath(__file__))
EVERY_MS = 20               # how often the values are read, in the game's time
BK_MAGIC = 0x314B4250       # padblocks.c: its programs are read


def _core():
    spec = importlib.util.spec_from_file_location("pad_blkwatch_core",
                                                  os.path.join(os.path.dirname(HERE), "blkwatch_core.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def wanted(prg):
    """The watch file beside *prg*, or None."""
    try:
        with open("%s.watch.json" % prg, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


class Blocks:
    """The watched modes of one machine, as blkwatch_core's Watcher takes a rig. Everything that touches the emulated
    processor runs on its own thread (the hook and :meth:`tick`); the others only read what it left."""

    def __init__(self, machine, conf):
        self.machine, self.pic = machine, machine.pic
        self.slots = {int(i): m["key"] for i, m in conf["modes"].items()}
        self.paths = {}                         # key -> its report; blkwatch_core only asks for the keys
        self.hits = {m["key"]: [0] * int(m["blocks"]) for m in conf["modes"].values()}
        self.held = {}                          # key -> the block it stands before
        self.stop = set()                       # the modes told to stop at their next block
        self.layout = conf["layout"]
        self.passing = False
        at = conf["at"]
        self.pic.mu.hook_add(UC_HOOK_CODE, self._at, begin=at, end=at)
        self.pic.on_ms.append(self.tick)

    # ---- on the emulated processor's thread ---------------------------------------------
    def _at(self, uc, _address, _size, _user):
        if self.passing:                        # the block it stood before: it goes on
            self.passing = False
            return
        key = self.slots.get(uc.reg_read(UC_MIPS_REG_4))
        n = uc.reg_read(UC_MIPS_REG_5)
        if key is None or n >= len(self.hits[key]):
            return
        self.hits[key][n] += 1
        if key in self.stop and not self.pic._in_isr:
            self.stop.discard(key)
            self._read(key)
            self.held[key] = n
            self.passing = True
            self.machine.paused = True
            self.pic.halt()

    def _words(self, at, n):
        return struct.unpack("<%dI" % n, self.pic.mu.mem_read(at & 0x1FFFFFFF, 4 * n)) if n else ()

    def _read(self, key):
        slot = next(i for i, k in self.slots.items() if k == key)
        magic, bm, o_var, o_end, o_nvars, o_ntimers, running, ends, step, player = self._words(self.layout, 10)
        if self._words(magic, 1)[0] != BK_MAGIC:
            return
        b = self._words(bm + 4 * slot, 1)[0]
        if not b:
            return
        mem = self.pic.mu.mem_read
        now = self.pic.millis
        nv, nt = mem((b + o_nvars) & 0x1FFFFFFF, 1)[0], mem((b + o_ntimers) & 0x1FFFFFFF, 1)[0]
        var, end = self._words(b + o_var, 1)[0], self._words(b + o_end, 1)[0]
        on = bool(mem((running + step * slot) & 0x1FFFFFFF, 1)[0])
        left = self._words(ends + step * slot, 1)[0]
        up = mem(player & 0x1FFFFFFF, 1)[0] & 3
        self.paths[key] = {
            "vars": tuple(v - (1 << 32) if v >> 31 else v for v in self._words(var, nv)),
            "timers": tuple(max(t - now, 0) if t else -1 for t in self._words(end, nt)),
            "on": on, "secs": (max(left - now, 0) + 999) // 1000 if on and left else None, "player": up or 1}

    def tick(self, ms):
        if ms % EVERY_MS == 0:
            for key in self.slots.values():
                self._read(key)

    # ---- blkwatch_core's rig ------------------------------------------------------------
    def files(self, _now):
        return self.paths

    def read(self, slug):
        got = self.paths.get(slug)
        return dict(got, hits=tuple(self.hits[slug]), held=self.held.get(slug)) if got else None

    def control(self, slug, cmd):
        (self.stop.add if cmd else self.stop.discard)(slug)
        self.held.pop(slug, None)

    def paused(self):
        return self.machine.paused

    def turn(self, on):
        self.machine.paused = on


class Server:
    """One listener on this computer, for one app at a time; *machine*: a function giving the machine that runs now."""

    def __init__(self, conf, prg, blocks):
        self.conf, self.blocks = conf, blocks
        self.core = _core()
        self.sock = socket.create_server(("127.0.0.1", 0))
        tmp = "%s.watch.port.tmp" % prg
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"run": conf["run"], "port": self.sock.getsockname()[1]}, f)
        os.replace(tmp, "%s.watch.port" % prg)
        threading.Thread(target=self._accept, daemon=True, name="pinheck-watch").start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                try:
                    self._talk(conn)
                except OSError:
                    pass

    def _talk(self, conn):
        def say(d):
            conn.sendall((json.dumps(d, separators=(",", ":")) + "\n").encode())

        def read(n, wait):
            conn.settimeout(wait)
            try:
                return conn.recv(n)
            except socket.timeout:
                return None
            finally:
                conn.settimeout(5)

        buf = b""
        while b"\n" not in buf:                     # the run it is asked about, first
            got = read(256, 5)
            if not got or len(buf) > 256:
                return
            buf += got
        run, buf = buf.split(b"\n", 1)
        if run.decode("ascii", "replace").strip() != self.conf["run"]:
            return
        say({"live": True})
        rig = self.blocks()
        w = self.core.Watcher(rig, say)
        try:
            while True:
                if self.blocks() is not rig:        # Power cycle: another machine, and nothing said of it yet
                    rig = w.rig = self.blocks()
                w.poll(time.monotonic())
                got = read(4096, w.wait_s())
                if got == b"":
                    return
                buf += got or b""
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    w.ask(line.decode("utf-8", "replace"))
        finally:
            w.leave()
