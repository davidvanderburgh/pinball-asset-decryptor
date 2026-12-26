"""What playing an emulator with a controller has in common on every maker's rig (PAD-2464, PAD-2528).

``spike2_emu/padjoy.py`` (Stern Spike 2 and 3) and ``ap_emu/padstream.py`` (the rigs with a ctl.sh) import this beside
the game; the app imports it for the emulators that run inside it.  Nothing here touches a rig.
"""
import os
import re
import select

AGAIN_S = 0.08          # one hit seen twice: the rule's switch, then the counter
HELD_S = 0.4            # a coil the game keeps re-firing to hold it is one hit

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
