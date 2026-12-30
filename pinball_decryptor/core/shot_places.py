"""PAD-2574: which lights are a shot's on the Modes tab's playfield, and which flipper makes it, on every platform but Spike 2.

A shot there is a switch. Its lights are the lamps ``tools/mode_ties`` ties it to (PAD-2493, and the title's own
``shot_lamp`` lines), at the places its places file has for them, or the game's port. A shot with no light
placed is shown where its switch is. Those switches, the flippers and some games' lights are in ``tools/mode_ties/places``, one
file a game (``mkplaces.py``), read from the game's own files, its manual or a VPX table. A game none of those place anything
for (Pulp Fiction, WWE, Transformers The Pin, most Spooky and Jersey Jack games) keeps the list: nothing is guessed.
"""
import functools
import importlib.util
import json
import os
import re

TIES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "mode_ties")

#: In the cabinet, or nothing a ball meets: never on the playfield
_OFF_FIELD = re.compile(r"button|coin|tilt|start|door|launch|action|service|volume|interlock|unused|not_used|power|cabinet"
                        r"|knocker|trough|jam$|always_closed|_eos(?:_|$)|^eos[lr]$|eos(?:back|front|[lr])$|^flipper(?:lw|mw|up)[lr]$|^(?:menu|credit)\d$|^dollar$"
                        r"|flipper_(?:lo|hi)|_home$|^switch_?\d+$|^cswitch\d*$|^(?:enter|exit|up|down|menu|select|back|plus|minus)$",
                        re.I)
#: On the playfield, and no flipper aims at them: the ball rolls or bounces there by itself
_NOT_AIMED = re.compile(r"return_?lane|out_?lane|in_?lane|sling|drain|shooter|outhole|plunger"
                        r"|autolaunch|under_flipper|_return$|return_[lr]$", re.I)
#: On a playfield of its own above the main one, which the bottom flippers don't reach
_UPPER_FIELD = re.compile(r"(?:^|_)(?:upf|up_?pf|upper_?pf|mini_?pf|upper_playfield)(?:_|$)", re.I)


@functools.lru_cache(None)
def _ties():
    spec = importlib.util.spec_from_file_location("pad_mode_ties_places", os.path.join(TIES_DIR, "ties.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@functools.lru_cache(None)
def places(game):
    """``places/<game>.json``, {} for a game with none."""
    try:
        with open(os.path.join(TIES_DIR, "places", "%s.json" % (game or "-")), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def route_name(shot):
    """core/shotpath.js's routeName: "Left ramp" -> left_ramp."""
    return re.sub(r"[^a-z0-9]+", "_", str(shot or "").lower()).strip("_")


def aim(game):
    """What the ball's path is drawn from: ``{"flippers": {side: [x, y] of its raised tip}, "low": the y below which no
    flipper shoots, "from": {shot: side}}``. {} where the flippers are not known."""
    data = places(game)
    bats = data.get("flippers") or {}
    if not ("left" in bats and "right" in bats):
        return {}
    low = min(bats[s]["pivot"][1] for s in ("left", "right")) - 0.13 * data["size"][1]
    return {"flippers": {s: list(b["up"]) for s, b in bats.items()}, "low": round(low, 1), "from": dict(data.get("aim") or {})}


def field(port, own=""):
    """The playfield of the game *port* is for: ``{"w", "h", "inserts": [{"name", "x", "y", "mono", "own", "shots"}], "aim",
    "placed": how many shots have a place}``. An insert with ``"sw": True`` is a switch's place, for a shot no placed light
    marks. *own*: title.cfg's ``shot_lamp`` lines. PAD-2679: ``switches`` = the place of each switch that has one, and
    ``ways`` = ``{shot: [[x, y], ...]}``, the title's own ball routes from the flipper to a shot, where PAD has them."""
    port = port or {}
    token = _ties().token
    data = places(port.get("game"))
    w, h = data.get("size") or (300, 600)
    names = {token(s).lower(): s for s in port.get("switches") or () if isinstance(s, str)}
    shots = {}                                      # lamp -> the shots it marks
    for sw, lamps in _ties().load(port, own).items():
        for lamp in lamps:
            shots.setdefault(token(lamp).lower(), []).append(names.get(sw, sw))
    # a places file's own lamps win: a port's lamp_xy may be stretched to 300 x 600, off the flippers and switches here
    lamps = {token(n).lower(): n for n in port.get("lamps") or ()}
    xy = {lamps[token(n).lower()]: p for n, p in (data.get("lamps") or {}).items() if token(n).lower() in lamps} \
        or port.get("lamp_xy") or {}
    inserts = [{"name": n, "x": p[0], "y": p[1], "mono": False, "own": "", "shots": sorted(shots.get(token(n).lower(), ()))}
               for n, at in sorted(xy.items()) for p in (at if isinstance(at[0], (list, tuple)) else [at])]
    lit = {s for i in inserts for s in i["shots"]}
    for sw, p in (data.get("switches") or {}).items():
        name = names.get(token(sw).lower())
        if name and name not in lit and not _OFF_FIELD.search(name) and 0 < p[0] < w and 0 < p[1] < h:
            inserts.append({"name": name, "x": p[0], "y": p[1], "mono": False, "own": "", "shots": [name], "sw": True})
            lit.add(name)
    to = aim(port.get("game"))
    for s in lit if to else ():
        if route_name(s) not in to["from"] and (_NOT_AIMED.search(s) or _UPPER_FIELD.search(s)):
            to["from"][route_name(s)] = ""
    def named(what):
        return {names[token(n).lower()]: v for n, v in (data.get(what) or {}).items() if token(n).lower() in names}
    return {"w": w, "h": h, "inserts": inserts, "aim": to, "placed": len(lit), "switches": named("switches"), "ways": named("ways")}


def why(got):
    """The line under the picture, saying what is on it."""
    lamps = any(not i.get("sw") for i in got["inserts"])
    marks = any(i.get("sw") for i in got["inserts"])
    if lamps and marks:
        return "The game's lights at their places. A shot with no light is marked where its switch is."
    if lamps:
        return "The game's lights at their places."
    if marks:
        return "PAD doesn't know where this game's lights sit, so each shot is marked where its switch is."
    return ""


def why_lights(got):
    """The same line for the Light shows page, which draws the lights alone."""
    if any(not i.get("sw") for i in got["inserts"]):
        return "The game's lights at their places."
    return "PAD doesn't know where this game's lights sit, so the outline shows none."


def placed(port, own=""):
    """Whether picking a shot of this game lights anything on its playfield."""
    return bool(port) and field(port, own)["placed"] > 0


#: Where each platform's ports are, under tools/
_PORTS = {"jjp": [("jjp_emu", "modes", "ports")], "pb": [("pb_modes", "ports")], "spooky": [("spooky_emu", "modes", "ports")],
          "bof": [("bof_emu", "modes", "ports")], "ap": [("proc_modes", "ports")],
          "dp": [("proc_modes", "ports"), ("dp_emu", "modes", "ports")], "cgc": [("cgc_emu", "modes", "ports")],
          "pedretti": [("pedretti_emu", "modes", "ports")], "spike1": [("padvm", "s1", "ports")]}


def ports(platform):
    """Every port of *platform*, a key of ``_PORTS``. American Pinball's and Dutch Pinball's share a folder."""
    for parts in _PORTS.get(platform, ()):
        folder = os.path.join(os.path.dirname(TIES_DIR), *parts)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if name.endswith(".json"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    port = json.load(f)
                if parts[0] != "proc_modes" or port.get("maker") == platform:
                    yield port


def offered(mfr):
    """Whether a shot picked in this maker's modes shows on the playfield, for at least one of its games."""
    key = getattr(mfr, "key", "")
    # parity: dispatch, Spike 2 and Spike 3 have playfield data of their own, and older Sterns have no modes
    if key == "stern":
        era = getattr(mfr, "_era", "")
        if era in ("spike2", "spike3"):
            return True
        key = era
    return any(placed(port) for port in ports(key))
