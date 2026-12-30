#!/usr/bin/env python3
"""modebot.py - the bot's hands on a Spike 3 rig (PAD-2579): ../modebot_core.py over this slot's switches, ball model
and clock.

    modebot.py SLOT           one process for as long as the bot plays (s3launch.sh --bot SLOT)

The game's own names are used for the switches (<slot>/switches.json, made by s3bridge.py); ../spike2_emu/shotmap.py
finds the one a mode's shot means. The balls are s3balls.py's: one that left the lane stays in play until it is drained.
"""
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
sys.path.append(os.path.join(os.path.dirname(HERE), "spike2_emu"))

import modebot_core as C  # noqa: E402
import s3balls  # noqa: E402
import s3keys  # noqa: E402
import s3press  # noqa: E402
import s3speed  # noqa: E402
import shotmap  # noqa: E402

GUIDED_S = 24                   # real seconds: Guided Setup's Save & Exit, pressed and gone
COINS = 4
COIN_GAP_S = 1.0
#: a title that waits for a choice before it serves the ball
WAKE = ("ACTION BUTTON", "ACTION", "LOCKBAR BUTTON", "LAUNCH BUTTON")


def places(tables):
    """``{SWITCH: (x, y)}`` on the playfield picture of a run's tables (s3pf.py's device_xy.txt): the middle of its box."""
    out, drawing = {}, None
    with open(os.path.join(tables, "device_xy.txt")) as f:
        for line in f:
            if line.startswith("# playfield image:"):
                drawing = line.split(":", 1)[1].rsplit("(", 1)[0].strip().replace(" ", "_")
            got = re.match(r"switch\s+(.+?)\s+(-?\d+)\s+(-?\d+)\s+(\d+)\s+(\d+)\s+-?\d+\s+-?\d+\s+\S+\s+(\S+)$", line)
            if got and got.group(6) == drawing:
                x, y, w, h = (int(got.group(i)) for i in (2, 3, 4, 5))
                out[got.group(1).upper()] = (x + w / 2.0, y + h / 2.0)
    return out


class Rig(C.Rig):
    name = "spike3"

    def __init__(self, slot):
        self.slot, self.dir = slot, s3press.BASE % slot
        with open(os.path.join(self.dir, "switches.json")) as f:
            self.table = {str(k).upper(): v for k, v in json.load(f).items()}
        with open(os.path.join(self.dir, "balls.json")) as f:
            self.where = json.load(f)
        self.nodesw = open(os.path.join(self.dir, "nodesw"), "r+b", buffering=0)
        self.block = s3speed.Block(slot)
        self.block.request(self.block.speed() or 1.0)       # every wait the game makes is on the shim's clock from here
        self.was = self.block.asked() or 1.0
        self.clock = s3speed.GameClock(self.block.speed)
        self.dump = os.path.join(self.dir, "dump")
        self.dump = self.dump if os.path.isdir(self.dump) else self.dir
        self.mode_dir = os.path.join(self.dir, "connectivity.up", "dump")
        self.count = C.Count(len(self.where["trough"]))
        self.asked = 0

    def now(self):
        return self.clock.now() / 1000.0

    def _nap(self, game_s):
        end = self.now() + game_s
        while self.now() < end:
            time.sleep(0.01)

    def set_speed(self, k):
        self.block.request(k)

    def _made(self, nb):
        node, bit = nb
        self.nodesw.seek(8 * node + bit // 8)
        return bool(self.nodesw.read(1)[0] & (1 << (bit % 8)))

    def balls(self):
        home = sum(self._made(nb) for nb in self.where["trough"])
        lane = bool(self.where["shooter"]) and self._made(self.where["shooter"])
        return self.count.out(home + lane, time.monotonic()), lane

    def find(self, name):
        got = shotmap.place([name], {}, set(self.table)).get(name)
        return str(list(got.values())[0]).upper() if got else None

    def has(self, sw):
        return str(sw).upper() in self.table

    def field(self, can):
        """The game's own playfield picture, which the emulator window shows too: s3pf.py put it in tables/<title>, a folder
        s3run.sh empties for each run. A title that places nothing on its playfield (Fallout) has none."""
        found = glob.glob(os.path.join(self.dir, "tables", "*", "playfield.png"))
        if not found:
            return None
        at = places(os.path.dirname(found[0]))
        return C.picture(found[0],
                         {n: at[str(s[0]).upper()] for n, s in can.items() if str(s[0]).upper() in at})

    def switch(self, sw, on):
        node, idx = self.table[str(sw).upper()]
        if node == 0:
            s3press.setbit(self.slot, idx - 8, on)
        else:
            s3press.node_bit(self.nodesw, 8 * node + idx // 8, idx, on)

    def _tap(self, sw, game_s=0.2):
        if self.has(sw):
            self.switch(sw, True)
            self._nap(game_s)
            self.switch(sw, False)

    def _move(self, verb):
        """Asked of s3balls.py; its answer is thrown away with the next one."""
        self.asked += 1
        for n in os.listdir(self.dump):
            if n.startswith(s3balls.ANS_PREFIX + "bot"):
                os.remove(os.path.join(self.dump, n))
        req = os.path.join(self.dump, s3balls.REQ_PREFIX + "bot%d" % self.asked)
        with open(req + ".tmp", "w") as f:
            f.write(verb + "\n")
        os.replace(req + ".tmp", req)

    def plunge(self):
        self._move("plunge")

    def drain(self):
        self._move("drain")

    def past_setup(self):
        """Guided Setup is up at every boot of a card, and a window run leaves it to the person (s3press.watchguide):
        coins and Start only walk its menu."""
        try:
            f = s3press.newest_frame(self.slot)
            if f and s3press.is_guided_setup(f):
                s3press.autoguide(self.slot, GUIDED_S)
        except (OSError, ValueError, ImportError):
            pass

    def start_game(self):
        self.past_setup()
        for _i in range(COINS):
            self._tap("LEFT COIN", 0.15)
            self._nap(COIN_GAP_S)
        self._tap("START BUTTON", 0.25)

    def buttons(self):
        """PAD-2738: the Split Flipper Battle is worked with these."""
        def first(*names):
            return next((n for n in names if self.has(n)), None)
        return {"left": first("LEFT FLIPPER BUTTON", "LEFT FLIPPER"), "right": first("RIGHT FLIPPER BUTTON", "RIGHT FLIPPER"),
                "action": first(*WAKE), "start": first("START BUTTON")}

    def coin(self):
        self._tap("LEFT COIN", 0.15)

    def wake(self):
        for sw in WAKE:
            if self.has(sw):
                return self._tap(sw)

    def touch(self, name):
        """Through the game's own root: its /dump is an overlay, and a name the game has looked for before stays missing
        there when the file is put in the layer underneath."""
        for pid in s3keys.game_pids(self.slot):
            with open("/proc/%d/root/connectivity/dump/%s" % (pid, name), "a"):
                return
        raise OSError("the game is gone")

    def close(self):
        try:
            self.block.request(self.was)
        except OSError:
            pass


def main():
    slot = int(sys.argv[1])

    def make():
        rig = Rig(slot)
        return rig, os.path.join(rig.mode_dir, "mode.log")
    return C.main(make)


if __name__ == "__main__":
    sys.exit(main())
