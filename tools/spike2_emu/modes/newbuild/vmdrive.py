#!/usr/bin/env python3
"""vmdrive.py - the cabinet played for PAD-1660's proof (a video mode inside a real game), in the game's own time.

  vmdrive.py ids <buttons.cfg>          the switches it presses, by name: left, right, action, start (the card's own
                                        buttons.cfg `input` lines, as the runtime reads them), tilt, slam, shooter and
                                        the coin door's buttons (the title's switch list)
  vmdrive.py play <buttons.cfg> <secs>  a live play of the video mode: Action held and tapped, the flippers tapped and
                                        held, both flippers together (the double flip that skips a skippable clip),
                                        for <secs> game seconds; prints every press
  vmdrive.py tilt <buttons.cfg>         the tilt pendulum three times (600 ms each), 4.5 game seconds apart (ends a ball)
  vmdrive.py slam <buttons.cfg>         the slam tilt once (the game ends)
  vmdrive.py door <buttons.cfg> <name>  a coin door button (select, back, plus, minus), 150 ms
  vmdrive.py playon <buttons.cfg> <secs>  the pinball game played on: a flipper tap every 1.5 s, the ball launched from
                                        the shooter lane whenever it waits there (plunge.py plunge), a drain every 40 s
                                        (plunge.py drain); prints a line a minute
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(HERE, "..", "..")
sys.path.insert(0, RIG)
import padsw  # noqa: E402
import gameinfo  # noqa: E402

padsw.set_source("p")


def switch_names():
    out = {}
    try:
        for line in open(gameinfo.table("switch_list.txt")):
            if line.startswith("#"):
                continue
            f = line.split(None, 4)
            if len(f) >= 5:
                out[f[4].strip().upper()] = int(f[0])
    except (OSError, TypeError, ValueError):
        pass
    return out


def ids(cfg):
    got = {}
    try:
        for line in open(cfg):
            p = line.split()
            if len(p) >= 3 and p[0] == "input":
                got[p[1]] = int(p[2])
    except OSError:
        pass
    names = switch_names()
    for n, i in names.items():
        if "TILT" in n and "SLAM" not in n and "tilt" not in got:
            got["tilt"] = i
        elif "SLAM" in n and "slam" not in got:
            got["slam"] = i
        elif n in ("SHOOTER LANE", "SHOOTER LANE OPTO") and "shooter" not in got:
            got["shooter"] = i
    for key in ("select", "back", "plus", "minus"):       # the coin door's service buttons (SERVICE SELECT ...)
        for n, i in names.items():
            if n in ("SERVICE " + key.upper(), "SERVICE " + {"select": "ENTER"}.get(key, key.upper())):
                got.setdefault(key, i)
    return got


def press(m, sw, ms, said=None):
    padsw.set_held(m, sw, 1)
    padsw.game_sleep(m, ms / 1000.0)
    padsw.set_held(m, sw, 0)
    if said:
        print("%9.3f %s %d ms" % (padsw.guest_ms(m) / 1000.0, said, ms), flush=True)


def play(m, k, secs):
    """The live play: every button the video mode reads, as levels and as taps."""
    t0 = time.time()
    L, R, A = k["left"], k["right"], k.get("action", k.get("start"))   # PAD-1672: no Action button, Start
    while time.time() - t0 < secs / max(padsw.speed(m), 0.01):
        press(m, A, 1200, "action held")
        padsw.game_sleep(m, 0.3)
        for _ in range(6):
            press(m, A, 60, "action tap")
            padsw.game_sleep(m, 0.09)
        press(m, L, 150, "left tap")
        padsw.game_sleep(m, 0.4)
        press(m, R, 150, "right tap")
        padsw.game_sleep(m, 0.4)
        press(m, L, 700, "left held")
        padsw.game_sleep(m, 0.3)
        for _ in range(4):                       # alternate
            press(m, L, 60, "left tap")
            padsw.game_sleep(m, 0.06)
            press(m, R, 60, "right tap")
            padsw.game_sleep(m, 0.06)
        padsw.set_held(m, L, 1)                  # the double flip
        padsw.set_held(m, R, 1)
        padsw.game_sleep(m, 0.2)
        padsw.set_held(m, L, 0)
        padsw.set_held(m, R, 0)
        print("%9.3f both flippers 200 ms" % (padsw.guest_ms(m) / 1000.0), flush=True)
        padsw.game_sleep(m, 0.8)


def plunge(what):
    return subprocess.run([sys.executable, os.path.join(RIG, "plunge.py"), what], capture_output=True, text=True,
                          timeout=120).stdout.strip()


def playon(m, k, secs):
    t0, last_min, last_drain, n = time.time(), -1, time.time(), 0
    while time.time() - t0 < secs:
        if "shooter" in k and padsw.merged(m, k["shooter"]):
            print("%9.3f ball in the lane: %s" % (padsw.guest_ms(m) / 1000.0, plunge("plunge")[-120:]), flush=True)
            last_drain = time.time()
        press(m, k["left"] if n % 2 else k["right"], 120)
        n += 1
        padsw.game_sleep(m, 1.5)
        if time.time() - last_drain > 40:
            print("%9.3f drain: %s" % (padsw.guest_ms(m) / 1000.0, plunge("drain")[-160:]), flush=True)
            last_drain = time.time()
        mins = int((time.time() - t0) // 60)
        if mins != last_min:
            last_min = mins
            print("%9.3f playing on, minute %d, %d flipper taps" % (padsw.guest_ms(m) / 1000.0, mins, n), flush=True)


def main():
    what, cfg = sys.argv[1], sys.argv[2]
    k = ids(cfg)
    if what == "names":
        for n, i in sorted(switch_names().items(), key=lambda kv: kv[1]):
            print(i, n)
        return 0
    if what == "ids":     # switches=<n>: how many switch names the run's table has (0 until it is written)
        print(" ".join("%s=%d" % kv for kv in sorted(k.items())), "switches=%d" % len(switch_names()))
        return 0
    m = padsw.open_block()
    if m is None:
        return 2
    if what == "play":
        play(m, k, float(sys.argv[3]))
    elif what == "tilt":
        for i in range(3):
            # 600 game ms: at 4x a 150 ms touch is under 40 ms of the wall, and a starved rig's game can miss it
            press(m, k["tilt"], 600, "tilt pendulum %d" % (i + 1))
            padsw.game_sleep(m, 4.5)
    elif what == "slam":
        press(m, k["slam"], 600, "slam tilt")
    elif what == "door":
        press(m, k[sys.argv[3]], 150, "coin door " + sys.argv[3])
    elif what == "playon":
        playon(m, k, float(sys.argv[3]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
