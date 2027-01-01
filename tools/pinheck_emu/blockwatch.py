"""blockwatch.py - the Modes tab watches a Blocks mode run on a pinHeck game (PAD-2392).

The other machines' mode runtimes keep a small file that a helper reads (tools/blkwatch_core.py). A pinHeck game has no
files, but this emulator runs every instruction itself: a watched Try it's program calls ``pad_blk_at(mode, block)``
before each block (tools/spooky_emu/modes/pinheck/padblocks.c), and :class:`Blocks` hooks that call. Block counts are
kept here, variables and timers are read from the game's RAM where the program says they are (``pad_blk_layout``), and
Pause and Step stop the emulated processor, so the game's own clock stands still with it.

``<PRG>.watch.json`` beside the program says what is watched. The Modes tab talks to this process over a socket on this
computer only, with the same lines as a helper's; ``<PRG>.watch.port`` says where.

A CHANGED MODE (PAD-2746). The game reads its blocks into RAM once, as it starts, so the tab sends the whole changed
program. A second emulated board boots it, out of sight, until its blocks are read; then, between two of the game's
milliseconds with no mode running, the running game gets that program and that memory. A mode whose blocks did not
change keeps its variables and timers.
"""
import base64
import importlib.util
import json
import os
import socket
import struct
import threading
import time
import zlib

from unicorn import UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_4, UC_MIPS_REG_5

HERE = os.path.dirname(os.path.abspath(__file__))
EVERY_MS = 20               # how often the values are read, in the game's time
BK_MAGIC = 0x314B4250       # padblocks.c: its programs are read
BLK_SIZE = 0xA000           # padblocks.c: BLK_END - BLK_RAM, all its memory
BM_LAST_BALLS = 116         # struct bglob: from bm to last_balls
BM_WAS_IN_GAME = 127        # ... and was_in_game, xmask
SAVER_SIZE = 40             # struct bsaver, the last of struct bglob: the first mode's memory follows
MAX_MODES = 24
FLASH = 0x1D000000          # where the program is, as the emulator maps it
FLASH_SIZE = 0x80000
FLASH_RUN = 0x9D000000      # ... and where it runs
BOOT_MS = 60000             # a changed program has read its blocks by then, in its own time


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
        self.conf, self.places = conf, self._words(conf["layout"], 10)
        self.new = None                         # the changed program on its way in
        self.serials = {}                       # key -> the number of its change
        self.answers = {}                       # key -> (number, "wait" / "ok" / "no <why>" / "fail <why>")
        self.newest = 0
        self._making = threading.Lock()
        if conf.get("entry"):
            self.pic.mu.hook_add(UC_HOOK_CODE, self._top, begin=conf["entry"], end=conf["entry"])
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

    # ---- a changed program (PAD-2746) ---------------------------------------------------
    def _idle(self):
        """No mode runs, and no ball save of a mode is on."""
        running, step = self.places[6], self.places[8]
        mem = self.pic.mu.mem_read
        if any(mem((running + step * i) & 0x1FFFFFFF, 1)[0] for i in range(MAX_MODES)):
            return False
        bm = [b for b in self._words(self.places[1], MAX_MODES) if b]
        return not bm or not mem((min(bm) - SAVER_SIZE) & 0x1FFFFFFF, 1)[0]

    def _top(self, uc, _address, _size, _user):
        """The runtime is called, as once a millisecond: nothing of a mode is under way."""
        new = self.new
        if new is None or self.pic._in_isr:
            return
        if self._idle():
            self.new = None
            self.pic.halt()                     # the program is written with the processor at rest
            self.machine._q.put((self._put_in, (new,)))
        else:
            for key, n in new["serials"].items():
                self.answers[key] = (n, "wait")

    def _put_in(self, new):
        mu, old, now = self.pic.mu, self.places, self.pic.millis
        ram = bytearray(new["ram"])
        base = old[0] - 4                       # BLK_RAM: magic is its second word

        def word(at):
            return struct.unpack_from("<I", ram, at - base)[0]

        def text(prg, at):                      # a mode's blocks, as its memory points at them
            at = (at & 0x1FFFFFFF) - FLASH
            return bytes(prg[at:prg.index(b"\0", at)])
        flash = mu.mem_read(FLASH, FLASH_SIZE)
        for i, b in enumerate(self._words(old[1], MAX_MODES)):
            n = word(old[1] + 4 * i)
            if not (b and n) or text(flash, self._words(b, 1)[0]) != text(new["flash"], word(n)):
                continue
            nv, nt = mu.mem_read((b + old[4]) & 0x1FFFFFFF, 1)[0], mu.mem_read((b + old[5]) & 0x1FFFFFFF, 1)[0]
            for at, count in ((old[2], nv), (old[2] + 8, nv), (old[3], nt)):    # var, last, t_end
                struct.pack_into("<%dI" % count, ram, word(n + at) - base, *self._words(self._words(b + at, 1)[0], count))
        for at, size in ((BM_LAST_BALLS, 4), (BM_WAS_IN_GAME, 2)):
            ram[old[1] + at - base:old[1] + at - base + size] = mu.mem_read((old[1] + at) & 0x1FFFFFFF, size)
        for at in range(0, len(flash), 64):
            part = new["flash"][at:at + 64]
            if part != flash[at:at + 64]:
                mu.mem_write(FLASH + at, part)
                mu.ctl_remove_cache(FLASH_RUN + at, FLASH_RUN + at + 64)        # the calls into what moved are code
        mu.mem_write(base & 0x1FFFFFFF, bytes(ram))
        for key, n in new["blocks"].items():
            self.hits[key] = [0] * n
        self._keep(new)
        for key, n in new["serials"].items():
            self.answers[key] = (n, "ok")
        print("== PAD: the changed blocks are in the running game (%d ms) ==" % now, flush=True)

    def _keep(self, new):
        """Power cycle starts the changed program too."""
        try:
            with open(self.machine.prg_path, "wb") as f:
                f.write(new["prg"])
            for m in self.conf["modes"].values():
                m["blocks"] = new["blocks"][m["key"]]
            with open(self.machine.prg_path + ".watch.json", "w", encoding="utf-8") as f:
                json.dump(self.conf, f)
        except OSError as e:
            print("== PAD: the changed program is not kept: %s ==" % e, flush=True)

    def _make(self, want):
        """The changed program's blocks, read by a second board. Off the emulated processor's thread."""
        with self._making:
            if want["n"] != self.newest:        # a newer one came meanwhile: it has these changes too
                return
            try:
                new = self._read_program(want)
            except Exception as e:              # noqa: BLE001: the page says it; the game plays on
                new = "fail %s" % (str(e) or type(e).__name__)
            if want["n"] != self.newest:
                return
            if isinstance(new, str):
                for key, n in self.serials.items():
                    self.answers[key] = (n, new)
                self.serials = {}
                return
            new["serials"] = dict(self.serials)
            self.new = new

    def _read_program(self, want):
        from tools.pinheck_emu.run import boot
        prg, base = want["prg"], self.places[0] - 4
        pic, _link = boot(prg, 0, nvram=None, game=self.machine.game or None)
        mem = pic.mu.mem_read
        for _ in range(BOOT_MS):
            pic.run_ms(1)
            if struct.unpack("<I", mem((base + 4) & 0x1FFFFFFF, 4))[0] == BK_MAGIC:
                break
        else:
            return "fail the changed program did not start"
        ram = bytes(mem(base & 0x1FFFFFFF, BLK_SIZE))
        bm = struct.unpack_from("<%dI" % MAX_MODES, ram, self.places[1] - base)
        if struct.unpack_from("<I", ram)[0]:
            return "no a mode of yours in it is written in C, and its values would be lost"
        for key, i in want["slots"].items():
            if not bm[i]:
                return "fail the game could not read its blocks"
        flash = bytes(mem(FLASH, FLASH_SIZE))     # with the emulator's own changes to the program, as the running one has
        return {"prg": prg, "flash": flash, "ram": ram, "blocks": want["blocks"]}

    def put_live(self, slug, serial, data):
        """A changed program for the running game: zlib'd JSON, ``prg`` in base64, ``slots`` ``{key: its number}`` and
        ``blocks`` ``{key: how many it has}``."""
        if not self.conf.get("entry"):
            return "this game's window is from an older version of the app"
        try:
            d = json.loads(zlib.decompress(data))
            want = dict(d, prg=base64.b64decode(d["prg"]))
        except (ValueError, KeyError, zlib.error):
            return "the change did not arrive whole"
        self.newest += 1
        want["n"] = self.newest
        self.answers.pop(slug, None)
        old, self.new = self.new, None
        if old:
            self.serials = dict(old["serials"], **self.serials)
        self.serials[slug] = serial
        threading.Thread(target=self._make, args=(want,), daemon=True, name="pinheck-change").start()
        return ""

    def said_live(self, slug):
        return self.answers.get(slug)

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
