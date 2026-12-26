#!/usr/bin/env python3
"""Play a Jersey Jack game with a controller (PAD-2528): ap_emu/padstream.py on this rig's shared switch block.

The other rigs answer a ctl.sh; this one has a block of memory, so the "stream" padstream asks is a class here. A press
is a bit in the switch frame, as the playfield window's keys are. A coil's hit is its rise counter moving. Launch, drain
and pause belong to the window's ball table (jjppf.py): they go down a named pipe it reads, and with no window open
they are not offered.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for d in (HERE, os.path.join(os.path.dirname(HERE), "ap_emu")):
    if d not in sys.path:
        sys.path.insert(0, d)

import jjpslot                                          # noqa: E402
import jjpsw                                            # noqa: E402
import padstream                                        # noqa: E402

PAD_PIPE = jjpslot.log_dir() + "/jjp_pad.pipe"

#: jjpsw.KEYMAP's label -> the controller's action
ACTIONS = {"Start": "start", "Coin": "coin", "L Flipper": "left", "R Flipper": "right", "Menu Enter": "select",
           "Menu +": "plus", "Menu -": "minus", "Menu Back": "back", "Action": "action"}
#: the flipper buttons' second stage, and the tilt bob: no key has them
ALSO = {"upleft": "dswitch_l_flipper_hi", "upright": "dswitch_r_flipper_hi", "tilt": "dswitch_plumb_tilt"}
SPARE = re.compile(r"^d?switch_(\d+|null)$")            # a frame bit with no switch on it
#: outputs a player does not feel: the topper's lights
UNFELT = re.compile(r"topper|panel|ticket")


def number(key):
    """A frame byte and mask as one number."""
    return key[0] * 8 + key[1].bit_length() - 1


def key_of(n):
    return n // 8, 1 << n % 8


class _Keys:
    """What jjpsw's key resolver reads of a matrix window."""

    def __init__(self, switches):
        self.switches = switches


def switch_table(devices):
    """The dumped devices as the switches.json padstream reads."""
    found = {}
    for s in devices.get("switches") or []:
        fb, mask = s.get("frame_byte"), s.get("frame_bit")
        sym = s.get("symbol") or ""
        if fb is None or not mask or fb >= jjpsw.FRAME_LEN or SPARE.match(sym) or s.get("name") == "not used":
            continue
        found.setdefault((fb, mask), s)
    roles = {ACTIONS[label]: [number(key)] for _ks, label, key in jjpsw.MatrixUI._resolve_keymap(_Keys(found))
             if key is not None and label in ACTIONS}
    by = {s.get("symbol"): number(k) for k, s in found.items()}
    roles.update({a: [by[sym]] for a, sym in ALSO.items() if sym in by})
    rows = []
    for key, s in found.items():
        sym = s.get("symbol") or ""
        rows.append({"n": number(key), "name": sym, "label": s.get("name") or sym,
                     "group": "Cabinet" if jjpsw.direct_byte(key[0]) else "Trough" if "trough" in sym else "Playfield",
                     "inverted": bool(s.get("inverted")) and not jjpsw.direct_byte(key[0])})
    return {"switches": rows, "roles": roles}


def coil_table(devices):
    """{symbol: (frame byte, bit number)} of the coils worth feeling."""
    return {c["symbol"]: (c["frame_byte"], c["frame_bit"].bit_length() - 1) for c in devices.get("coils") or []
            if c.get("symbol") and c.get("frame_bit") and 0 <= (c.get("frame_byte") or 0) < jjpsw.FRAME_LEN
            and not UNFELT.search(c["symbol"])}


def tell_window(line, path=None):
    """One line to the playfield window. False when none is open."""
    try:
        fd = os.open(path or PAD_PIPE, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        if line:
            os.write(fd, line.encode() + b"\n")
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


class Tables(padstream.Tables):
    """This title's switches and coils from the device dump."""

    def __init__(self, rig, slot="0", env=os.environ):
        super().__init__(rig, slot, env)
        self.window, self.inverted, self.outs = None, frozenset(), {}

    def path(self):
        return jjpslot.devices_json()

    def refresh(self):
        new, window = super().refresh(), tell_window("")
        changed, self.window = new or window != self.window, window
        return changed

    def use(self, devices):
        table = switch_table(devices)
        self.inverted = frozenset(key_of(s["n"]) for s in table["switches"] if s["inverted"])
        self.outs = coil_table(devices)
        super().use(table)

    def describe(self):
        d = super().describe()
        if not self.window:
            d["missing"] += ["launch", "drain", "pause"]
        return d


class Block:
    """padstream.Stream's place: the same lines, answered at once from the shared block."""

    def __init__(self, tables, on_reply):
        self.tables, self.on_reply, self.gone = tables, on_reply, False
        self.shm, self.ino = None, None

    def _open(self):
        """The block, opened again when a new run made a new one. Never made here."""
        path = "/dev/shm" + jjpslot.shm_name()
        try:
            ino = os.stat(path).st_ino
        except OSError:
            self.shm = None
            return None
        if self.shm is None or ino != self.ino:
            self.shm, self.ino = jjpsw.SwitchShm(jjpslot.shm_name()), ino
        self.shm.inverted = self.tables.inverted
        return self.shm

    @staticmethod
    def _game():
        """The game process's state letter, or None."""
        try:
            with open(jjpslot.pid_file()) as f:
                pid = int(f.read().strip())
            with open("/proc/%d/stat" % pid) as f:
                return f.read().rsplit(")", 1)[1].split()[0]
        except (OSError, ValueError, IndexError):
            return None

    def state(self):
        shm, game = self._open(), self._game()
        if shm is None or game in (None, "Z", "X"):
            return {"up": False}
        out = shm.out_frame(jjpsw.BOARD_IO)
        coils = self.tables.outs
        return {"up": True, "paused": game == "T",
                "switches": {str(n): shm.get_switch(*key_of(n)) for n in self.tables.watched()},
                "coils": {"fires": {c: shm.out_rise(jjpsw.BOARD_IO, fb, bit) for c, (fb, bit) in coils.items()},
                          "on": [c for c, (fb, bit) in coils.items() if out[fb] >> bit & 1]}}

    def ask(self, line):
        p = line.split()
        if p[0] == "state":
            self.on_reply(line, self.state())
        elif p[0] == "sw":
            shm = self._open()
            if shm is not None:
                shm.set_switch(*key_of(int(p[1])), p[2] == "1")
        else:
            tell_window(line)

    def close(self):
        pass


def main(argv=None, stdin=None, out=None):
    tables = Tables("jjp", os.environ.get("PAD_SLOT") or "0")
    return padstream.main(["jjp"], stdin, out, lambda _rig, on_reply: Block(tables, on_reply), tables)


if __name__ == "__main__":
    sys.exit(main())
