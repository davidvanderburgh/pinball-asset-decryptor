"""PAD-1711: four showcase video modes for Godzilla, in two looks, made here from nothing.

    python scripts/make_godzilla_video_modes.py --out <folder> [--only <mode>]

Writes <folder>/<mode>/: video_mode.json, art/*.png, fonts/kaiju.ttf, sound/*.wav and *.ogg, clips/*.mp4, preview.png.
A mode folder dropped into a Godzilla project's ``modes`` folder shows in the Video modes tab, plays there, and goes
onto the card with the project's other modes. They are a showcase kept outside the app (PAD ships no game content):
every picture is drawn by scripts/gz_vm_art.py, every sound and tune synthesized, every clip rendered here.

Look A, "16-bit" (a dusk city, shaded sprites):
  gz_tokyo_twilight   AIR RAID (defend: tail whip left, claw right) -> ATOMIC BREATH (aim and fire, with heat)
                      -> TOPPLE IT (mash)
  gz_titan_clash      INCOMING! (quick dodge) -> TITAN-X (boss: weak points) -> BEAM LOCK (tug of war)
Look B, "8-bit home computer" (fat pixels, sixteen colours, scanlines):
  gz_block_city       FEEDING TIME (catch) -> MONSTER STOMP (rhythm) -> ROAR BACK (button sequence from memory)
  gz_bay_run          CROSS THE BAY (chase in lanes) -> BRACE! (hold shield) -> STOMP ASHORE (alternate)

Twelve game kinds between them. Needs ffmpeg, numpy, Pillow and fontTools.
"""
import copy
import os
import shutil
import sys

import numpy as np
from PIL import Image, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import gz_vm_art as G  # noqa: E402
import make_video_mode_starters as MS  # noqa: E402
from pinball_decryptor.core.video_mode import document as D, kinds_buttons as K2  # noqa: E402

RATE = MS.RATE
W, H = 1360, 768


# ---- sound -------------------------------------------------------------------------------------------------------
def roar():
    """The monster's roar, synthesized: a falling growl with a rasp in it."""
    n = int(1.3 * RATE)
    t = np.arange(n) / RATE
    f = 250 * np.exp(-t * 1.1) + 60
    x = 0.6 * MS.osc("saw", f, n) + 0.4 * MS.osc("square", f * 1.498, n)
    x *= 0.6 + 0.4 * np.sin(2 * np.pi * 31 * t)
    x += 0.5 * MS.lowpass(MS.noise(n, 7), 1800)
    e = np.minimum(1.0, t / 0.06) * np.exp(-np.maximum(0, t - 0.5) / 0.3)
    return np.tanh(MS.lowpass(x, 2600) * e * 1.6) * 0.8


def chip_song(bpm, bars, chords, seed, intro_bars=0):
    """A tune in the manner of an 8-bit home computer's sound chip: a pulse lead in fast arpeggios, a triangle bass,
    a noise drum. ``chords``: (root midi, minor) a bar. Beat 0 is at 0 s."""
    beat = 60.0 / bpm
    n = int((bars * 4 * beat + 0.5) * RATE)
    buf = np.zeros(n)
    for bar in range(bars):
        root, minor = chords[bar % len(chords)]
        triad = [root, root + (3 if minor else 4), root + 7, root + 12]
        t0 = bar * 4 * beat
        quiet = bar < intro_bars
        for b in range(4):
            at = (t0 + b * beat) * RATE
            dn = int(0.09 * RATE)                                     # drums: a thump on the beat, noise off it
            tt = np.arange(dn) / RATE
            MS.mix_at(buf, 0.6 * MS.osc("tri", 150 * np.exp(-tt * 30) + 50, dn) * np.exp(-tt * 28), at)
            if b in (1, 3) and not quiet:
                MS.mix_at(buf, 0.35 * MS.noise(dn, seed + b) * np.exp(-tt * 40), at)
            MS.mix_at(buf, 0.12 * MS.noise(dn // 3, seed + 9 + b) * np.exp(-tt[:dn // 3] * 90), at + 0.5 * beat * RATE)
            for e in range(2):                                        # bass on the eighths
                bn = int(0.5 * beat * RATE * 0.85)
                MS.mix_at(buf, 0.42 * MS.osc("tri", MS.hz(root - 24 + (12 if e else 0)), bn) * MS.env(bn, 0.002, 0.2),
                          at + e * 0.5 * beat * RATE)
        if not quiet:
            seq = [0, 2, 1, 3, 2, 1, 3, 2] if bar % 2 else [0, 1, 2, 3, 2, 1, 2, 3]
            for i in range(16):                                       # lead: sixteenths up and down the chord
                m = triad[seq[i % 8]] + (12 if (bar % 4 == 3 and i >= 8) else 0)
                ln = int(beat / 4 * RATE * 0.9)
                tt = np.arange(ln) / RATE
                duty = 0.5 + 0.3 * np.sin(2 * np.pi * 5 * (t0 + i * beat / 4 + tt))
                p = (MS.hz(m + 12) * tt) % 1.0
                MS.mix_at(buf, 0.16 * np.where(p < duty, 1.0, -1.0) * MS.env(ln, 0.002, 0.09), (t0 + i * beat / 4) * RATE)
    peak = np.max(np.abs(buf)) or 1.0
    q = np.round(np.tanh(buf / peak * 1.3) * 24) / 24.0                # a little grit: few levels
    return q * 0.8


def sounds(out, music, effects, chip=False):
    """Write the mode's music ({id: (file, samples, bpm, loop)}) and effects ({id: (kind or samples, volume, role)});
    return the document's sounds list."""
    snd = os.path.join(out, "sound")
    os.makedirs(snd, exist_ok=True)
    rows = []
    for sid, (x, bpm, loop) in music.items():
        MS.write_ogg(os.path.join(snd, sid + ".ogg"), x)
        rows.append({"id": sid, "file": "sound/%s.ogg" % sid, "role": "music", "volume": 0.8, "loop": loop,
                     "fade_s": 1.0, "tempo_bpm": bpm, "beat_offset_s": 0.0, "beats_per_bar": 4})
    for sid, (what, vol, role) in effects.items():
        x = MS.sfx(what) if isinstance(what, str) else what
        if chip:
            x = np.round(x * 12) / 12.0
        MS.write_wav(os.path.join(snd, sid + ".wav"), x)
        rows.append({"id": sid, "file": "sound/%s.wav" % sid, "role": role, "volume": vol})
    return rows


# ---- the document's shared parts ---------------------------------------------------------------------------------
def pic(pid, img, out, anchor=(0.5, 0.5), frames=1, hitbox=None, animations=None, frame_w=0):
    path = os.path.join(out, "art", pid + ".png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, optimize=True)
    p = {"id": pid, "file": "art/%s.png" % pid, "anchor": [anchor[0], anchor[1]]}
    if frames > 1:                                   # a sheet, in rows of up to 2048 px (G.sheet)
        fw = frame_w or img.width // frames
        rows = -(-frames // (img.width // fw))
        p.update(frame_w=fw, frame_h=img.height // rows, frames=frames)
    if hitbox:
        p["hitbox"] = hitbox
    if animations:
        p["animations"] = animations
    return p


def box(x, y, w, h):
    return {"shape": "box", "x": x, "y": y, "w": w, "h": h}


def circle(r, x=0, y=0):
    return {"shape": "circle", "x": x, "y": y, "r": r}


def bg(picture, speed=0, y=0, tile=False):
    layer = {"picture": picture, "speed": speed, "y": y}
    if tile:
        layer["tile"] = True
    return layer


LOOKS = {
    "a": {"ink": "#ffffff", "hi": "#ffe14d", "grad": "#ff7a1a", "line": "#0e0c18", "hp": "#3be04a", "bad": "#ff4030",
          "glyph": "#ffffff", "accent": "#58d8ff", "bar": "#58d8ff", "bar2": "#ff5a3c", "name": "#ff5a3c"},
    "b": {"ink": "#ffffff", "hi": "#b8c76f", "grad": "#b8c76f", "line": "#000000", "hp": "#9ad284", "bad": "#9a6759",
          "glyph": "#6c5eb5", "accent": "#b8c76f", "bar": "#6c5eb5", "bar2": "#9a6759", "name": "#70a4b2"},
}


def hud(look, where, extra=()):
    """The HUD both looks share: who and their health top left, the clock in the middle, the score top right, the
    three buttons along the foot. ``where``: the place name under the clock."""
    c = LOOKS[look]
    words = {"font": "hud", "colour": c["ink"], "outline": c["line"], "shadow": c["line"] + "a0"}
    parts = [
        {"id": "who", "part": "text", "x": 28, "y": 12, "text": "GODZILLA", "align": "left", **dict(words, colour=c["name"])},
        {"id": "hp", "part": "health", "x": 28, "y": 54, "w": 330, "h": 22, "look": "pips" if look == "b" else "bar",
         "colour": c["hp"], "accent": c["ink"], "danger": c["bad"], "low": 0.34},
        {"id": "place", "part": "text", "x": 680, "y": 12, "text": where, "align": "centre", **dict(words, colour=c["hi"])},
        {"id": "clock", "part": "timer", "x": 680, "y": 50, "align": "centre", **words, "danger": c["bad"]},
        {"id": "progress", "part": "progress", "x": 480, "y": 92, "w": 400, "h": 6, "colour": c["ink"]},
        {"id": "score", "part": "score", "x": 1332, "y": 12, "align": "right", "count_up": 0.4, "pop": True, **words},
        {"id": "combo", "part": "combo", "x": 1332, "y": 50, "align": "right", "pop": True, **dict(words, colour=c["hi"])},
        {"id": "plus", "part": "popup", "x": 680, "y": 300, "font": "small", "colour": c["hi"], "outline": c["line"]},
        {"id": "prompts", "part": "prompts", "x": 0, "y": 716, "w": 1360, "h": 52, "look": "glyphs", "font": "prompt",
         "colour": c["glyph"], "accent": c["accent"], "outline": c["line"]},
        {"id": "callout", "part": "callout", "x": 680, "y": 190, "font": "big", "colour": c["hi"], "outline": c["line"],
         "shadow": c["line"] + "a0", **({"gradient": c["grad"]} if look == "a" else {})},
    ]
    return parts + list(extra)


def meter_bar(look, mid, value, phase, y=120):
    c = LOOKS[look]
    return {"id": mid, "part": "meter", "x": 380, "y": y, "w": 600, "h": 30, "value": value, "look": "bar",
            "colour": c["bar"], "accent": c["ink"], "phases": [phase], "zones": [{"from": 0.0, "to": 0.2, "colour": c["bar2"]}]}


def style(look):
    s = {"shake": True, "shake_amount": 1.0, "flash": True, "particles": True, "trails": True, "hit_stop": look == "a",
         "hit_stop_frames": 3, "squash": look == "a", "blink": True, "popups": True, "count_up": True, "pulse": True,
         "crt": False, "transition": "white_flash" if look == "a" else "wipe", "transition_s": 0.35,
         "bursts": {"kill": "boom", "hurt": "debris", "pickup": "glow", "hit": "spark", "fire": "none", "boss": "boom"},
         "preset": "arcade" if look == "a" else "retro_pixel"}
    return s


def particles(look):
    """One burst of its own a look: look A's fireball, look B's few big square sparks."""
    if look == "a":
        return [{"id": "boom", "preset": "spark", "count": 26, "speed": [120, 520], "life_s": 0.55, "size": 14, "size_end": 2,
                 "gravity": 500, "colour": "#fff2a0", "colour_end": "#ff5a1e", "blend": "add", "glow": 2}]
    return [{"id": "boom", "preset": "debris", "count": 10, "speed": [140, 420], "life_s": 0.5, "size": 16, "size_end": 16,
             "gravity": 300, "colour": "#b8c76f", "colour_end": "#9a6759", "blend": "normal"}]


def base(slug, title, look, notes, seed):
    doc = D.new(slug, title)
    doc.update(notes=notes, seed=seed)
    doc["stage"].update(background="#000000", safe={"x": 40, "y": 24, "w": 1280, "h": 720}, dots={"band_top": 214})
    doc["assets"] = {"pictures": [], "sounds": [], "particles": particles(look),
                     "fonts": [{"id": "hud", "face": "PAD Kaiju Pixel", "file": "fonts/kaiju.ttf", "size": 34, "outline": 4},
                               {"id": "small", "face": "PAD Kaiju Pixel", "file": "fonts/kaiju.ttf", "size": 24, "outline": 3},
                               {"id": "big", "face": "PAD Kaiju Pixel", "file": "fonts/kaiju.ttf", "size": 72, "outline": 6},
                               # the button prompts: the tug's two captions stand 150 px apart, so a narrow size
                               {"id": "prompt", "face": "PAD Kaiju Pixel", "file": "fonts/kaiju.ttf", "size": 17, "outline": 2}]}
    doc["things"], doc["values"], doc["phases"] = [], [], []
    doc["style"] = style(look)
    doc["combo"] = {"window_s": 1.5, "every": 4, "max": 4}
    doc["entry"] = {"declinable": True, "decline_score": 2000000, "skip_clips": "double_flip", "from_attract": True}
    doc["levels"] = {"carry": "player", "max_level": 5, "speed_step_pct": 10, "pay_step_pct": 25}
    doc["operator"] = {"can_turn_off": True, "length_pct_min": 50, "length_pct_max": 150}
    doc["editor"] = {"zoom": "fit", "grid": 8}
    return doc


def flow(doc, tries=None):
    """Intro clip, the phases in order (a lost phase goes to the lost clip), the won and lost clips, the ends."""
    ids = [p["id"] for p in doc["phases"]]
    cards = [{"id": "c_intro", "card": "clip", "clip": "intro", "then": "c_" + ids[0]}]
    for i, pid in enumerate(ids):
        c = {"id": "c_" + pid, "card": "phase", "phase": pid, "won": "c_" + ids[i + 1] if i + 1 < len(ids) else "c_won",
             "lost": "c_lost"}
        if tries and pid in tries:
            c["tries"] = tries[pid]
        cards.append(c)
    cards += [{"id": "c_won", "card": "clip", "clip": "won_clip", "then": "e_won"},
              {"id": "c_lost", "card": "clip", "clip": "lost_clip", "then": "e_lost"},
              {"id": "e_won", "card": "end", "outcome": "won"}, {"id": "e_lost", "card": "end", "outcome": "lost"}]
    doc["flow"] = {"start": "c_intro", "cards": cards}
    doc["assets"]["clips"] = [{"id": "intro", "file": "clips/intro.mp4"}, {"id": "won_clip", "file": "clips/won.mp4"},
                              {"id": "lost_clip", "file": "clips/lost.mp4", "skippable": True}]


def clips(out, scene, titles, accent):
    (it, isub), (wt, wsub), (lt, lsub) = titles
    MS.clip(os.path.join(out, "clips", "intro.mp4"), scene, it, isub, accent)
    MS.clip(os.path.join(out, "clips", "won.mp4"), scene, wt, wsub, (255, 220, 90), "won")
    MS.clip(os.path.join(out, "clips", "lost.mp4"), scene, lt, lsub, (255, 80, 70), "lost")


def pays(boss_phase, last_phase, best):
    return {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 10,
            "awards": [{"when": "each_kill", "award": "score", "amount": 5000},
                       {"when": "phase_won", "phase": boss_phase, "award": "add_a_ball", "amount": 1},
                       {"when": "phase_won", "phase": last_phase, "award": "light_jackpot", "amount": 1},
                       {"when": "flawless", "award": "score", "amount": 5000000},
                       {"when": "won", "award": "saved_value", "name": best, "amount": 1}]}


def finish(out, doc, scene, sprites=()):
    MS.preview(os.path.join(out, "preview.png"), scene, list(sprites))
    D.save(os.path.join(out, "video_mode.json"), doc)
    return doc


NOTE = ("A PAD-1711 showcase video mode for Godzilla, look %s. Every picture is drawn by a script, every sound "
        "synthesized, every clip rendered: nothing here is taken from a game or a film.")


# ==== look A: Tokyo Twilight =========================================================================================
def gz_side_a(out):
    return pic("gz", G.gz_a_sheet(), out, anchor=(0.5, 0.5), frames=6, frame_w=464, hitbox=box(-120, -150, 240, 340),
               animations=[{"id": "idle", "frames": [0, 1], "fps": 2, "loop": True},
                           {"id": "whip", "frames": [2, 2, 2, 0], "fps": 12, "loop": False},
                           {"id": "claw", "frames": [3, 3, 3, 0], "fps": 12, "loop": False},
                           {"id": "roar", "frames": [4, 5], "fps": 8, "loop": True}])


def tokyo_twilight(out):
    doc = base("gz-tokyo-twilight", "Godzilla: Tokyo Twilight", "a", NOTE % "A (16-bit)", 1711)
    a = doc["assets"]
    dusk, fire, topple = G.scene_a("dusk"), G.scene_a("fire"), G.scene_a("topple")
    a["pictures"] = [
        pic("dusk", dusk, out, (0, 0)), pic("fire", fire, out, (0, 0)), pic("topple", topple, out, (0, 0)),
        gz_side_a(out),
        pic("heli", G.heli_a(), out, frames=2, hitbox=circle(40), animations=[{"id": "spin", "frames": [0, 1], "fps": 16, "loop": True}]),
        pic("missile", G.missile_a(), out, frames=2, hitbox=circle(30), animations=[{"id": "burn", "frames": [0, 1], "fps": 14, "loop": True}]),
        pic("sight", G.sight_a(), out, hitbox=circle(16))]
    doc["values"] = [{"id": "heat", "type": "meter", "start": 0, "min": 0, "max": 100},
                     {"id": "power", "type": "meter", "start": 0, "min": 0, "max": 100},
                     {"id": "rest", "type": "timer", "start": 0, "min": 0, "max": 5}]
    doc["things"] = [
        {"id": "gz", "picture": "gz", "animation": "idle", "team": "player", "depth": 10},
        {"id": "gz_roar", "picture": "gz", "animation": "roar", "team": "scenery", "depth": 4},
        {"id": "heli", "picture": "heli", "animation": "spin", "team": "enemy", "health": 1, "points": 300},
        {"id": "missile", "picture": "missile", "animation": "burn", "team": "enemy", "health": 1, "points": 500,
         "mover": {"type": "straight", "speed": 105, "direction": 90}, "trail": {"particles": "smoke", "every_s": 0.12}},
        {"id": "sight", "picture": "sight", "team": "scenery", "depth": 30, "blend": "add"}]
    xs = [520, 980, 700, 1180, 440, 860, 1080, 620, 1240, 760, 500, 940]
    doc["phases"] = [
        {"id": "raid", "kind": "defend", "title": "AIR RAID", "objective": "Left: tail whip. Right: claw.", "length_s": 0,
         "music": "city", "background": [bg("dusk")],
         "settings": {"enemy": "heli", "from": "sides", "speed": 300, "every_s": 1.0, "count": 18, "reach": 320, "let_through": 3},
         "place": [{"thing": "gz", "x": 680, "y": 392}],
         "rules": [{"when": {"event": "pressed", "button": "left"},
                    "then": [{"do": "animate", "on": "all", "target": "gz", "animation": "whip"}, {"do": "set_value", "target": "rest", "value": 0.4}]},
                   {"when": {"event": "pressed", "button": "right"},
                    "then": [{"do": "animate", "on": "all", "target": "gz", "animation": "claw"}, {"do": "set_value", "target": "rest", "value": 0.4}]},
                   {"when": {"event": "timer_ends", "a": "rest"}, "then": [{"do": "animate", "on": "all", "target": "gz", "animation": "idle"}]}],
         "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}], "ramp": {"speed_from": 1, "speed_to": 1.45, "curve": "linear"}},
        {"id": "breath", "kind": "aim", "title": "ATOMIC BREATH", "objective": "Burn the missiles before they land", "length_s": 34,
         "music": "city", "background": [bg("fire")],
         "settings": {"sight": "sight", "move": "steer", "sweep_path": [[400, 330], [820, 240], [1260, 330]], "sweep_s": 2.5,
                      "steer_speed": 950, "fire": "hold", "fire_per_s": 7, "heat": "heat", "heat_per_s": 38, "cool_per_s": 32,
                      "overheat_lock_s": 1.4},
         "place": [{"thing": "gz_roar", "x": 190, "y": 392}, {"thing": "sight", "x": 820, "y": 240}],
         "spawns": [{"thing": "missile", "at_s": 1 + 1.7 * k, "x": x, "y": -50} for k, x in enumerate(xs)],
         "win": [{"when": "kills", "value": 9}], "lose": [{"when": "misses", "value": 3}, {"when": "time_up"}],
         "ramp": {"speed_from": 1, "speed_to": 1.5, "curve": "in"}},
        {"id": "topple", "kind": "mash", "title": "TOPPLE IT", "objective": "Mash Action to bring it down!", "length_s": 10,
         "music": "push", "background": [bg("topple")],
         "settings": {"meter": "power", "button": "action", "per_press": 6, "drain_per_s": 15, "goal": 100},
         "win": [{"when": "goal"}], "lose": [{"when": "time_up"}]}]
    doc["hud"] = hud("a", "LEVEL 1  TOKYO", [meter_bar("a", "heat_bar", "heat", "breath", 664), meter_bar("a", "power_bar", "power", "topple")])
    a["sounds"] = sounds(out, {"city": (MS.song(132, 10, [(52, True), (55, False), (50, True), (47, False)], 41, intro_bars=1), 132, True),
                               "push": (MS.song(150, 6, [(45, True), (45, True), (48, False), (50, False)], 42, drive=1.3), 150, True)},
                         {"swipe": ("whoosh", 0.8, "effect"), "boom": ("boom", 1.0, "effect"), "hurt": ("hurt", 1.0, "effect"),
                          "zap": ("laser", 0.5, "effect"), "roar": (roar(), 1.0, "callout"), "win": ("go", 1.0, "effect")})
    doc["cues"] = [{"on": "fire", "sound": "swipe"}, {"on": "kill", "sound": "boom"}, {"on": "hurt", "sound": "hurt"},
                   {"on": "phase_start", "sound": "roar", "duck_music": True}, {"on": "phase_won", "sound": "win"}]
    flow(doc)
    doc["pays"] = pays("breath", "topple", "tokyo_twilight_best")
    MS.font = lambda size: ImageFont.truetype(os.path.join(out, "fonts", "kaiju.ttf"), size)
    clips(out, topple, (("TOKYO TWILIGHT", "THE CITY SENDS EVERYTHING IT HAS."), ("TOKYO FALLS", "NOTHING IS LEFT STANDING."),
                        ("DRIVEN BACK", "THE SEA TAKES YOU HOME.")), (90, 210, 255))
    return finish(out, doc, topple)


# ==== look A: Titan Clash ============================================================================================
def titan_clash(out):
    doc = base("gz-titan-clash", "Godzilla: Titan Clash", "a", NOTE % "A (16-bit)", 1712)
    a = doc["assets"]
    night, beams = G.scene_a("night"), G.scene_a("beams")
    stand = G.scene_a("standoff")
    a["pictures"] = [
        pic("night", night, out, (0, 0)), pic("standoff", stand, out, (0, 0)), pic("beams", beams, out, (0, 0)),
        pic("mech", G.mech_a(), out, hitbox=box(-200, -200, 400, 420)),
        pic("gz_back", G.gz_back_a(), out, anchor=(0.5, 0.6), frames=2, hitbox=box(-80, -60, 160, 110),
            animations=[{"id": "glow", "frames": [0, 1], "fps": 4, "loop": True}]),
        pic("orb", G.orb_a(), out, hitbox=circle(18)), pic("sight", G.sight_a((255, 230, 120)), out, hitbox=circle(16))]
    doc["values"] = [{"id": "pull", "type": "meter", "start": 50, "min": 0, "max": 100}]
    doc["things"] = [
        {"id": "titan", "picture": "mech", "team": "enemy", "health": 6, "points": 25000, "depth": 2,
         "mover": {"type": "orbit", "speed": 40, "radius": 14}},
        {"id": "sight", "picture": "sight", "team": "scenery", "depth": 20, "blend": "add"},
        {"id": "gz_back", "picture": "gz_back", "animation": "glow", "team": "player", "health": 5, "depth": 10},
        {"id": "orb", "picture": "orb", "team": "enemy_shot", "blend": "add",
         "mover": {"type": "home", "target": "gz_back", "speed": 290, "turn_per_s": 80}, "trail": {"particles": "spark", "every_s": 0.1}}]
    doc["phases"] = [
        {"id": "incoming", "kind": "dodge", "title": "INCOMING!", "objective": "Press the side its fist comes from",
         "music": "dread", "background": [bg("standoff")],
         "settings": {"buttons": ["left", "right", "action"], "tell_s": 0.8, "window_s": 0.6, "count": 8},
         "win": [{"when": "goal"}], "lose": [{"when": "misses", "value": 3}]},
        {"id": "titan", "kind": "boss", "title": "TITAN-X", "objective": "Action as the sight crosses an open cannon", "length_s": 50,
         "music": "fight", "background": [bg("night")],
         "settings": {"boss": "titan", "hit_with": "sight", "sight": "sight", "stages": 2,
                      "weak_points": [{"x": -192, "y": -152, "r": 46, "hits": 2, "open_s": 2.0, "closed_s": 1.4, "offset_s": 0},
                                      {"x": 0, "y": -184, "r": 46, "hits": 2, "open_s": 2.0, "closed_s": 1.4, "offset_s": 0.7},
                                      {"x": 192, "y": -152, "r": 46, "hits": 2, "open_s": 2.0, "closed_s": 1.4, "offset_s": 1.4}],
                      "attacks": [{"thing": "orb", "every_s": 3.2, "aim": "player"}]},
         "place": [{"thing": "titan", "x": 680, "y": 330}, {"thing": "sight", "x": 680, "y": 170}, {"thing": "gz_back", "x": 680, "y": 668}],
         "win": [{"when": "boss_down"}], "lose": [{"when": "health_gone"}, {"when": "time_up"}]},
        {"id": "beams", "kind": "tug", "title": "BEAM LOCK", "objective": "Hold the flipper shown and mash Action", "length_s": 40,
         "music": "fight", "background": [bg("beams")],
         "settings": {"meter": "pull", "hold": "shown", "switch_every_s": 4, "per_press": 2, "pull_back_per_s": 8,
                      "shake_every_s": 5, "shake_pairs": 4, "goal": 100},
         "win": [{"when": "goal"}], "lose": [{"when": "time_up"}]}]
    doc["hud"] = hud("a", "LEVEL 2  DOWNTOWN", [meter_bar("a", "pull_bar", "pull", "beams")])
    a["sounds"] = sounds(out, {"dread": (MS.song(100, 8, [(45, True), (46, False), (45, True), (43, False)], 43, lead=False), 100, True),
                               "fight": (MS.song(140, 10, [(50, True), (46, False), (53, False), (48, False)], 44, drive=1.2), 140, True)},
                         {"zap": ("laser", 0.6, "effect"), "boom": ("boom", 1.0, "effect"), "hurt": ("hurt", 1.0, "effect"),
                          "clang": ("block", 0.9, "effect"), "miss": ("miss", 0.9, "effect"), "roar": (roar(), 1.0, "callout"),
                          "win": ("go", 1.0, "effect")})
    doc["cues"] = [{"on": "fire", "sound": "zap"}, {"on": "hit", "sound": "clang"}, {"on": "kill", "sound": "boom"},
                   {"on": "hurt", "sound": "hurt"}, {"on": "prompt_good", "sound": "clang"}, {"on": "prompt_perfect", "sound": "clang"},
                   {"on": "prompt_miss", "sound": "miss"}, {"on": "phase_start", "sound": "roar", "duck_music": True},
                   {"on": "phase_won", "sound": "win"}]
    flow(doc, {"titan": 2})
    doc["pays"] = pays("titan", "beams", "titan_clash_best")
    MS.font = lambda size: ImageFont.truetype(os.path.join(out, "fonts", "kaiju.ttf"), size)
    clips(out, stand, (("TITAN CLASH", "THEY BUILT A MACHINE TO STOP YOU."), ("SCRAP METAL", "TITAN-X IS A HEAP OF PARTS."),
                       ("OVERPOWERED", "THE MACHINE STANDS OVER YOU.")), (255, 110, 80))
    return finish(out, doc, beams)


# ==== look B: Block City =============================================================================================
def block_city(out):
    doc = base("gz-block-city", "Godzilla: Block City", "b", NOTE % "B (8-bit home computer)", 1713)
    a = doc["assets"]
    city, dim = G.scene_b("city"), G.scene_b("city_dim")
    a["pictures"] = [
        pic("city", city, out, (0, 0)), pic("city_dim", dim, out, (0, 0)),
        pic("gz_top", G.gz_back_b(), out, anchor=(0.5, 0.5), frames=2, hitbox=box(-90, -70, 180, 110),
            animations=[{"id": "grab", "frames": [0, 1], "fps": 4, "loop": True}]),
        pic("barrel", G.barrel_b(), out, hitbox=circle(28)), pic("bomb", G.bomb_b(), out, hitbox=circle(26))]
    doc["things"] = [
        {"id": "gz_top", "picture": "gz_top", "animation": "grab", "team": "player", "health": 3, "depth": 10},
        {"id": "barrel", "picture": "barrel", "team": "pickup", "points": 500},
        {"id": "bomb", "picture": "bomb", "team": "enemy"}]
    bpm, bars = 120, 16
    chart = K2.rhythm_chart(bars, seed=1711)
    doc["phases"] = [
        {"id": "feed", "kind": "catch", "title": "FEEDING TIME", "objective": "Catch the barrels, not the bombs", "length_s": 0,
         "music": "town", "background": [bg("city")],
         "settings": {"catcher": "gz_top", "move": "lanes", "lanes": 3, "speed": 1500, "misses_allowed": 4, "fall_speed": 310},
         "place": [{"thing": "gz_top", "x": 680, "y": 640}],
         "spawns": [{"thing": "barrel", "at_s": 1.0, "every_s": 3.0, "count": 6, "lane": 0},
                    {"thing": "barrel", "at_s": 2.0, "every_s": 3.0, "count": 6, "lane": 2},
                    {"thing": "barrel", "at_s": 3.0, "every_s": 3.0, "count": 6, "lane": 1},
                    {"thing": "bomb", "at_s": 4.5, "every_s": 4.5, "count": 3, "lane": 0},
                    {"thing": "bomb", "at_s": 6.0, "every_s": 4.5, "count": 3, "lane": 2}],
         "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}], "ramp": {"speed_from": 1, "speed_to": 1.5, "curve": "in"}},
        {"id": "stomp", "kind": "rhythm", "title": "MONSTER STOMP", "objective": "Press each button as it reaches the line",
         "background": [bg("city_dim")],
         "settings": {"music": "stomp", "tempo_bpm": bpm, "offset_ms": 0, "travel_beats": 2, "perfect_ms": 45, "good_ms": 100,
                      "chart": chart},
         "win": [{"when": "accuracy", "value": 70}], "lose": [{"when": "misses", "value": 14}]},
        {"id": "echo", "kind": "sequence", "title": "ROAR BACK", "objective": "Watch the run, then press it back",
         "music": "town", "background": [bg("city_dim")],
         "settings": {"length": 4, "shown": False, "flash_s": 2, "per_press_s": 1.5, "rounds": 3},
         "win": [{"when": "goal"}], "lose": [{"when": "misses", "value": 3}]}]
    doc["hud"] = hud("b", "BLOCK CITY")
    last = max(n["beat"] + n.get("hold_beats", 0) for n in chart)
    sbars = int(np.ceil((last + 6) / 4.0))
    a["sounds"] = sounds(out, {"town": (chip_song(112, 8, [(57, True), (53, False), (48, False), (55, False)], 51), 112, True),
                               "stomp": (chip_song(bpm, sbars, [(52, True), (52, True), (48, False), (50, False)], 52, intro_bars=1), bpm, False)},
                         {"get": ("pickup", 0.9, "effect"), "boom": ("boom", 0.9, "effect"), "hurt": ("hurt", 0.9, "effect"),
                          "thud": ("punch", 1.0, "effect"), "miss": ("miss", 0.9, "effect"), "roar": (roar(), 0.9, "callout"),
                          "win": ("go", 1.0, "effect")}, chip=True)
    doc["cues"] = [{"on": "pickup", "sound": "get"}, {"on": "hurt", "sound": "hurt"}, {"on": "prompt_perfect", "sound": "thud"},
                   {"on": "prompt_good", "sound": "thud"}, {"on": "prompt_miss", "sound": "miss"},
                   {"on": "phase_start", "sound": "roar", "duck_music": True}, {"on": "phase_won", "sound": "win"}]
    flow(doc)
    doc["pays"] = pays("stomp", "echo", "block_city_best")
    MS.font = lambda size: ImageFont.truetype(os.path.join(out, "fonts", "kaiju.ttf"), size)
    clips(out, dim, (("BLOCK CITY", "LOAD \"MONSTER\",8,1   RUN"), ("CITY FLATTENED", "READY."), ("?OUT OF MONSTER ERROR", "READY.")),
          (108, 94, 181))
    return finish(out, doc, dim)


# ==== look B: Bay Run ================================================================================================
def bay_run(out):
    doc = base("gz-bay-run", "Godzilla: Bay Run", "b", NOTE % "B (8-bit home computer)", 1714)
    a = doc["assets"]
    shore = G.scene_b("shore")
    a["pictures"] = [
        pic("bay_sky", G.bay_sky_b(), out, (0, 0)), pic("bay_water", G.bay_water_b(), out, (0, 0)), pic("shore", shore, out, (0, 0)),
        pic("swim", G.swim_b(), out, anchor=(0.5, 0.75), frames=2, hitbox=box(-120, -50, 250, 70),
            animations=[{"id": "swim", "frames": [0, 1], "fps": 4, "loop": True}]),
        pic("gunboat", G.gunboat_b(), out, anchor=(0.5, 0.75), hitbox=box(-110, -30, 220, 40)),
        pic("mine", G.mine_b(), out, anchor=(0.5, 0.7), hitbox=circle(26)),
        pic("fire", G.fire_b(), out, hitbox=box(-36, -14, 72, 28)),
        pic("barrel", G.barrel_b(), out, anchor=(0.5, 0.7), hitbox=circle(30))]
    doc["values"] = [{"id": "stride", "type": "meter", "start": 0, "min": 0, "max": 100},
                     {"id": "barrels", "type": "counter", "start": 0, "min": 0, "max": 99}]
    doc["things"] = [
        {"id": "swimmer", "picture": "swim", "animation": "swim", "team": "player", "health": 5, "depth": 10},
        {"id": "fire", "picture": "fire", "team": "player_shot", "depth": 9, "mover": {"type": "straight", "speed": 1300, "direction": 0}},
        {"id": "gunboat", "picture": "gunboat", "team": "enemy", "health": 1, "points": 500, "mover": {"type": "scroll", "speed": 380}},
        {"id": "mine", "picture": "mine", "team": "enemy_shot", "mover": {"type": "scroll", "speed": 470}},
        {"id": "barrel", "picture": "barrel", "team": "pickup", "points": 1000, "mover": {"type": "scroll", "speed": 470}}]
    doc["phases"] = [
        {"id": "bay", "kind": "chase", "title": "CROSS THE BAY", "objective": "Flippers change lane, Action breathes fire", "length_s": 32,
         "music": "bay", "background": [bg("bay_sky", -40, 0, True), bg("bay_water", -470, 300, True)],
         "settings": {"player": "swimmer", "steer": "lanes", "lanes": 3, "steer_speed": 1600, "fire": "action", "shot": "fire",
                      "fire_per_s": 3, "scroll_speed": 470, "health": 5, "hurt_blink_s": 1.0, "jump": "none", "jump_s": 0.7},
         "place": [{"thing": "swimmer", "x": 300, "y": 534}],
         "spawns": [{"thing": "gunboat", "at_s": 2.0, "every_s": 4.2, "count": 7, "x": 1500, "lane": 1},
                    {"thing": "gunboat", "at_s": 4.1, "every_s": 5.3, "count": 5, "x": 1500, "lane": 0},
                    {"thing": "gunboat", "at_s": 6.3, "every_s": 6.1, "count": 4, "x": 1500, "lane": 2},
                    {"thing": "mine", "at_s": 3.2, "every_s": 3.7, "count": 7, "x": 1440, "lane": 2},
                    {"thing": "mine", "at_s": 5.0, "every_s": 4.9, "count": 5, "x": 1440, "lane": 0},
                    {"thing": "barrel", "at_s": 7.5, "every_s": 6.5, "count": 4, "x": 1440, "lane": 1}],
         "win": [{"when": "survive_s", "value": 32}], "lose": [{"when": "health_gone"}],
         "ramp": {"speed_from": 1, "speed_to": 1.35, "curve": "in"}},
        {"id": "brace", "kind": "shield", "title": "BRACE!", "objective": "Hold Action while the guns fire",
         "music": "shore", "background": [bg("shore")],
         "settings": {"button": "action", "tell_s": 0.8, "hold_s": 1.2, "count": 5},
         "win": [{"when": "goal"}], "lose": [{"when": "misses", "value": 3}]},
        {"id": "ashore", "kind": "alternate", "title": "STOMP ASHORE", "objective": "Left, right, left, right!", "length_s": 10,
         "music": "shore", "background": [bg("shore")],
         "settings": {"meter": "stride", "per_pair": 8, "drain_per_s": 12, "start_side": "either", "goal": 100},
         "win": [{"when": "goal"}], "lose": [{"when": "time_up"}]}]
    c = LOOKS["b"]
    doc["hud"] = hud("b", "THE BAY", [meter_bar("b", "stride_bar", "stride", "ashore"),
                                      {"id": "barrels_n", "part": "counter", "x": 28, "y": 96, "value": "barrels", "font": "small",
                                       "text": "BARRELS {n}", "colour": c["hi"], "outline": c["line"], "phases": ["bay"]}])
    doc["phases"][0]["rules"] = [{"when": {"event": "touch", "a": "swimmer", "b": "barrel"},
                                  "then": [{"do": "change_value", "target": "barrels", "value": 1}]}]
    a["sounds"] = sounds(out, {"bay": (chip_song(136, 8, [(50, True), (46, False), (53, False), (48, False)], 53, intro_bars=1), 136, True),
                               "shore": (chip_song(104, 8, [(45, True), (45, True), (41, False), (43, False)], 54), 104, True)},
                         {"flame": ("laser", 0.5, "effect"), "boom": ("boom", 0.9, "effect"), "hurt": ("hurt", 0.9, "effect"),
                          "get": ("pickup", 0.9, "effect"), "clang": ("block", 0.9, "effect"), "miss": ("miss", 0.9, "effect"),
                          "roar": (roar(), 0.9, "callout"), "win": ("go", 1.0, "effect")}, chip=True)
    doc["cues"] = [{"on": "fire", "sound": "flame"}, {"on": "kill", "sound": "boom"}, {"on": "hurt", "sound": "hurt"},
                   {"on": "pickup", "sound": "get"}, {"on": "prompt_good", "sound": "clang"}, {"on": "prompt_perfect", "sound": "clang"},
                   {"on": "prompt_miss", "sound": "miss"}, {"on": "phase_start", "sound": "roar", "duck_music": True},
                   {"on": "phase_won", "sound": "win"}]
    flow(doc)
    doc["pays"] = pays("brace", "ashore", "bay_run_best")
    MS.font = lambda size: ImageFont.truetype(os.path.join(out, "fonts", "kaiju.ttf"), size)
    clips(out, shore, (("BAY RUN", "SOMETHING IS CROSSING THE BAY."), ("LANDFALL", "THE CITY IS YOURS."),
                       ("SUNK", "THE BAY CLOSES OVER YOU.")), (112, 164, 178))
    return finish(out, doc, shore)


MODES = [("gz_tokyo_twilight", tokyo_twilight), ("gz_titan_clash", titan_clash), ("gz_block_city", block_city),
         ("gz_bay_run", bay_run)]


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
