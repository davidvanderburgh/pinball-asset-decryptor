#!/usr/bin/env python3
"""Balls on a Spike 2 rig that travel a title's named shot routes (PAD-1975).

The Spike 2 half of what jjpdrive.py's `shoot` does on a JJP rig: the same route file grammar and
the same ball model (ballpath.py), with this rig's switch block for the presses and plunge.py's
trough for the feeder. The balls' plan goes to the dump folder as padballs.json, where the
playfield page reads it and draws them.

    python3 balldrive.py [--game NAME] [--routes FILE] STEPS...      (or --steps FILE, or --all)

--all plays plunge, every route in the file once, then drain; --auto [UNTIL] plays the auto-player
(the `auto` step). routecheck.sh runs it on a rig.

Steps, one per argument or line:

    plunge                launch the ball in the shooter lane up the plunge route
    shoot <route>[ &]     fly a route from the flipper a ball rests on; " &" does not wait for it
    drain [n]             n balls (1) roll down between the flippers into the trough
    settle [s]            wait for every ball in flight to come to rest (30 s at most)
    auto [game|<n> shots|<s>s]   the auto-player (autoplay.py) picks the shots: until the game
                          is over (the default), n shots or s seconds
    flip left|right       flip a flipper (its button is pressed)
    press <switch> [s]    close a switch (name, symbol or id) for s seconds (0.15)
    sleep <s>             wait
    note <text>           print a line

Route files: routes/<game>.json beside this file, or PAD_ROUTES. `python3 ballpath.py draft
--tables <tables folder>` writes a first one from the title's tables.

Nothing here is collision physics: a ball flies the route it is told to, at a pinball's speed.
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import autoplay  # noqa: E402
import ballpath  # noqa: E402

#: The page's Stop auto-play: this file in the dump folder ends the auto step.
STOP_FILE = "padauto.stop"

#: How often the balls are moved and their switches made (a spinner's press is ~40 ms).
TICK_S = 0.005


def routes_path(game, tdir=None):
    p = os.environ.get("PAD_ROUTES")
    if p:
        return p
    for name in (game, os.path.basename(tdir or "")):
        if name:
            f = os.path.join(HERE, "routes", name + ".json")
            if os.path.exists(f):
                return f
    return None


class Spike2Feed:
    """The rig's trough and shooter lane, in the five calls ballpath.Table follows."""

    def __init__(self, m, plunge):
        self.m, self.p = m, plunge
        ids = plunge._IDS
        self.total = len(plunge.TROUGH) + int(ids.get("extra", 0) or 0)

    def in_trough(self):
        return self.p._model().count(self.p._mrg(self.m))

    def lane_made(self):
        return bool(self.p._held(self.m, self.p.SHOOTER))

    def in_play(self):
        return max(0, self.total - self.in_trough() - int(self.lane_made()) - self.p._locked(self.m))

    def plunge(self):
        return self.p.do_plunge(self.m) == 0

    def drain(self):
        return self.p.do_drain(self.m) == 0


class Driver:
    def __init__(self, routes, ids, m=None, padsw=None, feed=None, plan=None, log=print,
                 now=time.time, sleep=time.sleep, start=None, stop_file=None):
        self.ids = ids
        self.now, self.sleep = now, sleep
        self.m, self.sw = m, padsw
        self.log = log
        self.plan_path = plan
        self._taken = set()
        self.feed = feed
        self.missing = set()         # route switches this game has no id for
        self.presses = 0
        self.start = start           # starts a game (the auto step, when no ball is anywhere)
        self.stop_file = stop_file   # the auto step ends when this appears (the page's Stop)
        self.table = ballpath.Table(routes, press=self.press, feed=feed, now=now,
                                    log=lambda s: log("ball: " + s))
        self.table.path = plan

    def press(self, sym, on):
        sid = self.ids.get(sym)
        if sid is None:
            self.missing.add(sym)
            return
        if on:
            self.presses += 1
        if self.m is None:
            return
        if sid not in self._taken:
            self.sw.take(self.m, (sid,))
            self._taken.add(sid)
        self.sw.set_held(self.m, sid, 1 if on else 0)

    def pump(self, secs=0.0):
        end = self.now() + secs
        while True:
            self.table.poll()
            if self.table.changed and self.plan_path:
                self.table.changed = False
                try:
                    ballpath.write_plan(self.plan_path, self.table.plan())
                except OSError as e:
                    self.log("ball: plan not written: %s" % e)
                    self.plan_path = None
            if self.now() >= end:
                return
            self.sleep(TICK_S)

    def settle(self, bid=None, secs=30.0):
        end = self.now() + secs
        while self.table.busy(bid) and self.now() < end:
            self.pump(0.05)
        return not self.table.busy(bid)

    def launch_button(self):
        """The game's Action / Launch / Fire button's switch id, or None."""
        for word in ("action", "lockdown", "launch", "fire"):
            for sym, sid in sorted(self.ids.items()):
                if word in sym and "button" in sym:
                    return sid
        return None

    def wake(self):
        """A tap of the Action button (the auto-player's, while it waits for a ball)."""
        sid = self.launch_button()
        if sid is None:
            return False
        if self.m is not None:
            if sid not in self._taken:
                self.sw.take(self.m, (sid,))
                self._taken.add(sid)
            self.sw.set_held(self.m, sid, 1)
            self.sleep(0.15)
            self.sw.set_held(self.m, sid, 0)
        return True

    def switch_id(self, arg):
        if arg.isdigit():
            return int(arg)
        sym = arg if arg.startswith("switch_") else ballpath.spike2_sym(arg)
        return self.ids.get(sym)

    def step(self, line):
        """One step; returns 0 when it did what it says."""
        parts = line.split(None, 1)
        if not parts or parts[0].startswith("#"):
            return 0
        op, arg = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        if op == "note":
            self.log("note: " + arg)
        elif op == "sleep":
            self.pump(float(arg or 1))
        elif op == "settle":
            ok = self.settle(secs=float(arg or 30))
            self.log("settle: %s" % ("every ball at rest" if ok else "still moving"))
        elif op == "plunge":
            self.pump(0.2)
            ok = self.table.plunge()
            if ok is False and self.feed is not None and self.feed.in_play():
                # The game launched the ball itself (auto-plunge); that ball is in play.
                self.log("plunge: the game already launched the ball")
                return 0
            self.log("plunge: %s" % ("launched" if ok is not False else "nothing in the shooter lane"))
            return 0 if ok is not False else 1
        elif op == "drain":
            for _ in range(int(arg or 1)):
                if not self.table.drain():
                    self.log("drain: no ball in play")
                    return 1
                self.settle(secs=8)
            self.log("drain: done")
        elif op == "auto":
            try:
                until = autoplay.parse_until(arg)
            except ValueError as e:
                self.log(str(e))
                return 1
            ap = autoplay.AutoPlayer(self.table, now=self.now, log=self.log, wake=self.wake)
            stop = (lambda: os.path.exists(self.stop_file)) if self.stop_file else None
            got = autoplay.run(ap, self.pump, until, now=self.now, stop=stop, start=self.start)
            self.settle(secs=10)
            self.log("auto: %s%s" % (ap.summary(), "" if got else " (stopped at the time cap)"))
            if not ap.shots and not (stop and stop()):
                return 1
        elif op == "flip":
            self.table.flip(arg or "left")
            self.pump(0.2)
        elif op == "press":
            a = arg.split()
            dur = 0.15
            if len(a) > 1:
                try:
                    dur = float(a[-1])
                    a = a[:-1]
                except ValueError:
                    pass
            sid = self.switch_id(" ".join(a))
            if sid is None:
                self.log("press: no switch %s" % arg)
                return 1
            if self.m is not None:
                self.sw.take(self.m, (sid,))
                self.sw.set_held(self.m, sid, 1)
                self.pump(dur)
                self.sw.set_held(self.m, sid, 0)
        elif op == "shoot":
            bg = arg.endswith("&")
            name = arg.rstrip("&").strip()
            for tries in (0, 1):
                try:
                    bid = self.table.shoot(name)
                    break
                except (KeyError, LookupError) as e:
                    if tries:
                        self.log("shoot %s: %s" % (name, e))
                        return 1
                    self.settle(secs=6)
            if not bg:
                self.settle(bid)
        else:
            self.log("unknown step: %s" % line)
            return 1
        self.pump(0)
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("steps", nargs="*")
    ap.add_argument("--steps", dest="steps_file")
    ap.add_argument("--game")
    ap.add_argument("--routes")
    ap.add_argument("--tables")
    ap.add_argument("--all", action="store_true", help="plunge, every route in the file once, drain")
    ap.add_argument("--auto", nargs="?", const="game", metavar="UNTIL",
                    help="the auto-player: game (the default), '<n> shots' or <s>s")
    ap.add_argument("--stop-file", help="the auto step ends when this file appears "
                    "(default: padauto.stop in the dump folder)")
    a = ap.parse_args(argv)
    import gameinfo
    import padpath
    import padsw
    game = gameinfo.active(a.game)
    tdir = a.tables or gameinfo.table_dir(game)
    rp = a.routes or routes_path(game, tdir)
    if not rp:
        print("no route file for %s (routes/%s.json, or PAD_ROUTES)" % (game, game))
        return 2
    tb = ballpath.spike2_tables(tdir)
    routes = ballpath.Routes.load(rp, tb["switches"])
    import plunge
    m = padsw.open_block()
    padsw.set_source("balldrive")
    dump = padpath.dump()
    plan = os.path.join(dump, ballpath.SPIKE2_PLAN) if dump else None
    stop_file = a.stop_file or (os.path.join(dump, STOP_FILE) if dump else None)
    if stop_file:
        try:
            os.remove(stop_file)
        except OSError:
            pass

    def start_game():                # plunge.py game's coins and Start; the serve is the auto step's
        plunge.do_coin(m, plunge.GAME_COINS)     # PAD-1979: a credit at any pricing (King Kong: $1)
        padsw.game_sleep(m, 1.5)
        plunge.do_start(m)

    drv = Driver(routes, tb["ids"], m=m, padsw=padsw, feed=Spike2Feed(m, plunge), plan=plan,
                 start=start_game, stop_file=stop_file, log=lambda s: print(s, flush=True))
    print("ball: routes %s (%d), plan %s" % (rp, len(routes.data.get("routes") or {}), plan))
    lines = list(a.steps)
    if a.steps_file:
        with open(a.steps_file) as f:
            lines += [ln.rstrip("\n") for ln in f]
    if a.auto:
        lines.append("auto " + a.auto)
    if a.all:
        lines += ["plunge", "settle"] + ["shoot " + n for n in routes.routes] + ["settle", "drain"]
    rc = 0
    try:
        drv.pump(0.3)
        for ln in lines:
            if ln.strip():
                print("> " + ln.strip(), flush=True)
                rc |= drv.step(ln.strip())
        drv.settle()
        print("ball: %d switch presses" % drv.presses)
        if drv.missing:
            print("ball: no switch of that name in this game: %s" % ", ".join(sorted(drv.missing)))
            rc |= 1
    finally:
        for sid in drv._taken:
            padsw.set_held(m, sid, 0)
        if plan:
            try:
                os.remove(plan)
            except OSError:
                pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
