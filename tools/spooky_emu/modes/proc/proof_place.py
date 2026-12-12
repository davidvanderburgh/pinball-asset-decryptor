"""PAD-2042: the emulator proof of a blocks mode in the place of one of the game's own modes (P-ROC).

Rick and Morty adds its Skillshot mode to the mode queue at each ball's start.  PLACE has a When the game starts
its Skillshot script that counts the balls:
  ball 1: Let the game's mode run (and no start)  -> the game's Skillshot starts at once
  ball 2: Start the mode + Let the game's mode run -> PLACE runs; Skillshot starts when PLACE ends (6 s)
  ball 3: the same, but the ball drains first      -> Skillshot is not started

    python proof_place.py <out dir>          -> <out>/modes, <out>/pad (the rig's overlay); prints SWITCHES
    python proof_place.py --check <log>      -> exit 0 when every line of EXPECT is there
"""
import io
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODES = os.path.dirname(HERE)
LABEL = "rick_and_morty-2022.09.02"
GM = "Skillshot"

#: after rigrun.sh's coin, start and launch: ball 1 drains, ball 2 lasts past PLACE's 6 s, ball 3 drains at once
#: each ball: launch, then two drains 8 s apart (the ball saver takes the first), then the bonus count and the next
#: ball.  Ours runs 60 s: on ball 2 it ends and the game's Skillshot starts before the drains; on ball 3 the ball
#: ends first
SWITCHES = ("wait:3 launchBall wait:4 drain wait:8 drain wait:24 "
            "launchBall wait:62 drain wait:8 drain wait:24 "
            "launchBall wait:3 drain wait:8 drain wait:20")
EXPECT = (
    "in_place_of: the game's mode queue is ours to look at first",
    "PLACE says: place 1",
    "the game's Skillshot: let run now",
    "PLACE says: place 2",
    "PLACE: started by its blocks",
    "the game's Skillshot starts when PLACE ends (let run)",
    "the game's Skillshot starts after PLACE (let run)",
    "PLACE says: place 3",
    "the game's Skillshot: not started after PLACE - the ball ended first",
)


def n(v):
    return {"k": "num", "v": v}


def log(t):
    return {"op": "log", "text": t}


def is_n(k):
    return {"k": "cmp", "op": "=", "a": {"k": "var", "name": "n"}, "b": n(k)}


def program():
    return {
        "vars": [{"name": "n", "reset": "kept"}], "timers": [],
        "scripts": [
            {"hat": {"kind": "game_mode", "mode": 0, "name": GM}, "do": [
                {"op": "change", "var": "n", "by": n(1)},
                {"op": "if", "cond": is_n(1), "then": [log("place 1"), {"op": "place_pass"}],
                 "else": [{"op": "if", "cond": is_n(2), "then": [log("place 2")], "else": [log("place 3")]},
                          {"op": "start_mode"}, {"op": "place_pass"}]}]},
            {"hat": {"kind": "mode_start"}, "do": [log("PLACE running")]},
        ]}


def _mk():
    sys.path.insert(0, MODES)
    import mkspkmodes
    return mkspkmodes


def main(out):
    mk = _mk()
    port = mk.load_port(LABEL)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    for d in (md, pad):
        if os.path.isdir(d):
            shutil.rmtree(d)
    os.makedirs(md)
    with io.open(os.path.join(md, "title.cfg"), "w", newline="") as f:
        f.write(u"game = %s\n" % (port.get("game") or "rick_and_morty"))
    with io.open(os.path.join(md, "1_place.mode"), "w", newline="") as f:
        f.write(u"name = PLACE\npoints = 1000\nseconds = 60\ncomplete = 0\ncomplete_points = 0\n")
    with io.open(os.path.join(md, "1_place.blocks.json"), "w", newline="") as f:
        f.write(u"%s" % json.dumps(program(), indent=1))
    _modes, problems = mk.check_modes(md, port)
    for p in problems:
        print("PROBLEM %s" % p)
    if problems:
        return 1
    mk.stage(md, pad, port)
    print("MODES=%s" % md)
    print("PAD=%s" % pad)
    print("SWITCHES='%s'" % SWITCHES)
    return 0


def check(log_path):
    with io.open(log_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    missing = [e for e in EXPECT if e not in text]
    for e in missing:
        print("MISSING %s" % e)
    print("%d of %d expected lines there" % (len(EXPECT) - len(missing), len(EXPECT)))
    return 1 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        sys.exit(check(sys.argv[2]))
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
