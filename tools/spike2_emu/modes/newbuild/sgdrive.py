#!/usr/bin/env python3
"""sgdrive.py - the cabinet buttons played for PAD-1656's proof (sgjob.sh): one process, the game's own time.

  sgdrive.py seq <left> <right> <action> <start>   the scripted sequence below; prints what it pressed
  sgdrive.py taps <id> <n> <per_s>                 n taps of one switch at per_s a second (half the period down)
  sgdrive.py rules <padled>                        the node boards' flipper rules: "8.0=<power>/<input> ..." for
                                                   every coil of node 8 whose rule names an input

THE SEQUENCE (game seconds; each a real edge pair through padsw, as swpoke.py makes one):
  taps    left, right, Action, Start, 150 ms each, 0.4 s apart
  holds   Action 1500 ms, then left 700 ms
  mash    Action 24 times at 8 a second (60 ms down, 65 ms up)
  alt     right, left, right ... 24 presses at 8 a second in all, starting on the right (the last flipper was left)
Expected in the input block (pm_input_reset at pm_screen_game(1) just before): presses L 14, R 13, A 26, S 1;
alternations 26 (L-R, R-L at the hold, then all 24); the Action hold's last_hold_ms about 1500; per_sec 8 during
the mash, alt_per_sec 8 during the alternation."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import padsw  # noqa: E402

padsw.set_source("p")


def press(m, sw, ms):
    padsw.set_held(m, sw, 1)
    padsw.game_sleep(m, ms / 1000.0)
    padsw.set_held(m, sw, 0)


def taps(m, sw, n, per_s):
    period = 1.0 / per_s
    for _ in range(n):
        padsw.set_held(m, sw, 1)
        padsw.game_sleep(m, period * 0.48)
        padsw.set_held(m, sw, 0)
        padsw.game_sleep(m, period * 0.52)


def seq(m, left, right, action, start):
    ids = (left, right, action, start)
    padsw.take(m, ids)
    for sw in ids:
        press(m, sw, 150)
        padsw.game_sleep(m, 0.4)
    print("SEQ taps done")
    press(m, action, 1500)
    padsw.game_sleep(m, 0.5)
    press(m, left, 700)
    padsw.game_sleep(m, 0.5)
    print("SEQ holds done")
    taps(m, action, 24, 8.0)
    padsw.game_sleep(m, 1.5)
    print("SEQ mash done")
    period = 1.0 / 8.0
    for i in range(24):
        sw = right if i % 2 == 0 else left
        padsw.set_held(m, sw, 1)
        padsw.game_sleep(m, period * 0.48)
        padsw.set_held(m, sw, 0)
        padsw.game_sleep(m, period * 0.52)
    padsw.game_sleep(m, 1.5)
    print("SEQ alternation done")


def rules(path):
    import coilmap
    with open(path, "rb") as f:
        data = f.read()
    out = []
    for c in range(16):
        r = coilmap.rule(data, 8, c)
        if r is None:
            print("rules: no version-7 rule table in %s" % path)
            return 1
        if r["input"] is not None:
            out.append("8.%d=%d/%d" % (c, r["power"], r["input"]))
    print("rules " + " ".join(out))
    return 0


def main(argv):
    if argv[0] == "rules":
        return rules(argv[1])
    m = padsw.open_block()
    if m is None:
        return 1
    if argv[0] == "seq":
        seq(m, *(int(a) for a in argv[1:5]))
    elif argv[0] == "taps":
        padsw.take(m, (int(argv[1]),))
        taps(m, int(argv[1]), int(argv[2]), float(argv[3]))
    m.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
