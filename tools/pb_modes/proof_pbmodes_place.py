"""proof_pbmodes_place.py <port label> <out dir> - PAD-2038's rig proof: modes that start in the place of one of a PB
game's own modes. Two mode folders, each played in its own game by proof_pbmodes_place.sh:

  <out>/form    INPLACE  (a form mode) starts instead of the game's skill shot (in_place_of); runs 8 s.
  <out>/blocks  PLACE    (a Blocks mode) with a "When the game starts its skill shot (in its place)" script that counts
                         the starts in a kept variable:
                           1st: Let the game's mode run         -> the game's skill shot runs at once, ours does not
                           2nd: Start the mode + Let it run     -> ours runs 6 s, then the game's starts
                           3rd: Start the mode                  -> ours runs in its place; the game's never starts

ABBA has no skill shot: there it is Super Trouper's multiball, started by rounds of the shots STARTERS lists.
Each folder holds modes/ (the mode files) and vm/ (padmodes.cfg, PADVM_DIR). Prints the target, a playfield switch and the target's starter switches.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mkpbmodes as M  # noqa: E402
import pbblocks as B  # noqa: E402

STARTERS = {"super_trooper_mb": ["song_scoop", "waterloo_scoop", "super_trouper_target", "sos_hold_target",
                                 "captive_target"]}


def target(port):
    places = port.get("place_modes") or []
    return next((g for g in places if re.match(r"skill_?shot$|skill$", g)),
                next((g for g in places if g in STARTERS), places[0] if places else None))


def log(t):
    return {"op": "log", "text": t}


def num(v):
    return {"k": "num", "v": v}


def upto(v):
    return {"k": "cmp", "op": "<=", "a": {"k": "var", "name": "n"}, "b": num(v)}


def program(port, gm):
    idx = sorted(port["game_modes"]).index(gm) if gm in port["game_modes"] else 0
    return {"format": 1, "vars": [{"name": "n", "reset": "kept"}], "scripts": [
        {"hat": {"kind": "game_mode", "mode": idx, "name": gm}, "do": [
            {"op": "change", "var": "n", "by": num(1)},
            {"op": "if", "cond": upto(1),
             "then": [log("PLACE: start 1, the game's runs"), {"op": "place_pass"}],
             "else": [{"op": "if", "cond": upto(2),
                       "then": [log("PLACE: start 2, ours then the game's"), {"op": "start_mode"}, {"op": "place_pass"}],
                       "else": [log("PLACE: start 3, ours in its place"), {"op": "start_mode"}]}]}]}]}


def clean(d):
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))


def write(port, out, gm):
    """-> {folder: problems}"""
    res = {}
    for kind in ("form", "blocks"):
        md, vm = os.path.join(out, kind, "modes"), os.path.join(out, kind, "vm")
        clean(md)
        clean(vm)
        with open(os.path.join(md, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
            f.write("game = %s\n" % port["game"])
        if kind == "form":
            with open(os.path.join(md, "1_inplace.mode"), "w", encoding="utf-8", newline="\n") as f:
                f.write("name = inplace\ntitle = INPLACE\nin_place_of = %s\nseconds = 8\npoints = 1000\n" % gm)
        else:
            with open(os.path.join(md, "1_place.mode"), "w", encoding="utf-8", newline="\n") as f:
                f.write("name = place\ntitle = PLACE\nseconds = 6\npoints = 1000\n")
            with open(os.path.join(md, "1_place" + B.SUFFIX), "w", encoding="utf-8", newline="\n") as f:
                json.dump(program(port, gm), f, indent=1)
        _modes, problems = M.check(md, port)
        res[kind] = problems
        if not problems:
            M.build_cfg(md, port, vm)
    return res


def main(label, out):
    port = json.load(open(os.path.join(HERE, "ports", label + ".json"), encoding="utf-8"))
    gm = target(port)
    if not gm:
        print("%s: none of its modes can be replaced" % label)
        return 1
    bad = {k: p for k, p in write(port, out, gm).items() if p}
    for k, p in bad.items():
        print("%s: %s" % (k, "\n".join(p)))
    if bad:
        return 1
    ids = port["switch_ids"]
    starts = [ids[k] for k in STARTERS.get(gm, []) if k in ids]
    pf = next(n for n in port["switches"] if re.search(r"target|lane|orbit|ramp|spinner|standup", n, re.I)
              and not re.search(r"trough|shooter|drain|outlane|launch|tilt", n, re.I))
    print("TARGET=%s PF=%d PLAYED='%s'" % (gm, ids[pf], " ".join(map(str, starts))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
