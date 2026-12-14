"""Split Flipper Battle on a Spike 2 card (PAD-2078; docs/plans/pad2078_split_flipper_battle.md).

DoomWalrus666 (Godzilla; Stern's Transformers "Optimus vs Megatron" his reference): two players at one machine, player
1 on the left flipper and player 2 on the right. Each picks a fighter, they pick a place, a head-to-head intro plays and
three timed rounds follow, with a button-combo phase between rounds 2 and 3. A lit shot fills its owner's power bar and
hurts the rival; a full bar gives the fighter's ability. More health left after round 3 wins.

It is an entry of its own on the game's Challenge menu, played by the mode runtime (``battle.c``, in the prebuilt
object), drawn with moving pictures. This module is the app's half: the project's settings (the sidecar's ``battle``,
edited on Play options > Split Flipper Battle), the presets (``battle_presets/<title stem>.json``), the shots each
player has by default (the port's insert places), and ``battle.cfg``, the runtime's file.
"""
import copy
import json
import os
import re

#: the project sidecar's key (core.staged_changes)
STAGED_KEY = "battle"
#: the presets beside this module, one per game: ``battle_presets/<title stem>.json``
PRESET_DIR = "battle_presets"
#: where the owner's pictures and music for the battle are kept in the project
ASSET_DIR = "battle"

#: the most fighters a side has (the select grid: two rows of five), and places
MAX_FIGHTERS = 10
MAX_LOCATIONS = 8
#: the glass's lettering: names and words are kept to what fits
NAME_MAX = 14
TITLE_MAX = 28
ABILITY_NAME_MAX = 16
BIO_MAX = 90
SUB_MAX = 60

#: what a fighter's ability can do: kind -> (the Fighters dialog's label, what its value is, the value's
#: range and default, what it does in the player's words with {v} the value). The runtime's battle.c knows each kind.
ABILITIES = {
    "blast": ("Blast", "% of health", (5, 50, 15), "The rival loses {v}% of their health at once."),
    "freeze": ("Freeze a flipper", "seconds", (2, 10, 5), "The rival's flipper goes dead for {v} seconds."),
    "steal": ("Steal shots", "seconds", (5, 20, 10), "For {v} seconds the rival's lit shots count for you."),
    "shield": ("Shield", "seconds", (5, 20, 10), "For {v} seconds the rival's hits do you no harm."),
    "heal": ("Heal", "% of health", (5, 50, 20), "You get back {v}% of your health."),
    "double": ("Double damage", "seconds", (5, 20, 10), "For {v} seconds your hits do twice the harm."),
    "drain": ("Drain power", "", (0, 0, 0), "The rival's power bar empties."),
    "lightall": ("Light every shot", "seconds", (5, 20, 10), "For {v} seconds every one of your shots is lit."),
    "addball": ("Add a ball", "balls", (1, 2, 1), "{v} more ball(s) join the fight."),
}

#: how a round lights each player's shots: all of them, a few at a time moving on every few seconds, or a few at
#: random with one worth double (it blinks fast)
LIT_KINDS = ("all", "rotate", "random")

#: the three rounds DoomWalrus666 asked for: 75 s all lit; 60 s two at a time moving every 10 s, two balls added half
#: way; 30 s at random with one worth double, multiball (three balls) all round
ROUNDS = [
    {"seconds": 75, "lit": "all", "count": 0, "every": 0, "double": False, "balls": 1, "add_balls": 0, "add_at": 0},
    {"seconds": 60, "lit": "rotate", "count": 2, "every": 10, "double": False, "balls": 1, "add_balls": 2,
     "add_at": 30},
    {"seconds": 30, "lit": "random", "count": 2, "every": 0, "double": True, "balls": 3, "add_balls": 0, "add_at": 0},
]
#: the combo phase between rounds 2 and 3: three combos a player, the first 3 buttons long and each pair one longer.
#: Each is shown `show` s and hidden, then entered in `seconds` s; player 2's is never player 1's. Whoever makes more
#: gets back `heal` % of full health.
COMBO = {"on": True, "count": 3, "first": 3, "grow": 1, "seconds": 3, "show": 3, "heal": 20}
#: the numbers of the fight: health each starts with, a lit shot's harm to the rival (% of health), how much of the
#: power bar a lit shot fills
NUMBERS = {"health": 100, "damage": 5, "power": 20}
#: the music slots, in the order the fight plays them
MUSIC_SLOTS = ("intro", "round1", "round2", "combo", "round3", "ending")
MUSIC_LABELS = {"intro": "Intro", "round1": "Round 1", "round2": "Round 2", "combo": "Combo phase",
                "round3": "Round 3", "ending": "Ending"}

#: shots that are no one's to light: the slings, lanes, pops and skill shot, and the cabinet's buttons
_NOT_SIDES = re.compile(r"(?i)sling|return lane|outlane|pop bumper|skill shot|button|trough")


class BattleError(ValueError):
    """The battle settings cannot go on the card; the message says why."""


# ---- presets ------------------------------------------------------------------------------------------------------

def preset_path(game):
    """The preset file for a game directory (``godzilla_le`` -> ``godzilla.json``), or "" when there is none."""
    stem = (game or "").split("_")[0].lower()
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), PRESET_DIR, stem + ".json")
    return p if stem and os.path.isfile(p) else ""


def preset(game):
    """The game's preset as a dict, or None."""
    p = preset_path(game)
    if not p:
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def offered(game):
    """True when the battle is offered on this game (it has a preset: Godzilla for now)."""
    return bool(preset_path(game))


# ---- the shots each player has ------------------------------------------------------------------------------------

def port_shot_places(port_text):
    """[(shot name, mean x of its inserts or None)] from a port's ``shot`` and ``lamp`` lines (x is 0-300 across the
    playfield picture, 150 the middle)."""
    shots = []
    for line in port_text.splitlines():
        m = re.match(r"shot\s+(0x[0-9a-fA-F]+)\s+(.+?)\s*$", line)
        if m:
            shots.append((m.group(2), int(m.group(1), 16)))
    xs = {}
    for line in port_text.splitlines():
        m = re.match(r"lamp\s+\S+\s+(0x[0-9a-fA-F]+|0)\s+.*\bat (\d+),(\d+)", line)
        if not m:
            continue
        mask, x, y = int(m.group(1), 16), int(m.group(2)), int(m.group(3))
        if not mask or not (x or y):
            continue
        for name, bit in shots:
            if mask & bit:
                xs.setdefault(name, []).append(x)
    return [(n, (sum(xs[n]) / len(xs[n])) if n in xs else None) for n, _b in shots]


def default_sides(port_text):
    """The shots each player has by default: player 1 (the left flipper) the right side of the playfield, player 2 the
    left, each shot by where its inserts are. Shots with no insert, and the slings, lanes, pops and buttons, are no
    one's."""
    p1, p2 = [], []
    for name, x in port_shot_places(port_text):
        if x is None or _NOT_SIDES.search(name):
            continue
        (p1 if x > 150 else p2).append(name)
    return [p1, p2]


# ---- the settings -------------------------------------------------------------------------------------------------

def _clip(s, n):
    return str(s or "").strip()[:n]


def _int(v, lo, hi, dflt):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return dflt
    return max(lo, min(hi, v))


def _colour(v, dflt="#ffffff"):
    v = str(v or "").strip()
    return v.lower() if re.fullmatch(r"#[0-9a-fA-F]{6}", v) else dflt


#: a fighter's animations on the fight screen (PAD-2078 round 2): standing, a hit of theirs, their ability
SPRITE_STATES = ("idle", "hit", "special")
SPRITE_FPS_MAX = 30


def clean_sprite(sp):
    """A fighter's own animation files (``idle``, ``hit``, ``special``: a picture, an animated GIF / PNG / WebP or a
    video clip), ``fps`` (0: each file's own speed) and ``flip`` (mirror them)."""
    sp = sp if isinstance(sp, dict) else {}
    out = {k: str(sp.get(k) or "") for k in SPRITE_STATES}
    out["fps"] = _int(sp.get("fps"), 0, SPRITE_FPS_MAX, 0)
    out["flip"] = bool(sp.get("flip"))
    return out


def clean_fighter(f):
    """One fighter, every field there and in range."""
    f = f if isinstance(f, dict) else {}
    ab = f.get("ability") if isinstance(f.get("ability"), dict) else {}
    kind = ab.get("kind") if ab.get("kind") in ABILITIES else "blast"
    lo, hi, dflt = ABILITIES[kind][2]
    return {
        "name": _clip(f.get("name"), NAME_MAX).upper() or "FIGHTER",
        "sub": _clip(f.get("sub"), SUB_MAX),
        "bio": _clip(f.get("bio"), BIO_MAX),
        "color": _colour(f.get("color")),
        "picture": str(f.get("picture") or ""),
        "sprite": clean_sprite(f.get("sprite")),
        "intro": str(f.get("intro") or ""),
        "ability": {"name": _clip(ab.get("name"), ABILITY_NAME_MAX).upper() or ABILITIES[kind][0].upper(),
                    "kind": kind, "value": _int(ab.get("value"), lo, hi, dflt)},
    }


def clean_round(r, dflt):
    r = r if isinstance(r, dict) else {}
    out = dict(dflt)
    out["seconds"] = _int(r.get("seconds"), 10, 300, dflt["seconds"])
    out["lit"] = r.get("lit") if r.get("lit") in LIT_KINDS else dflt["lit"]
    out["count"] = _int(r.get("count"), 1, 6, dflt["count"] or 2) if out["lit"] != "all" else 0
    out["every"] = _int(r.get("every"), 3, 60, dflt["every"] or 10) if out["lit"] == "rotate" else 0
    out["double"] = bool(r.get("double", dflt["double"])) and out["lit"] == "random"
    out["balls"] = _int(r.get("balls"), 1, 4, dflt["balls"])
    out["add_balls"] = _int(r.get("add_balls"), 0, 3, dflt["add_balls"])
    out["add_at"] = _int(r.get("add_at"), 0, out["seconds"], dflt["add_at"]) if out["add_balls"] else 0
    return out


def defaults(game, port_text=""):
    """The whole battle as it starts for a game: its preset, the default rounds and numbers, and each player's shots
    from the port. None when the game has no preset."""
    p = preset(game)
    if p is None:
        return None
    sides = default_sides(port_text) if port_text else [[], []]
    return clean({
        "on": False, "title": p.get("title") or "SPLIT FLIPPER BATTLE",
        "sides": [dict(p["sides"][k], shots=sides[k]) for k in range(2)],
        "fighters": p["fighters"], "locations": p["locations"],
        "rounds": copy.deepcopy(ROUNDS), "combo": dict(COMBO), "music": {},
        **NUMBERS,
    })


def clean(cfg):
    """The settings with every field there and in range (what is saved and what the card gets)."""
    cfg = cfg if isinstance(cfg, dict) else {}
    sides = cfg.get("sides") if isinstance(cfg.get("sides"), list) else []
    out_sides = []
    for k in range(2):
        s = sides[k] if k < len(sides) and isinstance(sides[k], dict) else {}
        shots = [str(x) for x in s.get("shots") or [] if str(x)]
        out_sides.append({"title": _clip(s.get("title"), 28).upper() or ("CHOOSE YOUR FIGHTER"),
                          "shots": list(dict.fromkeys(shots))})
    fighters = cfg.get("fighters") if isinstance(cfg.get("fighters"), list) else []
    out_f = [[clean_fighter(f) for f in (fighters[k] if k < len(fighters) and isinstance(fighters[k], list)
                                          else [])][:MAX_FIGHTERS] for k in range(2)]
    locs = [{"name": _clip(x.get("name"), NAME_MAX + 6).upper(), "picture": str(x.get("picture") or "")}
            for x in (cfg.get("locations") or []) if isinstance(x, dict) and _clip(x.get("name"), 20)]
    rounds = cfg.get("rounds") if isinstance(cfg.get("rounds"), list) else []
    out_r = [clean_round(rounds[k] if k < len(rounds) else {}, ROUNDS[k]) for k in range(3)]
    combo = cfg.get("combo") if isinstance(cfg.get("combo"), dict) else {}
    music = cfg.get("music") if isinstance(cfg.get("music"), dict) else {}
    return {
        "on": bool(cfg.get("on")),
        "title": _clip(cfg.get("title"), TITLE_MAX).upper() or "SPLIT FLIPPER BATTLE",
        "sides": out_sides, "fighters": out_f, "locations": locs[:MAX_LOCATIONS],
        "rounds": out_r,
        "combo": {"on": bool(combo.get("on", COMBO["on"])), "count": _int(combo.get("count"), 1, 8, COMBO["count"]),
                  "first": _int(combo.get("first"), 2, 8, COMBO["first"]),
                  "grow": _int(combo.get("grow"), 0, 3, COMBO["grow"]),
                  "seconds": _int(combo.get("seconds"), 2, 30, COMBO["seconds"]),
                  "show": _int(combo.get("show"), 1, 10, COMBO["show"]),
                  "heal": _int(combo.get("heal"), 0, 100, COMBO["heal"])},
        "health": _int(cfg.get("health"), 20, 1000, NUMBERS["health"]),
        "damage": _int(cfg.get("damage"), 1, 50, NUMBERS["damage"]),
        "power": _int(cfg.get("power"), 5, 100, NUMBERS["power"]),
        "music": {k: str(music.get(k) or "") for k in MUSIC_SLOTS if music.get(k)},
    }


def load(project, game="", port_text=""):
    """The project's battle: what its sidecar says over the game's defaults. None when the game has no preset."""
    base = defaults(game, port_text)
    if base is None:
        return None
    raw = {}
    if project:
        from ...core import staged_changes
        try:
            got = staged_changes.load(project).get(STAGED_KEY)
            raw = got if isinstance(got, dict) else {}
        except Exception:                               # noqa: BLE001 - an unreadable sidecar: the defaults
            raw = {}
    merged = dict(base)
    merged.update({k: v for k, v in raw.items() if k in base})
    if str(merged.get("title") or "").strip().upper() in (preset(game) or {}).get("old_titles", ()):
        merged["title"] = base["title"]                 # the preset's own title from before it was renamed
    return clean(merged)


def is_on(project):
    """Whether the project's sidecar asks for the battle."""
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001
        return False
    return bool(isinstance(raw, dict) and raw.get("on"))


def save(project, cfg):
    """Keep the settings in the project's sidecar (cleaned). Returns what was saved."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    out = clean(cfg)
    data[STAGED_KEY] = out
    staged_changes.save(project, data)
    return out


def set_on(project, on):
    """Tick or untick the battle, keeping everything else the owner set."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    was = bool(raw.get("on"))
    raw = dict(raw, on=bool(on))
    data[STAGED_KEY] = raw
    staged_changes.save(project, data)
    return was


# ---- checks -------------------------------------------------------------------------------------------------------

def problems(cfg, shot_names=None):
    """What keeps these settings off a card, in the owner's words ([] = none)."""
    out = []
    names = set(shot_names) if shot_names is not None else None
    for k in range(2):
        who = "Player %d" % (k + 1)
        if len(cfg["fighters"][k]) < 1:
            out.append("%s has no fighters to pick from." % who)
        if not cfg["sides"][k]["shots"]:
            out.append("%s has no shots to light." % who)
        if names is not None:
            bad = [s for s in cfg["sides"][k]["shots"] if s not in names]
            if bad:
                out.append("%s's shot%s %s %s not on this game." % (who, "s" if len(bad) > 1 else "", ", ".join(bad),
                                                                   "are" if len(bad) > 1 else "is"))
    both = set(cfg["sides"][0]["shots"]) & set(cfg["sides"][1]["shots"])
    if both:
        out.append("%s cannot belong to both players." % ", ".join(sorted(both)))
    if not cfg["locations"]:
        out.append("There is no place to fight.")
    return out


# ---- the card's battle.cfg ----------------------------------------------------------------------------------------

def _rgb(c):
    return c.lstrip("#").lower()


def _words(s):
    """Words for a cfg line's text: no line breaks, no '|' (the field separator)."""
    return re.sub(r"[|\s]+", " ", str(s or "")).strip()


def picture_name(side, index):
    """The picture set's name for a fighter's portrait (side 0/1, index from 0)."""
    return "f%d_%d" % (side + 1, index + 1)


def sprite_picture_name(side, index, state):
    """The picture set's name for a fighter's animation sheet (*state* one of :data:`SPRITE_STATES`)."""
    return "s%d_%d_%s" % (side + 1, index + 1, state)


def place_picture_name(index):
    return "place_%d" % (index + 1)


def intro_cue(side, index):
    """The cue of a fighter's intro video, its clip and its sound's call on the code mode (not "intro" / "start",
    which play by themselves as the mode starts)."""
    return "f%d_%d" % (side + 1, index + 1)


def cfg_text(cfg, shot_masks, buttons=None, music=None, gfx="battle.padgfx", flippers=None, anims=(), intros=()):
    """``battle.cfg``: the runtime's whole battle. *shot_masks* maps a shot's name to its mask (the title's profile);
    *buttons* the cabinet's switch ids (``left``, ``right``, ``action``, ``start``, ``lane``), *music* maps a slot to
    the name of the music bed the mode switches to for it (``music`` = its own first bed, else the slot's name: the
    code mode's ``assets.json``, :mod:`.battle_build`) for the slots that have one. *flippers* is each player's
    flipper mask (the game's flipper list: bit 0 its first flipper), the ones a freeze stops (the preset's
    ``flippers``). *anims* are the fighters' animation sheets on the set: ``(side, index, state, picture, frame_w,
    frame_h, columns, frames, fps, loop)`` (:func:`.battle_build.sprite_sheets`). *intros* are the ``(side, index)``
    of the fighters whose intro video the code mode carries (as the clip of :func:`intro_cue`)."""
    cfg = clean(cfg)
    bad = problems(cfg, list(shot_masks))
    if bad:
        raise BattleError(bad[0])
    L = ["# PAD-2078: the split flipper battle (pinball_decryptor/plugins/stern/split_battle.py)",
         "battle on", "title %s" % _words(cfg["title"]), "gfx %s" % gfx]
    if flippers:
        L.append("flippers %d %d" % (int(flippers[0]) & 0xff, int(flippers[1]) & 0xff))
    for k, v in (buttons or {}).items():
        if v:
            L.append("button %s %d" % (k, int(v)))
    L.append("numbers %d %d %d" % (cfg["health"], cfg["damage"], cfg["power"]))
    for k, r in enumerate(cfg["rounds"]):
        L.append("round %d %d %s %d %d %d %d %d %d" % (k + 1, r["seconds"], r["lit"], r["count"], r["every"],
                                                       int(r["double"]), r["balls"], r["add_balls"], r["add_at"]))
    c = cfg["combo"]
    L.append("combo %d %d %d %d %d %d %d" % (int(c["on"]), c["count"], c["first"], c["grow"], c["seconds"], c["show"],
                                              c["heal"]))
    for k, s in enumerate(cfg["sides"]):
        mask = 0
        for n in s["shots"]:
            mask |= int(shot_masks[n])
        L.append("side %d 0x%x %s" % (k + 1, mask, _words(s["title"])))
    for k, side in enumerate(cfg["fighters"]):
        for i, f in enumerate(side):
            a = f["ability"]
            L.append("fighter %d %s %s %d %d %s %s|%s|%s|%s" % (
                k + 1, _rgb(f["color"]), a["kind"], a["value"], 1, picture_name(k, i),
                _words(f["name"]), _words(f["sub"]), _words(a["name"]), _words(f["bio"])))
    for a in anims:
        L.append("anim %d %d %s %s %d %d %d %d %d %d" % (a[0] + 1, a[1] + 1, a[2], a[3], a[4], a[5], a[6], a[7],
                                                        int(round(a[8])), int(bool(a[9]))))
    for k, i in intros:
        L.append("intro %d %d %s" % (k + 1, i + 1, intro_cue(k, i)))
    for i, p in enumerate(cfg["locations"]):
        L.append("place %s %s" % (place_picture_name(i), _words(p["name"])))
    for slot in MUSIC_SLOTS:
        if music and music.get(slot):
            L.append("music %s %s" % (slot, music[slot]))
    return "\n".join(L) + "\n"


# ---- edits from the Play options page -----------------------------------------------------------------------------

#: the picture files the owner may pick (portraits, places) and the music files
PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")
MUSIC_EXTS = (".wav",)           # the sounds pipeline reads WAV
#: a fighter's animation: a picture, an animated picture or a video clip (the video modes' importer reads them all)
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".mpg", ".mpeg")
SPRITE_EXTS = PICTURE_EXTS + (".apng",) + VIDEO_EXTS
#: a fighter's intro video plays at most this long (its sound is a call, cut to this; film_cut.MAX_SECONDS)
INTRO_MAX_S = 30


def set_path(cfg, path, value):
    """*cfg* with one field set: *path* is dotted (``title``, ``rounds.1.seconds``, ``fighters.0.3.ability.kind``,
    ``combo.on``); the result is cleaned. A fighter or place added past the end is a new one (``fighters.1.10``)."""
    out = copy.deepcopy(cfg)
    keys = [int(k) if k.lstrip("-").isdigit() else k for k in str(path).split(".") if k != ""]
    if not keys:
        raise BattleError("Nothing to set.")
    node = out
    for i, k in enumerate(keys[:-1]):
        nxt = keys[i + 1]
        if isinstance(node, list):
            if not isinstance(k, int) or k < 0 or k > len(node):
                raise BattleError("No such field: %s" % path)
            if k == len(node):
                node.append([] if isinstance(nxt, int) else {})
            node = node[k]
        else:
            if k not in node or not isinstance(node[k], (dict, list)):
                node[k] = [] if isinstance(nxt, int) else {}
            node = node[k]
    last = keys[-1]
    if isinstance(node, list):
        if not isinstance(last, int) or last < 0 or last > len(node):
            raise BattleError("No such field: %s" % path)
        if value is None:
            if last < len(node):
                node.pop(last)
        elif last == len(node):
            node.append(value)
        else:
            node[last] = value
    else:
        node[last] = value
    # a fighter whose ability kind changed takes that kind's default value
    if len(keys) == 5 and keys[0] == "fighters" and keys[3:] == ["ability", "kind"] and value in ABILITIES:
        node["value"] = ABILITIES[value][2][2]
    return clean(out)


def move_shot(cfg, name, side):
    """*cfg* with the shot *name* given to player *side* + 1 (0 / 1), or to no one (-1)."""
    out = copy.deepcopy(cfg)
    for k in range(2):
        out["sides"][k]["shots"] = [s for s in out["sides"][k]["shots"] if s != name]
    if side in (0, 1):
        out["sides"][side]["shots"].append(name)
    return clean(out)


def store_file(project, src, stem):
    """Copy the owner's file into the project's ``battle`` folder as *stem* + its extension (any older one with that
    stem goes) and return the name kept in the settings (``battle/<stem><ext>``)."""
    import shutil
    ext = os.path.splitext(src)[1].lower()
    if ext not in SPRITE_EXTS + MUSIC_EXTS:
        raise BattleError("%s is not a picture or a sound file." % os.path.basename(src))
    folder = os.path.join(project, ASSET_DIR)
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        if os.path.splitext(old)[0] == stem:
            os.remove(os.path.join(folder, old))
    shutil.copyfile(src, os.path.join(folder, stem + ext))
    return ASSET_DIR + "/" + stem + ext


def asset_path(project, rel):
    """The full path of a kept file (``battle/f1_1.png``), or "" when it is gone."""
    if not rel:
        return ""
    p = os.path.join(project, *rel.split("/"))
    return p if os.path.isfile(p) else ""


def page_state(project, game, port_text):
    """What the Play options page shows: whether the battle is offered, its settings, what is wrong with them, and the
    lists its pickers offer."""
    cfg = load(project, game, port_text)
    if cfg is None:
        return {"offered": False}
    names = [n for n, _x in port_shot_places(port_text)] if port_text else []
    return {
        "offered": True, "on": cfg["on"], "cfg": cfg,
        "problems": problems(cfg, names or None),
        "shots": [n for n in names if not _NOT_SIDES.search(n)],
        "abilities": [{"key": k, "label": v[0], "unit": v[1], "lo": v[2][0], "hi": v[2][1], "does": v[3]}
                      for k, v in ABILITIES.items()],
        "lit_kinds": [{"value": "all", "label": "All lit"}, {"value": "rotate", "label": "A few, moving on"},
                      {"value": "random", "label": "A few at random"}],
        "music_slots": [{"key": k, "label": MUSIC_LABELS[k], "file": cfg["music"].get(k, "")} for k in MUSIC_SLOTS],
        "max_fighters": MAX_FIGHTERS, "max_places": MAX_LOCATIONS,
    }
