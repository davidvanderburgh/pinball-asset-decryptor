#!/usr/bin/env python3
"""boardbot.py - the bot's hands on the rigs without ball paths (PAD-2579): ../modebot_core.py over a Barrels of Fun,
Spooky, Pinball Brothers, American Pinball, Dutch Pinball or Jersey Jack run.

    boardbot.py BOARD RIG BLK RUN        started by each rig's modebot.sh; one process for as long as the bot plays

BOARD is ``sock:<path>`` (a board that answers ``sw``, ``plunge``, ``drain`` and ``state`` on a socket), ``ap`` or
``dp`` (the two that read a FIFO), or ``jjp`` (its switches are in shared memory). RIG is this slot's folder, BLK the folder its watched modes keep their files in: the
mode log and the modes' triggers are there too. RUN is the number the run was started with (BLK/watch.id).

The game's clock is the rig's padspeed block when the run has one (clock.sh); the bot's own runs do. Without it the game
keeps real time, and the time it stood frozen (../blkwatch_core.py keeps it) does not count.
"""
import base64
import glob
import heapq
import io
import json
import os
import re
import socket
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path[:0] = [HERE, TOOLS]

import modebot_core as C  # noqa: E402
import replayclock  # noqa: E402

COINS = 4
PRESSED_S = 8.0                 # game: a ball still in the lane this soon after the Launch button was pressed is sent off without it
COIN_GAP_S = 1.2                # real seconds: Alien drops a coin that comes sooner
LOOK_S = 0.04                   # real seconds between two looks at the board
FROZEN = 56                     # blkwatch_core.py: ms the game has stood frozen
NAMES = {                       # a rig's own names for the cabinet's switches, the best first
    "coin": (r"coin_?1", r"coin(_?drop|_?left)?", r"coin_?slot_?1", r"credit_?1", r"coin_?2", r"(?!.*door).*coin.*"),
    "start": (r"start(_?button)?", r".*start_?button.*"),
    "launch": (r"launch(_?ball)?(_?button)?", r"plunge(_?button)?", r".*launch.*button.*"),
    "left": (r"flipper_?(button_?ll|lw_?l|left)", r".*left_?flipper(_?button)?", r"flipper.*left"),
    "right": (r"flipper_?(button_?lr|lw_?r|right)", r".*right_?flipper(_?button)?", r"flipper.*right"),
}


ART_HIGH, ART_BYTES = 800, 250000   # the picture sent to the app is one line: no higher, and no bigger, than this


def picture(path, at, box=None):
    """What :meth:`Rig.field` answers: the picture in the file *path* with the places *at* = ``{shot: (x, y)}`` on it, in its
    own pixels or, with *box* = [x, y, w, h], in those of a drawing the picture fills that part of. None without a file."""
    if not path or not at or not os.path.isfile(path):
        return None
    from PIL import Image
    with Image.open(path) as im:
        w0, h0 = im.size
        k = min(1.0, ART_HIGH / float(h0))
        w, h = max(1, int(round(w0 * k))), max(1, int(round(h0 * k)))
        rgba = im.convert("RGBA").resize((w, h))
    flat = Image.new("RGB", (w, h), (24, 26, 30))
    flat.paste(rgba, mask=rgba.getchannel("A"))
    for quality in (82, 65, 45):
        out = io.BytesIO()
        flat.save(out, "JPEG", quality=quality)
        if len(out.getvalue()) <= ART_BYTES:
            break
    else:
        return None
    bx, by, bw, bh = box or (0, 0, w0, h0)
    return {"size": [w, h], "at": {n: [round((x - bx) * w / float(bw), 1), round((y - by) * h / float(bh), 1)]
                                   for n, (x, y) in at.items()},
            "art": "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")}


def pick(table, what):
    """The number of the switch that does *what* in ``{name: number}``, or None."""
    for rx in NAMES[what]:
        for name, n in table.items():
            if re.fullmatch(rx, name.strip().replace(" ", "_"), re.I):
                return n
    return None


def switch_table(rig):
    """``{name: number}`` as the rig's own files have it."""
    out = {}
    try:
        with open(os.path.join(rig, "switches.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return out
    for s in d.get("switches", []) if isinstance(d, dict) else []:
        name = s.get("name") or s.get("const") or s.get("label")
        if name is not None and s.get("n") is not None:
            out.setdefault(str(name), int(s["n"]))
    return out


class Sock:
    """A board's control socket, kept open: a line in, a line out."""

    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(5)
        self.s.connect(path)
        self.rest = b""

    def ask(self, line):
        self.s.sendall((line + "\n").encode())
        while b"\n" not in self.rest:
            got = self.s.recv(1 << 16)
            if not got:
                raise OSError("the board is gone")
            self.rest += got
        line, self.rest = self.rest.split(b"\n", 1)
        return line.decode("utf-8", "replace").strip()

    def balls(self):
        b = json.loads(self.ask("state")).get("balls") or {}
        return int(b.get("in_play") or 0), bool(b.get("shooter"))

    def switch(self, n, on):
        self.ask("sw %d %d" % (n, 1 if on else 0))

    def plunge(self):
        self.ask("plunge")

    def drain(self):
        self.ask("drain")

    def close(self):
        self.s.close()


class Ap:
    """American Pinball: apctl.py's FIFO; the balls are told by the switches its board makes."""

    BOOT_S = 120.0

    def __init__(self, rig):
        sys.path.append(os.path.join(TOOLS, "ap_emu"))
        import apctl

        def ctl():
            c = apctl.Ctl(os.environ.get("AP_SLOT") or os.environ.get("PAD_SLOT") or "0")
            c.rig = rig
            return c
        self.c = ctl()
        if not self.c.up():
            raise OSError("no game")
        self.trough, self.count = set(), C.Count()
        until = time.monotonic() + self.BOOT_S      # its input is open long before the game writes its switches
        while not self._booted() and time.monotonic() < until:
            if not self.c.up():
                raise OSError("no game")
            time.sleep(0.25)
        self.c = ctl()                              # which knows the shooter lane from those switches

    def _booted(self):
        """Has this game (not one before it) told its switches, with balls in its trough?"""
        try:
            at = [os.path.getmtime(os.path.join(self.c.rig, f)) for f in ("game.pid", "switches.json", "active")]
        except OSError:
            return False
        if min(at[1:]) < at[0]:
            return False
        self.trough = {n for name, n in switch_table(self.c.rig).items() if re.fullmatch(r"trough_?\d+", name, re.I)}
        return bool(self.c.active() & self.trough)

    def _ask(self, *words):
        if not self.c.run([str(w) for w in words]).get("ok"):
            if not self.c.up():
                raise OSError("the game is gone")

    def balls(self):
        on = self.c.active()
        home, lane = len(on & self.trough), self.c.shooter in on
        return self.count.out(home + lane, time.monotonic()), lane

    def switch(self, n, on):
        self._ask("sw", n, 1 if on else 0)

    def plunge(self):
        self._ask("plunge")

    def drain(self):
        self._ask("drain")

    def close(self):
        pass


class Dp:
    """Dutch Pinball's The Big Lebowski: its board is simulated inside the game and only a key moves a switch, so the ball
    is played here. The trough's switches are held while the ball is home; it leaves by the lane's exit switch."""

    SERVE_S = 4.0               # real seconds from the ball coming home to the next one waiting in the lane

    def __init__(self, rig):
        sys.path.append(os.path.join(TOOLS, "dp_emu"))
        import dpctl
        self.c = dpctl.Ctl(os.environ.get("DP_SLOT") or os.environ.get("PAD_SLOT") or "0")
        self.c.rig = rig
        if not self.c.up():
            raise OSError("no game")
        self.table = switch_table(rig)
        self.trough = [n for name, n in self.table.items() if re.fullmatch(r"trough\d", name)]
        self.exit = self.table["shooterLaneExit"]
        self.out, self.home, self.game_on, self.looked = 0, time.monotonic(), None, 0.0

    def balls(self):
        t = time.monotonic()
        if t - self.looked >= 1.0:
            self.looked = t
            if not self.c.up():
                raise OSError("the game is gone")
        if not self.game_on:
            self.out, self.home = 0, t
        return self.out, not self.out and t - self.home >= self.SERVE_S

    def switch(self, n, on):
        self.c.run(["sw", str(n), "1" if on else "0"])

    def plunge(self):
        for n in self.trough:
            if n in self.c.held:
                self.switch(n, False)
        self.c.run(["tap", str(self.exit), "150"])
        self.out = 1

    def drain(self):
        for n in self.trough:
            self.switch(n, True)
        self.out, self.home = 0, time.monotonic()

    def close(self):
        for n in sorted(self.c.held):
            self.switch(n, False)


class Jjp:
    """Jersey Jack: the switches are in shared memory, where the switch or playfield window reads and writes them too.
    That window's feeder answers the game's coils (a ball into the lane); here a ball only leaves the lane or comes home.
    With no window open (a hidden run) the coils are answered here."""

    def __init__(self):
        sys.path.append(os.path.join(TOOLS, "jjp_emu"))
        import jjpball
        import jjpslot
        import jjpsw
        with open(jjpslot.devices_json(), encoding="utf-8") as f:
            dev = json.load(f)
        self.keys, self.table, seen, self.at = [], {}, {}, {}
        for s in dev.get("switches", []):
            fb, mask = s.get("frame_byte"), s.get("frame_bit")
            if fb is None or not mask or fb >= jjpsw.FRAME_LEN:
                continue
            seen.setdefault((fb, mask), s)
            for name in (s.get("symbol"), s.get("name"), s.get("label")):
                if name:
                    self.table.setdefault(str(name), len(self.keys))
            if s.get("x") and s.get("y"):       # on the game's own photo of its playfield
                self.at[len(self.keys)] = (float(s["x"]), float(s["y"]))
            self.keys.append((fb, mask))
        self.shm = jjpsw.SwitchShm(jjpsw.DEFAULT_SHM)
        self.shm.inverted = {k for k, s in seen.items() if s.get("inverted") and not jjpsw.direct_byte(k[0])}
        self.q, self.n, self.looked = [], 0, 0.0
        self.pid = os.environ.get("JJP_PID_FILE", "")
        self.f = jjpball.Feeder(self.shm, seen, dev.get("coils") or [], after=self._after, now=time.monotonic,
                                auto_drain_s=0, plunge_delay_s=0, board=jjpsw.BOARD_IO)
        self.windowed, self.sought = self._window(), time.monotonic()
        if not self.windowed:
            self.f.poll()                           # what the coils did before is nobody's

    def _window(self):
        """Is this rig's switch or playfield window open?"""
        slot = (os.environ.get("JJP_SLOT") or "0").encode()
        for d in glob.glob("/proc/[0-9]*"):
            try:
                with open(d + "/cmdline", "rb") as f:
                    if not re.search(rb"/jjp(sw|pf)\.py\0", f.read()):
                        continue
                with open(d + "/environ", "rb") as f:
                    m = re.search(rb"(?:^|\0)JJP_SLOT=(\d*)", f.read())
            except OSError:
                continue
            if ((m.group(1) if m else b"") or b"0") == slot:
                return True
        return False

    def _after(self, ms, fn):
        self.n += 1
        heapq.heappush(self.q, (time.monotonic() + ms / 1000.0, self.n, fn))

    def balls(self):
        t = time.monotonic()
        while self.q and self.q[0][0] <= t:
            heapq.heappop(self.q)[2]()
        if t - self.sought >= 2.0:
            self.windowed, self.sought = self._window(), t
        if not self.windowed:
            self.f.poll()
        if self.pid and t - self.looked >= 1.0:
            self.looked = t
            try:
                with open(self.pid) as f:
                    os.kill(int(f.read().split()[0]), 0)
            except PermissionError:
                pass
            except (OSError, ValueError, IndexError):
                raise OSError("the game is gone")
        return self.f.in_play(), self.f.lane_made()

    def switch(self, n, on):
        self.shm.set_switch(self.keys[n][0], self.keys[n][1], bool(on))

    def plunge(self):
        self.f.plunge()

    def drain(self):
        self.f.drain()

    def close(self):
        pass


class Rig(C.Rig):
    def __init__(self, board, rig, blk, table=None, keys=None, art=None):
        self.b, self.rig, self.blk = board, rig, blk
        self.art, self.sent = art, False        # () -> (picture file, {switch: (x, y)}, its box or None)
        self.name = os.path.basename(rig)
        self.table = table or switch_table(rig)
        self.keys = {k: pick(self.table, k) for k in NAMES}
        self.keys.update(keys or {})
        self.block = replayclock.Block(os.path.join(rig, "padspeed"))
        self.fast = self.block.ok()
        self.clock = replayclock.GameClock(self.block.speed if self.fast else lambda: 1.0)
        self.was = (self.block.asked() or 1.0) if self.fast else 1.0
        self.had, self.looked = None, -9.0
        self.serve_speed = float(os.environ.get("BOT_SERVE_SPEED") or 0) or None
        self.by_button = os.environ.get("BOT_LAUNCH") == "1" and self.keys["launch"] is not None
        self.pressed = -99.0

    # ---- time
    def _frozen(self):
        for path in glob.glob(os.path.join(self.blk, "blk_*")):
            try:
                with open(path, "rb") as f:
                    f.seek(FROZEN)
                    return struct.unpack("<I", f.read(4))[0] / 1000.0
            except (OSError, struct.error):
                pass
        return 0.0

    def now(self):
        return self.clock.now() / 1000.0 - self._frozen()

    def _nap(self, game_s, least=0.0):
        end, real = self.now() + game_s, time.monotonic() + least
        while self.now() < end or time.monotonic() < real:
            time.sleep(0.01)

    def set_speed(self, k):
        if self.fast:
            self.block.request(k)

    # ---- the board
    def balls(self):
        t = time.monotonic()
        if self.had is None or t - self.looked >= LOOK_S:
            self.looked = t
            self.b.game_on = self.game_on
            self.had = self.b.balls()
        return self.had

    def find(self, name):
        return self.table.get(name)

    def field(self, can):
        if self.art is None or self.sent:
            return None
        self.sent = True
        path, at, box = self.art()
        return picture(path, {n: at[int(s[0])] for n, s in can.items() if int(s[0]) in at}, box)

    def switch(self, sw, on):
        self.b.switch(int(sw), on)

    def _tap(self, *sws):
        sws = [s for s in sws if s is not None]
        for s in sws:
            self.b.switch(s, True)
        self._nap(0.2, 0.15)
        for s in sws:
            self.b.switch(s, False)

    def plunge(self):
        self.had, now = None, self.now()
        if self.by_button and now - self.pressed > PRESSED_S:
            self.pressed = now
            self._tap(self.keys["launch"])
        else:                                   # there is no button, or it did nothing
            self.pressed = -99.0
            self.b.plunge()

    def drain(self):
        self.had = None
        self.b.drain()

    def start_game(self):
        if self.keys["coin"] is not None:
            for _i in range(COINS):
                self._tap(self.keys["coin"])
                self._nap(COIN_GAP_S, COIN_GAP_S)
        self._tap(self.keys["start"])

    def enter(self):
        self._tap(self.keys["start"])

    def wake(self):
        if self.keys["launch"] is not None:
            self._tap(self.keys["launch"])
        else:                                   # Queen sends its ball off with both flippers
            self._tap(self.keys["left"], self.keys["right"])

    def touch(self, name):
        path = os.path.join(self.blk, name)
        with open(path + ".tmp", "w"):
            pass
        os.chmod(path + ".tmp", 0o666)
        os.replace(path + ".tmp", path)

    def close(self):
        try:
            if self.fast:
                self.block.request(self.was)
            self.b.close()
        except OSError:
            pass


def bof_profile(rig):
    """Barrels of Fun: the table is the title's profile, which the board tells the name of -> (table, keys)."""
    with open(os.path.join(rig, "title"), encoding="utf-8") as f:
        name = f.read().strip()
    with open(os.path.join(TOOLS, "bof_emu", "profiles", name + ".json"), encoding="utf-8") as f:
        d = json.load(f)
    keys = d.get("keys") or {}
    return ({s["const"].lower(): s["n"] for s in d["switches"] if s.get("const")},
            {"coin": keys.get("coin"), "start": keys.get("start"), "launch": keys.get("launch"),
             "left": keys.get("flipper_left"), "right": keys.get("flipper_right")})


def bof_art(rig):
    """The drawing of the game's own switch test (pfart.py keeps it beside the unpacked build) and the profile's switches,
    which are measured on it."""
    with open(os.path.join(rig, "title"), encoding="utf-8") as f:
        name = f.read().strip()
    with open(os.path.join(TOOLS, "bof_emu", "profiles", name + ".json"), encoding="utf-8") as f:
        sws = json.load(f)["switches"]
    with open(os.path.join(rig, "binary"), encoding="utf-8") as f:
        there = os.path.dirname(f.read().strip())       # the build's folder, or one folder down in it
    path = next((p for d in (there, os.path.dirname(there)) for p in (os.path.join(d, "pfart" + e) for e in (".webp", ".png"))
                 if os.path.isfile(p)), None)
    return path, {int(s["n"]): (s["x"], s["y"]) for s in sws if s.get("x") and s.get("y")}, None


def spooky_art(rig):
    """Halloween's service menu drawing, which spkswitches.py puts beside the switch table; no other title has one."""
    with open(os.path.join(rig, "switches.json"), encoding="utf-8") as f:
        d = json.load(f)
    path = os.path.join(rig, d["art"]) if d.get("art") else None
    return path, {int(s["n"]): (s["x"], s["y"]) for s in d["switches"] if s.get("x") and s.get("y")}, d.get("art_rect")


def make(kind, rig, blk, run):
    try:
        with open(os.path.join(blk, "watch.id")) as f:
            mine = f.read().strip() == run
    except OSError:
        mine = False
    if not mine:
        raise ValueError("Another game is on the emulator by now.")
    table = keys = art = None
    if kind.startswith("sock:"):
        board = Sock(kind[5:])
        if os.path.isdir(os.path.join(rig, "hw")):
            table, keys = bof_profile(rig)
            art = lambda: bof_art(rig)                  # noqa: E731
        elif os.path.isfile(os.path.join(rig, "switches.json")):
            art = lambda: spooky_art(rig)               # noqa: E731  (a Pinball Brothers table names no picture)
    elif kind == "ap":
        board = Ap(rig)
    elif kind == "dp":
        board = Dp(rig)
        table = board.table
    elif kind == "jjp":
        board = Jjp()
        table = board.table
        art = lambda: (os.environ.get("JJP_PF_PNG"), board.at, None)        # noqa: E731
    else:
        raise ValueError("no such board: %s" % kind)
    return Rig(board, rig, blk, table, keys, art), os.path.join(blk, "mode.log")


if __name__ == "__main__":
    sys.exit(C.main(lambda: make(*sys.argv[1:5])))
