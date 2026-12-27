#!/usr/bin/env python3
"""PAD-2574: where a game's flippers and switches are on the picture the Modes tab draws, one JSON a game in places/.

    python mkplaces.py bof                              every Barrels of Fun title, from tools/bof_emu/profiles
    python mkplaces.py spooky                           Halloween and Ultraman, from tools/spooky_emu/spktitles.py
    python mkplaces.py pb                               the Pinball Brothers titles, from HAND below
    python mkplaces.py jjp <game> <devices.json>        a running game's device dump (tools/jjp_emu/jjpdevices.py)
    python mkplaces.py spike3 <game> <tables dir>       what tools/spike3_emu/s3pf.py wrote for the card

{"from": where it was read, "size": [w, h] of the picture, "flippers": {side: {"pivot", "tip", "up"}}, "switches":
{name: [x, y]}, "aim": {shot: the flipper that makes it, "" when no flipper the app knows does}}. The size is the one the
port's lamps are placed on (300 x 600 for JJP and PB, the drawing's own for Spike 3). core/shot_places.py reads them.
Lamps are not here: the port places those. A Spike 2 title's flippers are in its route file (tools/spike2_emu/routes).
"""
import collections
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
OUT = os.path.join(HERE, "places")
sys.path.insert(0, os.path.join(TOOLS, "spike2_emu"))
import ballpath  # noqa: E402

JJP_IN, JJP_SIZE = (20.1, 46.0), (300, 600)         # jjpport.py's PLAYFIELD_IN and its lamps' picture

#: Bats nobody's files place: {game: (where from, {side: pivot}, bat length in the picture's pixels)}
HAND = {
    "alien": ("set by hand from its GI_*_FLIPPER lights", {"left": (104, 503), "right": (201, 503)}, 31),
    "queen": ("set by hand from the last lights of its inlane guides", {"left": (86, 552), "right": (182, 552)}, 31),
    "abba": ("set by hand from the last lights of its inlane guides", {"left": (140, 513), "right": (217, 513)}, 26),
    "predator": ("set by hand from the last lights of its inlane guides", {"left": (83, 371), "right": (149, 371)}, 21),
    # their end-of-stroke switches are placed, which sit at the bat's side and not on its pivot
    "bonjovi": ("flippers set by hand from their EOS switches", {"left": (92, 576), "right": (189, 576)}, 31),
    "dune": ("flippers set by hand from their EOS switches", {"left": (94, 584), "right": (191, 584)}, 31),
    "labyrinth": ("flippers set by hand from their EOS switches", {"left": (75, 496), "right": (171, 496)}, 31),
    "winchester": ("flippers set by hand from their EOS switches", {"left": (96, 575), "right": (193, 575)}, 31),
}
#: Guns N' Roses' two bats as its playfield photo shows them, in the photo's pixels (its coils are only near them)
GNR_PHOTO = {"left": ((106, 647.5), (141.5, 672)), "right": ((222, 647.5), (184, 672))}
#: the shots of a playfield of its own, by the flipper there
AC_DC = {"low_pf_l_loop": "lower_right", "low_pf_left_tgt": "lower_right",
         "low_pf_right_tgt": "lower_left", "low_pf_r_loop": "lower_left", "low_pf_captive_ball_opto": "lower_left"}
#: Halloween's and Ultraman's middle playfield has flippers of its own, whose bats nothing places
MIDDLE = {n: "" for n in ("balcony_drop", "middle_drop_target", "middle_left_target", "middle_right_target",
                          "upper_drop_target", "upperscoop")}


def bat(side, pivot, length, tip=None):
    """One flipper from its pivot: a usual bat's angles, or the tip the picture shows."""
    sx = 1 if side.endswith("left") else -1
    low = side in ("left", "right") or side.startswith("lower")
    pivot = [round(float(v), 1) for v in pivot]
    tip = [round(float(v), 1) for v in tip] if tip else ballpath.turned(
        pivot, [pivot[0] + sx * length, pivot[1]], sx * (ballpath.LOWER_REST if low else ballpath.UPPER_REST))
    return {"pivot": pivot, "tip": tip,
            "up": ballpath.turned(pivot, tip, -sx * (ballpath.LOWER_SWING if low else ballpath.UPPER_SWING))}


def write(game, came, size, flippers, switches=None, aim=None):
    os.makedirs(OUT, exist_ok=True)
    data = collections.OrderedDict([("from", came), ("size", list(size)), ("flippers", flippers)])
    if switches:
        data["switches"] = collections.OrderedDict(sorted(switches.items()))
    if aim:
        data["aim"] = collections.OrderedDict(sorted(aim.items()))
    text = json.dumps(data, indent=1)
    text = re.sub(r"\[\s+([-\d.]+),\s+([-\d.]+)\s+\]", r"[\1, \2]", text)
    with open(os.path.join(OUT, game + ".json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
    print("%s: flippers %s, %d switches, %d aimed" % (game, " ".join(flippers), len(switches or ()), len(aim or ())))


def by_hand(game):
    came, pivots, length = HAND[game]
    return came, {s: bat(s, p, length) for s, p in pivots.items()}


def bof():
    for path in sorted(glob.glob(os.path.join(TOOLS, "bof_emu", "profiles", "*.json"))):
        game = os.path.basename(path)[:-5]
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["switches"]
        came, flippers = by_hand(game)
        write(game, "tools/bof_emu/profiles/%s.json (the game's own switch places); %s" % (game, came), (310, 670), flippers,
              {r["const"].lower(): [r["x"], r["y"]] for r in rows if r.get("x") and r.get("y") and r["x"] > 0})


def spooky():
    sys.path.insert(0, os.path.join(TOOLS, "spooky_emu"))
    import spktitles as T
    flippers = {}
    for side, (x0, y0, x1, y1, _w) in zip(("left", "right"), T.PINOTAUR_SKETCH):
        flippers[side] = bat(side, (x0, y0), 0, (x1, y1))
    for game in ("halloween_78", "ultraman"):
        path = sorted(glob.glob(os.path.join(TOOLS, "spooky_emu", "modes", "ports", game + "-*.json")))[-1]
        with open(path, encoding="utf-8") as f:
            ids = json.load(f)["switch_ids"]
        at = {n: T.PINOTAUR_SPOTS[i][1:3] for n, i in ids.items() if i in T.PINOTAUR_SPOTS}
        write(game, "tools/spooky_emu/spktitles.py: " + T.PINOTAUR_SPOTS_FROM, T.PINOTAUR_SPOTS_SIZE, flippers, at, MIDDLE)


def pb():
    for game in ("queen", "abba", "alien", "predator"):
        came, flippers = by_hand(game)
        write(game, came, JJP_SIZE, flippers)


def jjp(game, dump):
    with open(dump, encoding="utf-8") as f:
        d = json.load(f)
    cal = d["calibration"]
    if cal["x"]["inliers"] < 4:      # two matches fix nothing (Guns N' Roses): its photo is the whole playfield, 338 wide
        cal = {k: {"offset": 0.0, "scale": 338 / 20.25} for k in "xy"}

    def at(x, y):                    # the photo's pixels -> inches -> the lamps' picture
        return [round((v - cal[k]["offset"]) / cal[k]["scale"] / JJP_IN[i] * JJP_SIZE[i], 1)
                for i, (k, v) in enumerate((("x", x), ("y", y)))]
    aim = {}
    route = os.path.join(TOOLS, "jjp_emu", "routes", game + ".json")
    if os.path.isfile(route):
        with open(route, encoding="utf-8") as f:
            r = json.load(f)
        bats = {s: (b["pivot"], b["tip"], b["up"]) for s, b in r["flippers"].items()}
        for one in r["routes"].values():
            for step in one["path"]:
                name = step.get("at") if isinstance(step, dict) else step
                if isinstance(name, str) and re.match(r"d?switch_", name) and one.get("from") in bats:
                    aim.setdefault(name, one["from"])
        came = "tools/jjp_emu/routes/%s.json; switches from the running game" % game
    else:
        bats = {s: (p, t, bat(s, p, 0, t)["up"]) for s, (p, t) in GNR_PHOTO.items()}
        came = "the playfield photo in the game; switches from the running game"
    write(game, came, JJP_SIZE, {s: dict(zip(("pivot", "tip", "up"), (at(*p) for p in b))) for s, b in bats.items()},
          {r["symbol"]: [int(round(v)) for v in at(r["x"], r["y"])] for r in d["switches"] if r.get("x") and r.get("y")}, aim)


def spike3(game, tables):
    coils, size = collections.defaultdict(list), None
    with open(os.path.join(tables, "device_xy.txt"), encoding="utf-8") as f:
        for line in f:
            m = re.match(r"# playfield image: .*\((\d+)x(\d+)\)", line)
            if m:
                size = int(m.group(1)), int(m.group(2))
            m = re.match(r"coil\s+(.*?FLIP.*?)\s{2,}(\d+)\s+(\d+)", line)
            if m:
                name = m.group(1)
                side = ballpath.flipper_side(name)
                if side and name.startswith("LOW PF"):          # AC/DC's lower playfield has a pair of its own
                    side = "lower_" + side
                if side:
                    coils[side].append((int(m.group(2)), int(m.group(3))))
    pic = next((p for p in (os.path.join(tables, n) for n in ("playfield.png", "picnic_pf.png")) if os.path.isfile(p)), None)
    img = None
    if pic:
        from PIL import Image
        img = Image.open(pic)
        size = img.size
    ppi = size[0] / 20.25
    flippers, fitted = {}, []
    for side, at in sorted(coils.items()):
        p = [sum(v) / len(at) for v in zip(*at)]
        flippers[side], ok = ballpath.bat_at(side.replace("lower_", ""), p, ppi, img)
        fitted += [side] if ok else []
    write(game, "the card's device records (tools/spike3_emu/s3pf.py)%s" % (
        "; measured on its drawing: " + ", ".join(fitted) if fitted else ""), size, flippers, None,
        AC_DC if game == "ac_dc_remastered" else None)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("bof", "spooky", "pb", "jjp", "spike3"):
        sys.exit(__doc__)
    globals()[a[0]](*a[1:])
