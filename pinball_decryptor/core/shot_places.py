"""PAD-2574: which lights are a shot's on the Modes tab's playfield, and which flipper makes it, for every maker but Stern.

A shot of these makers is a switch. Its lights are the lamps ``tools/mode_ties`` ties it to (PAD-2493, and the title's own
``shot_lamp`` lines), at the places the game's port has for them. A shot with no light placed is shown where its switch is.
Those switches and the flippers are in ``tools/mode_ties/places``, one file a game (``mkplaces.py``).
"""
import functools
import importlib.util
import json
import os
import re

TIES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "mode_ties")

#: In the cabinet, or nothing a ball meets: never on the playfield
_OFF_FIELD = re.compile(r"button|coin|tilt|start|door|launch|action|service|volume|interlock|unused|not_used|power|cabinet"
                        r"|knocker|trough|jam$|_eos(?:_|$)|flipper_(?:lo|hi)|_home$|^switch_?\d+$|^cswitch\d*$|^(?:enter|exit|up|down|menu|select|back|plus|minus)$",
                        re.I)
#: On the playfield, and no flipper aims at them: the ball rolls or bounces there by itself
_NOT_AIMED = re.compile(r"return_?lane|out_?lane|in_?lane|sling|drain|shooter|outhole|plunger"
                        r"|autolaunch|under_flipper", re.I)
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
    marks. *own*: title.cfg's ``shot_lamp`` lines."""
    port = port or {}
    token = _ties().token
    data = places(port.get("game"))
    w, h = data.get("size") or (300, 600)
    names = {token(s).lower(): s for s in port.get("switches") or () if isinstance(s, str)}
    shots = {}                                      # lamp -> the shots it marks
    for sw, lamps in _ties().load(port, own).items():
        for lamp in lamps:
            shots.setdefault(token(lamp).lower(), []).append(names.get(sw, sw))
    xy = port.get("lamp_xy") or {}
    inserts = [{"name": n, "x": p[0], "y": p[1], "mono": False, "own": "", "shots": sorted(shots.get(token(n).lower(), ()))}
               for n, p in sorted(xy.items())]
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
    return {"w": w, "h": h, "inserts": inserts, "aim": to, "placed": len(lit)}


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


#: Each maker's ports, under tools/
_PORTS = {"jjp": ("jjp_emu", "modes", "ports"), "pb": ("pb_modes", "ports"), "spooky": ("spooky_emu", "modes", "ports"),
          "bof": ("bof_emu", "modes", "ports")}


def offered(mfr):
    """Whether a shot picked in this maker's Blocks modes shows on the playfield, for at least one of its games."""
    key = getattr(mfr, "key", "")
    # parity: Spike 1's modes are forms with no playfield view, and older Sterns have no modes
    if key == "stern":
        return getattr(mfr, "_era", "") in ("spike2", "spike3")
    # parity: CGC, Pedretti, American Pinball and Dutch Pinball modes are forms, so there is no playfield view to pick on
    if key not in _PORTS:
        return False
    folder = os.path.join(os.path.dirname(TIES_DIR), *_PORTS[key])
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        if name.endswith(".json"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                if placed(json.load(f)):
                    return True
    return False
