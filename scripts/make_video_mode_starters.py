"""PAD-1670: the three starter video modes, made here from nothing (PAD ships no game content).

    python scripts/make_video_mode_starters.py [--only <starter>] [--out <folder>]

Writes each starter into pinball_decryptor/core/video_mode/starter_games/<starter>/ (or <out>/<starter>/):
video_mode.json, art/*.png, sound/*.wav and *.ogg, clips/intro.mp4, won.mp4 and lost.mp4, preview.png; and the
catalog the New mode wizard lists them from (starter_games/catalog.json). Every picture is drawn here, every
sound and tune synthesized here, every clip rendered here; nothing is taken from a game or anyone else.

  night-harbour      a boat chase with a boss: steer and shoot, the warship's weak points, then alternate the
                     flippers to get away (the plan's worked example, docs/plans/video_mode_maker.md)
  star-hopper        a thrust flight: hold Action to climb, right flipper fires; the mothership's engines; then
                     pull away against its tractor beam
  rooftop-showdown   a rooftop fight: punches on the beat, a combination from memory, fast dodges, a shield held

Needs ffmpeg (the music is .ogg, the clips .mp4) and numpy. Regenerating changes the committed files: rerun the
starter tests' golden recordings afterwards (python tests/test_video_mode_starters.py --regenerate).
"""
import copy
import json
import math
import os
import shutil
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import vm_demo_art as NH_ART  # noqa: E402
from pinball_decryptor.core.video_mode import document as D, fonts as F, kinds as K  # noqa: E402

OUT = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "starter_games")
RATE = 32000
CLIP_W, CLIP_H, CLIP_FPS, CLIP_S = 680, 384, 30, 2.6


def ffmpeg():
    ff = shutil.which("ffmpeg")
    if not ff:
        raise SystemExit("ffmpeg is needed (the music is .ogg and the clips .mp4)")
    return ff


# ---- drawing --------------------------------------------------------------------------------------------------
def grad(w, h, stops):
    """A vertical gradient through [(t, (r, g, b)), ...]."""
    ys = np.linspace(0, 1, h)[:, None]
    out = np.zeros((h, 3))
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        m = (ys >= t0) & (ys <= t1)
        k = np.clip((ys - t0) / max(1e-6, t1 - t0), 0, 1)
        out = np.where(m, np.array(c0, float) + (np.array(c1, float) - np.array(c0, float)) * k, out)
    arr = np.repeat(out[:, None, :], w, axis=1).astype(np.uint8)
    return Image.fromarray(np.dstack([arr, np.full((h, w), 255, np.uint8)]), "RGBA")


def glow(img, colour, box, blur, ellipse=True):
    """A soft light added over img: a shape of colour blurred by blur px."""
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    (d.ellipse if ellipse else d.rectangle)(box, fill=colour)
    lay = lay.filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(img, lay)


def stars(img, n, seed, size=(1, 2), alpha=(90, 255), tile=False):
    rnd = np.random.RandomState(seed)
    d = ImageDraw.Draw(img)
    w, h = img.size
    for _ in range(n):
        x, y = rnd.randint(0, w), rnd.randint(0, h)
        r = rnd.uniform(*size) / 2
        a = int(rnd.randint(*alpha))
        c = (255, 255, 255, a) if rnd.rand() > 0.2 else (190, 210, 255, a)
        d.ellipse([x - r, y - r, x + r, y + r], fill=c)
    return img


def frames_sheet(frames):
    w, h = frames[0].size
    sheet = Image.new("RGBA", (w * len(frames), h), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.paste(f, (i * w, 0))
    return sheet


def font(size):
    try:
        return ImageFont.truetype(F.STAND_IN_FACE, size)
    except OSError:
        return ImageFont.load_default(size)


# ---- sound ----------------------------------------------------------------------------------------------------
def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12.0)


def env(n, a=0.005, d=0.2):
    t = np.arange(n) / RATE
    return np.minimum(1.0, t / max(a, 1e-4)) * np.exp(-t / max(d, 1e-4))


def osc(kind, f, n, phase=0.0):
    t = np.arange(n) / RATE
    p = (f * t + phase) % 1.0 if np.isscalar(f) else (np.cumsum(f) / RATE + phase) % 1.0
    if kind == "sine":
        return np.sin(2 * np.pi * p)
    if kind == "square":
        return np.where(p < 0.5, 1.0, -1.0)
    if kind == "saw":
        return 2 * p - 1
    if kind == "tri":
        return 4 * np.abs(p - 0.5) - 1
    raise ValueError(kind)


def lowpass(x, cut):
    a = math.exp(-2 * math.pi * cut / RATE)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):     # one pole; short buffers only
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def noise(n, seed):
    return np.random.RandomState(seed).uniform(-1, 1, n)


def kick(n=int(0.25 * RATE)):
    t = np.arange(n) / RATE
    f = 48 + 110 * np.exp(-t * 35)
    return 0.95 * osc("sine", f, n) * np.exp(-t * 9)


def snare(seed=3, n=int(0.2 * RATE)):
    t = np.arange(n) / RATE
    return (0.5 * noise(n, seed) + 0.35 * np.sin(2 * np.pi * 185 * t)) * np.exp(-t * 22)


def hat(seed=5, n=int(0.05 * RATE), open_=False):
    t = np.arange(n) / RATE
    x = noise(n, seed)
    x = x - np.concatenate([[0], x[:-1]])          # crude high pass
    return 0.22 * x * np.exp(-t * (30 if open_ else 110))


def mix_at(buf, x, at, gain=1.0):
    at = int(at)
    if at >= len(buf):
        return
    m = min(len(x), len(buf) - at)
    buf[at:at + m] += gain * x[:m]


def song(bpm, bars, chords, seed, drive=1.0, intro_bars=0, lead=True, swing=0.0):
    """An original tune: drums, a bass on eighths, a pad and a sixteenth arpeggio over `chords` (root midi notes of
    minor or major triads, one a bar, repeated). Beat 0 is at 0 s, so a chart's beat n is at n * 60 / bpm s."""
    beat = 60.0 / bpm
    n = int((bars * 4 * beat + 0.6) * RATE)
    buf = np.zeros(n)
    k, s = kick(), snare(seed)
    for bar in range(bars):
        root, minor = chords[bar % len(chords)]
        third = 3 if minor else 4
        triad = [root, root + third, root + 7]
        t0 = bar * 4 * beat
        quiet = bar < intro_bars
        for b in range(4):
            at = (t0 + b * beat) * RATE
            if not quiet or b == 0:
                mix_at(buf, k, at, 0.9)
            if not quiet and b in (1, 3):
                mix_at(buf, s, at, 0.7 * drive)
            for e in range(2):
                off = (0.5 + (swing if e else 0)) * beat * e
                mix_at(buf, hat(seed + b + e, open_=(e == 1 and b == 3)), at + off * RATE, 0.8 if not quiet else 0.4)
            # bass: root on the eighths, an octave up on the off-beat
            for e in range(2):
                bn = int(0.5 * beat * RATE * 0.9)
                f = hz(root - 24 + (12 if e and b % 2 else 0))
                x = 0.35 * lowpass(osc("saw", f, bn), 700) * env(bn, 0.003, 0.18)
                mix_at(buf, x, at + e * 0.5 * beat * RATE, 1.0 if not quiet else 0.6)
        # pad: the triad held through the bar
        pn = int(4 * beat * RATE)
        pad = sum(osc("saw", hz(m) * (1 + det), pn) for m in triad for det in (-0.003, 0.003))
        pad = lowpass(pad / 6.0, 1100) * np.minimum(1, np.arange(pn) / (0.25 * RATE)) * 0.22
        pad *= np.minimum(1, (pn - np.arange(pn)) / (0.05 * RATE))
        mix_at(buf, pad, t0 * RATE)
        if lead and not quiet:
            seq = [0, 1, 2, 1, 2, 3, 2, 1]
            for i in range(16):
                m = (triad + [root + 12])[seq[(i + bar) % 8]] + 12
                ln = int(beat / 4 * RATE * 0.8)
                x = 0.12 * osc("square", hz(m), ln) * env(ln, 0.002, 0.07)
                mix_at(buf, x, (t0 + i * beat / 4) * RATE)
    peak = np.max(np.abs(buf)) or 1.0
    return np.tanh(buf / peak * 1.4) * 0.8


def sfx(kind, seed=1):
    if kind == "laser":
        n = int(0.16 * RATE)
        f = np.linspace(1700, 260, n)
        return 0.5 * osc("square", f, n) * env(n, 0.001, 0.07)
    if kind == "boom":
        n = int(0.7 * RATE)
        x = lowpass(noise(n, seed), 900) * 3.0
        return np.clip(x * env(n, 0.002, 0.22) + 0.5 * kick(n), -1, 1)
    if kind == "hurt":
        n = int(0.32 * RATE)
        return 0.45 * osc("square", np.linspace(480, 140, n), n) * env(n, 0.002, 0.16)
    if kind == "pickup":
        out = []
        for m in (76, 81, 88):
            ln = int(0.08 * RATE)
            out.append(0.45 * osc("tri", hz(m), ln) * env(ln, 0.002, 0.08))
        return np.concatenate(out)
    if kind == "go":
        out = np.zeros(int(0.9 * RATE))
        for i, m in enumerate((72, 76, 79, 84)):
            ln = int(0.5 * RATE)
            mix_at(out, 0.3 * osc("tri", hz(m), ln) * env(ln, 0.004, 0.25), i * 0.09 * RATE)
        return out
    if kind == "punch":
        n = int(0.18 * RATE)
        return np.clip(0.8 * kick(n) + 0.5 * lowpass(noise(n, seed), 2500) * env(n, 0.001, 0.04), -1, 1)
    if kind == "block":
        n = int(0.45 * RATE)
        x = sum(0.2 * osc("sine", f, n) for f in (523, 1307, 2210, 3170))
        return x * env(n, 0.001, 0.12)
    if kind == "whoosh":
        n = int(0.35 * RATE)
        x = noise(n, seed)
        x = x - np.concatenate([[0], x[:-1]])
        return 0.4 * x * np.sin(np.linspace(0, np.pi, n)) ** 2
    if kind == "miss":
        n = int(0.3 * RATE)
        return 0.35 * osc("saw", np.linspace(160, 90, n), n) * env(n, 0.003, 0.15)
    raise ValueError(kind)


def write_wav(path, x):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = (np.clip(x, -1, 1) * 30000).astype("<i2").tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data)


def write_ogg(path, x):
    tmp = path + ".tmp.wav"
    write_wav(tmp, x)
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", tmp, "-c:a", "libvorbis", "-q:a", "2", path], check=True)
    os.remove(tmp)


# ---- clips: a title card that moves -------------------------------------------------------------------------
def clip(path, bg, title, sub, accent, mood="intro"):
    """A short title card, CLIP_S long: the backdrop drifting, a flash, the title easing in with a glow, the line
    under it fading up, light streaks crossing. Rendered frame by frame and encoded to H.264 (no sound: the
    machine plays a mode's clip picture only)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    size_px = 76
    while size_px > 30 and ImageDraw.Draw(Image.new("RGBA", (8, 8))).textlength(title, font=font(size_px)) > CLIP_W * 0.88:
        size_px -= 4
    big, small = font(size_px), font(26)
    base = bg.convert("RGBA").resize((int(CLIP_W * 1.12), int(CLIP_H * 1.12)), Image.LANCZOS)
    n = int(CLIP_S * CLIP_FPS)
    proc = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                             "%dx%d" % (CLIP_W, CLIP_H), "-r", str(CLIP_FPS), "-i", "-", "-c:v", "libx264",
                             "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", path],
                            stdin=subprocess.PIPE)
    rnd = np.random.RandomState(len(title))
    streaks = [(rnd.uniform(0, CLIP_H), rnd.uniform(200, 600), rnd.uniform(0.2, 1.0)) for _ in range(9)]
    for i in range(n):
        t = i / CLIP_FPS
        u = t / CLIP_S
        dx = int((base.width - CLIP_W) * (u if mood != "lost" else 1 - u))
        dy = int((base.height - CLIP_H) * 0.5)
        fr = base.crop((dx, dy, dx + CLIP_W, dy + CLIP_H))
        if mood == "lost":
            grey = fr.convert("L").convert("RGBA")
            fr = Image.blend(fr, grey, min(1.0, t / 1.2) * 0.7)
        shade = Image.new("RGBA", fr.size, (0, 0, 0, 120))
        fr = Image.alpha_composite(fr, shade)
        d = ImageDraw.Draw(fr)
        for y, sp, a in streaks:
            x = (t * sp * (1.6 if mood == "won" else 1.0)) % (CLIP_W + 300) - 300
            d.line([(x, y), (x + 120 * a, y)], fill=accent + (int(90 * a),), width=2)
        k = min(1.0, t / 0.45)
        ease = 1 - (1 - k) ** 3
        size = 0.6 + 0.4 * ease
        layer = Image.new("RGBA", fr.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        tw = ld.textlength(title, font=big)
        ld.text(((CLIP_W - tw) / 2, CLIP_H * 0.30), title, font=big, fill=(255, 255, 255, int(255 * ease)))
        g = layer.filter(ImageFilter.GaussianBlur(10))
        tint = Image.new("RGBA", fr.size, accent + (0,))
        tint.putalpha(g.getchannel("A"))
        fr = Image.alpha_composite(fr, tint)
        fr = Image.alpha_composite(fr, tint)
        if size < 0.999:
            sw, sh = int(CLIP_W * size), int(CLIP_H * size)
            sc = layer.resize((sw, sh), Image.LANCZOS)
            layer = Image.new("RGBA", fr.size, (0, 0, 0, 0))
            layer.paste(sc, ((CLIP_W - sw) // 2, (CLIP_H - sh) // 2))
        fr = Image.alpha_composite(fr, layer)
        sa = max(0.0, min(1.0, (t - 0.55) / 0.4))
        d = ImageDraw.Draw(fr)
        sw2 = d.textlength(sub, font=small)
        d.text(((CLIP_W - sw2) / 2, CLIP_H * 0.62), sub, font=small, fill=(235, 240, 250, int(235 * sa)))
        d.rectangle([CLIP_W * 0.3, CLIP_H * 0.585, CLIP_W * 0.3 + CLIP_W * 0.4 * sa, CLIP_H * 0.585 + 2],
                    fill=accent + (220,))
        if t < 0.18:                                     # the flash it opens on
            fr = Image.alpha_composite(fr, Image.new("RGBA", fr.size, (255, 255, 255, int(200 * (1 - t / 0.18)))))
        if t > CLIP_S - 0.3:                            # and the fade to black it ends on
            fr = Image.alpha_composite(fr, Image.new("RGBA", fr.size, (0, 0, 0, int(255 * (t - CLIP_S + 0.3) / 0.3))))
        proc.stdin.write(fr.convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait():
        raise SystemExit("ffmpeg failed on " + path)


# ---- the flow: intro, the phases, the win and the loss ----------------------------------------------------------
def with_clips(doc, intro="intro", won="won_clip", lost="lost_clip"):
    """The flow with its cutscene cards: the intro clip first, every way to the win through the won clip, every way
    to the loss through the lost clip (skippable)."""
    a = doc.setdefault("assets", {})
    a["clips"] = [{"id": intro, "file": "clips/intro.mp4"}, {"id": won, "file": "clips/won.mp4"},
                  {"id": lost, "file": "clips/lost.mp4", "skippable": True}]
    flow = doc["flow"]
    cards = flow["cards"]
    ends = {c["outcome"]: c["id"] for c in cards if c.get("card") == "end"}
    for c in cards:
        if c.get("card") == "phase":
            if c.get("won") == ends["won"]:
                c["won"] = "c_won"
            if c.get("lost") == ends["lost"]:
                c["lost"] = "c_lost"
    first = flow["start"]
    phases = [c for c in cards if c.get("card") == "phase"]
    rest = [c for c in cards if c.get("card") == "end"]
    flow["cards"] = ([{"id": "c_intro", "card": "clip", "clip": intro, "then": first}] + phases
                     + [{"id": "c_won", "card": "clip", "clip": won, "then": ends["won"]},
                        {"id": "c_lost", "card": "clip", "clip": lost, "then": ends["lost"]}] + rest)
    flow["start"] = "c_intro"
    return doc


def rename(doc, names):
    """Rename ids everywhere they are used (a JSON string equal to the old id)."""
    def walk(v):
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, str):
            if v in names:
                return names[v]
            if v.startswith("art/") and v[4:-4] in names:
                return "art/%s.png" % names[v[4:-4]]
        return v
    return walk(doc)


def chain(slug, title, kinds):
    doc, art = K.new_doc(kinds[0], slug, title)
    for k in kinds[1:]:
        doc, _, a = K.add_phase(doc, k)
        art.update(a)
    return doc


ENTRY = {"declinable": True, "decline_score": 2000000, "skip_clips": "double_flip", "from_attract": True}


def preview(path, bg, sprites):
    """The wizard's card picture: the starter's backdrop with its stars on it, 320 x 180."""
    img = bg.convert("RGBA").resize((1360, 768), Image.LANCZOS)
    for spr, (x, y), scale in sprites:
        s = spr.resize((max(1, int(spr.width * scale)), max(1, int(spr.height * scale))), Image.LANCZOS)
        img.alpha_composite(s, (int(x - s.width / 2), int(y - s.height / 2)))
    img.convert("RGB").resize((320, 180), Image.LANCZOS).save(path, optimize=True)


# ==== Night Harbour ===========================================================================================
def mine():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for a in range(0, 360, 45):
        r = math.radians(a)
        d.line([(32, 32), (32 + 29 * math.cos(r), 32 + 29 * math.sin(r))], fill=(120, 124, 134, 255), width=5)
    d.ellipse([12, 12, 52, 52], fill=(64, 70, 82, 255), outline=(150, 156, 170, 255), width=2)
    d.ellipse([22, 20, 32, 30], fill=(170, 180, 196, 160))
    d.ellipse([29, 29, 35, 35], fill=(255, 70, 60, 255))
    return img


def crate():
    img = Image.new("RGBA", (56, 56), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, 51, 51], fill=(176, 120, 60, 255), outline=(98, 62, 26, 255), width=3)
    for y in (18, 32):
        d.line([(6, y), (49, y)], fill=(130, 86, 40, 255), width=2)
    d.line([(6, 6), (49, 49)], fill=(120, 80, 36, 255), width=4)
    d.rectangle([20, 20, 35, 35], fill=(240, 226, 120, 255), outline=(98, 62, 26, 255))
    d.line([(27, 23), (27, 32)], fill=(200, 60, 50, 255), width=3)
    d.line([(23, 27), (32, 27)], fill=(200, 60, 50, 255), width=3)
    return img


def bolt():
    img = Image.new("RGBA", (24, 8), (0, 0, 0, 0))
    img = glow(img, (255, 210, 90, 200), [0, 1, 23, 6], 2)
    ImageDraw.Draw(img).rounded_rectangle([2, 2, 21, 5], 2, fill=(255, 250, 210, 255))
    return img


def ball(size, core, rim):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    img = glow(img, rim + (200,), [2, 2, size - 3, size - 3], 3)
    d = ImageDraw.Draw(img)
    d.ellipse([size * 0.2, size * 0.2, size * 0.8, size * 0.8], fill=core + (255,))
    d.ellipse([size * 0.3, size * 0.28, size * 0.46, size * 0.44], fill=(255, 255, 255, 200))
    return img


def night_harbour(out):
    NH_ART.make_mode(out)                   # the sea, skyline, boat, drone, warship and sight (PAD-1658's drawings)
    art = os.path.join(out, "art")
    mine().save(os.path.join(art, "mine.png"))
    crate().save(os.path.join(art, "crate.png"))
    bolt().save(os.path.join(art, "bolt.png"))
    ball(32, (255, 140, 90), (255, 90, 40)).save(os.path.join(art, "shell.png"))
    doc = D.load(os.path.join(out, "video_mode.json"))
    doc["notes"] = ("A PAD starter: a boat chase, a warship boss, then a getaway. Every picture, sound and clip is a "
                    "placeholder made for PAD; swap them for your own.")
    ph = {p["id"]: p for p in doc["phases"]}
    # the boss on the harbour's swell, the getaway at full speed past the skyline (the worked example left them bare)
    ph["boss"]["background"] = [{"picture": "skyline", "speed": 0, "y": 0},
                                {"picture": "sea", "speed": -60, "y": 300, "tile": True}]
    ph["charge"]["background"] = [{"picture": "skyline", "speed": -160, "y": 0, "tile": True},
                                  {"picture": "sea", "speed": -900, "y": 300, "tile": True}]
    snd = os.path.join(out, "sound")
    beat = 60.0 / 128
    chase = song(128, 10, [(57, True), (53, False), (60, False), (55, False)], 11, intro_bars=2)
    write_ogg(os.path.join(snd, "chase.ogg"), chase)
    write_ogg(os.path.join(snd, "boss.ogg"), song(96, 8, [(52, True), (48, False), (50, True), (47, False)], 12))
    for s in doc["assets"]["sounds"]:
        if s["id"] == "chase_music":
            s["loop_start_s"] = round(2 * 4 * beat, 4)
    for name, kind in (("zap", "laser"), ("boom", "boom"), ("ouch", "hurt"), ("chime", "pickup"), ("go_now", "go")):
        write_wav(os.path.join(snd, name + ".wav"), sfx(kind))
    sky = grad(1360, 768, [(0, (8, 14, 40)), (0.55, (30, 44, 88)), (0.6, (12, 30, 58)), (1, (3, 10, 22))])
    sky = stars(sky, 120, 7)
    sky.alpha_composite(Image.open(os.path.join(art, "skyline.png")).convert("RGBA"), (0, 168))
    sky.alpha_composite(Image.open(os.path.join(art, "sea.png")).convert("RGBA").crop((0, 0, 1360, 300)), (0, 468))
    clip(os.path.join(out, "clips", "intro.mp4"), sky, "NIGHT HARBOUR", "Outrun the drones. Sink the warship.", (90, 170, 255))
    clip(os.path.join(out, "clips", "won.mp4"), sky, "HARBOUR CLEAR", "The warship is going down.", (255, 200, 80), "won")
    clip(os.path.join(out, "clips", "lost.mp4"), sky, "SUNK", "The harbour keeps its secrets.", (255, 80, 70), "lost")
    boat = Image.open(os.path.join(art, "boat.png")).convert("RGBA").crop((0, 0, 192, 128))
    drone = Image.open(os.path.join(art, "drone.png")).convert("RGBA").crop((0, 0, 96, 64))
    preview(os.path.join(out, "preview.png"), sky, [(boat, (420, 640), 1.6), (drone, (900, 300), 1.6),
                                                    (drone, (1100, 220), 1.2)])
    D.save(os.path.join(out, "video_mode.json"), doc)
    return doc


# ==== Star Hopper =============================================================================================
def ship():
    w, h = 120, 70
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    img = glow(img, (90, 200, 255, 220), [0, 26, 30, 44], 5)           # the engine's flame
    d = ImageDraw.Draw(img)
    d.polygon([(14, 22), (36, 30), (36, 40), (14, 48)], fill=(255, 230, 140, 255))
    d.polygon([(26, 14), (92, 26), (116, 35), (92, 44), (26, 56), (34, 35)], fill=(214, 222, 236, 255),
              outline=(90, 100, 120, 255))
    d.polygon([(40, 14), (66, 26), (40, 28)], fill=(220, 70, 70, 255))
    d.polygon([(40, 56), (66, 44), (40, 42)], fill=(220, 70, 70, 255))
    d.ellipse([70, 28, 94, 42], fill=(80, 190, 255, 255), outline=(30, 60, 100, 255))
    d.ellipse([75, 30, 83, 35], fill=(220, 245, 255, 255))
    return img


def laser():
    img = Image.new("RGBA", (40, 10), (0, 0, 0, 0))
    img = glow(img, (120, 255, 200, 220), [0, 1, 39, 8], 3, ellipse=False)
    ImageDraw.Draw(img).rounded_rectangle([3, 3, 36, 6], 2, fill=(235, 255, 245, 255))
    return img


def rock_pillar():
    w, h = 80, 260
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rnd = np.random.RandomState(4)
    pts = [(8 + rnd.randint(0, 10), 0)]
    for y in range(20, h, 20):
        pts.append((2 + rnd.randint(0, 12), y))
    pts.append((6, h))
    pts.append((w - 6, h))
    for y in range(h - 20, 0, -20):
        pts.append((w - 2 - rnd.randint(0, 12), y))
    pts.append((w - 8 - rnd.randint(0, 10), 0))
    d.polygon(pts, fill=(92, 78, 104, 255), outline=(150, 132, 170, 255))
    for _ in range(14):
        x, y, r = rnd.randint(14, w - 14), rnd.randint(10, h - 10), rnd.randint(4, 10)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(70, 58, 82, 255))
        d.arc([x - r, y - r, x + r, y + r], 200, 320, fill=(170, 150, 190, 255))
    return img


def space_drone():
    w, h = 76, 56
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    img = glow(img, (255, 80, 160, 170), [22, 14, 54, 42], 6)
    d = ImageDraw.Draw(img)
    d.polygon([(4, 28), (24, 10), (52, 10), (72, 28), (52, 46), (24, 46)], fill=(70, 40, 90, 255),
              outline=(200, 120, 230, 255))
    d.ellipse([28, 18, 48, 38], fill=(255, 90, 170, 255))
    d.ellipse([33, 22, 40, 29], fill=(255, 220, 240, 255))
    return img


def fuel_cell():
    img = Image.new("RGBA", (44, 44), (0, 0, 0, 0))
    img = glow(img, (120, 255, 140, 170), [4, 4, 40, 40], 5)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([12, 8, 32, 38], 5, fill=(40, 120, 60, 255), outline=(190, 255, 200, 255), width=2)
    d.rectangle([17, 4, 27, 9], fill=(190, 255, 200, 255))
    d.polygon([(24, 13), (17, 25), (22, 25), (19, 34), (28, 21), (23, 21)], fill=(250, 255, 180, 255))
    return img


def mothership():
    w, h = 520, 220
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for x in (90, 260, 430):                                              # the engines' glow underneath
        img = glow(img, (255, 120, 60, 200), [x - 40, 150, x + 40, 214], 12)
    d = ImageDraw.Draw(img)
    d.polygon([(10, 110), (80, 50), (440, 50), (510, 110), (440, 170), (80, 170)], fill=(58, 64, 84, 255),
              outline=(150, 160, 190, 255))
    d.polygon([(150, 50), (200, 10), (320, 10), (370, 50)], fill=(78, 86, 110, 255), outline=(150, 160, 190, 255))
    for x in range(40, 480, 36):
        d.rectangle([x, 104, x + 18, 112], fill=(255, 210, 120, 255))
    for x in (90, 260, 430):
        d.ellipse([x - 32, 128, x + 32, 176], fill=(40, 30, 40, 255), outline=(255, 140, 80, 255), width=4)
        d.ellipse([x - 16, 140, x + 16, 164], fill=(255, 170, 90, 255))
    return img


def reticle():
    img = Image.new("RGBA", (76, 76), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([8, 8, 68, 68], outline=(120, 255, 200, 255), width=3)
    d.ellipse([28, 28, 48, 48], outline=(120, 255, 200, 200), width=2)
    for a, b in (((38, 0), (38, 18)), ((38, 58), (38, 76)), ((0, 38), (18, 38)), ((58, 38), (76, 38))):
        d.line([a, b], fill=(120, 255, 200, 255), width=3)
    return img


def gunship():
    w, h = 140, 84
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    img = glow(img, (255, 160, 60, 160), [110, 30, 140, 54], 6)
    d = ImageDraw.Draw(img)
    d.polygon([(4, 42), (40, 16), (118, 22), (136, 42), (118, 62), (40, 68)], fill=(110, 60, 50, 255),
              outline=(230, 150, 110, 255))
    d.rectangle([10, 38, 46, 46], fill=(60, 30, 26, 255))
    d.ellipse([52, 30, 80, 54], fill=(255, 190, 90, 255), outline=(120, 60, 30, 255), width=2)
    return img


def space_bg(seed, top, bottom, nebula):
    img = grad(1360, 768, [(0, top), (1, bottom)])
    for i, (x, y, r, c) in enumerate(nebula):
        img = glow(img, c, [x - r, y - r * 0.6, x + r, y + r * 0.6], r * 0.35)
    return stars(img, 260, seed, (1, 3))


def star_layer():
    img = Image.new("RGBA", (1360, 768), (0, 0, 0, 0))
    return stars(img, 90, 21, (2, 4), (160, 255))


def star_hopper(out):
    doc = chain("star-hopper", "Star Hopper", ["thrust", "boss", "tug"])
    names = {"pic_space": "space", "pic_stars": "stars", "pic_rocket": "ship", "pic_zap": "laser",
             "pic_column": "rock_pillar", "pic_drone": "drone", "pic_cell": "fuel_cell", "pic_storm": "nebula",
             "pic_fortress": "mothership", "pic_reticle": "reticle", "pic_gunboat": "gunship", "pic_shell": "plasma",
             "rocket": "hopper", "zap": "bolt", "column": "pillar", "cell": "cell", "fortress": "mothership_boss",
             "gunboat": "escort", "shell": "plasma_shot"}
    doc = rename(doc, names)
    doc["notes"] = ("A PAD starter: a thrust flight through a rock field, the mothership's engines, then pulling away "
                    "from its tractor beam. Every picture, sound and clip is a placeholder made for PAD; swap them "
                    "for your own.")
    ph = {p["id"]: p for p in doc["phases"]}
    ph["flight"].update(title="Rock field", objective="Hold Action to climb, right flipper fires",
                        music="flight_music")
    ph["boss"].update(title="The mothership", objective="Hit its engines with Action as the sight passes",
                      music="boss_music")
    ph["tug"].update(title="Tractor beam!", objective="Hold the flipper shown and mash Action",
                     music="boss_music")
    ph["tug"]["background"] = [{"picture": "nebula", "speed": 0, "y": 0}, {"picture": "stars", "speed": -600, "y": 0,
                                                                             "tile": True}]
    art = os.path.join(out, "art")
    os.makedirs(art, exist_ok=True)
    space = space_bg(3, (4, 6, 22), (18, 10, 40), [(300, 200, 260, (80, 40, 140, 120)), (1000, 560, 320, (30, 90, 150, 110))])
    neb = space_bg(9, (20, 6, 30), (50, 14, 30), [(700, 300, 420, (200, 60, 90, 140)), (250, 600, 260, (255, 140, 60, 90))])
    drawn = {"space": space, "stars": star_layer(), "ship": ship(), "laser": laser(), "rock_pillar": rock_pillar(),
             "drone": space_drone(), "fuel_cell": fuel_cell(), "nebula": neb, "mothership": mothership(),
             "reticle": reticle(), "gunship": gunship(), "plasma": ball(30, (255, 200, 120), (255, 120, 40))}
    for p in doc["assets"]["pictures"]:
        img = drawn[p["id"]]
        assert img.size == (p.get("frame_w", img.width), p.get("frame_h", img.height)), (p["id"], img.size)
        img.save(os.path.join(out, p["file"]), optimize=True)
    snd = os.path.join(out, "sound")
    write_ogg(os.path.join(snd, "flight.ogg"), song(140, 8, [(62, True), (58, False), (65, False), (60, False)], 21))
    write_ogg(os.path.join(snd, "boss.ogg"), song(110, 8, [(57, True), (57, True), (53, False), (52, False)], 22,
                                                  swing=0.08))
    effects = (("laser", "laser"), ("boom", "boom"), ("hurt", "hurt"), ("pickup", "pickup"), ("go", "go"))
    for name, kind in effects:
        write_wav(os.path.join(snd, name + ".wav"), sfx(kind))
    doc["assets"]["sounds"] = (
        [{"id": "flight_music", "file": "sound/flight.ogg", "role": "music", "volume": 0.8, "loop": True,
          "fade_s": 1.0, "tempo_bpm": 140, "beat_offset_s": 0.0, "beats_per_bar": 4},
         {"id": "boss_music", "file": "sound/boss.ogg", "role": "music", "volume": 0.8, "loop": True, "fade_s": 1.5,
          "tempo_bpm": 110, "beat_offset_s": 0.0, "beats_per_bar": 4}]
        + [{"id": n, "file": "sound/%s.wav" % n, "role": "callout" if n == "go" else "effect",
            "volume": 0.6 if n == "laser" else 1.0} for n, _ in effects])
    doc["cues"] = [{"on": "fire", "sound": "laser"}, {"on": "kill", "sound": "boom"}, {"on": "hurt", "sound": "hurt"},
                   {"on": "pickup", "sound": "pickup"}, {"on": "phase_start", "sound": "go", "duck_music": True}]
    with_clips(doc)
    for c in doc["flow"]["cards"]:
        if c.get("phase") == "boss":
            c["tries"] = 2
    doc["entry"] = dict(ENTRY)
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1,
                   "awards": [{"when": "each_kill", "award": "score", "amount": 500},
                              {"when": "phase_won", "phase": "boss", "award": "add_a_ball", "amount": 1},
                              {"when": "won", "award": "light_jackpot", "amount": 1},
                              {"when": "flawless", "award": "score", "amount": 5000000}]}
    clip(os.path.join(out, "clips", "intro.mp4"), space, "STAR HOPPER", "Thread the rocks. Stop the mothership.",
         (120, 200, 255))
    clip(os.path.join(out, "clips", "won.mp4"), neb, "ESCAPED", "The mothership drifts away in pieces.",
         (120, 255, 200), "won")
    clip(os.path.join(out, "clips", "lost.mp4"), neb, "SHOT DOWN", "Lost among the rocks.", (255, 90, 90), "lost")
    preview(os.path.join(out, "preview.png"), space, [(rock_pillar(), (980, 640), 1.2), (ship(), (420, 380), 2.0),
                                                      (space_drone(), (1120, 260), 1.5)])
    D.save(os.path.join(out, "video_mode.json"), doc)
    return doc


# ==== Rooftop Showdown ========================================================================================
def fighter(facing, body, trim, pose="guard"):
    """A plain figure in a fighting stance, drawn from shapes (about 300 px tall)."""
    w, h = 260, 330
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = w // 2
    d.ellipse([cx - 70, h - 18, cx + 70, h - 2], fill=(0, 0, 0, 110))                       # its shadow
    d.line([(cx - 10, 190), (cx - 46, 250), (cx - 40, h - 14)], fill=body, width=26, joint="curve")   # legs
    d.line([(cx + 10, 190), (cx + 40, 252), (cx + 56, h - 14)], fill=body, width=26, joint="curve")
    d.rounded_rectangle([cx - 36, 92, cx + 36, 200], 22, fill=body)                          # body
    d.rectangle([cx - 36, 176, cx + 36, 190], fill=trim)                                     # belt
    d.ellipse([cx - 28, 30, cx + 28, 90], fill=(226, 186, 150, 255))                         # head
    d.rectangle([cx - 30, 44, cx + 30, 54], fill=trim)                                       # headband
    reach = 88 if pose == "strike" else 50
    d.line([(cx, 110), (cx + reach, 120 if pose == "strike" else 96)], fill=body, width=20, joint="curve")
    d.ellipse([cx + reach - 14, (106 if pose == "strike" else 82), cx + reach + 14, (134 if pose == "strike" else 110)],
              fill=trim)
    d.line([(cx - 4, 116), (cx + 34, 140), (cx + 26, 104)], fill=body, width=18, joint="curve")
    d.ellipse([cx + 14, 90, cx + 40, 116], fill=trim)
    return img if facing > 0 else img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)


def rooftop(hot=False):
    sky = grad(1360, 768, [(0, (10, 8, 30)), (0.5, (60, 24, 70) if not hot else (90, 20, 40)), (0.66, (150, 70, 80)),
                           (0.67, (28, 26, 40)), (1, (16, 14, 22))])
    sky = glow(sky, (255, 220, 170, 200), [1040, 70, 1160, 190], 6)                          # the moon
    sky = stars(sky, 80, 31)
    d = ImageDraw.Draw(sky)
    rnd = np.random.RandomState(8)
    x = 0
    while x < 1360:                                                                          # the city behind
        bw, bh = rnd.randint(50, 120), rnd.randint(140, 330)
        d.rectangle([x, 512 - bh, x + bw, 512], fill=(24, 20, 40, 255))
        for wy in range(512 - bh + 12, 504, 22):
            for wx in range(x + 8, x + bw - 8, 16):
                if rnd.rand() < 0.3:
                    d.rectangle([wx, wy, wx + 6, wy + 10], fill=(255, 200, 110, 255) if rnd.rand() < 0.8
                                else (130, 220, 255, 255))
        x += bw + rnd.randint(2, 10)
    d.rectangle([0, 512, 1360, 768], fill=(40, 38, 52, 255))                                 # the roof
    for gx in range(0, 1360, 85):
        d.line([(gx, 512), (gx - 120, 768)], fill=(52, 50, 66, 255), width=2)
    d.rectangle([0, 506, 1360, 518], fill=(90, 86, 110, 255))                                # its ledge
    d.rectangle([140, 430, 260, 512], fill=(66, 62, 80, 255))                                # a water tank's stand
    d.ellipse([120, 330, 280, 440], fill=(96, 70, 60, 255))
    if hot:
        sky = glow(sky, (255, 60, 40, 90), [700, 380, 1300, 720], 60)
    sky.alpha_composite(fighter(1, (60, 120, 220, 255), (255, 255, 255, 255)), (230, 400))
    sky.alpha_composite(fighter(-1, (190, 50, 60, 255), (30, 30, 30, 255), "strike" if hot else "guard"), (870, 400))
    return sky


def clouds():
    img = Image.new("RGBA", (1360, 768), (0, 0, 0, 0))
    rnd = np.random.RandomState(12)
    for _ in range(9):
        x, y, r = rnd.randint(0, 1360), rnd.randint(30, 300), rnd.randint(60, 160)
        img = glow(img, (200, 150, 190, 60), [x - r * 2, y - r * 0.4, x + r * 2, y + r * 0.4], r * 0.3)
    return img


def rooftop_showdown(out):
    doc = chain("rooftop-showdown", "Rooftop Showdown", ["rhythm", "sequence", "dodge", "shield"])
    doc["notes"] = ("A PAD starter: a rooftop fight on the beat, a combination from memory, fast dodges and a shield "
                    "held. Every picture, sound and clip is a placeholder made for PAD; swap them for your own.")
    ph = {p["id"]: p for p in doc["phases"]}
    ph["rhythm"].update(title="Trade blows", objective="Press each button as its note reaches the line")
    ph["sequence"].update(title="Combination", objective="Watch the combination, then press it back")
    ph["dodge"].update(title="Dodge!", objective="Press the side the attack comes from, in time")
    ph["shield"].update(title="Block!", objective="Hold Action through each attack")
    calm = [{"picture": "rooftop", "speed": 0, "y": 0}, {"picture": "clouds", "speed": -18, "y": 0, "tile": True}]
    hot = [{"picture": "rooftop_hot", "speed": 0, "y": 0}, {"picture": "clouds", "speed": -60, "y": 0, "tile": True}]
    for pid in ph:
        ph[pid]["background"] = copy.deepcopy(calm if pid in ("rhythm", "sequence") else hot)
        if pid != "rhythm":
            ph[pid]["music"] = "tension_music"
    art = os.path.join(out, "art")
    os.makedirs(art, exist_ok=True)
    calm_img, hot_img = rooftop(), rooftop(True)
    calm_img.save(os.path.join(art, "rooftop.png"), optimize=True)
    hot_img.save(os.path.join(art, "rooftop_hot.png"), optimize=True)
    clouds().save(os.path.join(art, "clouds.png"), optimize=True)
    doc["assets"]["pictures"] = [
        {"id": "rooftop", "file": "art/rooftop.png", "anchor": [0, 0]},
        {"id": "rooftop_hot", "file": "art/rooftop_hot.png", "anchor": [0, 0]},
        {"id": "clouds", "file": "art/clouds.png", "anchor": [0, 0]}]
    rh = ph["rhythm"]["settings"]
    bpm = rh["tempo_bpm"]
    last = max(n["beat"] + n.get("hold_beats", 0) for n in rh["chart"])
    bars = int(math.ceil((last + 6) / 4.0))
    snd = os.path.join(out, "sound")
    write_ogg(os.path.join(snd, "fight.ogg"), song(bpm, bars, [(52, True), (52, True), (48, False), (50, False)], 31))
    write_ogg(os.path.join(snd, "tension.ogg"), song(100, 8, [(45, True), (46, False), (45, True), (43, False)], 32,
                                                     lead=False))
    effects = (("punch", "punch"), ("block", "block"), ("whoosh", "whoosh"), ("miss", "miss"), ("go", "go"))
    for name, kind in effects:
        write_wav(os.path.join(snd, name + ".wav"), sfx(kind))
    old = rh["music"]
    rh["music"] = "fight_music"
    doc["assets"]["sounds"] = (
        [{"id": "fight_music", "file": "sound/fight.ogg", "role": "music", "volume": 0.8, "loop": False,
          "tempo_bpm": bpm, "beat_offset_s": 0.0, "beats_per_bar": 4},
         {"id": "tension_music", "file": "sound/tension.ogg", "role": "music", "volume": 0.7, "loop": True,
          "fade_s": 1.0, "tempo_bpm": 100, "beat_offset_s": 0.0, "beats_per_bar": 4}]
        + [{"id": n, "file": "sound/%s.wav" % n, "role": "callout" if n == "go" else "effect"} for n, _ in effects])
    doc = rename(doc, {old: "fight_music"}) if old != "fight_music" else doc
    doc["cues"] = [{"on": "prompt_perfect", "sound": "punch"}, {"on": "prompt_good", "sound": "punch"},
                   {"on": "prompt_miss", "sound": "miss"}, {"on": "hurt", "sound": "whoosh"},
                   {"on": "phase_won", "sound": "block"}, {"on": "phase_start", "sound": "go", "duck_music": True}]
    with_clips(doc)
    doc["entry"] = dict(ENTRY)
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1,
                   "awards": [{"when": "phase_won", "phase": "rhythm", "award": "score", "amount": 1000000},
                              {"when": "phase_won", "phase": "sequence", "award": "add_a_ball", "amount": 1},
                              {"when": "won", "award": "extra_ball", "amount": 1},
                              {"when": "flawless", "award": "score", "amount": 5000000}]}
    clip(os.path.join(out, "clips", "intro.mp4"), calm_img, "ROOFTOP SHOWDOWN", "Keep the beat. Keep your guard up.",
         (255, 120, 180))
    clip(os.path.join(out, "clips", "won.mp4"), calm_img, "KNOCKOUT", "The rooftop is yours.", (255, 210, 90), "won")
    clip(os.path.join(out, "clips", "lost.mp4"), hot_img, "DOWN AND OUT", "Get up and try again.", (255, 80, 80), "lost")
    preview(os.path.join(out, "preview.png"), calm_img, [])
    D.save(os.path.join(out, "video_mode.json"), doc)
    return doc


STARTERS = [
    ("night-harbour", night_harbour, "Night Harbour", "A boat chase with a boss",
     "Steer between lanes and shoot the drones, hit the warship's weak points as the sight passes, then alternate the "
     "flippers to get away."),
    ("star-hopper", star_hopper, "Star Hopper", "A thrust flight",
     "Hold Action to climb through a rock field while the right flipper fires, knock out the mothership's engines, "
     "then pull away from its tractor beam."),
    ("rooftop-showdown", rooftop_showdown, "Rooftop Showdown", "A rhythm and button-sequence fight",
     "Trade blows on the beat, press a combination back from memory, dodge fast attacks and hold a shield."),
]


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else OUT
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    catalog = []
    for sid, make, title, kind_words, blurb in STARTERS:
        d = os.path.join(out, sid)
        if not only or only == sid:
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
            doc = make(d)
            probs = D.check(doc)
            if probs:
                raise SystemExit("%s does not check: %s" % (sid, probs[:5]))
            print("made", sid, flush=True)
        doc = D.load(os.path.join(d, "video_mode.json"))
        catalog.append({"id": sid, "title": title, "kind": kind_words, "blurb": blurb,
                        "phases": [{"id": p["id"], "kind": p["kind"], "title": p.get("title", "")}
                                   for p in doc["phases"]],
                        "preview": "%s/preview.png" % sid})
    with open(os.path.join(out, "catalog.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"format": 1, "starters": catalog}, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
