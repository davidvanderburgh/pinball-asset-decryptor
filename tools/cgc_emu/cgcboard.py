#!/usr/bin/env python3
"""cgcboard.py - talk to a running Chicago Gaming or Pedretti rig:

  --rig cgc     the WPC remakes (tools/cgc_emu: Medieval Madness, Attack From
                Mars, Monster Bash, Cactus Canyon), through cgcshim.so's
                control FIFO and its state file
  --rig cgcpf   Pulp Fiction (tools/cgcpf_emu), through pfshim.so's io.bin
  --rig pedretti   Tales of the Arabian Nights Remake (tools/pedretti_emu), whose
                totan_shim.so speaks the first one's words, with coloured lamps

  cgcboard.py [--rig R] [--slot N] <request...> | --stream

Requests, one JSON reply line each (the switch window, tools/ap_emu/appf.py,
speaks them to every maker's rig):
  sw N 0|1      hold a switch open / closed
  tap N [ms]    close it for a moment
  rip N 0|1     open and close it fast until told to stop (a spinner)
  plunge | drain | reset      the ball: into play, back in the trough, all home
  pause 0|1     freeze the game / let it go on
  state         switches, lights, coils, balls

--stream reads requests from stdin until it closes: one process for a whole
window, because starting wsl.exe per click costs too long for a flipper.

Switch numbers: a WPC remake's matrix keeps its own (11-88), the coin door's
D1-D8 are 101-108 and the flipper column's F1-F8 are 111-118.  Pulp Fiction's
are its own, 0-79.
"""
import errno
import importlib.util
import json
import os
import re
import signal
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import cgctitles  # noqa: E402

#: the lamp boards have no colour the game knows: a warm white
LIT, DARK = [255, 214, 150], [0, 0, 0]
RIP_S = 0.05
#: Pulp Fiction's lamp banks in the packet it sends its playfield board: byte
#: n is bank n.  Its later bytes are the coils'
PF_LAMP_BANKS = 19


def open_input(path, tries=7):
    """The game's FIFO, to write to. A game that is standing still for a moment
    (Rewind takes its picture, PAD-2735) may have it closed just then: the open
    is tried for a third of a second before "nobody reads it" is believed."""
    while True:
        try:
            return os.open(path, os.O_WRONLY | getattr(os, "O_APPEND", 0) | getattr(os, "O_NONBLOCK", 0))
        except OSError as e:
            tries -= 1
            if e.errno != errno.ENXIO or tries <= 0:
                raise
            time.sleep(0.05)


def load(path, name):
    """A module by its file: both rigs have a sw.py."""
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def number(key):
    """names.json's key -> the window's number: "13", "D8" -> 108, "F2" -> 112"""
    return {"D": 100, "F": 110}[key[0]] + int(key[1:]) if key[0] in "DF" else int(key)


def key_of(n):
    return "D%d" % (n - 100) if 100 < n < 109 else "F%d" % (n - 110) if 110 < n < 119 else str(n)


def outer_pid(box, inner):
    """The number out here of process <inner> of the container <box> (tools/xbox_emu)."""
    with open(os.path.join(box, "game.pid")) as f:
        ns = os.readlink("/proc/%d/ns/pid" % int(f.read()))
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.readlink("/proc/%s/ns/pid" % p) != ns:
                continue
            with open("/proc/%s/status" % p) as f:
                if re.search(r"^NSpid:.*\s%d$" % inner, f.read(), re.M):
                    return int(p)
        except OSError:
            pass
    raise ValueError("not running")


def note_press():
    """A boxed game's boot is kept only when nobody has played yet
    (tools/xbox_emu/boxwarm.py): the rig's own start does not count."""
    box = os.environ.get("PAD_BOX")
    if box and not os.environ.get("PAD_BOX_BOOT"):
        try:
            open(os.path.join(box, "pressed"), "w").close()
        except OSError:
            pass


class Board:
    """What both rigs share: the request line, pause, rip."""

    def __init__(self, rig):
        self.rig = rig
        self.ripping = {}
        self.lock = threading.Lock()

    # -- the game's process
    def pid(self):
        try:
            with open(os.path.join(self.rig, "game.pid")) as f:
                p = int(f.read().strip())
            box = os.path.join(os.path.dirname(self.rig), "box" + os.path.basename(self.rig)[3:])
            if not os.environ.get("PAD_BOX") and os.path.exists(os.path.join(box, "boxed")):
                p = outer_pid(box, p)       # a game that can be saved: its number counts in its container
            os.kill(p, 0)
            return p
        except PermissionError:
            return p
        except (OSError, ValueError):
            return None

    def paused(self):
        p = self.pid()
        try:
            with open("/proc/%d/stat" % p) as f:
                return f.read().rsplit(")", 1)[1].split()[0] == "T"
        except (OSError, TypeError, IndexError):
            return False

    def set_pause(self, on):
        p = self.pid()
        if p:
            os.kill(p, signal.SIGSTOP if on else signal.SIGCONT)
            for _ in range(20):                 # a stop lands a moment later
                if self.paused() == on:
                    break
                time.sleep(0.01)
        return self.paused()

    # -- switches
    def rip(self, n, on):
        old = self.ripping.pop(n, None)
        if old:
            old.set()
        if not on:
            return
        stop = self.ripping[n] = threading.Event()

        def spin():
            v = 1
            while not stop.is_set() and self.pid():
                self.set(n, v)
                v ^= 1
                stop.wait(RIP_S)
            if self.pid():
                self.set(n, 0)
        threading.Thread(target=spin, daemon=True).start()

    def close(self):
        for n in list(self.ripping):
            self.rip(n, 0)
        time.sleep(RIP_S)

    def ask(self, line):
        """One request -> one JSON line."""
        with self.lock:
            try:
                return json.dumps(self.do(line.split()))
            except (OSError, ValueError, KeyError) as e:
                return json.dumps({"err": str(e) or type(e).__name__})

    def do(self, p):
        if not p:
            return {"err": "empty request"}
        if not self.pid():
            return {"up": False} if p[0] == "state" else {"err": "the game is not running"}
        if p[0] == "state":
            out = self.state()
            out.update(up=True, paused=self.paused())
            return out
        if p[0] == "pause":
            return {"paused": self.set_pause(len(p) > 1 and p[1] == "1")}
        if p[0] in ("plunge", "drain", "reset"):
            if self.paused():
                return {"err": "the game is paused"}
            getattr(self, p[0])()
            return {"ok": True}
        if p[0] in ("sw", "tap", "rip") and len(p) >= 2 and p[1].isdigit():
            n = int(p[1])
            if not self.valid(n):
                return {"err": "no switch %d" % n}
            note_press()
            on = len(p) < 3 or p[2] not in ("0", "off")
            if p[0] == "sw":
                self.set(n, on)
            elif p[0] == "rip":
                self.rip(n, on)
            else:
                self.set(n, 1)
                ms = int(p[2]) if len(p) > 2 and p[2].isdigit() else 150
                time.sleep(ms / 1000.0)
                self.set(n, 0)
            return {"ok": True}
        return {"err": "unknown request: " + " ".join(p)}


class Wpc(Board):
    """tools/cgc_emu: the control FIFO, the state file, the events log."""

    def __init__(self, rig):
        super().__init__(rig)
        self.names = {"switches": {}, "flippers": {}, "coils": {}}
        try:
            with open(os.path.join(rig, "names.json")) as f:
                self.names.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.optos = set()          # the state file has these the wrong way round
        try:
            with open(os.path.join(rig, "balls")) as f:
                for part in f.read().strip().split(";"):
                    k, _, v = part.partition("=")
                    if k == "optos":
                        self.optos = {int(x) for x in v.split(",") if x}
            with open(os.path.join(rig, "title")) as f:
                if cgctitles.TITLES[f.read().strip()]["program"] == "pin":
                    self.optos = set()      # Cactus Canyon's program keeps them right
        except (OSError, ValueError, KeyError):
            pass
        self.fires, self.ev_pos, self.ev_tail = {}, 0, ""

    def valid(self, n):
        return (n % 10 in range(1, 9) and 11 <= n <= 88) or 101 <= n <= 108 or 111 <= n <= 118

    def send(self, *lines):
        # the FIFO's reader is the game: never wait for one that has gone.  Paused,
        # the lines wait in the pipe and the game takes them when it goes on
        fd = open_input(os.path.join(self.rig, "ctl"))
        try:
            os.write(fd, "".join(ln + "\n" for ln in lines).encode())
        finally:
            os.close(fd)

    def set(self, n, on):
        k = key_of(n)
        bank = {"D": 0, "F": 1}.get(k[0])
        self.send("sw %d %d" % (n, bool(on)) if bank is None
                  else "sys %d %d %d" % (bank, int(k[1:]) - 1, bool(on)))

    def raw(self):
        out = {}
        with open(os.path.join(self.rig, "state")) as f:
            for ln in f:
                k, _, v = ln.strip().partition(" ")
                out[k] = v
        return out

    def balls(self, raw=None):
        raw = self.raw() if raw is None else raw
        b = dict(kv.split("=", 1) for kv in raw.get("balls", "").split() if "=" in kv)
        return [int(b.get(k) or 0) for k in ("trough", "shooter", "play")]

    def plunge(self):
        self.send("plunge")

    def drain(self):
        _t, shooter, play = self.balls()
        self.send(*(["plunge"] if shooter and not play else []), "drain")

    def reset(self):
        self.send("balls reset")

    def _events(self):
        """The coils fired since the last look (the shim logs `<ms> sol <n>`)."""
        try:
            with open(os.path.join(self.rig, "events")) as f:
                f.seek(self.ev_pos)
                text = self.ev_tail + f.read()
                self.ev_pos = f.tell()
        except OSError:
            return
        whole, _, self.ev_tail = text.rpartition("\n")
        for ln in whole.split("\n"):
            w = ln.split()
            if len(w) == 3 and w[1] == "sol":
                n = self.coil(w[2])
                self.fires[n] = self.fires.get(n, 0) + 1

    def coil(self, n):
        return self.names["coils"].get(str(n)) or "coil %s" % n

    def state(self):
        raw = self.raw()

        def bits(hexs):
            return [(c + 1) * 10 + r + 1 for c in range(len(hexs) // 2)
                    for r in range(8) if int(hexs[2 * c:2 * c + 2], 16) >> r & 1]
        up = set(bits(raw.get("sw", ""))) ^ self.optos
        door = raw.get("sys", "0000")
        for bank, base in ((0, 101), (1, 111)):
            v = int(door[2 * bank:2 * bank + 2] or "0", 16)
            up |= {base + k for k in range(8) if v >> k & 1}
        lamps = set(bits(raw.get("lamps", "")))
        self._events()
        sols = int(raw.get("sols") or "0", 16)
        t, s, p = self.balls(raw)
        return {"switches": {str(n): 1 for n in sorted(up)},
                "lights": {"Lamp %d%d" % (c, r): LIT if c * 10 + r in lamps else DARK
                           for c in range(1, 9) for r in range(1, 9)},
                "coils": {"fires": dict(self.fires),
                          "on": [self.coil(n + 1) for n in range(32) if sols >> n & 1]},
                "balls": {"trough": t, "shooter": s, "in_play": p},
                "frames": int(raw.get("frames") or 0)}


class Totan(Wpc):
    """tools/pedretti_emu: the same pipe and files, and every lamp has its colour."""

    def state(self):
        out = super().state()
        rgb, names, out["lights"] = self.raw().get("rgb", ""), self.names.get("lamps") or {}, {}
        for i in range(len(rgb) // 6):
            n = "%d%d" % (i // 8 + 1, i % 8 + 1)
            if n in names or not names:
                out["lights"]["%s %s" % ((n, names[n]) if names else ("Lamp", n))] = list(bytes.fromhex(rgb[6 * i:6 * i + 6]))
        return out


class PulpFiction(Board):
    """tools/cgcpf_emu: the switches and the game's packets in io.bin."""

    COINS = (72, 73, 74)

    def __init__(self, rig):
        super().__init__(rig)
        self.sw = load(os.path.join(TOOLS, "cgcpf_emu", "sw.py"), "pf_sw")
        self.io = None

    def dev(self):
        if self.io is None:
            self.io = self.sw.IO(os.path.join(self.rig, "io", "io.bin"))
        return self.io

    def valid(self, n):
        return n < len(self.sw.NAMES) and bool(self.sw.NAMES[n])

    def set(self, n, on):
        if n in self.COINS:
            # the game takes a coin switch closed for more than a few
            # hundredths of a second as a stuck one: a coin is one pulse,
            # however long the key is held
            if on:
                self.dev().set(n, True)
                time.sleep(0.05)
                self.dev().set(n, False)
            return
        self.dev().set(n, bool(on))

    def balls(self):
        io, sw = self.dev(), self.sw
        t = sum(1 for n in sw.TROUGH if io.closed(n))
        s = 1 if io.closed(sw.SHOOTER) else 0
        return [t, s, max(0, len(sw.TROUGH) - t - s)]

    def plunge(self):
        io, sw = self.dev(), self.sw
        if not io.closed(sw.SHOOTER):
            return
        io.set(sw.SHOOTER, False)
        time.sleep(0.05)
        io.set(sw.SHOOTER_UPPER, True)
        time.sleep(0.06)
        io.set(sw.SHOOTER_UPPER, False)

    def drain(self):
        io, sw = self.dev(), self.sw
        if self.balls()[2] <= 0:
            if not io.closed(sw.SHOOTER):
                return
            io.set(sw.SHOOTER, False)
        for n in sw.TROUGH:
            if not io.closed(n):
                io.set(n, True)
                return

    def reset(self):
        self.dev().home()

    def state(self):
        io = self.dev()
        t, s, p = self.balls()
        # pfball.py watches every packet and keeps what was lit and what fired
        seen = {}
        try:
            with open(os.path.join(self.rig, "seen.json")) as f:
                seen = json.load(f)
        except (OSError, ValueError):
            pass
        lamps = bytes.fromhex(seen.get("lamps", "")) or bytes(PF_LAMP_BANKS)
        return {"switches": {str(n): 1 for n in range(len(self.sw.NAMES))
                             if self.valid(n) and io.closed(n)},
                "lights": {"Lamp %02d-%d" % (b, k): LIT if lamps[b] >> k & 1 else DARK
                           for b in range(PF_LAMP_BANKS) for k in range(8)},
                "coils": {"fires": {"coil %s" % n: c for n, c in seen.get("fires", {}).items()},
                          "on": []},
                "balls": {"trough": t, "shooter": s, "in_play": p}}


#: --rig -> (the board, the environment variable of its root, the root)
RIGS = {"cgc": (Wpc, "CGC_ROOT", "/var/tmp/pad_cgc"),
        "cgcpf": (PulpFiction, "CGCPF_ROOT", "/var/tmp/pad_cgcpf"),
        "pedretti": (Totan, "PED_ROOT", "/var/tmp/pad_pedretti")}


def rig_dir(rig, slot):
    _c, env, root = RIGS[rig]
    return os.path.join(os.environ.get(env) or root, "rig%s" % slot)


def board(rig, slot):
    return RIGS[rig][0](rig_dir(rig, slot))


def main(argv):
    rig, slot = "cgc", os.environ.get("PAD_SLOT") or "0"
    while argv[:1] in (["--slot"], ["--rig"]) and len(argv) > 1:
        if argv[0] == "--slot":
            slot = argv[1]
        else:
            rig = argv[1]
        argv = argv[2:]
    if not argv or rig not in RIGS:
        print(__doc__, file=sys.stderr)
        return 2
    b = board(rig, slot)
    if argv == ["--stream"]:
        try:
            for line in sys.stdin:
                if line.strip():
                    print(b.ask(line), flush=True)
        finally:
            b.close()                       # a spinner let go with its window
        return 0
    reply = b.ask(" ".join(argv))
    print(reply)
    return 1 if reply.startswith('{"err"') or reply.startswith('{"up": false') else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
