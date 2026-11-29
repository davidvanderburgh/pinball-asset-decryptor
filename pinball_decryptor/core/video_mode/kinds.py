"""The game kinds' catalog (PAD-1662, PAD-1663): what the phase picker offers and what the inspector shows.

One entry per kind of phase. The picker lists them by ``group`` with their ``label`` and ``blurb``; the
inspector draws a page from ``settings`` (plain words, a range, a default, a one-line help); ``starter``
makes the things, pictures and phase that drop in already playable, with placeholder art drawn by the
app (``art``: never game content, PAD ships none).

Shape of an entry::

    "chase": {
        "label": "Chase", "group": "Steer and shoot", "blurb": "...",
        "buttons": {"left": "Lane up", "right": "Lane down", "action": "Fire"},
        "settings": [ {"name", "label", "type", "default", "help", (min, max, step, unit, choices, advanced)} ],
        "curve": True,          # the page shows the phase's difficulty curve (ramp)
        "starter": function(ids) -> starter dict (see _Starter.done)
    }

``type`` is one of ``number``, ``int``, ``seconds``, ``choice`` (``choices``: [[value, words]]), ``bool``,
``thing`` (a thing's id), ``value`` (a meter's id), ``button`` (left, right, action), ``points`` (a list of
[x, y], drawn on the stage), ``list`` (a list of small records, ``fields`` names theirs).

``add_phase(doc, kind)`` merges a kind's starter into a document (ids kept unique, its card put last in the
storyboard before the end); ``new_doc(kind, slug, title)`` is a whole mode of one phase. Both return new
documents and never touch the disk; the app draws the starter's ``art`` into the mode's art folder.
"""

import copy

from . import document

W, H = 1360, 768

# ---- the shared look of a starter's placeholder art (drawn by art_placeholder.draw) -------------------
INK = "#e9eae7"
TEAM_FILL = {"player": "#5aa9e6", "enemy": "#f0705f", "enemy_shot": "#f2c14e", "player_shot": "#fff3b0",
             "pickup": "#5ee07a", "health": "#ff8fb1", "scenery": "#9aa0a6"}


def S(name, label, type_, default, help_, **kw):
    d = {"name": name, "label": label, "type": type_, "default": default, "help": help_}
    d.update(kw)
    return d


def CH(*pairs):
    return [list(p) for p in pairs]


SPEED = dict(min=0, max=4000, step=10, unit="px/s")
BTN = CH(("left", "Left flipper"), ("right", "Right flipper"), ("action", "Action button"))
BTN_NONE = BTN + [["none", "None"]]

# ---- the starters -----------------------------------------------------------------------------------
class _Starter:
    """Builds one kind's starter with ids made unique against the document it goes into."""

    def __init__(self, taken):
        self.taken = set(taken)
        self.ids = {}
        self.pictures, self.things, self.values, self.art, self.hud, self.sounds = [], [], [], {}, [], []
        self.files = {}   # other files to make: {relative path: [what, args]} (kinds_buttons.make_files)

    def id(self, want):
        if want in self.ids:
            return self.ids[want]
        got, n = want, 2
        while got in self.taken:
            got = "%s_%d" % (want, n)
            n += 1
        self.taken.add(got)
        self.ids[want] = got
        return got

    def picture(self, pid, w, h, shape, team, hitbox=None, anchor=(0.5, 0.5), **art):
        i = self.id("pic_" + pid)
        pc = {"id": i, "file": "art/%s.png" % i, "frame_w": int(w), "frame_h": int(h), "frames": 1,
              "anchor": [anchor[0], anchor[1]]}
        if hitbox:
            pc["hitbox"] = hitbox
        self.pictures.append(pc)
        spec = {"shape": shape, "fill": art.pop("fill", TEAM_FILL.get(team, INK)), "edge": art.pop("edge", INK)}
        spec.update(art)
        self.art[i] = spec
        return i

    def thing(self, tid, picture, team, **kw):
        i = self.id(tid)
        t = {"id": i, "picture": picture, "team": team}
        t.update(kw)
        self.things.append(t)
        return i

    def value(self, vid, **kw):
        i = self.id(vid)
        v = {"id": i, "type": "meter"}
        v.update(kw)
        self.values.append(v)
        return i

    def done(self, phase, hud=()):
        phase["id"] = self.id(phase["id"])
        return {"pictures": self.pictures, "things": self.things, "values": self.values, "phase": phase,
                "hud": list(hud), "art": self.art, "sounds": self.sounds, "files": self.files}

    def sound(self, sid, **kw):
        """A sound the starter brings (its file made by ``files``, PAD-1663's rhythm loop)."""
        i = self.id(sid)
        snd = {"id": i}
        snd.update(kw)
        self.sounds.append(snd)
        return i


def box(x, y, w, h):
    return {"shape": "box", "x": x, "y": y, "w": w, "h": h}


def circle(r):
    return {"shape": "circle", "x": 0, "y": 0, "r": r}


def _sky(st, name, top, bottom):
    return st.picture(name, W, H, "gradient", "scenery", anchor=(0, 0), fill=top, edge=bottom)


def starter_chase(st):
    sky = _sky(st, "chase_sky", "#13233d", "#05080f")
    sea = st.picture("chase_sea", W, 468, "waves", "scenery", anchor=(0, 0), fill="#0a2240", edge="#2f6fa8")
    boat = st.picture("boat", 160, 96, "boat", "player", box(-60, -40, 120, 56), anchor=(0.5, 0.7))
    bolt = st.picture("bolt", 10, 34, "bar", "player_shot", box(-4, -16, 8, 32))
    plane = st.picture("plane", 110, 60, "plane", "enemy", circle(26))
    torpedo = st.picture("torpedo", 90, 28, "capsule", "enemy_shot", box(-40, -10, 80, 20))
    crate = st.picture("crate", 52, 52, "crate", "pickup", box(-24, -24, 48, 48))
    heart = st.picture("heart", 48, 44, "heart", "health", circle(20))
    p = st.thing("boat", boat, "player", health=5, depth=10)
    sh = st.thing("bolt", bolt, "player_shot", blend="add", depth=9, mover={"type": "straight", "speed": 1400, "direction": -90})
    pl = st.thing("plane", plane, "enemy", health=1, points=500,
                  mover={"type": "path", "speed": 300, "path": [[1440, 150], [960, 230], [480, 170], [-80, 230]], "easing": "in_out"})
    tp = st.thing("torpedo", torpedo, "enemy_shot", mover={"type": "scroll", "speed": 520})
    cr = st.thing("crate", crate, "pickup", points=1000, mover={"type": "scroll", "speed": 420})
    hp = st.thing("heart", heart, "health", mover={"type": "scroll", "speed": 420})
    return st.done({
        "id": "chase", "kind": "chase", "title": "Chase", "objective": "Reach the harbour mouth", "length_s": 30,
        "background": [{"picture": sky, "speed": -20, "y": 0, "tile": True}, {"picture": sea, "speed": -420, "y": 300, "tile": True}],
        "settings": {"player": p, "steer": "lanes", "lanes": 3, "steer_speed": 1600, "fire": "action", "shot": sh,
                     "fire_per_s": 6, "scroll_speed": 420, "health": 5, "hurt_blink_s": 1.0, "jump": "none", "jump_s": 0.7},
        "place": [{"thing": p, "x": 680, "y": 700}],
        "spawns": [{"thing": pl, "at_s": 1.5, "every_s": 2.4, "count": 11},
                   {"thing": tp, "at_s": 3, "every_s": 3.1, "count": 8, "x": 1440, "lane": 1},
                   {"thing": tp, "at_s": 4.6, "every_s": 3.7, "count": 6, "x": 1440, "lane": 0},
                   {"thing": tp, "at_s": 6.2, "every_s": 4.3, "count": 5, "x": 1440, "lane": 2},
                   {"thing": cr, "at_s": 7, "every_s": 6, "count": 4, "x": 1440, "lane": 2},
                   {"thing": hp, "at_s": 15, "x": 1440, "lane": 0}],
        "win": [{"when": "survive_s", "value": 30}], "lose": [{"when": "health_gone"}],
        "ramp": {"speed_from": 1, "speed_to": 1.35, "curve": "in"}})


def starter_thrust(st):
    sky = _sky(st, "space", "#0a0b1e", "#1a0f2e")
    stars = st.picture("stars", W, H, "stars", "scenery", anchor=(0, 0), fill="#ffffff", edge="#8f9bd8")
    ship = st.picture("rocket", 120, 70, "rocket", "player", box(-46, -22, 92, 44))
    zap = st.picture("zap", 40, 10, "bar", "player_shot", box(-18, -4, 36, 8))
    col = st.picture("column", 80, 260, "pillar", "enemy_shot", box(-34, -128, 68, 256))
    drone = st.picture("drone", 76, 56, "saucer", "enemy", circle(24))
    cell = st.picture("cell", 44, 44, "diamond", "pickup", circle(18))
    p = st.thing("rocket", ship, "player", health=4, depth=10)
    z = st.thing("zap", zap, "player_shot", blend="add", depth=9, mover={"type": "straight", "speed": 1500, "direction": 0})
    c = st.thing("column", col, "enemy_shot", mover={"type": "scroll", "speed": 380})
    dr = st.thing("drone", drone, "enemy", health=1, points=400, mover={"type": "scroll", "speed": 520})
    ce = st.thing("cell", cell, "pickup", points=1000, mover={"type": "scroll", "speed": 380})
    return st.done({
        "id": "flight", "kind": "thrust", "title": "Flight", "objective": "Through the fire to the warship", "length_s": 30,
        "background": [{"picture": sky, "speed": 0, "y": 0}, {"picture": stars, "speed": -120, "y": 0, "tile": True}],
        "settings": {"player": p, "thrust_button": "action", "fire_button": "right", "shot": z, "gravity": 1500,
                     "thrust": 3200, "max_fall": 800, "scroll_speed": 380, "health": 4},
        "place": [{"thing": p, "x": 260, "y": 384}],
        "spawns": [{"thing": c, "at_s": 2, "every_s": 2.2, "count": 12, "x": 1440, "y": 110},
                   {"thing": c, "at_s": 2, "every_s": 2.2, "count": 12, "x": 1440, "y": 660},
                   {"thing": dr, "at_s": 3.1, "every_s": 4.4, "count": 6, "x": 1440, "y": 384, "spread": 40},
                   {"thing": ce, "at_s": 5.3, "every_s": 6.6, "count": 4, "x": 1440, "y": 384}],
        "win": [{"when": "survive_s", "value": 30}], "lose": [{"when": "health_gone"}],
        "ramp": {"speed_from": 1, "speed_to": 1.3, "curve": "linear"}})


def starter_aim(st):
    sky = _sky(st, "dusk", "#2a1b3d", "#0b0f1c")
    ground = st.picture("ridge", W, 200, "hills", "scenery", anchor=(0, 0), fill="#141a24", edge="#2c3a4f")
    sight = st.picture("crosshair", 84, 84, "ring", "scenery", circle(12), fill="#00000000", edge="#f2c14e")
    saucer = st.picture("saucer", 92, 52, "saucer", "enemy", circle(28))
    pod = st.picture("pod", 46, 46, "diamond", "pickup", circle(20))
    heat = st.value("heat", start=0, min=0, max=100)
    si = st.thing("crosshair", sight, "scenery", depth=30, blend="add")
    sa = st.thing("saucer", saucer, "enemy", health=1, points=500, mover={"type": "straight", "speed": 95, "direction": 90})
    po = st.thing("pod", pod, "pickup", points=1500, mover={"type": "straight", "speed": 140, "direction": 90})
    xs = [300, 820, 560, 1080, 430, 950, 690, 1180, 360, 760]
    spawns = [{"thing": sa, "at_s": 1 + 1.6 * k, "x": x, "y": -40} for k, x in enumerate(xs)]
    spawns.append({"thing": po, "at_s": 8, "x": 640, "y": -40})
    return st.done({
        "id": "aim", "kind": "aim", "title": "Shoot them down", "objective": "Before they land", "length_s": 32,
        "background": [{"picture": sky, "speed": 0, "y": 0}, {"picture": ground, "speed": 0, "y": 568}],
        "settings": {"sight": si, "move": "steer", "sweep_path": [[120, 430], [680, 330], [1240, 430]], "sweep_s": 2.5,
                     "steer_speed": 900, "fire": "hold", "fire_per_s": 6, "heat": heat, "heat_per_s": 40,
                     "cool_per_s": 30, "overheat_lock_s": 1.5},
        "place": [{"thing": si, "x": 680, "y": 330}],
        "spawns": spawns,
        "win": [{"when": "kills", "value": 8}], "lose": [{"when": "misses", "value": 3}, {"when": "time_up"}],
        "ramp": {"speed_from": 1, "speed_to": 1.5, "curve": "in"}},
        hud=[{"id": st.id("heat_bar"), "part": "meter", "x": 480, "y": 690, "w": 400, "h": 14, "value": heat,
              "look": "bar", "colour": "#f2c14e", "accent": "#f0705f"}])


def starter_boss(st):
    sky = _sky(st, "storm", "#1b2333", "#06090f")
    hull = st.picture("fortress", 520, 220, "fortress", "enemy", box(-250, -100, 500, 200), fill="#5b6472")
    sight = st.picture("reticle", 76, 76, "ring", "scenery", circle(10), fill="#00000000", edge="#f2c14e")
    boat = st.picture("gunboat", 140, 84, "boat", "player", box(-54, -34, 108, 48), anchor=(0.5, 0.7))
    shell = st.picture("shell", 30, 30, "orb", "enemy_shot", circle(13))
    b = st.thing("fortress", hull, "enemy", health=6, points=25000, depth=2, mover={"type": "orbit", "speed": 40, "radius": 16})
    si = st.thing("reticle", sight, "scenery", depth=20, blend="add")
    p = st.thing("gunboat", boat, "player", health=5, depth=10)
    sh = st.thing("shell", shell, "enemy_shot", mover={"type": "home", "target": p, "speed": 280, "turn_per_s": 80})
    return st.done({
        "id": "boss", "kind": "boss", "title": "The fortress", "objective": "Hit the weak spots", "length_s": 45,
        "background": [{"picture": sky, "speed": 0, "y": 0}],
        "settings": {"boss": b, "hit_with": "sight", "sight": si, "stages": 2,
                     "weak_points": [{"x": -170, "y": -20, "r": 34, "hits": 2, "open_s": 2.0, "closed_s": 1.4, "offset_s": 0},
                                     {"x": 0, "y": -60, "r": 34, "hits": 2, "open_s": 2.0, "closed_s": 1.4, "offset_s": 0.7},
                                     {"x": 170, "y": -20, "r": 34, "hits": 2, "open_s": 2.0, "closed_s": 1.4, "offset_s": 1.4}],
                     "attacks": [{"thing": sh, "every_s": 3.2, "aim": "player"}]},
        "place": [{"thing": b, "x": 680, "y": 300}, {"thing": si, "x": 680, "y": 280}, {"thing": p, "x": 680, "y": 690}],
        "win": [{"when": "boss_down"}], "lose": [{"when": "health_gone"}, {"when": "time_up"}]})


def starter_defend(st):
    sky = _sky(st, "crypt", "#1d1428", "#07050b")
    floor = st.picture("floor", W, 200, "tiles", "scenery", anchor=(0, 0), fill="#1a1620", edge="#2e2838")
    hero = st.picture("guard", 90, 120, "figure", "player", box(-30, -56, 60, 112))
    ghoul = st.picture("ghoul", 80, 96, "blob", "enemy", box(-28, -40, 56, 80))
    g = st.thing("guard", hero, "player", depth=10)
    e = st.thing("ghoul", ghoul, "enemy", health=1, points=300)
    return st.done({
        "id": "defend", "kind": "defend", "title": "Hold the door", "objective": "Strike the side they come from", "length_s": 0,
        "background": [{"picture": sky, "speed": 0, "y": 0}, {"picture": floor, "speed": 0, "y": 540}],
        "settings": {"enemy": e, "from": "sides", "speed": 260, "every_s": 1.1, "count": 16, "reach": 230, "let_through": 3},
        "place": [{"thing": g, "x": 680, "y": 476}],
        "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}],
        "ramp": {"speed_from": 1, "speed_to": 1.4, "curve": "linear"}})


def starter_catch(st):
    sky = _sky(st, "meadow", "#3b6ea8", "#9ed0f0")
    grass = st.picture("grass", W, 130, "hills", "scenery", anchor=(0, 0), fill="#3f8f4f", edge="#6fcf7f")
    basket = st.picture("basket", 150, 70, "basket", "player", box(-66, -30, 132, 50))
    star = st.picture("star", 50, 50, "star", "pickup", circle(22))
    rock = st.picture("rock", 56, 50, "rock", "enemy", circle(22))
    b = st.thing("basket", basket, "player", health=3, depth=10)
    s = st.thing("star", star, "pickup", points=500)
    r = st.thing("rock", rock, "enemy")
    spawns = [{"thing": s, "at_s": 1.0, "every_s": 3.0, "count": 6, "lane": 0},
              {"thing": s, "at_s": 2.0, "every_s": 3.0, "count": 6, "lane": 2},
              {"thing": s, "at_s": 3.0, "every_s": 3.0, "count": 6, "lane": 1},
              {"thing": r, "at_s": 4.5, "every_s": 4.5, "count": 3, "lane": 0},
              {"thing": r, "at_s": 6.0, "every_s": 4.5, "count": 3, "lane": 2}]
    return st.done({
        "id": "catch", "kind": "catch", "title": "Catch the stars", "objective": "Not the rocks", "length_s": 0,
        "background": [{"picture": sky, "speed": 0, "y": 0}, {"picture": grass, "speed": 0, "y": 640}],
        "settings": {"catcher": b, "move": "lanes", "lanes": 3, "speed": 1400, "misses_allowed": 4, "fall_speed": 300},
        "place": [{"thing": b, "x": 680, "y": 660}],
        "spawns": spawns,
        "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}],
        "ramp": {"speed_from": 1, "speed_to": 1.5, "curve": "in"}})


def starter_runner(st):
    sky = _sky(st, "dawn", "#f2a65a", "#5b3a6e")
    ground = st.picture("track", W, 150, "ground", "scenery", anchor=(0, 0), fill="#3a2f2a", edge="#7a6150")
    run = st.picture("runner", 70, 100, "figure", "player", box(-24, -96, 48, 92), anchor=(0.5, 1.0))
    low = st.picture("hurdle", 56, 60, "crate", "enemy_shot", box(-24, -56, 48, 54), anchor=(0.5, 1.0))
    tall = st.picture("wall", 60, 200, "pillar", "enemy_shot", box(-26, -196, 52, 194), anchor=(0.5, 1.0))
    gem = st.picture("gem", 40, 40, "diamond", "pickup", circle(18))
    r = st.thing("runner", run, "player", health=3, depth=10)
    lo = st.thing("hurdle", low, "enemy_shot", mover={"type": "scroll"})
    hi = st.thing("wall", tall, "enemy_shot", mover={"type": "scroll"})
    ge = st.thing("gem", gem, "pickup", points=500, mover={"type": "scroll"})
    return st.done({
        "id": "run", "kind": "runner", "title": "Run!", "objective": "Jump everything in the way", "length_s": 0,
        "background": [{"picture": sky, "speed": 0, "y": 0}, {"picture": ground, "speed": -480, "y": 618, "tile": True}],
        "settings": {"runner": r, "jump": "action", "long_jump": "both_flippers", "jump_px": 170, "long_jump_px": 280,
                     "scroll_speed": 480, "waves": 3},
        "place": [{"thing": r, "x": 300, "y": 618}],
        "spawns": [{"thing": lo, "at_s": 1.0, "every_s": 2.6, "count": 3, "x": 1420},
                   {"thing": hi, "at_s": 2.3, "every_s": 2.6, "count": 2, "x": 1420},
                   {"thing": ge, "at_s": 1.6, "every_s": 2.6, "count": 3, "x": 1420, "y": 470}],
        "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}]})


def starter_lander(st):
    sky = _sky(st, "moon_sky", "#03040a", "#151a2c")
    stars = st.picture("moon_stars", W, H, "stars", "scenery", anchor=(0, 0), fill="#ffffff", edge="#8f9bd8")
    ship = st.picture("lander", 80, 80, "lander", "player", box(-30, -32, 60, 64))
    s = st.thing("lander", ship, "player", health=1, depth=10)
    return st.done({
        "id": "landing", "kind": "lander", "title": "Touch down", "objective": "Land softly on a pad", "length_s": 0,
        "background": [{"picture": sky, "speed": 0, "y": 0}, {"picture": stars, "speed": 0, "y": 0}],
        "settings": {"ship": s, "gravity": 240, "side_thrust": 400, "up": "action", "up_thrust": 620, "fuel_s": 14,
                     "max_land_speed": 150,
                     "pads": [{"x": 160, "w": 150, "points": 1000}, {"x": 640, "w": 110, "points": 3000},
                              {"x": 1060, "w": 170, "points": 500}]},
        "place": [{"thing": s, "x": 300, "y": 110}],
        "win": [{"when": "landed"}], "lose": [{"when": "crashed"}]})


def starter_route(st):
    sky = _sky(st, "mine", "#1c1712", "#0a0806")
    cart = st.picture("cart", 96, 84, "cart", "player", box(-40, -34, 80, 68))
    c = st.thing("cart", cart, "player", health=3, points=1000, depth=10)
    return st.done({
        "id": "route", "kind": "route", "title": "Pick the way", "objective": "Left or right, before the fork", "length_s": 0,
        "background": [{"picture": sky, "speed": 0, "y": 0}],
        "settings": {"vehicle": c, "fork_count": 8, "speed": 600, "speed_up_pct": 6},
        "place": [{"thing": c, "x": 680, "y": 640}],
        "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}]})


# ---- the catalog -----------------------------------------------------------------------------------
KINDS = {
    "chase": {
        "label": "Chase", "group": "Steer and shoot",
        "blurb": "Steer between lanes and fire; things to shoot, dodge and pick up arrive as the world scrolls.",
        "buttons": {"left": "Lane up", "right": "Lane down", "action": "Fire"}, "curve": True,
        "starter": starter_chase,
        "settings": [
            S("player", "Player", "thing", None, "The thing the player steers."),
            S("steer", "Steering", "choice", "lanes", "How the flippers move it.",
              choices=CH(("lanes", "A press moves one lane"), ("hold", "Hold a flipper to sit in that side's lane"), ("free", "Hold to slide freely"))),
            S("lanes", "Lanes", "int", 3, "How many rows to steer between.", min=2, max=7),
            S("steer_speed", "Steering speed", "number", 1600, "How fast it moves to a new lane.", **SPEED),
            S("fire", "Action fires", "choice", "action", "Whether Action fires the shot.", choices=CH(("action", "Yes"), ("none", "No"))),
            S("shot", "Shot", "thing", None, "What a shot is (a thing on the player shot team)."),
            S("fire_per_s", "Shots a second", "number", 6, "While Action is held.", min=0.5, max=30, step=0.5),
            S("ammo", "Ammo", "int", 0, "Shots in all; 0 is unlimited.", min=0, max=999, advanced=True),
            S("jump", "Jump", "choice", "none", "A button that jumps over enemies and their shots; pickups are still caught in the air.", choices=BTN_NONE),
            S("jump_s", "Jump length", "seconds", 0.7, "How long a jump stays in the air.", min=0.2, max=3, step=0.05),
            S("scroll_speed", "World speed", "number", 420, "How fast the world scrolls by.", **SPEED),
            S("health", "Health", "int", 5, "Hits it can take.", min=1, max=99),
            S("hurt_blink_s", "Safe after a hit", "seconds", 1.0, "How long it blinks and cannot be hurt again.", min=0, max=5, step=0.1, advanced=True),
            S("gears", "Gears", "int", 1, "Speeds to shift between; each is faster.", min=1, max=5, advanced=True),
            S("gear_button", "Shift with", "button", "action", "The button that shifts gear.", choices=BTN, advanced=True),
        ]},
    "thrust": {
        "label": "Thrust flight", "group": "Steer and shoot",
        "blurb": "Hold to rise, let go to fall; the right flipper fires; gaps, enemies and pickups scroll in.",
        "buttons": {"left": "", "right": "Fire", "action": "Hold to rise"}, "curve": True,
        "starter": starter_thrust,
        "settings": [
            S("player", "Ship", "thing", None, "The thing that flies."),
            S("thrust_button", "Rise with", "button", "action", "Hold it to rise.", choices=BTN),
            S("fire_button", "Fire with", "choice", "right", "The button that fires.", choices=BTN_NONE),
            S("shot", "Shot", "thing", None, "What a shot is."),
            S("gravity", "Fall pull", "number", 1500, "How hard it falls when let go.", min=0, max=20000, step=50, unit="px/s²"),
            S("thrust", "Rise push", "number", 3200, "How hard it rises when held.", min=0, max=20000, step=50, unit="px/s²"),
            S("max_fall", "Top speed", "number", 800, "The fastest it rises or falls.", **SPEED),
            S("scroll_speed", "World speed", "number", 380, "How fast the world scrolls by.", **SPEED),
            S("health", "Health", "int", 4, "Hits it can take; leaving the screen is a hit.", min=1, max=99),
            S("ammo", "Ammo", "int", 0, "Shots in all; 0 is unlimited.", min=0, max=999, advanced=True),
        ]},
    "aim": {
        "label": "Aim and fire", "group": "Steer and shoot",
        "blurb": "A sight sweeps or is steered with the flippers; Action fires or is held; holding too long overheats.",
        "buttons": {"left": "Aim", "right": "Aim", "action": "Fire"}, "curve": True,
        "starter": starter_aim,
        "settings": [
            S("sight", "Sight", "thing", None, "The thing that marks where a shot lands."),
            S("move", "The sight", "choice", "steer", "Who moves it.",
              choices=CH(("steer", "The flippers move it along its way"), ("sweep", "It sweeps by itself"))),
            S("sweep_path", "Its way", "points", [[120, 430], [680, 330], [1240, 430]], "The line it moves along; drag the points on the stage."),
            S("sweep_s", "One sweep", "seconds", 2.5, "How long it takes to sweep across once.", min=0.3, max=20, step=0.1),
            S("steer_speed", "Steering speed", "number", 900, "How fast the flippers move it.", **SPEED),
            S("fire", "Firing", "choice", "hold", "How Action fires.",
              choices=CH(("press", "One shot a press"), ("hold", "Fires while held"), ("auto", "Fires by itself over a target"))),
            S("fire_per_s", "Shots a second", "number", 6, "Held or automatic fire.", min=0.5, max=30, step=0.5),
            S("heat", "Heat meter", "value", None, "A meter that fills as it fires; full locks the gun. None: no overheating."),
            S("heat_per_s", "Heats up", "number", 40, "How fast the meter fills while firing.", min=0, max=1000, step=1, unit="/s"),
            S("cool_per_s", "Cools down", "number", 30, "How fast it empties when not firing.", min=0, max=1000, step=1, unit="/s"),
            S("overheat_lock_s", "Locked when hot", "seconds", 1.5, "How long it cannot fire after overheating.", min=0, max=10, step=0.1),
            S("ammo", "Ammo", "int", 0, "Shots in all; 0 is unlimited.", min=0, max=999, advanced=True),
        ]},
    "boss": {
        "label": "Boss", "group": "Steer and shoot",
        "blurb": "A big thing whose weak points open on a pattern; dodge its attacks and bring its health bar down.",
        "buttons": {"left": "Dodge", "right": "Dodge", "action": "Fire"}, "curve": True,
        "starter": starter_boss,
        "settings": [
            S("boss", "Boss", "thing", None, "The big thing."),
            S("hit_with", "Hit it with", "choice", "sight", "How its weak points are hit.",
              choices=CH(("sight", "Action as the sight crosses an open one"), ("shots", "The player's shots"))),
            S("sight", "Sight", "thing", None, "The sight that sweeps across it."),
            S("weak_points", "Weak points", "list", None, "Where it can be hurt, how many hits each takes, and when each is open.",
              fields=["x", "y", "r", "hits", "open_s", "closed_s", "offset_s"]),
            S("attacks", "Attacks", "list", None, "What it throws at the player, and how often.", fields=["thing", "every_s", "aim"]),
            S("stages", "Phases", "int", 2, "Times its weak points must all be hit; each phase attacks faster.", min=1, max=5),
        ]},
    "defend": {
        "label": "Defend", "group": "Strike and catch",
        "blurb": "Enemies come from the sides or the top; the flipper on that side strikes; a few may get through.",
        "buttons": {"left": "Strike left", "right": "Strike right", "action": "Strike middle"}, "curve": True,
        "starter": starter_defend,
        "settings": [
            S("enemy", "Enemy", "thing", None, "What comes at you."),
            S("from", "They come from", "choice", "sides", "Where they come from.",
              choices=CH(("sides", "Both sides: each flipper strikes its side"), ("top", "The top, in three columns: left, Action, right"))),
            S("speed", "Their speed", "number", 260, "How fast they come.", **SPEED),
            S("every_s", "One every", "seconds", 1.1, "How often the next one comes.", min=0.2, max=20, step=0.1),
            S("count", "How many", "int", 16, "Enemies in all.", min=1, max=999),
            S("reach", "Strike reach", "number", 230, "How far from the middle a strike lands.", min=20, max=700, step=5, unit="px"),
            S("let_through", "May get through", "int", 3, "How many may reach the middle before it is lost.", min=0, max=99),
        ]},
    "catch": {
        "label": "Catch", "group": "Strike and catch",
        "blurb": "Move a catcher between lanes or freely to catch what falls; let too much fall and it is lost.",
        "buttons": {"left": "Move left", "right": "Move right", "action": ""}, "curve": True,
        "starter": starter_catch,
        "settings": [
            S("catcher", "Catcher", "thing", None, "The thing that catches."),
            S("move", "Moving", "choice", "lanes", "How the flippers move it.",
              choices=CH(("lanes", "A press moves one lane"), ("free", "Hold to slide freely"))),
            S("lanes", "Lanes", "int", 3, "Columns to move between.", min=2, max=7),
            S("speed", "Its speed", "number", 1400, "How fast it moves.", **SPEED),
            S("fall_speed", "Fall speed", "number", 300, "How fast things fall.", **SPEED),
            S("misses_allowed", "Misses allowed", "int", 4, "Pickups that may hit the ground before it is lost.", min=0, max=99),
        ]},
    "runner": {
        "label": "Runner", "group": "Jump and fly",
        "blurb": "A runner jumps what comes: one button a short jump, both flippers a long one; it comes in waves.",
        "buttons": {"left": "Long jump", "right": "Long jump", "action": "Jump"}, "curve": True,
        "starter": starter_runner,
        "settings": [
            S("runner", "Runner", "thing", None, "The thing that runs."),
            S("jump", "Jump with", "button", "action", "The short jump.", choices=BTN),
            S("long_jump", "Long jump with", "choice", "both_flippers", "The long jump.",
              choices=[["both_flippers", "Both flippers"]] + BTN_NONE),
            S("jump_px", "Jump height", "number", 170, "How high a short jump goes.", min=20, max=600, step=5, unit="px"),
            S("long_jump_px", "Long jump height", "number", 280, "How high a long jump goes.", min=20, max=700, step=5, unit="px"),
            S("scroll_speed", "Running speed", "number", 480, "How fast the world comes at it.", **SPEED),
            S("waves", "Waves", "int", 3, "Times the spawns come round, each faster.", min=1, max=20),
        ]},
    "lander": {
        "label": "Lander", "group": "Jump and fly",
        "blurb": "Side thrusters on the flippers, Action thrusts up; land softly on a pad before the fuel runs out.",
        "buttons": {"left": "Thrust left", "right": "Thrust right", "action": "Thrust up"}, "curve": True,
        "starter": starter_lander,
        "settings": [
            S("ship", "Ship", "thing", None, "The thing that lands."),
            S("gravity", "Gravity", "number", 240, "How hard it falls.", min=0, max=5000, step=10, unit="px/s²"),
            S("up", "Thrust up with", "choice", "action", "The button that pushes it up.",
              choices=CH(("action", "Action"), ("both_flippers", "Both flippers"))),
            S("up_thrust", "Up thrust", "number", 620, "How hard thrusting up pushes.", min=0, max=8000, step=10, unit="px/s²"),
            S("side_thrust", "Side thrust", "number", 400, "How hard a flipper pushes it sideways.", min=0, max=8000, step=10, unit="px/s²"),
            S("fuel_s", "Fuel", "seconds", 14, "Seconds of thrust in the tank.", min=1, max=120, step=0.5),
            S("max_land_speed", "Softest landing", "number", 150, "The fastest it may touch down and still land.", **SPEED),
            S("pads", "Pads", "list", None, "Where it may land and what each pays.", fields=["x", "w", "points"]),
        ]},
    "route": {
        "label": "Route", "group": "Jump and fly",
        "blurb": "The way forks; pick left or right before each fork as it speeds up; the closed way shows late.",
        "buttons": {"left": "Go left", "right": "Go right", "action": ""}, "curve": True,
        "starter": starter_route,
        "settings": [
            S("vehicle", "Vehicle", "thing", None, "The thing on the track."),
            S("fork_count", "Forks", "int", 8, "How many forks there are (each drawn at random; set the layout to the same every time to make it learnable).", min=1, max=64),
            S("forks", "Fixed forks", "sides", None, "The open way at each fork, in order, instead of drawing them.", advanced=True),
            S("speed", "Speed", "number", 600, "How fast it travels.", **SPEED),
            S("speed_up_pct", "Speeds up", "number", 6, "Faster by this much after each fork.", min=0, max=100, step=1, unit="%"),
        ]},
}

GROUPS = ["Steer and shoot", "Strike and catch", "Jump and fly"]

# PAD-1663's kinds (mash, alternate, tug, rhythm, sequence, dodge, shield, timing, pick) live in their own file in
# the same shape, so the two tickets never edit each other's entries.
try:
    from .kinds_buttons import KINDS2, GROUP2
    KINDS.update(KINDS2)
    GROUPS.append(GROUP2)
except ImportError:
    pass

# PAD-1665: the kind that starts empty. Its play is its things and its rule cards (rules.py); the C SDK's step hook
# (vm_set_step_hook) is there for a maker who wants code of their own. Last in the picker, in a group of its own.
def starter_custom(st):
    return st.done({
        "id": "custom", "kind": "custom", "title": "Your game", "objective": "Made with rule cards", "length_s": 0,
        "settings": {"health": 3},
        "win": [{"when": "survive_s", "value": 30}], "lose": [{"when": "health_gone"}]})


GROUP_OWN = "Your own"
KINDS["custom"] = {
    "label": "Custom", "group": GROUP_OWN,
    "blurb": "Starts empty: put things on the stage and give them rule cards (when this happens, then do that).",
    "buttons": {"left": "", "right": "", "action": ""}, "curve": False,
    "starter": starter_custom,
    "settings": [S("health", "Lives", "int", 3, "Health the HUD shows and cards add to or take; 0: none.", min=0, max=99)]}
GROUPS.append(GROUP_OWN)

# what every kind's page shows beside its own settings: the difficulty curve and how it ends
CURVE_CHOICES = CH(("linear", "Steady"), ("in", "Gentle, then steep"), ("out", "Steep, then gentle"), ("in_out", "Gentle at both ends"))
ENDS = CH(("time_up", "The clock runs out"), ("survive_s", "Survive a time"), ("score", "Score"), ("kills", "Kills"),
          ("pickups", "Pickups"), ("goal", "The kind's own goal"), ("health_gone", "Health gone"),
          ("misses", "Misses"), ("boss_down", "Boss down"), ("hits", "Hits"), ("accuracy", "Accuracy (%)"),
          ("ammo_out", "Ammo out"), ("landed", "Landed"), ("crashed", "Crashed"))


def catalog():
    """The catalog as the page reads it: everything but the starter functions."""
    out = {}
    for k, v in KINDS.items():
        out[k] = {key: val for key, val in v.items() if key != "starter"}
    return {"kinds": out, "groups": GROUPS, "curves": CURVE_CHOICES, "ends": ENDS}


# ---- the HUD a new mode starts with ------------------------------------------------------------------
def base_hud():
    return [{"id": "hp", "part": "health", "x": 28, "y": 22, "w": 180, "h": 22, "look": "pips", "colour": "#5ee07a"},
            {"id": "progress", "part": "progress", "x": 380, "y": 22, "w": 600, "h": 6, "colour": "#e9eae7"},
            {"id": "score", "part": "score", "x": 1332, "y": 18, "font": "hud", "colour": "#ffffff"},
            {"id": "prompts", "part": "prompts", "x": 0, "y": 728, "w": 1360, "h": 40, "look": "glyphs"},
            {"id": "callout", "part": "callout", "x": 680, "y": 200, "font": "big", "colour": "#f2c14e", "accent": "#1b1d1f"}]


BASE_FONTS = [{"id": "hud", "face": "card:default", "size": 28}, {"id": "big", "face": "card:default", "size": 64}]


def _taken(doc):
    ids = set()
    for p in doc.get("assets", {}).get("pictures", []):
        ids.add(p["id"])
    for key in ("things", "values", "phases", "hud"):
        for x in doc.get(key, []):
            ids.add(x["id"])
    for c in doc.get("flow", {}).get("cards", []):
        ids.add(c["id"])
    return ids


def _drop_untouched_start(doc):
    """A new mode's one empty phase (document.new), never changed: the first kind picked takes its place."""
    phs = doc.get("phases") or []
    if len(phs) != 1:
        return
    ph = phs[0]
    if ph.get("kind") != "custom" or ph.get("place") or ph.get("spawns") or ph.get("background") or ph.get("rules")             or ph.get("title") or ph.get("objective"):
        return
    fresh = document.new(doc.get("id", "x"), "x")["phases"][0]
    if {k: v for k, v in ph.items() if k != "id"} != {k: v for k, v in fresh.items() if k != "id"}:
        return
    doc["phases"] = []
    flow = doc.get("flow") or {}
    flow["cards"] = [c for c in flow.get("cards", []) if c.get("phase") != ph["id"]]
    flow["start"] = None


def starter(kind, doc=None):
    """The kind's starter, with ids that are free in ``doc``."""
    if kind not in KINDS:
        raise KeyError("no such game kind: %s" % kind)
    return KINDS[kind]["starter"](_Starter(_taken(doc or {})))


def merge_starter(doc, kind):
    """``doc`` with a ``kind`` phase's starter merged in (its things, pictures, values, sounds, fonts and HUD parts,
    the phase last of the phases) and the flow left alone: the storyboard's Add a phase wires it in where it was
    asked for (PAD-1664). Returns (new doc, phase id, art)."""
    out = copy.deepcopy(doc)
    st = starter(kind, out)
    ph = _merge(out, st)
    return out, ph["id"], _art(st)


def _art(st):
    art = dict(st["art"])
    if st.get("files"):   # other files the starter needs (a sound loop): {relative path: [what, args]}
        art["_files"] = st["files"]
    return art


def _merge(out, st):
    a = out.setdefault("assets", {})
    a.setdefault("pictures", []).extend(st["pictures"])
    fonts = a.setdefault("fonts", [])
    have = {f["id"] for f in fonts}
    fonts.extend(copy.deepcopy(f) for f in BASE_FONTS if f["id"] not in have)
    sounds = st.get("sounds") or []
    if sounds:
        a.setdefault("sounds", []).extend(sounds)
    out.setdefault("things", []).extend(st["things"])
    if st["values"]:
        out.setdefault("values", []).extend(st["values"])
    hud = out.setdefault("hud", [])
    if not hud:
        hud.extend(base_hud())
    ph = st["phase"]
    for h in st["hud"]:
        h["phases"] = [ph["id"]]
        hud.append(h)
    out.setdefault("phases", []).append(ph)
    return ph


def add_phase(doc, kind):
    """``doc`` with a ``kind`` phase added, ready to play: its things, pictures and values, its HUD parts, and
    its card last in the storyboard. Returns (new doc, phase id, art) where art is {picture id: drawing}."""
    out = copy.deepcopy(doc)
    _drop_untouched_start(out)
    st = starter(kind, out)
    ph = _merge(out, st)
    flow = out.setdefault("flow", {"start": None, "cards": []})
    cards = flow.setdefault("cards", [])
    ends = {c["outcome"]: c["id"] for c in cards if c.get("card") == "end"}
    taken = _taken(out)
    for outcome in ("won", "lost"):
        if outcome not in ends:
            cid = "e_" + outcome
            while cid in taken:
                cid += "_"
            cards.append({"id": cid, "card": "end", "outcome": outcome})
            ends[outcome] = cid
            taken.add(cid)
    cid = "c_" + ph["id"]
    while cid in taken:
        cid += "_"
    card = {"id": cid, "card": "phase", "phase": ph["id"], "won": ends["won"], "lost": ends["lost"]}
    # the new phase plays after the last one that went on to the win
    last = [c for c in cards if c.get("card") == "phase" and c.get("won") == ends["won"]]
    if last:
        last[-1]["won"] = cid
    cards.insert(len([c for c in cards if c.get("card") != "end"]), card)
    if not flow.get("start"):
        flow["start"] = cid
    return out, ph["id"], _art(st)


def write_files(mode_dir, doc, art):
    """Everything a starter brings onto the disk: its placeholder pictures, and its other files (PAD-1663)."""
    from . import art_placeholder
    paths = art_placeholder.write_all(mode_dir, doc, art)
    if art.get("_files"):
        from . import kinds_buttons
        paths += list(kinds_buttons.make_files(mode_dir, art["_files"]) or [])
    return paths


def new_doc(kind, slug, title):
    """A whole mode of one ``kind`` phase. Returns (doc, art)."""
    base = document.new(slug, title)
    base["phases"] = []
    base["flow"] = {"start": None, "cards": [{"id": "e_won", "card": "end", "outcome": "won"},
                                             {"id": "e_lost", "card": "end", "outcome": "lost"}]}
    base["stage"]["background"] = "#05080f"
    base["stage"]["safe"] = {"x": 40, "y": 24, "w": 1280, "h": 720}
    base["style"] = {"preset": "comic", "shake": True, "flash": True, "particles": True, "hit_stop": True,
                     "crt": False, "transition": "white_flash"}
    doc, _, art = add_phase(base, kind)
    return doc, art
