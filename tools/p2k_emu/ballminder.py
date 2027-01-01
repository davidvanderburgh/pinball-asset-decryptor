#!/usr/bin/env python3
"""ballminder.py - keeps the balls of an emulated Pinball 2000 machine, and
works its switches for whoever asks.

The emulator runs the game but has no playfield under it.  The switches in
the ball trough, the poppers and the ramp entrances are light beams: closed
while the beam is clear, open while a ball blocks it.  With nothing holding
them closed the game sees a ball in every one of them and refuses Start.

This holds them closed, watches the driver board for the coils that move a
ball, and moves the trough and shooter lane switches to match:

    trough eject coil   a ball leaves the trough and rolls into the lane
    autoplunger coil    the lane's ball goes into play (Revenge From Mars)
    a hand plunger      no coil: the lane empties by itself (Star Wars)
    the drain key       a ball in play comes back to the trough

The switches are worked through letters of a keymap file of our own
(--write-keymap), pressed over QMP and held; the driver board is read from
the emulator's trace of the board's port, a named pipe.

    ballminder.py --write-keymap FILE GAME      the emulator's keymap
    ballminder.py --write-table FILE GAME       switches.json, for a controller
    ballminder.py GAME RIG_FOLDER               run beside the emulator
    ballminder.py --wait RIG_FOLDER SECONDS     until the game is in attract mode
    ballminder.py --ask RIG_FOLDER REQUEST...   one request, or a line each
                                                from stdin with --stream

Requests, each answered with a line of JSON:
    state         switches closed, coils fired, balls, paused
    sw N 0|1      let go of / hold a switch by its number
    key K 0|1     the same for a key of the emulator's window (its QEMU name)
    plunge        the launch button; Star Wars: the hand plunger
    drain         a ball in play comes back
    pause 0|1     stop / go on
"""
import json
import os
import re
import select
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

EJECT_S = 0.5       # from the trough to the shooter lane
PLUNGE_S = 1.5      # how long a ball waits for the hand plunger
PRESS_S = 0.2       # the launch button, pressed for `plunge`
HOLD_AGAIN_S = 0.25  # a held letter the player tapped is pressed again

OP_READ, OP_COLUMN = 0x04, 0x05
#: the driver board's registers -> the number of the first of their 8 coils
DRIVES = {0x0B: 1, 0x0A: 9, 0x09: 17, 0x0D: 25, 0x0C: 33}
EJECT = 9
LAUNCH_BUTTON = 23
#: "game info" of the game's console, in attract mode
GAME_OVER = re.compile(rb"m_game_over\W+(?:True|1)\b", re.I)


def load():
    with open(os.path.join(HERE, "keys.json"), encoding="utf-8") as fh:
        return json.load(fh)


def table(game):
    both = load()
    return dict(both[game], cabinet=both["cabinet"], roles=both["roles"])


def letters(tab):
    """{letter: switch} of the keymap."""
    out = {}
    for part in ("trough", "lane", "clear"):
        out.update(tab[part])
    out.update({key.lower(): switch for key, switch, _what in tab["keys"]})
    return out


def keymap(game):
    """The emulator's keymap file for *game*."""
    return "switches:\n" + "".join(
        "  %s: %d\n" % kv for kv in sorted(letters(table(game)).items()))


def switch_table(game):
    """switches.json, as tools/ap_emu/padstream.py reads it."""
    tab = table(game)
    sws = [{"n": n, "name": what, "group": "Playfield"}
           for _key, n, what in tab["keys"]
           if n != LAUNCH_BUTTON and n != drain_of(tab)]
    sws += [{"n": int(n), "name": what, "group": "Playfield"}
            for n, what in tab["beams"].items()]
    sws += [{"n": n, "name": role, "group": "Cabinet"}
            for role, ns in tab["roles"].items() for n in ns
            if not any(s["n"] == n for s in sws)]
    return {"title": tab["title"], "switches": sws, "roles": tab["roles"],
            "coils": tab["coils"]}


def drain_of(tab):
    return next(n for key, n, _what in tab["keys"] if key == "D")


class Balls:
    """Where the balls are, and which letters are held for that."""

    def __init__(self, tab):
        self.tab = tab
        self.trough = tab["balls"]
        self.rolling = []       # when each ejected ball lands in the lane
        self.lane = 0
        self.lane_since = 0.0
        self.play = 0

    def ejected(self, now):
        # one ball at a time: the lane holds no second one
        if self.trough and not self.rolling and not self.lane:
            self.trough -= 1
            self.rolling.append(now + EJECT_S)

    def launched(self):
        if self.lane:
            self.lane -= 1
            self.play += 1

    def drained(self):
        if self.play:
            self.play -= 1
            self.trough += 1

    def tick(self, now):
        while self.rolling and self.rolling[0] <= now:
            self.rolling.pop(0)
            self.lane += 1
            self.lane_since = now
        if (self.tab["auto_launch"] and self.lane
                and now - self.lane_since >= PLUNGE_S):
            self.launched()

    def held(self):
        keys = set(self.tab["clear"])
        keys.update(k for i, k in enumerate(self.tab["trough"])
                    if i >= self.trough)
        if self.lane:
            keys.update(self.tab["lane"])
        return keys

    def state(self):
        return {"trough": self.trough, "shooter": self.lane + len(self.rolling),
                "in_play": self.play}


class Board:
    """The driver board's port, read back from the emulator's trace lines."""

    def __init__(self):
        self.data = self.control = self.opcode = self.column = 0
        self.drives = {}
        self.rows = {}
        self.fires = {}         # coil -> how often it came on

    def line(self, text):
        """Feed one line; returns the events in it: ("coil", number) as a coil
        comes on, ("switch", number) as a switch closes."""
        try:
            _stamp, way, what = text.split()
            off, val = what.split("=")
            off, val = int(off, 16), int(val, 16)
        except ValueError:
            return []
        if way == "W" and off == 0:
            self.data = val
        elif way == "W" and off == 2:
            was, self.control = self.control, val
            if val & 4 and not was & 4:
                self.opcode = self.data
            if was & 1 and not val & 1:
                return self._dispatch()
        elif way == "R" and off == 0 and self.opcode == OP_READ:
            return self._rows(val)
        return []

    def _dispatch(self):
        if self.opcode == OP_COLUMN:
            self.column = self.data
        first = DRIVES.get(self.opcode)
        if first is None:
            return []
        on = self.data & ~self.drives.get(first, 0)
        self.drives[first] = self.data
        out = [("coil", first + b) for b in range(8) if on >> b & 1]
        for _kind, n in out:
            self.fires[n] = self.fires.get(n, 0) + 1
        return out

    def _rows(self, val):
        col = self.column
        if not col or col & (col - 1):
            return []
        num = col.bit_length()
        new = val & ~self.rows.get(num, 0)
        self.rows[num] = val
        return [("switch", num * 10 + r + 1) for r in range(8) if new >> r & 1]

    def closed(self):
        return [c * 10 + r + 1 for c, v in self.rows.items()
                for r in range(8) if v >> r & 1]

    def coils_on(self):
        return [first + b for first, v in self.drives.items()
                for b in range(8) if v >> b & 1]


class Keys:
    """Keys held down in the emulator, over QMP."""

    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(path)
        self.down = set()
        self.do("qmp_capabilities")

    def do(self, what, **args):
        msg = {"execute": what}
        if args:
            msg["arguments"] = args
        self.sock.sendall(json.dumps(msg).encode() + b"\n")

    def key(self, key, down):
        self.do("input-send-event", events=[
            {"type": "key", "data": {"down": down, "key": {
                "type": "qcode", "data": key}}}])

    def hold(self, want, again=()):
        for k in sorted(self.down - want):
            self.key(k, False)
        for k in sorted((want - self.down) | (set(again) & want)):
            self.key(k, True)
        self.down = set(want)

    def alive(self):
        """Read the replies away; False once the emulator has gone."""
        return bool(self.sock.recv(65536))


class Minder:
    """What is held, from the balls and from the requests."""

    def __init__(self, tab, keys, clock=time.monotonic):
        self.tab, self.keys, self.clock = tab, keys, clock
        self.balls, self.board = Balls(tab), Board()
        self.names = {str(n): what for n, what in tab["coils"].items()}
        self.launch = next((int(n) for n, what in tab["coils"].items()
                            if what == "Autoplunger"), 0)
        self.drain = drain_of(tab)
        self.key_of = {n: k for k, n in letters(tab).items()}
        self.key_of.update({int(n): k for n, k in tab["cabinet"].items()})
        self.pressed, self.broken = set(), set()
        self.tap_till = 0.0
        self.paused = False
        self.say_paused = lambda on: None
        self.next_hold = 0.0

    def trace(self, text):
        now = self.clock()
        for kind, n in self.board.line(text):
            if kind == "coil" and n == EJECT:
                self.balls.ejected(now)
            elif kind == "coil" and n == self.launch:
                self.balls.launched()
            elif kind == "switch" and n == self.drain:
                self.balls.drained()

    def tick(self):
        now = self.clock()
        if self.paused:
            return
        self.balls.tick(now)
        ours = self.balls.held() - self.broken
        want = ours | self.pressed
        if now < self.tap_till:
            want.add(self.key_of[LAUNCH_BUTTON])
        again = ()
        if now >= self.next_hold:
            self.next_hold = now + HOLD_AGAIN_S
            again = ours
        self.keys.hold(want, again)

    def ask(self, line):
        words = line.split()
        try:
            return self._ask(*words)
        except (TypeError, ValueError, AttributeError, KeyError):
            return {"err": "not a request: " + line.strip()}

    def _ask(self, what, *args):
        return getattr(self, "do_" + what)(*args)

    def do_state(self):
        return {"up": True, "paused": self.paused, "balls": self.balls.state(),
                "switches": {str(n): 1 for n in self.board.closed()},
                "coils": {"fires": {str(n): c for n, c in
                                    self.board.fires.items()
                                    if str(n) in self.names},
                          "on": [str(n) for n in self.board.coils_on()
                                 if str(n) in self.names]}}

    def do_sw(self, num, level):
        key = self.key_of[int(num)]
        # a light beam is closed while nothing is there: a "hit" opens it
        into = self.broken if key in self.tab["clear"] else self.pressed
        (into.add if int(level) else into.discard)(key)
        return {"ok": True}

    def do_key(self, key, level):
        (self.pressed.add if int(level) else self.pressed.discard)(key)
        return {"ok": True}

    def do_plunge(self):
        if not self.balls.lane:
            return {"err": "No ball in the shooter lane"}
        if self.tab["auto_launch"]:
            self.balls.launched()
        else:
            self.tap_till = self.clock() + PRESS_S
        return {"ok": True}

    def do_drain(self):
        if not self.balls.play:
            return {"err": "No ball in play"}
        self.balls.drained()
        return {"ok": True}

    def do_pause(self, level):
        self.paused = bool(int(level))
        self.keys.do("stop" if self.paused else "cont")
        self.say_paused(self.paused)
        return {"ok": True}


def say_paused(rig, on):
    """A pause, for the app's Sound and video log when this run keeps one."""
    log = os.path.join(rig, "played.jsonl")
    try:
        if os.path.exists(log):
            with open(log, "a", encoding="utf-8") as f:
                f.write('{"s": %.3f, "paused": %s}\n' % (time.time(), json.dumps(bool(on))))
    except OSError:
        pass


def run(game, rig):
    tab = table(game)
    trace = os.open(os.path.join(rig, "lpt"), os.O_RDONLY | os.O_NONBLOCK)
    for _ in range(100):
        try:
            keys = Keys(os.path.join(rig, "qmp"))
            break
        except OSError:
            time.sleep(0.1)
    else:
        sys.exit("ballminder: the emulator never opened its control socket")
    door = socket.socket(socket.AF_UNIX)
    door.bind(os.path.join(rig, "ctl"))
    os.chmod(os.path.join(rig, "ctl"), 0o666)
    door.listen(8)
    minder = Minder(tab, keys)
    minder.say_paused = lambda on: say_paused(rig, on)
    clients = {}                        # socket -> the start of a line
    rest, shown = b"", None
    while True:
        # Not woken by the trace: a line is written per port access, thousands
        # a second, so it is read by the batch.
        ready = select.select([keys.sock, door] + list(clients), [], [],
                              0.02)[0]
        if keys.sock in ready and not keys.alive():
            return
        if door in ready:
            clients[door.accept()[0]] = b""
        while True:
            try:
                got = os.read(trace, 1 << 16)
            except BlockingIOError:
                break
            if not got:
                break
            lines = (rest + got).split(b"\n")
            rest = lines.pop()
            for text in lines:
                minder.trace(text.decode("ascii", "replace"))
            if len(got) < 1 << 16:
                break
        for who in [c for c in clients if c in ready]:
            try:
                got = who.recv(4096)
                lines = (clients[who] + got).split(b"\n")
                clients[who] = lines.pop()
                for text in lines:
                    reply = minder.ask(text.decode("utf-8", "replace"))
                    who.sendall(json.dumps(reply).encode() + b"\n")
            except OSError:
                got = b""
            if not got:
                del clients[who]
                who.close()
        minder.tick()
        if minder.balls.state() != shown:
            shown = minder.balls.state()
            path = os.path.join(rig, "balls.json")
            with open(path + ".new", "w", encoding="ascii") as fh:
                fh.write(json.dumps(shown) + "\n")
            os.replace(path + ".new", path)
            print("%.1f %s" % (time.monotonic(), json.dumps(shown)),
                  flush=True)


def wait(rig, seconds):
    """Ask the game's own console until it says no game is on; 0 when it did.

    The console answers long before the game does, so what counts is its
    word on the game.  Everything it prints is read: the game stands still
    when its console is full."""
    end, sock, said = time.monotonic() + seconds, None, b""
    with open(os.path.join(rig, "game.pid"), encoding="ascii") as fh:
        game = "/proc/" + fh.read().strip()
    while time.monotonic() < end and os.path.exists(game):
        try:
            if sock is None:
                sock = socket.socket(socket.AF_UNIX)
                sock.connect(os.path.join(rig, "uart"))
                sock.settimeout(1.0)
            sock.sendall(b"game info\r")
            until = time.monotonic() + 1.0
            while time.monotonic() < until:
                got = sock.recv(4096)
                if not got:
                    return 1            # the emulator stopped
                said = (said + got)[-8192:]
                if GAME_OVER.search(said):
                    return 0
        except socket.timeout:
            pass
        except OSError:
            if sock is not None:
                sock.close()
            sock = None
            time.sleep(0.5)
    print(said[-600:].decode("ascii", "replace"), file=sys.stderr)
    return 1


def ask(rig, requests):
    """Send each of *requests* and print its answer; 0 when all were done."""
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.connect(os.path.join(rig, "ctl"))
        lines, bad = sock.makefile("rb"), 0
        for req in requests:
            sock.sendall(req.strip().encode() + b"\n")
            reply = lines.readline().decode()
            if not reply:
                raise OSError
            print(reply.strip(), flush=True)
            bad |= "err" in json.loads(reply)
        return bad
    except OSError:
        print('{"err": "no game is running", "up": false}', flush=True)
        return 1


def main(argv):
    if len(argv) == 3 and argv[0] in ("--write-keymap", "--write-table"):
        text = (keymap(argv[2]) if argv[0] == "--write-keymap"
                else json.dumps(switch_table(argv[2]), indent=1) + "\n")
        with open(argv[1], "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return 0
    if len(argv) > 2 and argv[0] == "--ask":
        if argv[2] == "--stream":
            return ask(argv[1], iter(sys.stdin.readline, ""))
        return ask(argv[1], [" ".join(argv[2:])])
    if len(argv) == 3 and argv[0] == "--wait":
        return wait(argv[1], float(argv[2]))
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        run(*argv)
    except (BrokenPipeError, ConnectionResetError):
        pass                            # the emulator was stopped
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
