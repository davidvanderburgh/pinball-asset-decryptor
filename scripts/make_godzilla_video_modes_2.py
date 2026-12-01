"""PAD-1745: two more showcase video modes for Godzilla, each played the way a classic pinball video mode played.

    python scripts/make_godzilla_video_modes_2.py --out <folder> [--only <mode>]

Writes <folder>/<mode>/ as scripts/make_godzilla_video_modes.py does (PAD-1711), and the same way: every picture from
the open image model on the maker's own PC (scripts/gz_vm_art3.py, prompts in scripts/pad1745_art_prompts.json), every
sound synthesized, every clip rendered. Nothing is taken from either game: only the way each one plays.

  gz_torpedo_bay   after Fish Tales' video mode (Williams, 1992). Boats cross the bay in three rows, near, middle and
                   far; any button fires an atomic torpedo straight up the bay from the monster's mouth, and it takes
                   time to get there, so you lead the boat. 20 seconds, 20 torpedoes, 20 targets. A boat pays more
                   the farther its row (1x, 2x, 3x); 15 hits pay an accuracy bonus and all 20 pay it twice. The
                   special targets are rival monsters (PAD-1763): after three far-row hits Ebirah, the giant lobster,
                   swims the far row, and hitting it lights an add-a-ball, with a sound of its own; after three
                   middle-row hits a Battra larva swims the middle row for big points. Each crosses once: missed, it
                   is gone. It cannot be lost: it pays what you hit.
  gz_blood_moon    after Bram Stoker's Dracula's video mode (Williams, 1993). Beasts come at the monster from the left
                   and the right; the left flipper breathes fire to the left, the right flipper to the right, at the
                   nearest one on that side. There are five more breaths than beasts. A beast pays more the closer it
                   is when it falls (it grows as it comes, and bares its fangs at the last); one that reaches the
                   monster, or a flipper pressed with no breath left, ends it lost. Won pays a completion bonus that
                   grows with the level (five levels, each faster), a bonus for every breath left, and an add-a-ball.
"""
import copy
import os
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import gz_vm_art as G  # noqa: E402
import gz_vm_art3 as A3  # noqa: E402
import make_godzilla_video_modes as GM  # noqa: E402
import make_video_mode_starters as MS  # noqa: E402
from pinball_decryptor.core.video_mode import document as D  # noqa: E402

pic, box, circle, bg, sounds, roar = GM.pic, GM.box, GM.circle, GM.bg, GM.sounds, GM.roar
NOTE = ("A PAD-1745 showcase video mode for Godzilla, played the way %s's video mode played. Every picture is made by "
        "an open image model and cut out by a script, every sound synthesized, every clip rendered: nothing here is "
        "taken from a game or a film.")
INK, LINE = "#ffffff", "#0e0c18"


def words(colour=INK, font="hud"):
    return {"font": font, "colour": colour, "outline": LINE, "shadow": LINE + "a0"}


def flow1(doc, pid):
    """Intro clip, the one phase, the won or lost clip: the originals were one screen each."""
    doc["flow"] = {"start": "c_intro", "cards": [
        {"id": "c_intro", "card": "clip", "clip": "intro", "then": "c_" + pid},
        {"id": "c_" + pid, "card": "phase", "phase": pid, "won": "c_won", "lost": "c_lost"},
        {"id": "c_won", "card": "clip", "clip": "won_clip", "then": "e_won"},
        {"id": "c_lost", "card": "clip", "clip": "lost_clip", "then": "e_lost"},
        {"id": "e_won", "card": "end", "outcome": "won"}, {"id": "e_lost", "card": "end", "outcome": "lost"}]}
    doc["assets"]["clips"] = [{"id": "intro", "file": "clips/intro.mp4"}, {"id": "won_clip", "file": "clips/won.mp4"},
                              {"id": "lost_clip", "file": "clips/lost.mp4", "skippable": True}]


def base(slug, title, inspired, seed):
    doc = GM.base(slug, title, "a", "", seed)
    doc["notes"] = NOTE % inspired
    return doc


# ==== Torpedo Bay (Fish Tales) ========================================================================================
FAR_Y, MID_Y, NEAR_Y = A3.FT_ROWS              # where each row's boats ride (their keel line)
LAUNCH = (A3.LIGHTHOUSE[0], A3.FT_MOUTH_Y)       # the torpedo leaves the monster's head, straight below the lighthouse
TORPEDO_SPEED = 600
# the rows: (thing, picture, y, speed px/s, heading right?, count, first at, every) - 7 near, 6 middle, 5 far, and the
# two rival monsters make 20
ROWS = [("near", NEAR_Y, 440, True, 7, 0.6, 2.7), ("mid", MID_Y, 340, False, 6, 1.5, 2.5),
        ("far", FAR_Y, 240, True, 5, 1.0, 3.0)]
EB_SPEED = 520                                   # Ebirah, along the far row heading right (the extra ball)
BATTRA_SPEED = 600                               # the Battra larva, along the middle row heading left
EBIRAH_POINTS, BATTRA_POINTS = 2500, 3000
# the boats speed up through the 20 seconds: a boat launched in each quarter is this much faster (4x in the last)
TIERS = (1.0, 1.6, 2.5, 4.0)


def tier(at_s):
    return min(len(TIERS) - 1, int(at_s // 5))
POINTS = {"near": 500, "mid": 1000, "far": 1500}


def torpedo_bay(out):
    doc = base("gz-torpedo-bay", "Godzilla: Torpedo Bay", "Fish Tales", 1745)
    a = doc["assets"]
    bay = A3.ft_bay()
    gz_sheet, gz_n, gz_w = A3.ft_gz_back()
    a["pictures"] = [
        pic("bay", bay, out, (0, 0)),
        pic("gz", gz_sheet, out, anchor=(0.5, 1.0), frames=gz_n, frame_w=gz_w,
            animations=[{"id": "idle", "frames": [0, 1, 2, 3], "fps": 6, "loop": True},
                        {"id": "fire", "frames": [4, 5, 4, 0], "fps": 12, "loop": False}]),
        pic("orb", A3.ft_orb(), out, frames=4, hitbox=circle(16),
            animations=[{"id": "fly", "frames": [0, 1, 2, 3], "fps": 9, "loop": False}]),
        pic("splash", A3.ft_splash(), out, anchor=(0.5, 0.8), frames=5,
            animations=[{"id": "pop", "frames": [0, 1, 2, 3, 4], "fps": 12, "loop": False}]),
        pic("boom", A3.ft_boom(), out),
        pic("trigger", A3.blank(8, 8), out, hitbox=box(-4, -4, 8, 8)),
        pic("magazine", A3.blank(8, 8), out, hitbox=box(-60, -120, 120, 240)),
        pic("lighthouse", A3.ft_lighthouse(), out, (0, 0), frames=4,
            animations=[{"id": "lh%d" % k, "frames": [k], "fps": 1, "loop": True} for k in range(4)]),
        pic("fizzle", A3.ft_fizzle(), out, anchor=(0.5, 0.8), frames=4,
            animations=[{"id": "pop", "frames": [0, 1, 2, 3], "fps": 10, "loop": False}]),
        pic("horizon", A3.blank(8, 8), out, hitbox=box(-40, -6, 80, 12))]
    for row, y, _speed, right, _n, _at, _every in ROWS:
        img, hb = A3.ft_boat(row, right)
        a["pictures"].append(pic("boat_" + row, img, out, anchor=(0.5, 0.85), hitbox=hb))
    for kaiju, right in (("ebirah", True), ("battra", False)):    # the rival monsters (PAD-1763)
        img, hb = A3.ft_boat(kaiju, right)
        a["pictures"].append(pic(kaiju, img, out, anchor=(0.5, 0.85), hitbox=hb))
    doc["values"] = [{"id": "torps", "type": "counter", "start": 20, "min": 0, "max": 20},
                     {"id": "hits", "type": "counter", "start": 0, "min": 0, "max": 99},
                     {"id": "far", "type": "counter", "start": 0, "min": 0, "max": 99},
                     {"id": "mid", "type": "counter", "start": 0, "min": 0, "max": 99},
                     {"id": "eb", "type": "counter", "start": 0, "min": 0, "max": 1},
                     {"id": "battra_hit", "type": "counter", "start": 0, "min": 0, "max": 1},
                     {"id": "misses", "type": "counter", "start": 0, "min": 0, "max": 99},
                     {"id": "last", "type": "timer", "start": 0, "min": 0, "max": 5},
                     dict(GM.REST)]
    doc["things"] = [
        {"id": "gz", "picture": "gz", "animation": "idle", "team": "scenery", "depth": 20},
        {"id": "magazine", "picture": "magazine", "team": "scenery", "depth": 0},
        {"id": "trigger", "picture": "trigger", "team": "scenery", "depth": 0,
         "mover": {"type": "straight", "speed": 2400, "direction": 270}},
        {"id": "torpedo", "picture": "orb", "animation": "fly", "team": "scenery", "depth": 15, "blend": "add",
         "mover": {"type": "straight", "speed": TORPEDO_SPEED, "direction": 270}, "trail": {"particles": "glow", "every_s": 0.04}},
        {"id": "splash", "picture": "splash", "animation": "pop", "team": "scenery", "depth": 12},
        {"id": "fizzle", "picture": "fizzle", "animation": "pop", "team": "scenery", "depth": 2},
        {"id": "lighthouse", "picture": "lighthouse", "animation": "lh0", "team": "scenery", "depth": 1},
        {"id": "horizon", "picture": "horizon", "team": "scenery", "depth": 0}]
    for row, y, speed, right, _n, _at, _every in ROWS:
        for k, f in enumerate(TIERS):
            doc["things"].append({"id": "boat_%s%d" % (row, k), "picture": "boat_" + row, "team": "scenery",
                                  "depth": {"far": 3, "mid": 4, "near": 6}[row],
                                  "mover": {"type": "straight", "speed": int(speed * f), "direction": 0 if right else 180}})
    doc["things"] += [{"id": "ebirah", "picture": "ebirah", "team": "scenery", "depth": 3,
                       "mover": {"type": "straight", "speed": EB_SPEED, "direction": 0}},
                      {"id": "battra", "picture": "battra", "team": "scenery", "depth": 4,
                       "mover": {"type": "straight", "speed": BATTRA_SPEED, "direction": 180}}]
    spawns = []
    for row, y, _speed, right, n, at, every in ROWS:
        for i in range(n):
            t = round(at + i * every, 2)
            spawns.append({"thing": "boat_%s%d" % (row, tier(t)), "at_s": t, "every_s": 1, "count": 1,
                           "x": -170 if right else 1530, "y": y})
    rules = []
    for btn in ("left", "right", "action"):          # any button fires (the flippers too, as on the machine)
        rules.append({"when": {"event": "pressed", "button": btn},
                      "then": [{"do": "spawn", "target": "trigger", "at": "xy", "x": LAUNCH[0], "y": LAUNCH[1]}]})
    # the trigger fires a torpedo only while the magazine is there (it goes with the last torpedo)
    rules.append({"when": {"event": "touch", "a": "trigger", "b": "magazine"},
                  "then": [{"do": "spawn", "target": "torpedo", "at": "a"}, {"do": "remove", "on": "a"},
                           {"do": "change_value", "target": "torps", "value": -1},
                           {"do": "animate", "on": "all", "target": "gz", "animation": "fire"},
                           {"do": "set_value", "target": "rest", "value": 0.4}, {"do": "sound", "target": "zap"}]})
    rules.append(GM.rested("gz"))
    rules.append({"when": {"event": "value_crosses", "a": "torps", "dir": "down", "value": 0.5},
                  "then": [{"do": "remove", "on": "all", "target": "magazine"}, {"do": "set_value", "target": "last", "value": 1.2}]})
    rules.append({"when": {"event": "timer_ends", "a": "last"}, "then": [{"do": "win"}]})
    for row, k in [(r, k) for r in ("near", "mid", "far") for k in range(len(TIERS))]:
        then = [{"do": "spawn", "target": "splash", "at": "b"}, {"do": "remove", "on": "b"}, {"do": "remove", "on": "a"},
                {"do": "score", "value": POINTS[row]}, {"do": "change_value", "target": "hits", "value": 1},
                {"do": "shake", "value": 4 if row == "near" else 3}, {"do": "sound", "target": "boom"}]
        if row in ("far", "mid"):
            then.append({"do": "change_value", "target": row, "value": 1})
        rules.append({"when": {"event": "touch", "a": "torpedo", "b": "boat_%s%d" % (row, k)}, "then": then})
    # a miss runs on to the far shore: the first three hit the lighthouse, the rest go out at the horizon
    rules.append({"when": {"event": "touch", "a": "torpedo", "b": "horizon"},
                  "then": [{"do": "spawn", "target": "fizzle", "at": "a"}, {"do": "remove", "on": "a"},
                           {"do": "change_value", "target": "misses", "value": 1}, {"do": "sound", "target": "miss"}]})
    for k in (1, 2, 3):
        rules.append({"when": {"event": "value_crosses", "a": "misses", "dir": "up", "value": k - 0.5},
                      "then": [{"do": "animate", "on": "all", "target": "lighthouse", "animation": "lh%d" % k},
                               {"do": "spawn", "target": "splash", "at": "xy", "x": A3.LIGHTHOUSE[0], "y": A3.LIGHTHOUSE[1] - 30},
                               {"do": "shake", "value": 3 + 3 * k}, {"do": "sound", "target": "boom"}]})
    # the special targets are rival monsters (PAD-1763), each crossing once: missed, it is gone (David, PAD-1715).
    # Three far-row hits bring Ebirah along the far row (the extra ball); three middle-row hits a Battra larva along
    # the middle row
    rules += [
        {"when": {"event": "value_crosses", "a": "far", "dir": "up", "value": 2.5},
         "then": [{"do": "spawn", "target": "ebirah", "at": "xy", "x": -170, "y": FAR_Y}, {"do": "sound", "target": "cry_ebirah"}]},
        {"when": {"event": "value_crosses", "a": "mid", "dir": "up", "value": 2.5},
         "then": [{"do": "spawn", "target": "battra", "at": "xy", "x": 1530, "y": MID_Y}, {"do": "sound", "target": "cry_battra"}]},
        # a hit counts on a counter that tops out at 1 and pays as it crosses, so two torpedoes reaching a monster
        # on the same step pay it once
        {"when": {"event": "touch", "a": "torpedo", "b": "ebirah"},
         "then": [{"do": "spawn", "target": "splash", "at": "b"}, {"do": "remove", "on": "b"}, {"do": "remove", "on": "a"},
                  {"do": "change_value", "target": "eb", "value": 1}]},
        {"when": {"event": "value_crosses", "a": "eb", "dir": "up", "value": 0.5},
         "then": [{"do": "score", "value": EBIRAH_POINTS}, {"do": "change_value", "target": "hits", "value": 1},
                  {"do": "shake", "value": 6}, {"do": "flash", "colour": "#ffe14d"}, {"do": "sound", "target": "extra"}]},
        {"when": {"event": "touch", "a": "torpedo", "b": "battra"},
         "then": [{"do": "spawn", "target": "splash", "at": "b"}, {"do": "remove", "on": "b"}, {"do": "remove", "on": "a"},
                  {"do": "change_value", "target": "battra_hit", "value": 1}]},
        {"when": {"event": "value_crosses", "a": "battra_hit", "dir": "up", "value": 0.5},
         "then": [{"do": "score", "value": BATTRA_POINTS}, {"do": "change_value", "target": "hits", "value": 1},
                  {"do": "shake", "value": 6}, {"do": "flash", "colour": "#ff4030"}, {"do": "sound", "target": "kaiju_down"}]},
        # the accuracy bonus: 15 of the 20, and again for all 20
        {"when": {"event": "value_crosses", "a": "hits", "dir": "up", "value": 14.5},
         "then": [{"do": "score", "value": 10000}, {"do": "flash", "colour": "#ffffff"}, {"do": "sound", "target": "bonus"}]},
        {"when": {"event": "value_crosses", "a": "hits", "dir": "up", "value": 19.5},
         "then": [{"do": "score", "value": 10000}, {"do": "flash", "colour": "#ffffff"}, {"do": "sound", "target": "bonus"}]}]
    doc["phases"] = [{"id": "bay", "kind": "custom", "title": "TORPEDO BAY", "objective": "Any button fires. Lead the boats!",
                      "length_s": 20, "music": "surf", "background": [bg("bay")], "settings": {"health": 0},
                      "place": [{"thing": "gz", "x": LAUNCH[0], "y": 768}, {"thing": "magazine", "x": LAUNCH[0], "y": LAUNCH[1]},
                                {"thing": "lighthouse", "x": A3.LH_BOX[0], "y": A3.LH_BOX[1]},
                                {"thing": "horizon", "x": LAUNCH[0], "y": A3.LIGHTHOUSE[1] - 40}],
                      "spawns": spawns, "rules": rules,
                      "win": [{"when": "survive_s", "value": 20}], "lose": []}]
    hi = "#ffe14d"
    doc["hud"] = [
        {"id": "score", "part": "score", "x": 1332, "y": 14, "align": "right", "count_up": 0.4, "pop": True, **words()},
        {"id": "clock", "part": "timer", "x": 680, "y": 14, "align": "centre", **words(), "danger": "#ff4030"},
        {"id": "torps_n", "part": "counter", "x": 28, "y": 14, "value": "torps", "text": "TORPEDOES {n}", "align": "left", **words(hi)},
        {"id": "hits_n", "part": "counter", "x": 28, "y": 56, "value": "hits", "text": "HITS {n}/20", "align": "left", **words(INK, "small")},
        {"id": "rows", "part": "text", "x": 1332, "y": 56, "text": "NEAR 1X  MID 2X  FAR 3X", "align": "right", **words("#58d8ff", "small")},
        {"id": "plus", "part": "popup", "x": 680, "y": 300, "font": "small", "colour": hi, "outline": LINE},
        {"id": "prompts", "part": "prompts", "x": 0, "y": 716, "w": 1360, "h": 52, "look": "glyphs", "font": "prompt",
         "colour": INK, "accent": "#58d8ff", "outline": LINE},
        {"id": "callout", "part": "callout", "x": 680, "y": 190, "font": "big", "colour": hi, "outline": LINE,
         "shadow": LINE + "a0", "gradient": "#ff7a1a"}]
    a["sounds"] = sounds(out, {"surf": (MS.song(150, 10, [(55, False), (60, False), (57, True), (62, False)], 45, intro_bars=1), 150, True)},
                         {"zap": ("laser", 0.6, "effect"), "boom": ("boom", 1.0, "effect"), "bonus": ("go", 1.0, "effect"),
                          "cry_ebirah": (kaiju_cry(900, 0.0), 0.9, "effect"), "cry_battra": (kaiju_cry(520, 0.5), 0.9, "effect"),
                          "kaiju_down": (kaiju_down(), 1.0, "effect"), "miss": ("miss", 0.9, "effect"),
                          "extra": (extra_ball_sound(), 1.0, "effect"),
                          "roar": (roar(), 1.0, "callout")})
    doc["cues"] = [{"on": "phase_start", "sound": "roar", "duck_music": True}]
    flow1(doc, "bay")
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1000,
                   "awards": [{"when": "won", "award": "add_a_ball", "amount": 1, "per": "eb"},
                              {"when": "won", "award": "saved_value", "name": "torpedo_bay_best", "amount": 1}]}
    poster = A3.ft_poster()
    font = os.path.join(out, "fonts", "kaiju.ttf")
    G.pixel_clip(os.path.join(out, "clips", "intro.mp4"), poster, "TORPEDO BAY", "20 TORPEDOES. 20 SECONDS.", (90, 210, 255), font, "intro", "a")
    G.pixel_clip(os.path.join(out, "clips", "won.mp4"), poster, "BAY CLEARED", "THE FLEET GOES HOME IN PIECES.", (255, 220, 90), font, "won", "a")
    G.pixel_clip(os.path.join(out, "clips", "lost.mp4"), poster, "ALL AT SEA", "THE FLEET SAILS ON.", (255, 110, 90), font, "lost", "a")
    return GM.finish(out, doc, poster)


# ==== Blood Moon (Dracula) ============================================================================================
D_GROUND = A3.DR_GROUND
BEASTS = 16
# the lines a beast crosses on its way in (px from the middle): it turns to face in, grows, bares its fangs
FAR_X, MID_X, NEAR_X = 610, 470, 320


def blood_moon(out):
    doc = base("gz-blood-moon", "Godzilla: Blood Moon", "Bram Stoker's Dracula", 1746)
    doc["levels"] = {"carry": "player", "max_level": 5, "speed_step_pct": 15, "pay_step_pct": 100}
    a = doc["assets"]
    gz_sheet, gz_frames, gz_w, mouth = A3.dr_gz()
    wolf_sheet, wolf_frames, wolf_w = A3.dr_wolf()
    # the breath comes down onto the road where the beasts fall (about NEAR_X out), and on to the road itself
    aim = (NEAR_X + 10 - mouth[0], -70 - mouth[1])
    reach = (int(aim[0] * -mouth[1] / float(aim[1])), -mouth[1])
    a["pictures"] = [
        pic("castle", A3.dr_castle(), out, (0, 0)),
        pic("gz", gz_sheet, out, anchor=(0.5, 1.0), frames=len(gz_frames), frame_w=gz_w, hitbox=box(-80, -300, 160, 300),
            animations=[{"id": "idle_r", "frames": [gz_frames.index("idle_r%d" % i) for i in range(4)], "fps": 6, "loop": True},
                        {"id": "idle_l", "frames": [gz_frames.index("idle_l%d" % i) for i in range(4)], "fps": 6, "loop": True},
                        {"id": "fire_r", "frames": [gz_frames.index("fire_r")] * 3 + [gz_frames.index("idle_r0")], "fps": 12, "loop": False},
                        {"id": "fire_l", "frames": [gz_frames.index("fire_l")] * 3 + [gz_frames.index("idle_l0")], "fps": 12, "loop": False}]),
        pic("wolf", wolf_sheet, out, anchor=(0.5, 1.0), frames=len(wolf_frames), frame_w=wolf_w, hitbox=box(-60, -120, 120, 120),
            animations=[{"id": stage + "_" + side, "frames": [wolf_frames.index("%s_%s%d" % (stage, side, k)) for k in range(2)],
                         "fps": 6, "loop": True} for stage in ("far", "mid", "near") for side in "rl"]),
        pic("beam_r", A3.dr_beam(True, reach), out, anchor=(A3.BEAM_S[0] / A3.BEAM_W, A3.BEAM_S[1] / A3.BEAM_H), frames=3,
            animations=[{"id": "off", "frames": [0], "fps": 1, "loop": True}, {"id": "shoot", "frames": [1, 2, 1, 0], "fps": 14, "loop": False}]),
        pic("beam_l", A3.dr_beam(False, reach), out, anchor=(1 - A3.BEAM_S[0] / A3.BEAM_W, A3.BEAM_S[1] / A3.BEAM_H), frames=3,
            animations=[{"id": "off", "frames": [0], "fps": 1, "loop": True}, {"id": "shoot", "frames": [1, 2, 1, 0], "fps": 14, "loop": False}]),
        pic("boom", A3.dr_boom(), out),
        pic("zone", A3.blank(8, 8), out, hitbox=box(-4, -400, 8, 400))]
    doc["values"] = [{"id": "breath", "type": "counter", "start": BEASTS + 5, "min": -1, "max": 99},
                     {"id": "rest_l", "type": "timer", "start": 0, "min": 0, "max": 5},
                     {"id": "rest_r", "type": "timer", "start": 0, "min": 0, "max": 5}]
    zones = [("zf_l", 680 - FAR_X), ("zm_l", 680 - MID_X), ("zn_l", 680 - NEAR_X),
             ("zf_r", 680 + FAR_X), ("zm_r", 680 + MID_X), ("zn_r", 680 + NEAR_X)]
    doc["things"] = [
        {"id": "gz", "picture": "gz", "animation": "idle_r", "team": "player", "depth": 10},
        {"id": "wolf", "picture": "wolf", "animation": "far_r", "team": "enemy", "health": 1, "points": 100, "depth": 8},
        {"id": "beam_r", "picture": "beam_r", "animation": "off", "team": "scenery", "depth": 12, "blend": "add"},
        {"id": "beam_l", "picture": "beam_l", "animation": "off", "team": "scenery", "depth": 12, "blend": "add"}]
    doc["things"] += [{"id": z, "picture": "zone", "team": "scenery", "depth": 0} for z, _x in zones]
    mx, my = mouth

    def fire(side):
        other = "l" if side == "r" else "r"
        return {"when": {"event": "pressed", "button": "right" if side == "r" else "left"},
                "then": [{"do": "change_value", "target": "breath", "value": -1},
                         {"do": "animate", "on": "all", "target": "gz", "animation": "fire_" + side},
                         {"do": "animate", "on": "all", "target": "beam_" + side, "animation": "shoot"},
                         {"do": "set_value", "target": "rest_" + side, "value": 0.3},
                         {"do": "set_value", "target": "rest_" + other, "value": 0}]}
    rules = [fire("l"), fire("r"),
             {"when": {"event": "timer_ends", "a": "rest_l"}, "then": [{"do": "animate", "on": "all", "target": "gz", "animation": "idle_l"}]},
             {"when": {"event": "timer_ends", "a": "rest_r"}, "then": [{"do": "animate", "on": "all", "target": "gz", "animation": "idle_r"}]},
             # a flipper pressed with no breath left: the beasts are on you
             {"when": {"event": "value_crosses", "a": "breath", "dir": "down", "value": -0.5},
              "then": [{"do": "sound", "target": "click"}, {"do": "lose"}]}]
    for side in "lr":
        face = "r" if side == "l" else "l"          # coming from the left, it faces right
        rules += [{"when": {"event": "touch", "a": "wolf", "b": "zf_" + side},
                   "then": [{"do": "animate", "on": "a", "animation": "far_" + face}]},
                  {"when": {"event": "touch", "a": "wolf", "b": "zm_" + side},
                   "then": [{"do": "animate", "on": "a", "animation": "mid_" + face}, {"do": "score", "value": 400},
                            {"do": "animate", "on": "all", "target": "gz", "animation": "idle_" + side}]},   # it turns to the threat
                  {"when": {"event": "touch", "a": "wolf", "b": "zn_" + side},
                   "then": [{"do": "animate", "on": "a", "animation": "near_" + face}, {"do": "score", "value": 500},
                            {"do": "sound", "target": "growl"}]}]
    gx = 680
    doc["phases"] = [{"id": "night", "kind": "defend", "title": "BLOOD MOON", "objective": "Left flipper: breathe left. Right: right.",
                      "length_s": 24, "music": "night", "background": [bg("castle")],
                      "settings": {"enemy": "wolf", "from": "sides", "speed": 170, "every_s": 1.3, "count": BEASTS, "reach": 520,
                                   "let_through": 0},
                      "place": [{"thing": "gz", "x": gx, "y": D_GROUND},
                                {"thing": "beam_r", "x": gx + mx, "y": D_GROUND + my},
                                {"thing": "beam_l", "x": gx - mx, "y": D_GROUND + my}]
                      + [{"thing": z, "x": x, "y": D_GROUND} for z, x in zones],
                      "rules": rules, "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}],
                      # the pack closes in faster and faster: 4 times as fast by the end of the wave
                      "ramp": {"speed_from": 1, "speed_to": 4.0, "curve": "in"}}]
    hi, blood = "#ffd0d0", "#ff3a3a"
    doc["hud"] = [
        {"id": "score", "part": "score", "x": 1332, "y": 14, "align": "right", "count_up": 0.4, "pop": True, **words()},
        {"id": "breath_n", "part": "counter", "x": 28, "y": 14, "value": "breath", "text": "BREATH {n}", "align": "left", **words("#8fd8ff")},
        {"id": "progress", "part": "progress", "x": 480, "y": 26, "w": 400, "h": 8, "colour": blood},
        {"id": "lvl", "part": "text", "x": 680, "y": 52, "text": "THE BEASTS COME FROM BOTH SIDES", "align": "centre", **words(hi, "small")},
        {"id": "plus", "part": "popup", "x": 680, "y": 300, "font": "small", "colour": hi, "outline": LINE},
        {"id": "prompts", "part": "prompts", "x": 0, "y": 716, "w": 1360, "h": 52, "look": "glyphs", "font": "prompt",
         "colour": INK, "accent": blood, "outline": LINE},
        {"id": "callout", "part": "callout", "x": 680, "y": 190, "font": "big", "colour": blood, "outline": LINE, "shadow": LINE + "a0"}]
    a["sounds"] = sounds(out, {"night": (MS.song(96, 8, [(50, True), (49, True), (50, True), (45, False)], 46, lead=False), 96, True)},
                         {"zap": ("laser", 0.7, "effect"), "boom": ("boom", 1.0, "effect"), "click": ("miss", 1.0, "effect"),
                          "growl": (A3.growl(), 0.8, "effect"), "hurt": ("hurt", 1.0, "effect"), "roar": (roar(), 1.0, "callout"),
                          "win": ("go", 1.0, "effect")})
    doc["cues"] = [{"on": "fire", "sound": "zap"}, {"on": "kill", "sound": "boom"}, {"on": "hurt", "sound": "hurt"},
                   {"on": "phase_start", "sound": "roar", "duck_music": True}, {"on": "phase_won", "sound": "win"}]
    flow1(doc, "night")
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1000,
                   "awards": [{"when": "won", "award": "score", "amount": 5000},
                              {"when": "won", "award": "score", "amount": 2000, "per": "breath"},
                              {"when": "won", "award": "add_a_ball", "amount": 1},
                              {"when": "won", "award": "saved_value", "name": "blood_moon_best", "amount": 1}]}
    poster = A3.dr_poster()
    font = os.path.join(out, "fonts", "kaiju.ttf")
    G.pixel_clip(os.path.join(out, "clips", "intro.mp4"), poster, "BLOOD MOON", "THEY COME FROM BOTH SIDES.", (255, 70, 70), font, "intro", "a")
    G.pixel_clip(os.path.join(out, "clips", "won.mp4"), poster, "DAWN BREAKS", "NOT ONE OF THEM GOT THROUGH.", (255, 220, 90), font, "won", "a")
    G.pixel_clip(os.path.join(out, "clips", "lost.mp4"), poster, "OVERRUN", "THE PACK HAS YOU.", (255, 110, 90), font, "lost", "a")
    return GM.finish(out, doc, poster)


MODES = [("gz_torpedo_bay", torpedo_bay), ("gz_blood_moon", blood_moon)]


def kaiju_cry(pitch, rasp):
    """A rival monster surfacing: a shrill rising-then-falling screech (higher than the monster's own roar), with
    ``rasp`` (0..1) of growl in it, so each one is known by ear (PAD-1763)."""
    n = int(0.9 * MS.RATE)
    t = np.arange(n) / MS.RATE
    f = pitch * (1 + 0.5 * np.sin(np.pi * np.minimum(1.0, t / 0.7))) * np.exp(-t * 0.6)
    x = 0.55 * MS.osc("saw", f, n) + 0.35 * MS.osc("square", f * 1.26, n)
    x *= 0.7 + 0.3 * np.sin(2 * np.pi * (19 + 30 * rasp) * t)
    x += rasp * 0.4 * MS.lowpass(MS.noise(n, 11), 1500)
    e = np.minimum(1.0, t / 0.04) * np.exp(-np.maximum(0, t - 0.45) / 0.18)
    return np.tanh(MS.lowpass(x, 3600) * e * 1.5) * 0.7


def kaiju_down():
    """Hitting a rival monster: the hit's boom under its cry falling away."""
    n = int(1.2 * MS.RATE)
    out = np.zeros(n)
    MS.mix_at(out, 0.8 * MS.sfx("boom"), 0)
    m = int(0.8 * MS.RATE)
    t = np.arange(m) / MS.RATE
    f = 700 * np.exp(-t * 2.2) + 90
    MS.mix_at(out, 0.35 * MS.osc("saw", f, m) * np.exp(-t / 0.35), 0.05 * MS.RATE)
    return np.clip(out, -1, 1)


def extra_ball_sound():
    """Hitting Ebirah (was the EB tug): the hit's boom under a quick rising fanfare, so the extra ball is heard apart from the
    boats and the accuracy bonus (PAD-1715)."""
    n = int(1.5 * MS.RATE)
    out = np.zeros(n)
    MS.mix_at(out, 0.6 * MS.sfx("boom"), 0)
    for i, m in enumerate((67, 72, 76, 79, 84)):
        ln = int(0.16 * MS.RATE)
        MS.mix_at(out, 0.26 * MS.osc("square", MS.hz(m), ln) * MS.env(ln, 0.003, 0.1), (0.1 + 0.07 * i) * MS.RATE)
    ln = int(0.8 * MS.RATE)
    for m in (84, 88, 91):
        MS.mix_at(out, 0.16 * MS.osc("square", MS.hz(m), ln) * MS.env(ln, 0.004, 0.5), 0.45 * MS.RATE)
    return np.clip(out, -1, 1)


def main():
    if "--out" not in sys.argv:
        raise SystemExit(__doc__)
    out = os.path.abspath(sys.argv[sys.argv.index("--out") + 1])
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    for folder, make in MODES:
        if only and only != folder:
            continue
        d = os.path.join(out, folder)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        G.make_font(os.path.join(d, "fonts", "kaiju.ttf"))
        doc = make(d)
        probs = D.check(copy.deepcopy(doc))
        if probs:
            raise SystemExit("%s does not check: %s" % (folder, probs[:8]))
        print("made", folder, flush=True)


if __name__ == "__main__":
    main()
