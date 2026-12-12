"""PAD-2042: the emulator proof of a blocks mode in the place of one of the game's own modes, on the Spooky Unity
titles (Scooby-Doo, Beetlejuice, Texas Chainsaw) and Looney Tunes (Godot).  proc/proof_place.py is P-ROC's.

PLACE has a When the game starts its <mode> script that counts the starts:
  1st: Let the game's mode run (and no start)       -> the game's mode starts at once
  2nd: Start the mode + Let the game's mode run      -> PLACE runs; the game's starts when PLACE ends
  3rd: the same, but the ball drains first           -> the game's mode is not started
A trace_place file in the mode folder has the runtime log every start the game makes.

    python proof_place_spk.py <title> <out dir>      -> <out>/modes, <out>/pad (the rig's overlay); prints SWITCHES
    python proof_place_spk.py --check <title> <log>  -> exit 0 when every line of EXPECT is there
"""
import io
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

#: per title: its port, the update the rig boots, the game's mode PLACE takes the place of, an inlane switch
W = lambda n: " ".join(["wait"] * n)
TITLES = {
    "scooby": ("scooby_doo-2025.12.01.09", "/mnt/d/Pinball/images/Spooky/v2025.12.01.09.scooby", "SKILLSHOT", 12),
    "bj": ("beetlejuice-2026.09.15.11", "/mnt/d/Pinball/images/Spooky/v2026.09.15.11.beetlejuice", "MYSTERY AWARD", 22),
    "tcm": ("texas_chainsaw-1.00", "/mnt/d/Pinball/images/Spooky/tcm-1_00.pkg", "mystery", 22),
    "tera": ("legends_of_tera-2025.10.08", "/mnt/d/Pinball/images/Spooky/2025.10.08.looney", "skillshot", 22),
}
#: how long PLACE runs: ball 2 lasts past it, ball 3 ends before it
SECONDS = 30
# Beetlejuice's ball save keeps its ball 3 out for over 30 s: its PLACE runs longer, for the ball to end first
SECONDS_OF = {"bj": 60}


def switches(sw, secs=SECONDS):
    """unity/rigrun.sh's, after its coin, start and plunge: ball 1 ends; ball 2 is launched and lasts past PLACE
    (secs / 2.5 + 2 waits of 2.5 s); ball 3 ends while PLACE still runs."""
    return " ".join(("endball:%d ready:%d" % (sw, sw), W(secs * 2 // 5 + 2), "endball:%d endball:%d" % (sw, sw), W(4)))


def switches_of(title):
    """The proof's switches for <title>.  Texas Chainsaw starts no mode of its own each ball: its four lanes
    light Mystery and the front scoop, held, starts it (logicMode.front_scoop_action)."""
    sw, secs = TITLES[title][3], SECONDS_OF.get(title, SECONDS)
    if title != "tcm":
        return switches(sw, secs)
    # the scoop serves Character Select first when it is lit, then Mystery: lanes and scoop until Mystery starts
    scoop = "until:19:22,14,15,23"
    ready = "ready:%d %s " % (sw, W(2))
    return " ".join((scoop, W(3), "endball:%d" % sw, ready + scoop, W(secs * 2 // 5 + 2),
                     "endball:%d" % sw, ready + scoop, "endball:%d" % sw, W(4)))


def gm(title):
    return TITLES[title][2]


#: the name the runtime logs the game's mode by, where its own name is not its class's (mystery: "mysteryMode")
LOG_NAME_OF = {"tcm": "mysteryMode"}


def expect(title):
    g = LOG_NAME_OF.get(title, gm(title))
    return (
        "in the place of the game's modes: ",
        "PLACE says: place 1",
        "the game's %s: let run now" % g,
        "PLACE says: place 2",
        "PLACE: started by its blocks",
        "the game's %s starts when PLACE ends (let run)" % g,
        "the game's %s starts after PLACE (let run)" % g,
        "PLACE says: place 3",
        "the game's %s: not started after PLACE - the ball ended first" % g,
    )


def n(v):
    return {"k": "num", "v": v}


def log(t):
    return {"op": "log", "text": t}


def is_n(k):
    return {"k": "cmp", "op": "=", "a": {"k": "var", "name": "n"}, "b": n(k)}


def program(port, g):
    return {
        "vars": [{"name": "n", "reset": "kept"}], "timers": [],
        "scripts": [
            {"hat": {"kind": "game_mode", "mode": list(port["game_modes"]).index(g), "name": g}, "do": [
                {"op": "change", "var": "n", "by": n(1)},
                {"op": "if", "cond": is_n(1), "then": [log("place 1"), {"op": "place_pass"}],
                 "else": [{"op": "if", "cond": is_n(2), "then": [log("place 2")], "else": [log("place 3")]},
                          {"op": "start_mode"}, {"op": "place_pass"}]}]},
            {"hat": {"kind": "mode_start"}, "do": [log("PLACE running")]},
        ]}


def _mk():
    sys.path.insert(0, HERE)
    import mkspkmodes
    return mkspkmodes


def main(title, out):
    mk = _mk()
    label, _upd, g, sw = TITLES[title]
    port = mk.load_port(label)
    md, pad = os.path.join(out, "modes"), os.path.join(out, "pad")
    for d in (md, pad):
        if os.path.isdir(d):
            shutil.rmtree(d)
    os.makedirs(md)
    with io.open(os.path.join(md, "title.cfg"), "w", newline="") as f:
        f.write(u"game = %s\n" % port.get("game", title))
    with io.open(os.path.join(md, "1_place.mode"), "w", newline="") as f:
        f.write(u"name = PLACE\npoints = 1000\nseconds = %d\ncomplete = 0\ncomplete_points = 0\n" % SECONDS_OF.get(title, SECONDS))
    with io.open(os.path.join(md, "1_place.blocks.json"), "w", newline="") as f:
        f.write(u"%s" % json.dumps(program(port, g), indent=1))
    _modes, problems = mk.check_modes(md, port)
    for p in problems:
        print("PROBLEM %s" % p)
    if problems:
        return 1
    mk.stage(md, pad, port)
    open(os.path.join(pad, "modes", "trace_place"), "w").close()
    print("UPDATE=%s" % TITLES[title][1])
    print("SWITCHES='%s'" % switches_of(title))
    return 0


def check(title, log_path):
    with io.open(log_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    want = expect(title)
    missing = [e for e in want if e not in text]
    for e in missing:
        print("MISSING %s" % e)
    print("%d of %d expected lines there" % (len(want) - len(missing), len(want)))
    return 1 if missing else 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--check":
        sys.exit(check(sys.argv[2], sys.argv[3]))
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
