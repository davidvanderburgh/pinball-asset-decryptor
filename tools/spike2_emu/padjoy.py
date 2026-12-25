#!/usr/bin/env python3
"""padjoy.py - a game controller's way into a running Spike 2 game (PAD-2464).

The app reads the controller (pinball_decryptor/core/gamepad.py) and knows no
switch; this runs beside the game, knows this title's switches and coils, and
is the only half that is Stern's. One process for the whole run, as swkeys.py
is, so a flipper costs a pipe write and not a new process.

STDIN, one line each:

    do <action> <0|1>     an action pressed or let go (ACTIONS below, or
                          key:<label> for any other shot of this title)

EOF RELEASES EVERYTHING STILL HELD, as swkeys.py does.

STDOUT:

    HELLO padjoy 1        the game's blocks are open; presses count from here
    ACTIONS <json>        {"extra": [[action, label]..], "missing": [action..]}:
                          this title's other shots, and what it does not have
    R <kind> <low> <high> <ms>   a coil just fired: shake this hard, this long
    S <level>             the shaker motor runs at this level (0..1), 0 = stopped
    SAY <words>           what plunge.py said about a coin, a launch or a drain
    LOST <id> <level>     a switch the game never took
    ERR <words>           and exit

ACTIONS GO BY padbinds' KEYS, not by a table of our own: which switch a key is
on this title is decided once, in padglhost.c. A cabinet button is also held by
NAME (cab[]), so the boot menu's flippers work before a title has a switch list.

THE BALL IS plunge.py'S. A coin, a launch and a drain are moves with their own
timing, so they run as that script does them, one at a time and off this loop:
no flipper waits for a ball.

WHAT SHAKES. Flippers, slingshots and pop bumpers are fired by the node board's
own rule and the game sends nothing per hit, so those are read as the board
decides them: the rule's input closes while its power is on. Everything else is
the game's fire counter. Outputs that are no hit (meters, magnets, motors that
turn a toy, a post held up) shake nothing.
"""
import json
import os
import queue
import re
import select
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import coilmap    # noqa: E402
import gameinfo   # noqa: E402
import keybinds   # noqa: E402
import padlink    # noqa: E402
import padpath    # noqa: E402
import padsw      # noqa: E402
import swkeys     # noqa: E402

padsw.set_source("j")   # joypad; PAD_SW_SRC overrides

LOOK_S = 0.002
TABLES_S = 1.0          # how often the title's tables are looked at for a change
BLOCKS_S = 90.0         # a first boot stages its card before the blocks exist
AGAIN_S = 0.08          # one hit seen twice: the rule's switch, then the counter
HELD_S = 0.4            # a coil the game keeps re-firing to hold it is one hit

#: action -> (the padbinds keys it holds, the cabinet button's name).
#: A flipper button closes the upper flipper's switch too, as pressing the
#: machine's all the way does; the upper one alone is there for who wants it.
HOLDS = {
    "left": (("Left", "Up"), "left"), "right": (("Right", "Down"), "right"),
    "upleft": (("Up",), None), "upright": (("Down",), None),
    "start": (("1",), "start"), "action": (("Space",), "action"),
    "select": (("Enter",), "select"), "plus": (("=",), "plus"),
    "minus": (("-",), "minus"), "back": (("Bksp",), "back"),
    "tilt": (("T",), None), "lsling": (("A",), None), "rsling": (("S",), None),
    "pop": (("E",), None),
}
#: action -> plunge.py's verb
BALL = {"coin": "coin", "launch": "plunge", "drain": "drain"}
#: keys that are no shot of their own in the extra list
KNOWN_KEYS = {k for keys, _cab in HOLDS.values() for k in keys} | {"5", "F"}

#: kind -> (low motor, high motor, ms)
FEEL = {"flipper": (0.15, 0.35, 80), "sling": (0.9, 0.5, 120), "pop": (0.6, 0.6, 90), "kick": (0.5, 0.4, 100)}
#: outputs that are switched or turned, not fired at a ball
QUIET = re.compile(r"METER|DISPENSER|ENABLE|LOCKOUT|MAGNET|MOTOR|SERVO|STEPPER|POST|DIVERTER|GATE|LAMP|LIGHT|FLASH|LED\b"
                   r"|RELAY|HEAD (UP|DOWN)")


def kind_of(name):
    """What a coil feels like, or None for one that is no hit."""
    n = (name or "").upper()
    if "SHAKER" in n:
        return None                       # follows its drive, see Shaker
    if re.search(r"SLINGSHOT|\bSLING\b", n):
        return "sling"
    if "FLIP" in n:
        return "flipper"
    if "BUMPER" in n:
        return "pop"
    return None if not n or n == "?" or QUIET.search(n) else "kick"


def wires(path):
    """{(node, bit): switch id} from a switch_list.txt."""
    out = {}
    try:
        with open(path) as f:
            for line in f:
                p = line.split(None, 4)
                if len(p) >= 4 and not line.startswith("#"):
                    try:
                        out[(int(p[2]), int(p[3]))] = int(p[0])
                    except ValueError:
                        continue
    except OSError:
        pass
    return out


class Tables:
    """This title's keys, coils and switches, read again when a file changes."""

    def __init__(self, binds=None, tables=None):
        self.binds_path = binds or os.path.join(padpath.dump() or "", "padbinds")
        self.tables = tables            # None: whichever title is running
        self.stamp = None
        self.rows, self.coils, self.sw, self.shaker = [], [], {}, None

    def _paths(self):
        if self.tables:
            return [os.path.join(self.tables, n) for n in ("device_xy.txt", "switch_list.txt")]
        return [gameinfo.table(n) or "" for n in ("device_xy.txt", "switch_list.txt")]

    def refresh(self):
        """True when anything changed."""
        paths = [self.binds_path] + self._paths()
        stamp = []
        for p in paths:
            try:
                st = os.stat(p)
                stamp.append((p, st.st_mtime_ns, st.st_size))
            except OSError:
                stamp.append((p, 0, 0))
        if stamp == self.stamp:
            return False
        self.stamp = stamp
        self.rows = keybinds.load(self.binds_path)
        self.sw = wires(paths[2])
        self.coils = [(c["node"], c["index"], kind_of(c["name"])) for c in coilmap.load(paths[1])
                      if c.get("node") is not None and c["index"] < coilmap.COIL_N]
        self.coils = [c for c in self.coils if c[2]]
        self.shaker = coilmap.shaker_address(paths[1])
        return True

    def key(self, key):
        """The switch ids one key holds on this title."""
        for r in self.rows:
            if key in r["keys"] and not r["na"]:
                return list(r["ids"])
        return []

    def shots(self):
        """[(action, label)] for the title's other keys."""
        return [("key:" + r["label"], r["label"]) for r in self.rows
                if not (r["na"] or r["toggle"] or r["cabinet"] or KNOWN_KEYS & set(r["keys"]))]

    def holds(self, action):
        """(switch ids, cabinet name) an action holds."""
        if action.startswith("key:"):
            for r in self.rows:
                if r["label"] == action[4:] and not (r["na"] or r["toggle"]):
                    return list(r["ids"]), None
            return [], None
        keys, cab = HOLDS.get(action, ((), None))
        return list(dict.fromkeys(i for k in keys for i in self.key(k))), cab

    def describe(self):
        missing = [a for a in HOLDS if self.holds(a) == ([], None)] if self.rows else []
        return {"extra": [list(s) for s in self.shots()], "missing": missing}


class Presses:
    """Actions to switches. Two actions may hold one switch (the left flipper
    and the upper left one): it opens when the last lets go. What a press closed
    is what its release opens, whatever the tables say by then."""

    def __init__(self, hold, tables):
        self.hold, self.tables = hold, tables
        self.down = {}                  # action -> its edges' (kind, what)
        self.count = {}

    def do(self, action, level):
        if level:
            if action in self.down:
                return
            ids, cab = self.tables.holds(action)
            what = [("sw", i) for i in ids] + ([("cab", cab)] if cab else [])
            self.down[action] = what
            for w in what:
                self.count[w] = self.count.get(w, 0) + 1
                if self.count[w] == 1:
                    self.hold.handle(w + (1,))
        else:
            for w in self.down.pop(action, []):
                self.count[w] -= 1
                if self.count[w] == 0:
                    self.hold.handle(w + (0,))


class Shaker:
    """The motor's level now. The block gives a drive's length and when it was
    last commanded on the GUEST's clock, so it is timed from the change, as the
    playfield window's ShakerWatch does."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.key = self.at = None

    def level(self, d):
        if d is None:
            return 0.0
        key = tuple(d[k] for k in ("until", "pulse_ms", "hold_ms", "pulse_pwr", "hold_pwr"))
        now = self.clock()
        if key != self.key:
            self.at = now if self.key is not None else None     # the first look is old news
            self.key = key
        if self.at is None or not d["until"]:
            return 0.0
        ms = (now - self.at) * 1000.0
        if ms < d["pulse_ms"]:
            return d["pulse_pwr"] / 255.0
        return d["hold_pwr"] / 255.0 if ms < d["pulse_ms"] + d["hold_ms"] else 0.0


class Feel:
    """Which coils fired since the last look, as the lines to send."""

    def __init__(self, tables, clock=time.monotonic):
        self.tables, self.clock = tables, clock
        self.mrg = self.fires = None
        self.last = {}                  # (node, index) -> when it last shook
        self.shaker = Shaker(clock)
        self.level = 0.0

    def look(self, mrg, led, paused=False):
        out = []
        now = self.clock()
        fires = led[coilmap.COIL_OFF:coilmap.LVL_OFF]
        if self.mrg is not None and (mrg != self.mrg or fires != self.fires):
            for node, index, kind in self.tables.coils:
                if self._fired(mrg, led, fires, node, index):
                    quiet = HELD_S if kind == "kick" else AGAIN_S
                    seen = self.last.get((node, index))
                    self.last[(node, index)] = now
                    if seen is None or now - seen >= quiet:
                        out.append("R %s %.2f %.2f %d" % ((kind,) + FEEL[kind]))
        self.mrg, self.fires = mrg, fires
        at = self.tables.shaker
        level = 0.0 if at is None else self.shaker.level(coilmap.drive(led, *at))
        level = 0.0 if paused else round(level, 2)
        if level != self.level:
            self.level = level
            out.append("S %.2f" % level)
        return out

    def _fired(self, mrg, led, fires, node, index):
        k = node * coilmap.COIL_N + index
        if fires[k] != self.fires[k]:
            return True
        r = coilmap.rule(led, node, index)
        if not r or not r["power"] or r["input"] is None:
            return False
        sw = self.tables.sw.get((node, r["input"]))
        return sw is not None and bool(mrg[sw]) and not self.mrg[sw]


class Balls:
    """plunge.py's verbs, one at a time, off the loop. A second press while one
    is waiting is dropped: a mashed Launch is one launch."""

    def __init__(self, say, run=None):
        self.say, self.run = say, run or self._plunge
        self.q = queue.Queue(maxsize=2)
        threading.Thread(target=self._work, daemon=True).start()

    def ask(self, verb):
        try:
            self.q.put_nowait(verb)
        except queue.Full:
            pass

    @staticmethod
    def _plunge(verb):
        r = subprocess.run([sys.executable, os.path.join(HERE, "plunge.py"), verb], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        return r.stdout.decode("utf-8", "replace")

    def _work(self):
        while True:
            verb = self.q.get()
            try:
                text = self.run(verb)
            except (OSError, subprocess.SubprocessError) as e:
                text = "%s: %s" % (verb, e)
            for ln in (text or "").splitlines()[:1]:
                self.say("SAY " + ln.strip())


def parse(line):
    """("action", level) of a `do` line, or None. An action's label may have
    spaces, so the level is the last word."""
    p = line.strip().split(" ")
    if len(p) < 3 or p[0] != "do" or p[-1] not in ("0", "1"):
        return None
    return " ".join(p[1:-1]), int(p[-1])


class Lines:
    """Whole lines off a pipe, without ever waiting longer than asked."""

    def __init__(self, fd):
        self.fd, self.buf, self.eof = fd, b"", False

    def get(self, wait):
        r, _w, _x = select.select([self.fd], [], [], wait)
        if r:
            chunk = os.read(self.fd, 4096)
            if not chunk:
                self.eof = True
            self.buf += chunk
        *whole, self.buf = self.buf.split(b"\n")
        return [w.decode("utf-8", "replace") for w in whole]


def open_blocks(lines, budget=BLOCKS_S):
    """(switch block, light block), once the run has both; None when the app went away or it never did."""
    led = padlink.Block(padlink.led_path(), coilmap.STEP_READ)
    end = time.monotonic() + budget
    while not lines.eof and time.monotonic() < end:
        if led.open() and led.read(0, 4) == padlink.LED_MAGIC:
            m = padsw.open_block()
            if m is not None:
                return m, led
        lines.get(0.25)                 # presses before the game is there are not kept
    led.close()
    return None


def main(stdin=None, out=None):
    out = out or sys.stdout
    lock = threading.Lock()

    def send(text):
        with lock:
            out.write(text + "\n")
            out.flush()

    lines = Lines((stdin or sys.stdin).fileno())
    got = open_blocks(lines)
    if got is None:
        if not lines.eof:
            send("ERR the game's switches never appeared")
        return 1
    m, led = got
    tables = Tables()
    tables.refresh()
    hold = swkeys.Holder(m, on_lost=lambda sw, val: send("LOST %d %d" % (sw, val)))
    presses, feel, balls = Presses(hold, tables), Feel(tables), Balls(send)
    ino = os.stat(padsw.PATH).st_ino
    lo, hi = padsw.OFF_MRG, padsw.OFF_MRG + padsw.MAX_ID
    try:
        send("HELLO padjoy 1")
        send("ACTIONS " + json.dumps(tables.describe()))
        due = time.monotonic() + TABLES_S
        while not lines.eof:
            for ln in lines.get(LOOK_S):
                edge = parse(ln)
                if edge is None:
                    continue
                if edge[0] == "pause":
                    if edge[1]:
                        hold.handle(("pause", None, None))
                elif edge[0] in BALL:
                    if edge[1]:
                        balls.ask(BALL[edge[0]])
                else:
                    presses.do(*edge)
            hold.tick()
            now = time.monotonic()
            if now >= due:
                due = now + TABLES_S
                if tables.refresh():
                    send("ACTIONS " + json.dumps(tables.describe()))
                if led.moved():
                    led.open()
                try:
                    if os.stat(padsw.PATH).st_ino != ino:
                        send("ERR a new game started")      # its own switch block: the app starts us again
                        break
                except OSError:
                    pass
            if led.m is not None:
                for ln in feel.look(bytes(m[lo:hi]), led.read(), bool(m[padsw.OFF_PAUSED])):
                    send(ln)
    except (BrokenPipeError, OSError):
        pass                            # the app went away: release below
    finally:
        hold.release()
        m.close()
        led.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
