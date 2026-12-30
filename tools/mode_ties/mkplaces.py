#!/usr/bin/env python3
"""PAD-2574: where a game's flippers and switches are on the picture the Modes tab draws, one JSON a game in places/.

    python mkplaces.py bof                              every Barrels of Fun title, from tools/bof_emu/profiles
    python mkplaces.py spooky                           Halloween and Ultraman, from tools/spooky_emu/spktitles.py
    python mkplaces.py pb                               the Pinball Brothers titles, from HAND below
    python mkplaces.py jjp <game> <devices.json>        a running game's device dump (tools/jjp_emu/jjpdevices.py)
    python mkplaces.py ways <game>                      its ball routes (tools/jjp_emu/routes) into the file jjp made
    python mkplaces.py spike3 <game> <tables dir>       what tools/spike3_emu/s3pf.py wrote for the card
    python mkplaces.py proc <game> <file>               American Pinball / Dutch Pinball: the yaml or .layout out of the package
    python mkplaces.py alice <lamp rows>                Alice's Adventures in Wonderland: "address name [ten numbers]" a line
    python mkplaces.py wpc <game> <wpc-emu db .js>      Chicago Gaming's AFM, CC and MM: wpc-emu's lamp places
    python mkplaces.py drawing <game>                   MB and TOTAN: drawings.py
    python mkplaces.py funhouse <PinMAME fh.c>          Funhouse 2.0: its fh_lampPos
    python mkplaces.py vpx <port label> <table.vpx> [<card>]   Spike 1: a VPX table's switches, and its lights by the card's boards

{"from": where it was read, "size": [w, h] of the picture, "flippers": {side: {"pivot", "tip", "up"}}, "switches":
{name: [x, y]}, "lamps": {name: [x, y], or a list of them for a lamp with several bulbs}, "aim": {shot: the flipper that makes it, "" when no flipper the app knows does},
"ways": {switch: the ball's way to it from the flipper, [[x, y], ...]}}. The size is the one the
port's lamps are placed on (300 x 600 for JJP and PB, the drawing's own for Spike 3). core/shot_places.py reads them.
Lamps are here only where the port has no places for them, or has them stretched to 300 x 600 (PAD-2369); the rest of the ports
place their own. A Spike 2 title's flippers are in its route file (tools/spike2_emu/routes).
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


def write(game, came, size, flippers, switches=None, aim=None, lamps=None):
    os.makedirs(OUT, exist_ok=True)
    data = collections.OrderedDict([("from", came), ("size", list(size)), ("flippers", flippers)])
    if switches:
        data["switches"] = collections.OrderedDict(sorted(switches.items()))
    if lamps:
        data["lamps"] = collections.OrderedDict(sorted(lamps.items()))
    if aim:
        data["aim"] = collections.OrderedDict(sorted(aim.items()))
    save(game, data)
    print("%s: flippers %s, %d switches, %d lamps, %d aimed" % (
        game, " ".join(flippers), len(switches or ()), len(lamps or ()), len(aim or ())))


def save(game, data):
    text = json.dumps(data, indent=1)
    text = re.sub(r"\[\s+([-\d.]+),\s+([-\d.]+)\s+\]", r"[\1, \2]", text)
    text = re.sub(r"\[\s+(\[[^\[\]]+\](?:,\s+\[[^\[\]]+\])+)\s+\]", lambda m: "[%s]" % re.sub(r"\s+", " ", m.group(1)), text)
    with open(os.path.join(OUT, game + ".json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")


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


def ways(game):
    """PAD-2679: puts ``"ways": {switch: [[x, y], ...]}`` into the places file: the way a ball rolls from the flipper to a switch, out of the title's ball
    routes (tools/jjp_emu/routes), in that file's pixels: both files have the same flippers, which say how the one
    picture lies on the other. A switch on several routes gets the one that meets the fewest others first."""
    with open(os.path.join(TOOLS, "jjp_emu", "routes", game + ".json"), encoding="utf-8") as f:
        r = json.load(f)
    with open(os.path.join(OUT, game + ".json"), encoding="utf-8") as f:
        data = json.load(f)
    both = [(r["flippers"][s][k], b[k]) for s, b in data["flippers"].items() for k in ("pivot", "tip", "up")]
    fit = []
    for i in (0, 1):
        mx, my = (sum(p[j][i] for p in both) / len(both) for j in (0, 1))
        k = sum((a[i] - mx) * (b[i] - my) for a, b in both) / sum((a[i] - mx) ** 2 for a, _b in both)
        fit.append((k, my - k * mx))
    if max(abs(a[i] * fit[i][0] + fit[i][1] - b[i]) for a, b in both for i in (0, 1)) > 1.0:
        raise SystemExit("%s: the route file and the places file have different flippers" % game)
    sws, out = data["switches"], {}
    for one in r["routes"].values():
        if one.get("from") not in data["flippers"]:
            continue
        line, met = [tuple(data["flippers"][one["from"]]["up"])], 0
        for step in one["path"]:
            at = step.get("at") if isinstance(step, dict) else step
            if isinstance(at, str):
                name = at.lstrip("~")
                if name not in sws:
                    break                                   # a place of its own: the ball is on its way back
                line.append(tuple(sws[name]))
                if not at.startswith("~") and (name not in out or met < out[name][0]):
                    out[name] = met, list(line)
                met += 1
            else:
                line.append(tuple(at[i] * fit[i][0] + fit[i][1] for i in (0, 1)))
    data["ways"] = {n: [[round(x, 1), round(y, 1)] for x, y, _k in ballpath.smooth(line, 14.0)]
                    for n, (_m, line) in sorted(out.items())}
    save(game, data)
    print("%s: %d ways" % (game, len(data["ways"])))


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
    if os.path.isfile(route):
        ways(game)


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


def port_of(folder, label):
    """The port *label* (newest of its versions when there are several) under tools/*folder*."""
    path = sorted(glob.glob(os.path.join(TOOLS, folder, "ports", label + "*.json")))[-1]
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def scaled(at, size, wide=300):
    """(name -> place) and the size in a picture *wide* across, everything off the picture dropped."""
    k = wide / float(size[0])

    def one(p):
        return [round(p[0] * k, 1), round(p[1] * k, 1)]
    got = {}
    for n, p in at.items():
        spots = [one(q) for q in (p if isinstance(p, list) else [p]) if 0 < q[0] < size[0] and 0 < q[1] < size[1]]
        if spots:
            got[n] = spots if len(spots) > 1 else spots[0]
    return got, (wide, int(round(size[1] * k)))


def bats(pivots, length, size):
    """Hand-set bats, scaled the same way."""
    at, _ = scaled({s: tuple(p) for s, p in pivots.items()}, size)
    return {s: bat(s, p, length * 300.0 / size[0]) for s, p in at.items()}


def by_number(ids, at):
    return {n: at[i] for n, i in ids.items() if i in at}


def proc(game, path):
    import drawings
    sys.path.insert(0, os.path.join(TOOLS, "proc_modes"))
    import lampplaces
    port = port_of("proc_modes", game)
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read().replace("\t", "    ")
    import yaml
    doc = yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))

    def read(want, *parts):          # a lamp and a switch may share a name, so each kind is read from its own part
        one = {k: doc[k] for k in parts if doc.get(k)}
        lampplaces.LAMP_SECTIONS = parts
        got = lampplaces.places_in(os.path.basename(path), yaml.safe_dump(one))[0]
        names = {n.lower(): n for n in want}
        return {names[n.lower()]: tuple(p) for n, p in got.items() if n.lower() in names}
    size, bat_at, off = drawings.PROC[game]
    lamps = read(port["lamps"], "APLEDs", "PRLEDs", "PRLamps", "PRMatrixLamps", "lamp_locations")
    switches = {n: (x + off[0], y + off[1])
                for n, (x, y) in read(port["switches"], "PRSwitches", "APSwitches", "button_locations").items()}
    flippers = {}
    for side, (pivot, tip) in bat_at.items():
        k = 300.0 / size[0]
        flippers[side] = bat(side, [v * k for v in pivot], 62 * k, tip and [v * k for v in tip])
    lamps, wide = scaled(lamps, size)
    write(game, "%s in the game's package; flippers %s" % (
        os.path.basename(path).split("~")[-1], "on its playfield picture" if game != "big_lebowski" else "set by hand"),
        wide, flippers, scaled(switches, size)[0], None, lamps)


def alice(rows):
    import drawings
    port = port_of("dp_emu/modes", "AAIW")
    names = {re.sub(r"[^a-z0-9]+", "_", n.lower()).strip("_"): n for n in port["lamps"]}
    lamps = {}
    with open(rows, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"\S+ (.+?) \[(.*)\]", line)
            name = m and names.get(re.sub(r"[^a-z0-9]+", "_", m.group(1).lower()).strip("_"))
            if name:
                v = [int(x) if x.strip().lstrip("-").isdigit() else 0 for x in m.group(2).split(",")]
                down, across = (v[4], v[5]) if v[4] > 100 else (v[2], v[3])
                if (down, across) != (1854, 513):           # where the program puts a light it never places
                    lamps[name] = (across, down)
    lamps, size = scaled(lamps, drawings.ALICE_SIZE)
    # each lock has a light on both sides of the playfield, and the plunger makes the skill shots: no path is drawn to those
    aim = {n: "" for n in ("lock_1_opto", "lock_2_opto", "lock_3_opto", "skill_shot_opto", "skill_shot_rollover_insert")}
    write("AAIW", "the lamp table in the game's program; flippers set by hand", size,
          bats(*drawings.ALICE_BATS, drawings.ALICE_SIZE), None, aim, lamps)


def line(pairs):
    """v -> a * v + b through (from, to) pairs, by least squares."""
    n = float(len(pairs))
    mx, my = sum(p[0] for p in pairs) / n, sum(p[1] for p in pairs) / n
    a = sum((x - mx) * (y - my) for x, y in pairs) / sum((x - mx) ** 2 for x, _y in pairs)
    return lambda v: a * v + my - a * mx


def wpc(game, js):
    import drawings
    with open(js, encoding="utf-8") as f:
        text = f.read()
    at = {}
    for i, row in enumerate(re.findall(r"\[(\{.*?\})\]", text[text.index("lamps:"):], re.S)[:64]):
        spots = [(int(x), int(y)) for x, y in re.findall(r"x:\s*(\d+),\s*y:\s*(\d+)", row)]
        if any(any(p) for p in spots):
            at[(i // 8 + 1) * 10 + i % 8 + 1] = [p for p in spots if any(p)]
    if game.startswith("CC"):       # Left Return Quick Draw is 150 above its right twin there: a slip, so it gets no place
        at.pop(46, None)
    port = port_of("cgc_emu/modes", game)
    came, switches = "wpc-emu's %s (MIT); flippers set by hand" % os.path.basename(js), {}
    if game == "MM":
        fx, fy = (line([(p[k], at[i][0][k]) for i, p in drawings.MM_LAMPS.items()]) for k in (0, 1))
        switches = {i: (fx(x), fy(y)) for i, (x, y) in drawings.MM_SWITCHES.items()}
        came += "; switches off the Switch Locations drawing in its manual, read by eye"
    lamps, size = scaled(by_number(port["lamp_ids"], at), (200, 400))
    write(game, came, size, bats(*drawings.WPC_BATS, (200, 400)),
          scaled(by_number(port["switch_ids"], switches), (200, 400))[0], None, lamps)


def drawing(game):
    import drawings
    d = getattr(drawings, game)
    port = port_of("cgc_emu/modes" if game == "MB" else "pedretti_emu/modes", game)

    def on(kind, p):
        x0, y0, w = d[kind][0]
        return ((p[0] - x0) * 300.0 / w, (p[1] - y0) * 300.0 / w)
    got = {kind: scaled(by_number(port[ids], {
        i: [on(kind, q) for q in p] if isinstance(p, list) else on(kind, p) for i, p in d[kind][1].items()}), d["size"])[0]
        for kind, ids in (("lamps", "lamp_ids"), ("switches", "switch_ids"))}
    kind, drawn = d["flippers"]
    write(game, d["from"], d["size"], {s: bat(s, on(kind, p), 0, on(kind, t)) for s, (p, t) in drawn.items()},
          got["switches"], None, got["lamps"])


def funhouse(source):
    import drawings
    with open(source, encoding="utf-8", errors="replace") as f:
        text = f.read()
    body = re.sub(r"/\*.*?\*/|//[^\n]*", "", text[text.index("fh_lampPos"):], flags=re.S)
    body = body[body.index("{", body.index("=")):body.index("};")]
    port, at, i = port_of("pedretti_emu/modes", "FH2"), {}, 0
    for n, spots in re.findall(r"\{\s*(\d+)\s*,\s*\{((?:\s*\{[^{}]*\}\s*,?)+)\}", body):
        cells = re.findall(r"\{\s*(\d+)\s*,\s*(\d+)", spots)[:int(n)]
        at[i] = [(int(c) - 0.5, (int(r) - 0.5) * 29 * 2 / 39.0) for r, c in cells]
        i += 1
    size, (pivots, length) = (29, 58), drawings.FH_BATS
    lamps, wide = scaled(by_number(port["lamp_ids"], at), size)
    write("FH2", "FunHouse's fh_lampPos in PinMAME; flippers set by hand", wide,
          bats({s: (x - 0.5, (y - 0.5) * 29 * 2 / 39.0) for s, (x, y) in pivots.items()}, length, size), None, None, lamps)


def table(path):
    """{part's name in lower case: (kind, (x, y), its other records)} of a VPX table, and the table's size."""
    import struct

    import olefile
    sys.path.insert(0, os.path.join(TOOLS, "spike2_emu", "vpx"))
    import vpxfile
    with olefile.OleFileIO(path) as o:
        raw = o.openstream("GameStg/GameData").read()
        size = [struct.unpack("<f", raw[i + 4:i + 8])[0] for i in (raw.find(b"RGHT"), raw.find(b"BOTM"))]
        items = {}
        for e in o.listdir():
            if e[0] != "GameStg" or not e[1].startswith("GameItem"):
                continue
            d = o.openstream(e).read()
            kind = struct.unpack("<I", d[:4])[0]
            if not (kind <= 12 or 19 <= kind <= 24):
                continue
            rows, drag = {}, []
            try:
                for rec in vpxfile.item_records(d):
                    tag = rec[0].decode("latin1") if isinstance(rec[0], bytes) else rec[0]
                    p = d[rec[1][0]:rec[1][1]] if isinstance(rec[1], tuple) else rec[1]
                    if tag == "VCEN":
                        drag.append(struct.unpack("<ff", p[:8]))
                    rows.setdefault(tag, p)
            except (ValueError, IndexError, struct.error):
                pass
            if not rows.get("NAME"):
                continue
            c = rows.get("VCEN") or rows.get("VPOS")
            at = struct.unpack("<ff", c[:8]) if c else (
                tuple(sum(v) / len(drag) for v in zip(*drag)) if drag else None)
            items[rows["NAME"][4:].decode("utf-16le", "replace").lower()] = (kind, at, rows)
    return items, size


def board_lights(card, port):
    """{lamp: its LED's number in a Spike 1 card's own light table}."""
    sys.path[:0] = [os.path.dirname(TOOLS), os.path.join(TOOLS, "spike1_emu")]
    import s1elf
    from pinball_decryptor.plugins.stern import spike1
    from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions
    elf = s1elf._Elf(spike1.read_game_elf(card, spike1_linux_partitions(card)))
    return {name: elf.read_u16(elf.read_u32(elf.syms["light_table_data"] + 8 * i)) for name, i in port["lamp_ids"].items()}


def kiss_name(s):
    """The port's name for a light as KISS's table notes name it: K(I)SS -> left_4_bank_target_2_lp."""
    m = re.match(r"^(BONUS )?([A-Z]*)\(([A-Z])\)([A-Z]*)$", s)
    if m:
        word, i, letter = m.group(2) + m.group(3) + m.group(4), len(m.group(2)), m.group(3).lower()
        if m.group(1):
            return "bonus_%s_%s_lp" % (word.lower(), "s2" if (word, i) == ("KISS", 3) else letter)
        if word == "DEMON":
            return "demon_%s_lp" % letter
        return "%s_4_bank_target_%d_lp" % ({"KISS": "left", "STAR": "center", "ARMY": "right"}[word], i + 1)
    s = {"ROCK AGAIN": "SHOOT AGAIN", "LIGHT LOCK (LEFT)": "DEMON TARGET LEFT", "LIGHT LOCK (RIGHT)": "DEMON TARGET RIGHT",
         "BACKSTAGE PASS (LEFT)": "BACKSTAGE PASS L", "BACKSTAGE PASS (RIGHT)": "BACKSTAGE PASS R"}.get(s, s)
    s = re.sub(r"^(LEFT|RIGHT|BOTTOM) BUMPER$", r"\1 POP BUMPER", re.sub(r"^L\. ", "LEFT ", re.sub(r"^R\. ", "RIGHT ", s)))
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") + "_lp"


def vpx(label, path, card=""):
    import struct
    port = port_of("padvm/s1", label)
    game = port["game"]
    with open(os.path.join(TOOLS, "spike2_emu", "vpx", game.lower() + ".shadow.json"), encoding="utf-8") as f:
        shadow = json.load(f)
    items, size = table(path)
    ids = {v: n for n, v in port["switch_ids"].items()}
    switches, lamps, flippers = {}, {}, {}
    for part, key in (("switches", "id"), ("saucers", "switch")):
        for obj, m in (shadow.get(part) or {}).items():
            guess = isinstance(m, dict) and str(m.get("note", "")).startswith("GUESS")      # the notes' own word for it
            name = ids.get(m.get(key)) if isinstance(m, dict) and not guess else None
            spot = items.get(obj.lower(), (0, None))[1]
            if name and spot:
                switches.setdefault(name, spot)
    if game == "KISS_LE":        # its table notes number two boards differently from the program, and name every light
        for obj, m in sorted((shadow.get("lamps") or {}).items(), key=lambda v: (len(v[0]), v[0])):
            spot = items.get(obj.lower(), (0, None))[1]
            name = kiss_name(m["name"]) if isinstance(m, dict) and m.get("name") else ""
            if spot and name in port["lamp_ids"]:
                lamps.setdefault(name, spot)
    elif card:
        # The table's li<N> is the manual's LED N, three (one light) on from the program's: only then do the outlanes, the
        # return lanes, both banks and the top lanes sit at their own switches, and its script calls li11 an outlane.
        for name, led in board_lights(card, port).items():
            spot = items.get("li%d" % (led + 3), (0, None))[1] if led else None
            if spot:
                lamps[name] = spot
    k = 300.0 / size[0]
    for name, (kind, at, rows) in items.items():
        side = {"leftflipper": "left", "rightflipper": "right"}.get(name)
        if kind == 1 and side:
            start, end, length = (struct.unpack("<f", rows[t][:4])[0] for t in ("ANGS", "ANGE", "FLPR"))
            pivot = [round(v * k, 1) for v in at]
            tips = [ballpath.turned(pivot, [pivot[0], pivot[1] - length * k], a) for a in (start, end)]
            flippers[side] = {"pivot": pivot, "tip": tips[0], "up": tips[1]}
    lamps, wide = scaled(lamps, size)
    aim = {n: "" for n in port["switches"] if n.startswith("up_")} if game == "GOT_LE" else None     # its upper playfield
    for one in [game] + (["WN"] if game == "can_crusher" else []):         # Whoa Nellie is the same playfield
        write(one, "the VPX table %s%s" % (os.path.basename(path)[:-4], "; its lights by name" if game == "KISS_LE" else "; its lights by the board numbers in the card's program" if card else ""),
              wide, {s: flippers[s] for s in ("left", "right")}, scaled(switches, size)[0], aim, lamps)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("bof", "spooky", "pb", "jjp", "ways", "spike3", "proc", "alice", "wpc", "drawing", "funhouse", "vpx"):
        sys.exit(__doc__)
    globals()[a[0]](*a[1:])
