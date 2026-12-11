"""proof_pb2036.py <port label> <out dir> - PAD-2036's rig proof: one Blocks mode, SHO, that uses each block PAD-2036
gave the PB palette, on the title's own switches (proof_pbmodes_keys.picks). proof_pb2036.sh plays it.

  A while it is not running starts it. Its start runs the ready-made drawn show "Blue beams" and the game's first own
  light show, sets the HUD's gauge to 1 of 5 pips and the panel's number to 1,234,567. Every second the gauge fills
  one more pip. B opens the menu "Prize" (the ball held: the flippers and coils off, the clock stopped); picking from it
  logs the pick and puts pick * 111 on the panel. C opens the menu "Quick" (the flippers still flip) that runs out after
  4 s and picks its default, 2. D runs the mode's own drawn show "Twirl" until the mode ends. A while it runs ends it.

<out dir>/modes the mode folder, <out dir>/vm padmodes.cfg (PADVM_DIR). Prints the switch numbers and the buttons.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mkpbmodes as M  # noqa: E402
import pbblocks as B  # noqa: E402
from proof_pbmodes_keys import picks  # noqa: E402


def n(v):
    return {"k": "num", "v": v}


def log(t):
    return {"op": "log", "text": t}


def program(port):
    gs = sorted(port["game_shows"], key=lambda k: port["game_shows"][k])[0]
    return {
        "vars": [{"name": "g", "reset": "mode"}],
        "menus": [{"name": "Prize", "title": "PICK A PRIZE", "items": ["Points", "Time", "Ball save"], "default": 1,
                   "seconds": 20, "hold": "lane", "color": "#ffb000"},
                  {"name": "Quick", "title": "QUICK PICK", "items": ["Left", "Middle", "Right"], "default": 2,
                   "seconds": 4, "hold": "none", "color": "#00c0ff"}],
        "shows": [{"name": "Twirl", "repeat": 0, "steps": [
            {"fx": "rainbow", "ms": 1500, "a": "#000000", "b": "#000000", "at": "center", "rate": 60, "gi": "keep"},
            {"fx": "spiral_out", "ms": 1200, "a": "#ff00ff", "b": "#200020", "at": "flippers", "rate": 0, "gi": "flash",
             "blend": 300}]}],
        "scripts": [
            {"hat": {"kind": "shot", "shot": "A", "when": "idle"}, "do": [{"op": "start_mode"}]},
            {"hat": {"kind": "shot", "shot": "A", "when": "running"}, "do": [log("SHO ends"), {"op": "end_mode"}]},
            {"hat": {"kind": "mode_start"}, "do": [
                log("SHO: beams, game show %s, gauge, panel" % gs),
                {"op": "show", "show": "beams"}, {"op": "game_show", "name": gs},
                {"op": "set", "var": "g", "value": n(1)},
                {"op": "hud_gauge", "count": 5, "color": "#ff7800", "value": {"k": "var", "name": "g"}},
                {"op": "hud_progress", "value": n(1234567)}]},
            {"hat": {"kind": "every", "seconds": 1}, "do": [
                {"op": "change", "var": "g", "by": n(1)},
                {"op": "hud_gauge", "count": 5, "color": "#ff7800", "value": {"k": "var", "name": "g"}}]},
            {"hat": {"kind": "shot", "shot": "B", "when": "running"}, "do": [{"op": "menu_open", "menu": "Prize"}]},
            {"hat": {"kind": "menu_pick", "menu": "Prize"}, "do": [
                log("SHO picked a prize"),
                {"op": "hud_progress", "value": {"k": "op", "op": "*", "a": {"k": "menu_pick", "menu": "Prize"}, "b": n(111)}}]},
            {"hat": {"kind": "shot", "shot": "C", "when": "running"}, "do": [{"op": "menu_open", "menu": "Quick"}]},
            {"hat": {"kind": "menu_pick", "menu": "Quick"}, "do": [
                {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "menu_pick", "menu": "Quick"}, "b": n(2)},
                 "then": [log("SHO quick pick: the default")], "else": [log("SHO quick pick: another")]}]},
            {"hat": {"kind": "shot", "shot": "D", "when": "running"}, "do": [{"op": "show", "show": "mine", "name": "Twirl"}]},
        ]}


def main(label, out):
    port = json.load(open(os.path.join(HERE, "ports", label + ".json"), encoding="utf-8"))
    (a, b, c, d), _lamps, _skill = picks(port)
    prog = json.loads(json.dumps(program(port)).replace('"shot": "A"', '"shot": "%s"' % a)
                      .replace('"shot": "B"', '"shot": "%s"' % b).replace('"shot": "C"', '"shot": "%s"' % c)
                      .replace('"shot": "D"', '"shot": "%s"' % d))
    md = os.path.join(out, "modes")
    os.makedirs(md, exist_ok=True)
    for f in os.listdir(md):
        os.remove(os.path.join(md, f))
    with open(os.path.join(md, "title.cfg"), "w", encoding="utf-8", newline="\n") as f:
        f.write("game = %s\n" % port["game"])
    with open(os.path.join(md, "1_sho.mode"), "w", encoding="utf-8", newline="\n") as f:
        f.write("name = sho\ntitle = SHO\nshots = %s\nseconds = 60\npoints = 0\ncomplete = 0\ncomplete_points = 0\n" % c)
    with open(os.path.join(md, "1_sho" + B.SUFFIX), "w", encoding="utf-8", newline="\n") as f:
        json.dump(prog, f, indent=1)
    _modes, problems = M.check(md, port)
    if problems:
        print("\n".join(problems))
        return 1
    vm = os.path.join(out, "vm")
    if os.path.isdir(vm):
        for f in os.listdir(vm):
            os.remove(os.path.join(vm, f))
    M.build_cfg(md, port, vm)
    ids = port["switch_ids"]
    left, right, action = B.menu_buttons(port)
    print("SW_A=%d SW_B=%d SW_C=%d SW_D=%d BL=%d BR=%d BA=%d" % (ids[a], ids[b], ids[c], ids[d], left, right, action))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
