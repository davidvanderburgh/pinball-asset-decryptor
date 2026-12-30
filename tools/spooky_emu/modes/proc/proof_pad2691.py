"""PAD-2691: the emulator proof of the drop target block: one mode, DROP, for a title of any maker that has the block.

    python proof_pad2691.py <pb|spooky|bof|ap|jjp> <port label> <out dir> [<group to stand up, * all> [<group to knock down>]]

  A switch starts it. As it starts it stands the first group up; every GAP seconds it goes on: the other group knocked
  down, knocked down again (already there: no coil fires), stood up again, and the mode is over.
Prints PAD= (the rig's folder), START= (its start switch) and a UNIT= line for each coil: up or down | coil |
what its switches read once it has pulled | its switches (numbers where the rig takes numbers).
"""
import importlib
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
GAP = 5
STANDARD = r"(?i)inlane|orbit|sling|spinner|ramp|vuk"


def program(start, up="*", down=""):
    """The blocks of DROP. *start*: a shot, or "" when the mode's own start line does it (JJP)."""
    n = {"k": "var", "name": "n"}

    def num(v):
        return {"k": "num", "v": v}

    def at(k, *do):
        return {"op": "if", "cond": {"k": "cmp", "op": "=", "a": n, "b": num(k)}, "then": list(do), "else": None}

    def drop(what, to):
        return {"op": "drop", "what": what, "to": to}
    later = [at(1, drop(down, "down")), at(2, drop(down, "down")), at(3, drop(down, "up")), at(4, {"op": "end_mode"})] \
        if down else [at(1, {"op": "end_mode"})]
    scripts = [{"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "asks up"}, drop(up, "up")]},
               {"hat": {"kind": "every", "seconds": GAP}, "do": [{"op": "change", "var": "n", "by": num(1)}] + later}]
    if start:
        scripts.insert(0, {"hat": {"kind": "shot", "shot": start, "when": "idle"}, "do": [{"op": "start_mode"}]})
    return {"v": 1, "vars": [{"name": "n", "start": 0, "reset": "mode"}], "scripts": scripts}


def start_shot(port, units):
    """A lane or a ramp of the game that is none of its drop targets."""
    mine = {s for u in units for s in u[2]}
    names = [s for s in port["switches"] if re.search(STANDARD, s) and "flipper" not in s.lower() and s not in mine]
    return sorted(names, key=lambda s: ("inlane" not in s.lower(), s))[0]


def main(maker, label, out, up="*", down=""):
    out = os.path.abspath(out)
    shutil.rmtree(os.path.join(out, "home"), ignore_errors=True)
    for k in ("PB", "SPOOKY", "AP", "BOF", "JJP"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(out, "home")
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from pinball_decryptor.plugins.jjp import block_drops as DR, block_modes as BM
    if maker == "ap":
        from pinball_decryptor.plugins import proc_modes
        cm = proc_modes.maker("ap")
    else:
        cm = importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % maker)
    port = cm.load_port(label)
    units = [("up",) + tuple(u) for u in DR.moves(port, up, "up")[1]]
    units += [("down",) + tuple(u) for u in (DR.moves(port, down, "down")[1] if down else [])]
    if maker == "jjp":
        prog = program("", up, down)
        bad = BM.problems(prog, dict({"kit": "jjp"}, drops=DR.choices(port)))
        if bad:
            return "\n".join(bad)
        pad = os.path.join(out, "modes")
        shutil.rmtree(pad, ignore_errors=True)
        os.makedirs(pad)
        start = start_shot(port, units)
        for name, text in (("drop" + BM.SUFFIX, json.dumps(prog, indent=1)), ("drop.cpp", BM.to_cpp(prog, "DROP", "drop", port=port)),
                           ("drop.mode", "name = DROP\ntitle = DROP\ncode = drop\nstart = %s\nstart_count = 1\nseconds = 60\n" % start)):
            with open(os.path.join(pad, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    else:
        start = start_shot(port, units)
        d = cm.title_dir(label)
        os.makedirs(d, exist_ok=True)
        for f in os.listdir(d):                              # the samples a new folder starts with
            if f.endswith(".mode"):
                os.remove(os.path.join(d, f))
        shots = "shots = %s\n" % start if maker == "pb" else ""
        with open(os.path.join(d, "1_drop.mode"), "w", encoding="utf-8", newline="\n") as f:
            f.write("name = DROP\ntitle = DROP\n%sseconds = 60\npoints = 0\ncomplete = 0\ncomplete_points = 0\n" % shots)
        with open(cm.blocks_path(label, "1_drop.mode"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(program(start, up, down), f, indent=1)
        bad = cm.check(label)[1]
        if bad:
            return "\n".join("PROBLEM %s" % (p,) for p in bad)
        if maker == "pb":
            pad = os.path.join(out, "vm")
            shutil.rmtree(pad, ignore_errors=True)
            os.makedirs(pad)
            cm.stage(label, pad)
            if not os.path.isfile(os.path.join(pad, "padmodes.cfg")):
                cm.mk().build_cfg(cm.title_dir(label), port, pad)
        else:
            shutil.rmtree(os.path.join(out, label), ignore_errors=True)
            pad = cm.stage_try(label, out)
    ids = port.get("switch_ids") or {}
    if isinstance(ids, list):
        ids = dict(zip(port["switches"], ids))
    print("PAD=%s" % pad)
    print("START=%s" % start)
    print("STARTSW=%s" % ids.get(start, start))
    for way, coil, sws, down_is in units:
        print("UNIT=%s|%s|%d|%s" % (way, ids.get(coil, coil), down_is if way == "down" else 1 - down_is,
                                    " ".join(str(ids.get(s, s)) for s in sws)))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
