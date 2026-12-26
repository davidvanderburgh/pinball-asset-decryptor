#!/usr/bin/env python3
"""cgcswitches.py [--rig cgc|cgcpf] <rig folder> - write <rig
folder>/switches.json, the table the switch window (cgcpf.py ->
tools/ap_emu/appf.py) and the picture window's keys (cgcview.py) work from.

The names are the game's own: a WPC remake's from its ROM (names.json,
cgcroms.py), Pulp Fiction's from its program (tools/cgcpf_emu/sw.py).  The
layout, the keys and the balls panel are tools/pb_emu/pbswitches.py's, so
every maker's window has the same keys.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(os.path.dirname(HERE), "pb_emu"))
import cgcboard  # noqa: E402
import cgctitles  # noqa: E402
import pbswitches  # noqa: E402

ALWAYS_CLOSED, DOOR, JAM, SHOOTER, TROUGH = 24, 22, 31, 18, [32, 33, 34, 35]


def tidy(name):
    """The ROM's text as a person would write it: MARTI"A"N TARGET (one
    letter lit out of seven) -> MARTIAN TARGET 6 (A), DROP ##1 -> DROP #1."""
    m = re.match(r'^(\w*)"(\w)"(\w*)(.*)$', name)
    if m:
        name = "%s%s%s%s %d (%s)" % (m[1], m[2], m[3], m[4], len(m[1]) + 1, m[2])
    return name.replace("##", "#").replace("E.O.S.", "EOS").replace("BUT.", "BUTTON")


def wpc_profile(title, names, optos):
    """names.json of one WPC remake, in pbtitles' shape."""
    sws = {str(cgcboard.number(k)): tidy(v)
           for part in ("switches", "flippers") for k, v in names[part].items()}
    sws.pop(str(ALWAYS_CLOSED), None)
    if str(DOOR) in sws:
        sws[str(DOOR)] = "COIN DOOR"            # the window finds it by this name
    cab = {"start": 13, "coin": 101, "launch": 11, "tilt": 14, "exit": 105, "down": 106,
           "up": 107, "enter": 108, "rflip": 112, "lflip": 114, "urflip": 116, "ulflip": 118}
    cab = {k: n for k, n in cab.items() if str(n) in sws}
    return {"title": title, "switches": sws, "optos": sorted(optos),
            "trough_switches": TROUGH, "jam_switch": JAM, "shooter_switch": SHOOTER,
            "cabinet": cab,
            "cabinet_switches": sorted(int(n) for n in sws
                                       if int(n) > 100 or int(n) in (11, 13, 14, 21, DOOR))}


def optos(folder):
    """The rig's balls line: optos=31,32,...;trough=..."""
    with open(os.path.join(folder, "balls")) as f:
        m = re.search(r"optos=([0-9,]*)", f.read())
    return [int(n) for n in m[1].split(",") if n] if m else []


def pf_profile():
    sw = cgcboard.load(os.path.join(os.path.dirname(HERE), "cgcpf_emu", "sw.py"), "pf_sw")
    return {"title": "Pulp Fiction (CGC)",
            "switches": {str(n): s for n, s in enumerate(sw.NAMES) if s},
            "optos": sorted(sw.OPTOS), "trough_switches": list(sw.TROUGH), "jam_switch": 0,
            "shooter_switch": sw.SHOOTER,
            "cabinet": {"start": 64, "coin": 72, "tilt": 66, "ulflip": 68, "urflip": 69,
                        "lflip": 70, "rflip": 71, "exit": 76, "down": 77, "up": 78, "enter": 79},
            "cabinet_switches": list(range(64, 80))}


def table(rig, folder):
    if rig == "cgcpf":
        t = pf_profile()
    else:
        with open(os.path.join(folder, "names.json")) as f:
            names = json.load(f)
        if rig == "pedretti":           # its shim turns the light beams round itself
            t = wpc_profile("Tales of the Arabian Nights", names, [])
            t["cabinet"].pop("launch", None)        # switch 11 is a playfield switch here: a plunger, no button
            t["cabinet_switches"].remove(11)
        else:
            with open(os.path.join(folder, "title")) as f:
                key = f.read().strip()
            t = wpc_profile(cgctitles.TITLES[key]["title"], names, optos(folder))
    out = pbswitches.table(t=t)
    out["coin_door"] = next((s["n"] for s in out["switches"] if s["name"] == "coinDoor"), None)
    return out


def main(argv):
    rig = "cgc"
    if argv[:1] == ["--rig"]:
        rig, argv = argv[1], argv[2:]
    if len(argv) != 1 or rig not in cgcboard.RIGS:
        sys.exit(__doc__)
    out = os.path.join(argv[0], "switches.json")
    with open(out + ".tmp", "w") as f:
        json.dump(table(rig, argv[0]), f, indent=1)
    os.replace(out + ".tmp", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
