"""switchbot.py - the bot's hands on a Spike 2 game that has no ball paths (PAD-2738): ../modebot_core.py over the rig's
switches, ball feeder and clock, started by modebot.py when the title has no routes/<game>.json.

A shot is the switch it is made with, closed for as long after a flip as a ball takes to get there. Which switch that is
comes from the game's own port file where it says so (``switch <id> <mask> <name>``), else from the name (shotmap.py).
"""
import glob
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import modebot_core as C  # noqa: E402
import setupwalk  # noqa: E402
import shotmap  # noqa: E402

PORTS = os.path.join(HERE, "modes", "sdk", "ports")
LOOK_S = 2.0                    # real seconds between two looks whether the game still runs
#: never a shot, whatever the port calls it: the ball is lost there, or was never flown
NOT_SHOTS = {"outlane", "trough", "shooter", "tilt", "coin", "door", "start"}


def port_switches(game, ports=PORTS):
    """{shot name in lower case: switch id} of every build of *game* here: a title's builds number their switches alike."""
    out = {}
    for path in sorted(glob.glob(os.path.join(glob.escape(ports), glob.escape(game) + "-*.port"))):
        with open(path, encoding="utf-8") as f:
            for m in re.finditer(r"^switch\s+(\d+)\s+0x[0-9a-fA-F]+\s+(\S.*?)\s*$", f.read(), re.M):
                out.setdefault(m[2].lower(), int(m[1]))
    return out


def action_button(ids):
    """The id of the button on the lockdown bar, or None: its name differs by title."""
    for word in ("action", "lockdown", "launch", "fire"):
        for sym, sid in sorted(ids.items()):
            if word in sym and "button" in sym:
                return sid
    return None


def switch_of(name, by_port, ids):
    """The switch id the shot *name* is made with, or None."""
    if set(shotmap.words(name)) & NOT_SHOTS:
        return None
    if name.lower() in by_port:
        return by_port[name.lower()]
    if name.lower() in ("action button", "launch button"):
        return action_button(ids)
    got = shotmap.place([name], {}, set(ids)).get(name)
    return ids[list(got.values())[0]] if got else None


class Rig(C.Rig):

    def __init__(self, game, ids, m, padsw, plunge, feed, clock, dump, up):
        self.name, self.ids, self.m, self.sw, self.p = game, ids, m, padsw, plunge
        self.feed, self.clock, self.dump, self.up = feed, clock, dump, up
        self.by_port = port_switches(game)
        self.known = {str(v) for v in ids.values()}
        self.before, self.taken, self.looked = padsw.speed(m), set(), time.monotonic()

    def now(self):
        if time.monotonic() - self.looked >= LOOK_S:
            self.looked = time.monotonic()
            if not self.up():
                raise OSError("the game is gone")
        return self.clock.now()

    def set_speed(self, k):
        self.sw.request_speed(self.m, k)

    def balls(self):
        return self.feed.in_play(), self.feed.lane_made()

    def find(self, name):
        sid = switch_of(name, self.by_port, self.ids)
        return None if sid is None else str(sid)

    def has(self, sw):
        return str(sw) in self.known

    def switch(self, sw, on):
        sid = int(sw)
        if sid not in self.taken:
            self.sw.take(self.m, (sid,))
            self.taken.add(sid)
        self.sw.set_held(self.m, sid, 1 if on else 0)

    def plunge(self):
        self.feed.plunge()

    def drain(self):
        """Out by a side lane where the title has one: a ball that touched nothing is served again."""
        sid = next((self.ids[s] for s in ("switch_left_outlane", "switch_right_outlane") if s in self.ids), None)
        if sid is not None:
            self._tap(sid, 0.1)
        self.feed.drain()

    def _tap(self, sid, secs=0.3):
        self.switch(sid, True)
        self.sw.game_sleep(self.m, secs)
        self.switch(sid, False)

    def past_setup(self):
        setupwalk.leave(self.ids, self._tap, lambda s: self.sw.game_sleep(self.m, s), lambda n: setupwalk.row(self.dump, n))

    def start_game(self):
        self.past_setup()
        self.p.do_coin(self.m, self.p.GAME_COINS)
        self.sw.game_sleep(self.m, 1.5)
        self.p.do_start(self.m)

    def buttons(self):
        def first(*syms):
            return next((str(self.ids[s]) for s in syms if s in self.ids), None)
        left = first("switch_left_flipper_button", "switch_left_flipper", "switch_l_flipper_button")
        right = first("switch_right_flipper_button", "switch_right_flipper", "switch_r_flipper_button")
        if left is None or right is None:
            return None                         # the start menu cannot be worked without them
        act = action_button(self.ids)
        return {"left": left, "right": right,
                "action": None if act is None else str(act), "start": str(self.p.START)}

    def coin(self):
        self.p.do_coin(self.m, 1)

    def enter(self):
        self.p.do_start(self.m)

    def wake(self):
        sid = action_button(self.ids)
        if sid is not None:
            self._tap(sid)

    def touch(self, name):
        with open(os.path.join(self.dump, name), "a"):
            pass

    def close(self):
        for sid in self.taken:
            self.sw.set_held(self.m, sid, 0)
        self.sw.request_speed(self.m, self.before)
