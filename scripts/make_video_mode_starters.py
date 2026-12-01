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


# ==== the classic-style starters (PAD-1757): one screen each, built on rule cards ==============================
class SS:
    """Draw at K times the size and shrink once at the end, so the shapes come out smooth: every coordinate given in
    the picture's own pixels."""
    K = 3

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.img = Image.new("RGBA", (w * self.K, h * self.K), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)

    def _p(self, pts):
        return [(x * self.K, y * self.K) for x, y in pts]

    def poly(self, pts, fill, outline=None, width=1):
        self.d.polygon(self._p(pts), fill=fill, outline=outline, width=width * self.K if outline else 0)

    def ell(self, box, fill=None, outline=None, width=1):
        self.d.ellipse([v * self.K for v in box], fill=fill, outline=outline, width=width * self.K)

    def rect(self, box, fill=None, outline=None, width=1, r=0):
        b = [v * self.K for v in box]
        if r:
            self.d.rounded_rectangle(b, r * self.K, fill=fill, outline=outline, width=width * self.K)
        else:
            self.d.rectangle(b, fill=fill, outline=outline, width=width * self.K)

    def line(self, pts, fill, width=1):
        self.d.line(self._p(pts), fill=fill, width=max(1, int(width * self.K)))

    def done(self):
        return self.img.resize((self.w, self.h), Image.LANCZOS)


def blank(w=8, h=8):
    return Image.new("RGBA", (w, h), (0, 0, 0, 0))


def mirror(img):
    return img.transpose(Image.FLIP_LEFT_RIGHT)


def pic(out, pid, img, anchor=(0.5, 0.5), frames=1, hitbox=None, animations=None):
    """Save a picture under art/ and return its document entry (a sheet of ``frames`` frames side by side)."""
    path = os.path.join(out, "art", pid + ".png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, optimize=True)
    p = {"id": pid, "file": "art/%s.png" % pid, "anchor": [round(anchor[0], 4), round(anchor[1], 4)]}
    if frames > 1:
        p.update(frame_w=img.width // frames, frame_h=img.height, frames=frames)
    if hitbox:
        p["hitbox"] = hitbox
    if animations:
        p["animations"] = animations
    return p


def hbox(x, y, w, h):
    return {"shape": "box", "x": x, "y": y, "w": w, "h": h}


def music_row(sid, bpm, fade=1.0):
    return {"id": sid, "file": "sound/%s.ogg" % sid, "role": "music", "volume": 0.8, "loop": True, "fade_s": fade,
            "tempo_bpm": bpm, "beat_offset_s": 0.0, "beats_per_bar": 4}


def effects(out, table):
    """Write each effect ({id: (kind or samples, volume, role)}) and return the document's rows for them."""
    rows = []
    for sid, (what, vol, role) in table.items():
        write_wav(os.path.join(out, "sound", sid + ".wav"), sfx(what) if isinstance(what, str) else what)
        rows.append({"id": sid, "file": "sound/%s.wav" % sid, "role": role, "volume": vol})
    return rows


def one_phase(doc, pid):
    """The flow of a one-phase starter made from a kind's new_doc, pointed at its phase's own id."""
    for c in doc["flow"]["cards"]:
        if c.get("card") == "phase":
            if doc["flow"]["start"] == c["id"]:
                doc["flow"]["start"] = "c_" + pid
            c.update(id="c_" + pid, phase=pid)
    return doc


def fanfare():
    """The extra ball: a boom under a quick rising fanfare, heard apart from every other hit."""
    n = int(1.5 * RATE)
    out = np.zeros(n)
    mix_at(out, 0.6 * sfx("boom"), 0)
    for i, m in enumerate((67, 72, 76, 79, 84)):
        ln = int(0.16 * RATE)
        mix_at(out, 0.26 * osc("square", hz(m), ln) * env(ln, 0.003, 0.1), (0.1 + 0.07 * i) * RATE)
    ln = int(0.8 * RATE)
    for m in (84, 88, 91):
        mix_at(out, 0.16 * osc("square", hz(m), ln) * env(ln, 0.004, 0.5), 0.45 * RATE)
    return np.clip(out, -1, 1)


def cannon_shot():
    """A cork-gun pop: a short thump with a puff of noise on top."""
    n = int(0.22 * RATE)
    return np.clip(0.7 * kick(n) + 0.45 * lowpass(noise(n, 17), 3000) * env(n, 0.001, 0.03), -1, 1)


def twang():
    """A crossbow: a plucked string falling in pitch, and the bolt's hiss."""
    n = int(0.28 * RATE)
    s = 0.4 * osc("saw", np.linspace(330, 180, n), n) * env(n, 0.001, 0.07)
    h = noise(n, 23)
    h = (h - np.concatenate([[0], h[:-1]])) * 0.2 * env(n, 0.01, 0.12)
    return np.clip(s + h, -1, 1)


def growl():
    n = int(0.6 * RATE)
    f = 70 + 18 * np.sin(np.linspace(0, 9 * np.pi, n))
    x = 0.5 * lowpass(osc("saw", f, n) + 0.6 * noise(n, 29), 700)
    return np.clip(x * np.sin(np.linspace(0, np.pi, n)) ** 0.5 * 1.6, -1, 1)


def howl():
    n = int(1.6 * RATE)
    t = np.linspace(0, 1, n)
    f = 380 + 260 * np.sin(np.minimum(t * 1.6, 1) * np.pi / 2) - 180 * np.maximum(0, t - 0.6) / 0.4
    f = f * (1 + 0.012 * np.sin(2 * np.pi * 6 * t * 1.6))
    x = 0.35 * osc("sine", f, n) + 0.08 * osc("tri", f * 2, n)
    return x * np.sin(np.linspace(0, np.pi, n)) ** 0.7


# ---- Lakeside Gallery (after Fish Tales' video mode) -----------------------------------------------------------
HORIZON_Y = 306                            # where the lake meets the far shore
LG_ROWS = (372, 458, 560)                  # far, middle, near: each row's waterline
LG_LAUNCH = (680, 600)                     # the cannon's muzzle on the pier: every shot leaves from here
LG_SHOT_SPEED = 600
# the rows: (row, y, speed px/s, heading right?, how many, first at s, every s): 7 near, 7 middle, 5 far
LG_ROW_TABLE = [("near", LG_ROWS[2], 440, True, 7, 0.6, 2.7), ("mid", LG_ROWS[1], 340, False, 7, 1.5, 2.5),
                ("far", LG_ROWS[0], 240, True, 5, 1.0, 3.0)]
LG_PRIZE_SPEED = 520
LG_TIERS = (1.0, 1.6, 2.5, 4.0)            # a boat launched in each 5 s quarter is this much faster
LG_POINTS = {"near": 500, "mid": 1000, "far": 1500}


def lake_bg():
    w, h = 1360, 768
    img = grad(w, h, [(0, (34, 52, 112)), (0.25, (150, 104, 150)), (HORIZON_Y / 768.0 - 0.01, (255, 170, 110)),
                      (HORIZON_Y / 768.0, (150, 170, 200)), (0.62, (60, 110, 160)), (1, (14, 40, 78))])
    img = glow(img, (255, 214, 140, 200), [900, 190, 1060, 350], 30)
    d = ImageDraw.Draw(img)
    d.ellipse([944, 232, 1016, 304], fill=(255, 236, 190, 255))
    rnd = np.random.RandomState(1757)
    for k, col in enumerate(((110, 92, 140), (78, 70, 118))):    # two ranges of low hills on the far shore
        pts = [(x, HORIZON_Y - (40 - 16 * k) - rnd.uniform(0, 34 - 12 * k)) for x in np.linspace(-40, w + 40, 14)]
        d.polygon([(-40, HORIZON_Y)] + pts + [(w + 40, HORIZON_Y)], fill=col + (255,))
    for x in range(0, w, 9):                 # a row of little trees along the far shore
        t = rnd.uniform(8, 18)
        d.polygon([(x, HORIZON_Y), (x + 4.5, HORIZON_Y - t), (x + 9, HORIZON_Y)], fill=(46, 58, 82, 255))
    d.rectangle([0, HORIZON_Y - 2, w, HORIZON_Y], fill=(46, 58, 82, 255))
    # the sun's path on the water
    lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    for y in range(HORIZON_Y + 2, 640, 5):
        k = (y - HORIZON_Y) / 340.0
        half = 26 + 120 * k
        for _ in range(3):
            cx = 980 + rnd.uniform(-half, half)
            ln = rnd.uniform(10, 30) * (0.5 + k)
            ld.line([(cx - ln, y), (cx + ln, y)], fill=(255, 220, 160, int(180 * (1 - k * 0.8))), width=2)
    img = Image.alpha_composite(img, lay.filter(ImageFilter.GaussianBlur(0.6)))
    # ripples, wider apart and longer the nearer they are
    d = ImageDraw.Draw(img)
    y = HORIZON_Y + 6.0
    while y < h:
        k = (y - HORIZON_Y) / (h - HORIZON_Y)
        for _ in range(int(10 + 10 * k)):
            cx, ln = rnd.uniform(0, w), rnd.uniform(8, 26) * (0.4 + 2 * k)
            d.line([(cx - ln, y), (cx + ln, y)], fill=(220, 236, 255, int(70 + 40 * (1 - k))), width=1 if k < 0.4 else 2)
        y += 4 + 22 * k * k
    # the pier the cannon stands on
    s = SS(w, h)
    s.poly([(560, h), (600, 690), (760, 690), (800, h)], (120, 84, 52, 255))
    for i in range(1, 7):
        yy = 690 + i * 13
        k = (yy - 690) / 78.0
        s.line([(600 - 40 * k, yy), (760 + 40 * k, yy)], (82, 56, 34, 255), 2)
    s.line([(600, 690), (760, 690)], (170, 128, 84, 255), 3)
    for px in (594, 766):
        s.rect([px - 6, 670, px + 6, 700], (92, 64, 40, 255), r=3)
    return Image.alpha_composite(img, s.done())


def target_disc(s, cx, cy, r):
    for i, col in enumerate(((220, 40, 40), (250, 250, 245), (220, 40, 40), (250, 250, 245), (220, 40, 40))):
        rr = r * (1 - i / 5.0)
        s.ell([cx - rr, cy - rr, cx + rr, cy + rr], col + (255,))
    s.ell([cx - r, cy - r, cx + r, cy + r], None, (60, 30, 30, 255), 2)


def lg_boat(row):
    """A target boat for its row, heading right: (picture, anchor, hitbox). Near a rowboat carrying a bullseye
    board, middle a sailboat with one on its sail, far a little tug with a ringed funnel; prize the golden boat."""
    if row == "near":
        w, h, keel = 200, 130, 116
        s = SS(w, h)
        s.line([(100, 92), (100, 70)], (90, 60, 36, 255), 5)
        target_disc(s, 100, 44, 36)
        s.poly([(14, 86), (190, 86), (172, 116), (34, 116)], (168, 70, 44, 255), (90, 36, 22, 255), 2)
        s.line([(22, 96), (182, 96)], (240, 226, 200, 255), 4)
        s.line([(14, 86), (190, 86)], (210, 150, 90, 255), 4)
        hb = hbox(-84, -110, 168, 112)
    elif row == "mid":
        w, h, keel = 150, 150, 138
        s = SS(w, h)
        s.line([(72, 120), (72, 12)], (80, 60, 40, 255), 4)
        s.poly([(76, 16), (76, 112), (134, 112)], (248, 246, 236, 255), (150, 150, 160, 255), 1)
        s.poly([(68, 30), (68, 112), (24, 112)], (226, 232, 240, 255), (150, 150, 160, 255), 1)
        target_disc(s, 97, 86, 17)
        s.poly([(12, 116), (138, 116), (124, 138), (26, 138)], (44, 86, 160, 255), (20, 40, 90, 255), 2)
        s.line([(18, 124), (132, 124)], (250, 250, 250, 255), 3)
        hb = hbox(-64, -128, 128, 130)
    elif row == "far":
        w, h, keel = 100, 72, 62
        s = SS(w, h)
        s.rect([28, 30, 64, 50], (240, 230, 200, 255), (100, 90, 70, 255), 1)
        s.rect([36, 34, 44, 40], (90, 140, 200, 255))
        s.rect([48, 34, 56, 40], (90, 140, 200, 255))
        s.rect([42, 6, 56, 32], (220, 40, 40, 255))
        for yy in (12, 22):
            s.rect([42, yy, 56, yy + 5], (250, 250, 245, 255))
        s.poly([(6, 46), (94, 46), (84, 62), (16, 62)], (44, 120, 76, 255), (20, 60, 36, 255), 2)
        hb = hbox(-46, -58, 92, 60)
    else:                                   # the prize boat
        w, h, keel = 124, 96, 84
        s = SS(w, h)
        s.line([(62, 66), (62, 6)], (90, 70, 40, 255), 3)
        s.poly([(64, 6), (110, 16), (64, 28)], (220, 40, 50, 255))
        cx, cy = 82, 17
        star = [(cx + (8 if i % 2 == 0 else 3.5) * math.cos(math.radians(-90 + 36 * i)),
                 cy + (8 if i % 2 == 0 else 3.5) * math.sin(math.radians(-90 + 36 * i))) for i in range(10)]
        s.poly(star, (255, 226, 80, 255))
        s.rect([36, 44, 88, 66], (255, 244, 200, 255), (160, 110, 20, 255), 1)
        s.poly([(6, 64), (118, 64), (106, 84), (18, 84)], (246, 196, 40, 255), (150, 96, 10, 255), 2)
        s.line([(14, 70), (112, 70)], (255, 246, 170, 255), 3)
        hb = hbox(-56, -80, 112, 82)
    img = s.done()
    return img, (0.5, keel / float(h)), hb


def cannon_sheet():
    """The pier's cannon, barrel up: at rest, kicked back with its flash, settling with a puff of smoke."""
    frames = []
    for k, (drop, flash, smoke) in enumerate(((0, False, False), (10, True, False), (5, False, True))):
        w, h = 170, 160
        s = SS(w, h)
        if flash:
            pts = [(85 + (34 if i % 2 == 0 else 12) * math.cos(math.radians(-90 + 30 * i)),
                    14 + (30 if i % 2 == 0 else 10) * math.sin(math.radians(-90 + 30 * i))) for i in range(12)]
            s.poly(pts, (255, 220, 90, 255))
            s.ell([72, 2, 98, 26], (255, 252, 220, 255))
        s.rect([64, 18 + drop, 106, 118], (52, 56, 66, 255), (20, 22, 28, 255), 2, r=6)
        s.rect([72, 22 + drop, 80, 112], (100, 106, 120, 255), r=3)
        for yy in (40, 76):
            s.rect([60, yy + drop, 110, yy + 8 + drop], (196, 150, 60, 255), (110, 80, 30, 255), 1, r=2)
        s.ell([58, 10 + drop, 112, 28 + drop], (210, 166, 70, 255), (110, 80, 30, 255), 2)
        s.ell([70, 14 + drop, 100, 24 + drop], (20, 20, 24, 255))
        s.rect([30, 104, 140, 140], (110, 72, 40, 255), (60, 38, 20, 255), 2, r=6)
        for wx in (42, 128):
            s.ell([wx - 22, 114, wx + 22, 158], (80, 52, 30, 255), (40, 26, 14, 255), 2)
            for a in range(0, 180, 45):
                r = math.radians(a)
                s.line([(wx - 18 * math.cos(r), 136 - 18 * math.sin(r)), (wx + 18 * math.cos(r), 136 + 18 * math.sin(r))],
                       (150, 110, 66, 255), 3)
            s.ell([wx - 6, 130, wx + 6, 142], (196, 150, 60, 255))
        if smoke:
            for (sx, sy, r) in ((78, 6, 13), (96, 2, 11), (88, -6, 9)):
                s.ell([sx - r, sy + 10 - r, sx + r, sy + 10 + r], (210, 210, 214, 170))
        frames.append(s.done())
    return frames_sheet(frames)


def cork_sheet():
    """The shot, shrinking as it runs away up the lake (4 frames, 40 px each)."""
    frames = []
    for r in (13, 11, 9, 7):
        f = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        f = glow(f, (255, 170, 70, 200), [20 - r - 5, 20 - r - 5, 20 + r + 5, 20 + r + 5], 4)
        d = ImageDraw.Draw(f)
        d.ellipse([20 - r, 20 - r, 20 + r, 20 + r], fill=(255, 236, 190, 255))
        d.ellipse([20 - r * 0.5, 20 - r * 0.6, 20, 20 - r * 0.1], fill=(255, 255, 255, 230))
        frames.append(f)
    return frames_sheet(frames)


def splash_sheet(w=120, h=110):
    frames = []
    base = int(h * 0.8)
    for k, (tall, alpha) in enumerate(((30, 255), (72, 255), (92, 230), (60, 170), (24, 110))):
        s = SS(w, h)
        s.ell([60 - 20 - 8 * k, base - 6 - k, 60 + 20 + 8 * k, base + 6 + k], None, (230, 244, 255, alpha), 2)
        s.poly([(44, base), (52, base - tall), (60, base - tall - 8), (68, base - tall), (76, base)],
               (210, 234, 255, alpha))
        s.poly([(52, base), (58, base - tall * 0.7), (64, base - tall * 0.7), (68, base)], (255, 255, 255, alpha))
        for i in range(6):
            a = math.radians(200 + i * 28)
            dist = 10 + tall * 0.6
            x, y = 60 + dist * math.cos(a), base - tall * 0.5 + dist * math.sin(a) * 0.6 - k * 4
            s.ell([x - 3, y - 3, x + 3, y + 3], (230, 244, 255, alpha))
        frames.append(s.done())
    return frames_sheet(frames)


def fizzle_sheet(w=60, h=30):
    frames = []
    for k in range(4):
        s = SS(w, h)
        rx, ry, a = 6 + 7 * k, 2 + 1.5 * k, 240 - 55 * k
        s.ell([30 - rx, 24 - ry, 30 + rx, 24 + ry], None, (240, 248, 255, a), 2)
        if k < 2:
            s.ell([27, 14 - 3 * k, 33, 20 - 3 * k], (255, 240, 210, a))
        frames.append(s.done())
    return frames_sheet(frames)


def lakeside_gallery(out):
    doc, _art = K.new_doc("custom", "lakeside-gallery", "Lakeside Gallery")
    doc["notes"] = ("A PAD starter: a shooting gallery on one screen, built on rule cards. Boats cross the lake in three "
                    "rows; any button fires one shot straight up the lake from the pier, so you lead them. 20 seconds, "
                    "20 shots, 20 targets: the farther the row the more it pays, 15 hits pay an accuracy bonus and all "
                    "20 pay it again, and after three far-row hits the golden prize boat crosses once, lighting an "
                    "add-a-ball. It cannot be lost. Every picture, sound and clip is a placeholder made for PAD; swap "
                    "them for your own.")
    a = doc["assets"]
    a["fonts"].append({"id": "small", "face": "card:default", "size": 22})
    scene = lake_bg()
    a["pictures"] = [
        pic(out, "lake", scene, (0, 0)),
        pic(out, "cannon", cannon_sheet(), (0.5, 1.0), frames=3,
            animations=[{"id": "ready", "frames": [0], "fps": 1, "loop": True},
                        {"id": "fire", "frames": [1, 1, 2, 2, 0], "fps": 14, "loop": False}]),
        pic(out, "shot", cork_sheet(), frames=4, hitbox={"shape": "circle", "x": 0, "y": 0, "r": 12},
            animations=[{"id": "fly", "frames": [0, 1, 2, 3], "fps": 7, "loop": False}]),
        pic(out, "splash", splash_sheet(), (0.5, 0.8), frames=5,
            animations=[{"id": "pop", "frames": [0, 1, 2, 3, 4], "fps": 12, "loop": False}]),
        pic(out, "fizzle", fizzle_sheet(), (0.5, 0.8), frames=4,
            animations=[{"id": "pop", "frames": [0, 1, 2, 3], "fps": 10, "loop": False}]),
        # three markers no one sees: the press, the rack of shots, the far shore
        pic(out, "trigger", blank(), hitbox=hbox(-4, -4, 8, 8)),
        pic(out, "rack", blank(), hitbox=hbox(-60, -120, 120, 240)),
        pic(out, "far_shore", blank(), hitbox=hbox(-40, -6, 80, 12))]
    boats = {}
    for row in ("near", "mid", "far", "prize"):
        img, anchor, hb = lg_boat(row)
        boats[row] = img
        a["pictures"].append(pic(out, "boat_" + row, img, anchor, hitbox=hb))
        if row in ("mid",):                  # the middle row heads left: its own picture, turned round
            a["pictures"].append(pic(out, "boat_mid_left", mirror(img), anchor, hitbox=hb))
    doc["values"] = [{"id": "shots", "type": "counter", "start": 20, "min": 0, "max": 20},
                     {"id": "hits", "type": "counter", "start": 0, "min": 0, "max": 99},
                     {"id": "far_hits", "type": "counter", "start": 0, "min": 0, "max": 99},
                     {"id": "prize", "type": "counter", "start": 0, "min": 0, "max": 9},
                     {"id": "last", "type": "timer", "start": 0, "min": 0, "max": 5}]
    doc["things"] = [
        {"id": "cannon", "picture": "cannon", "animation": "ready", "team": "scenery", "depth": 20},
        {"id": "rack", "picture": "rack", "team": "scenery", "depth": 0},
        {"id": "trigger", "picture": "trigger", "team": "scenery", "depth": 0,
         "mover": {"type": "straight", "speed": 2400, "direction": 270}},
        {"id": "shot", "picture": "shot", "animation": "fly", "team": "scenery", "depth": 15, "blend": "add",
         "mover": {"type": "straight", "speed": LG_SHOT_SPEED, "direction": 270},
         "trail": {"particles": "glow", "every_s": 0.04}},
        {"id": "splash", "picture": "splash", "animation": "pop", "team": "scenery", "depth": 12},
        {"id": "fizzle", "picture": "fizzle", "animation": "pop", "team": "scenery", "depth": 2},
        {"id": "far_shore", "picture": "far_shore", "team": "scenery", "depth": 0}]
    # each row's boat is a thing of its own per speed (one per 5 s quarter), so the rule cards can tell them apart
    for row, _y, speed, right, _n, _at, _every in LG_ROW_TABLE:
        for k, f in enumerate(LG_TIERS):
            doc["things"].append({"id": "%s_boat%d" % (row, k), "picture": "boat_" + row + ("" if right else "_left"),
                                  "team": "scenery", "depth": {"far": 3, "mid": 4, "near": 6}[row],
                                  "mover": {"type": "straight", "speed": int(speed * f), "direction": 0 if right else 180}})
    doc["things"].append({"id": "prize_boat", "picture": "boat_prize", "team": "scenery", "depth": 3,
                          "mover": {"type": "straight", "speed": LG_PRIZE_SPEED, "direction": 0}})
    spawns = []
    for row, y, _speed, right, n, at, every in LG_ROW_TABLE:
        for i in range(n):
            t = round(at + i * every, 2)
            spawns.append({"thing": "%s_boat%d" % (row, min(len(LG_TIERS) - 1, int(t // 5))), "at_s": t, "every_s": 1,
                           "count": 1, "x": -170 if right else 1530, "y": y})
    rules = []
    for btn in ("left", "right", "action"):          # any button fires
        rules.append({"when": {"event": "pressed", "button": btn},
                      "then": [{"do": "spawn", "target": "trigger", "at": "xy", "x": LG_LAUNCH[0], "y": LG_LAUNCH[1]}]})
    # a press fires only while the rack is there: it is taken away with the last shot
    rules.append({"when": {"event": "touch", "a": "trigger", "b": "rack"},
                  "then": [{"do": "spawn", "target": "shot", "at": "a"}, {"do": "remove", "on": "a"},
                           {"do": "change_value", "target": "shots", "value": -1},
                           {"do": "animate", "on": "all", "target": "cannon", "animation": "fire"},
                           {"do": "sound", "target": "pop"}]})
    rules.append({"when": {"event": "value_crosses", "a": "shots", "dir": "down", "value": 0.5},
                  "then": [{"do": "remove", "on": "all", "target": "rack"}, {"do": "set_value", "target": "last", "value": 1.2}]})
    rules.append({"when": {"event": "timer_ends", "a": "last"}, "then": [{"do": "win"}]})
    for row in ("near", "mid", "far"):
        for k in range(len(LG_TIERS)):
            then = [{"do": "spawn", "target": "splash", "at": "b"}, {"do": "remove", "on": "b"}, {"do": "remove", "on": "a"},
                    {"do": "score", "value": LG_POINTS[row]}, {"do": "change_value", "target": "hits", "value": 1},
                    {"do": "shake", "value": 4 if row == "near" else 3}, {"do": "sound", "target": "hit"}]
            if row == "far":
                then.append({"do": "change_value", "target": "far_hits", "value": 1})
            rules.append({"when": {"event": "touch", "a": "shot", "b": "%s_boat%d" % (row, k)}, "then": then})
    # a miss runs on up the lake and goes out at the far shore
    rules.append({"when": {"event": "touch", "a": "shot", "b": "far_shore"},
                  "then": [{"do": "spawn", "target": "fizzle", "at": "a"}, {"do": "remove", "on": "a"},
                           {"do": "sound", "target": "miss"}]})
    rules += [
        # three far-row hits bring the prize boat along the far row, once: missed, it is gone
        {"when": {"event": "value_crosses", "a": "far_hits", "dir": "up", "value": 2.5},
         "then": [{"do": "spawn", "target": "prize_boat", "at": "xy", "x": -170, "y": LG_ROWS[0]},
                  {"do": "sound", "target": "bell"}]},
        {"when": {"event": "touch", "a": "shot", "b": "prize_boat"},
         "then": [{"do": "spawn", "target": "splash", "at": "b"}, {"do": "remove", "on": "b"}, {"do": "remove", "on": "a"},
                  {"do": "score", "value": 2500}, {"do": "change_value", "target": "prize", "value": 1},
                  {"do": "change_value", "target": "hits", "value": 1},
                  {"do": "flash", "colour": "#ffe14d"}, {"do": "sound", "target": "extra"}]},
        # the accuracy bonus: 15 of the 20, and again for all 20
        {"when": {"event": "value_crosses", "a": "hits", "dir": "up", "value": 14.5},
         "then": [{"do": "score", "value": 10000}, {"do": "flash", "colour": "#ffffff"}, {"do": "sound", "target": "bonus"}]},
        {"when": {"event": "value_crosses", "a": "hits", "dir": "up", "value": 19.5},
         "then": [{"do": "score", "value": 10000}, {"do": "flash", "colour": "#ffffff"}, {"do": "sound", "target": "bonus"}]}]
    doc["phases"] = [{"id": "gallery", "kind": "custom", "title": "Shooting gallery",
                      "objective": "Any button fires. Lead the boats!", "length_s": 20, "music": "gallery_music",
                      "background": [{"picture": "lake", "speed": 0, "y": 0}], "settings": {"health": 0},
                      "place": [{"thing": "cannon", "x": LG_LAUNCH[0], "y": 752},
                                {"thing": "rack", "x": LG_LAUNCH[0], "y": LG_LAUNCH[1]},
                                {"thing": "far_shore", "x": LG_LAUNCH[0], "y": HORIZON_Y + 12}],
                      "spawns": spawns, "rules": rules,
                      "win": [{"when": "survive_s", "value": 20}], "lose": []}]
    ink, line, hi = "#ffffff", "#10131c", "#ffe14d"
    words = {"colour": ink, "outline": line}
    doc["hud"] = [
        {"id": "score", "part": "score", "x": 1332, "y": 14, "align": "right", "font": "hud", "count_up": 0.4, "pop": True, **words},
        {"id": "clock", "part": "timer", "x": 680, "y": 14, "align": "centre", "font": "hud", "danger": "#ff4030", **words},
        {"id": "shots_n", "part": "counter", "x": 28, "y": 14, "value": "shots", "text": "SHOTS {n}", "align": "left",
         "font": "hud", "colour": hi, "outline": line},
        {"id": "hits_n", "part": "counter", "x": 28, "y": 52, "value": "hits", "text": "HITS {n}/20", "align": "left",
         "font": "small", **words},
        {"id": "rows", "part": "text", "x": 1332, "y": 52, "text": "NEAR 1X  MIDDLE 2X  FAR 3X", "align": "right",
         "font": "small", "colour": "#9fe4ff", "outline": line},
        {"id": "plus", "part": "popup", "x": 680, "y": 300, "font": "small", "colour": hi, "outline": line},
        {"id": "prompts", "part": "prompts", "x": 0, "y": 728, "w": 1360, "h": 40, "look": "glyphs"},
        {"id": "callout", "part": "callout", "x": 680, "y": 190, "font": "big", "colour": hi, "accent": line}]
    write_ogg(os.path.join(out, "sound", "gallery.ogg"),
              song(150, 8, [(60, False), (65, False), (67, False), (60, False)], 51, intro_bars=1))
    a["sounds"] = [music_row("gallery_music", 150)] + effects(out, {
        "pop": (cannon_shot(), 0.7, "effect"), "hit": ("boom", 1.0, "effect"), "miss": ("miss", 0.9, "effect"),
        "bonus": ("go", 1.0, "effect"), "bell": ("pickup", 0.9, "effect"), "extra": (fanfare(), 1.0, "effect"),
        "go": ("go", 1.0, "callout")})
    for s in a["sounds"]:
        if s["id"] == "gallery_music":
            s["file"] = "sound/gallery.ogg"
    doc["cues"] = [{"on": "phase_start", "sound": "go", "duck_music": True}]
    with_clips(one_phase(doc, "gallery"))
    doc["entry"] = dict(ENTRY)
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1000,
                   "awards": [{"when": "won", "award": "add_a_ball", "amount": 1, "per": "prize"},
                              {"when": "won", "award": "saved_value", "name": "lakeside_gallery_best", "amount": 1}]}
    clip(os.path.join(out, "clips", "intro.mp4"), scene, "LAKESIDE GALLERY", "20 shots. 20 seconds. Lead them!",
         (90, 200, 255))
    clip(os.path.join(out, "clips", "won.mp4"), scene, "GALLERY CLOSED", "Step up and collect your prize.",
         (255, 220, 90), "won")
    clip(os.path.join(out, "clips", "lost.mp4"), scene, "ALL AT SEA", "The boats sail on.", (255, 110, 90), "lost")
    preview(os.path.join(out, "preview.png"), scene,
            [(boats["near"], (420, 520), 1.0), (mirror(boats["mid"]), (930, 400), 1.0), (boats["far"], (300, 340), 1.0),
             (boats["prize"], (1120, 340), 0.9), (cannon_sheet().crop((0, 0, 170, 160)), (680, 672), 1.0)])
    D.save(os.path.join(out, "video_mode.json"), doc)
    return doc


# ---- Wolf Moon (after Bram Stoker's Dracula's video mode) ------------------------------------------------------
WM_GROUND = 696
WM_WOLVES = 16
WM_FAR_X, WM_MID_X, WM_NEAR_X = 610, 470, 320       # the marks a wolf crosses on its way in (px from the middle)
WM_BOW = (62, -118)                                  # the crossbow's tip, from the hunter's feet, facing right


def moon_bg():
    w, h = 1360, 768
    img = grad(w, h, [(0, (8, 8, 28)), (0.55, (34, 24, 62)), (0.8, (70, 40, 74)), (1, (20, 14, 26))])
    img = stars(img, 160, 1757, alpha=(60, 220))
    img = glow(img, (255, 236, 190, 150), [470, 30, 890, 450], 60)
    d = ImageDraw.Draw(img)
    d.ellipse([560, 110, 800, 350], fill=(250, 240, 206, 255))
    rnd = np.random.RandomState(9)
    for _ in range(9):
        cx, cy, r = rnd.uniform(600, 760), rnd.uniform(150, 310), rnd.uniform(8, 22)
        if (cx - 680) ** 2 + (cy - 230) ** 2 < (118 - r) ** 2:
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(226, 214, 182, 255))
    s = SS(w, h)
    for col, top, n in (((44, 30, 66, 255), 520, 9), ((28, 20, 44, 255), 590, 7)):
        xs = np.linspace(-60, w + 60, n)
        pts = [(x, top + rnd.uniform(-50, 30)) for x in xs]
        s.poly([(-60, h)] + pts + [(w + 60, h)], col)
    # bare trees at either side
    def tree(x, base, height, lean):
        s.poly([(x - 9, base), (x + lean - 3, base - height), (x + lean + 3, base - height), (x + 9, base)], (14, 10, 20, 255))
        for i in range(6):
            yy = base - height * (0.35 + 0.1 * i)
            sgn = 1 if i % 2 else -1
            ln = 70 - 8 * i
            s.line([(x + lean * (0.35 + 0.1 * i), yy), (x + lean * (0.35 + 0.1 * i) + sgn * ln, yy - ln * 0.6)],
                   (14, 10, 20, 255), 6 - 0.6 * i)
    tree(90, 700, 400, 20)
    tree(250, 700, 260, -14)
    tree(1270, 700, 420, -24)
    tree(1110, 700, 250, 12)
    # the road
    s.rect([0, 650, w, h], (24, 18, 30, 255))
    s.poly([(0, 690), (w, 690), (w, 740), (0, 740)], (62, 54, 66, 255))
    s.line([(0, 690), (w, 690)], (120, 106, 120, 255), 2)
    for x in range(20, w, 70):
        s.rect([x, 712, x + 34, 716], (96, 86, 98, 255))
    for x in range(0, w, 46):                # a fence along the far side of the road
        s.rect([x, 640, x + 5, 676], (36, 26, 40, 255))
    s.line([(0, 650), (w, 650)], (36, 26, 40, 255), 4)
    s.line([(0, 664), (w, 664)], (36, 26, 40, 255), 4)
    return Image.alpha_composite(img, s.done())


def hunter_frame(firing, step):
    """The hunter, facing right: hood and cloak, a lantern at the hip, the crossbow raised."""
    w, h = 200, 240
    s = SS(w, h)
    bob = 2 if step else 0
    cx, feet = 100, 236
    s.ell([cx - 52, feet - 10, cx + 52, feet + 4], (0, 0, 0, 90))
    s.poly([(cx - 40, feet), (cx - 30, feet - 120 + bob), (cx + 26, feet - 120 + bob), (cx + 36, feet)],
           (60, 34, 56, 255), (24, 12, 22, 255), 2)                     # the cloak
    s.rect([cx - 28, feet - 30, cx - 10, feet], (40, 30, 30, 255))
    s.rect([cx + 6, feet - 30, cx + 24, feet], (40, 30, 30, 255))
    s.rect([cx - 30, feet - 160 + bob, cx + 28, feet - 100 + bob], (110, 70, 48, 255), (50, 30, 20, 255), 2, r=8)
    s.ell([cx - 26, feet - 206 + bob, cx + 26, feet - 150 + bob], (60, 34, 56, 255), (24, 12, 22, 255), 2)   # hood
    s.ell([cx - 8, feet - 192 + bob, cx + 20, feet - 162 + bob], (226, 190, 160, 255))                       # face
    s.ell([cx + 8, feet - 182 + bob, cx + 13, feet - 177 + bob], (30, 20, 20, 255))
    # the lantern
    lx, ly = cx - 36, feet - 92 + bob
    s.line([(lx, ly - 18), (lx, ly - 6)], (60, 50, 40, 255), 2)
    s.rect([lx - 9, ly - 6, lx + 9, ly + 16], (255, 210, 110, 255), (80, 60, 30, 255), 2, r=2)
    # the crossbow, raised to the right
    by = feet + WM_BOW[1] + bob
    s.line([(cx + 4, by + 6), (cx + WM_BOW[0], by)], (110, 74, 40, 255), 7)
    s.line([(cx + WM_BOW[0] - 14, by - 22), (cx + WM_BOW[0] - 6, by), (cx + WM_BOW[0] - 14, by + 22)], (70, 50, 30, 255), 5)
    s.line([(cx + WM_BOW[0] - 14, by - 22), (cx + WM_BOW[0] - (30 if not firing else 18), by),
            (cx + WM_BOW[0] - 14, by + 22)], (220, 220, 220, 255), 1.5)
    s.ell([cx + 6, by - 2, cx + 22, by + 14], (226, 190, 160, 255))           # the hand
    if firing:
        s.ell([cx + WM_BOW[0] - 4, by - 10, cx + WM_BOW[0] + 18, by + 10], (255, 240, 180, 255))
    img = s.done()
    return glow(img, (255, 200, 90, 90), [lx - 30, ly - 26, lx + 30, ly + 34], 10)


def hunter_sheet():
    names, frames = [], []
    for side in "rl":
        for name, (firing, step) in (("idle_%s0", (False, 0)), ("idle_%s1", (False, 1)), ("fire_%s", (True, 0))):
            f = hunter_frame(firing, step)
            frames.append(f if side == "r" else mirror(f))
            names.append(name % side)
    return frames_sheet(frames), names


def wolf_frame(stage, step):
    """A wolf running right, smaller the farther it is; near, it bares its fangs."""
    w, h = 180, 140
    k = {"far": 0.55, "mid": 0.78, "near": 1.0}[stage]
    s = SS(w, h)
    body, rim = (84, 86, 110, 255), (186, 192, 226, 255)

    def P(x, y):                              # wolf drawn about its feet at (90, 136), scaled by k
        return (90 + (x - 90) * k, 136 + (y - 136) * k)
    s.ell([*P(36, 70), *P(126, 112)], body)                                   # body
    s.poly([P(40, 82), P(4, 64 if step else 76), P(10, 92), P(44, 98)], body)  # tail
    legs = ((50, 60), (64, 48), (104, 118), (118, 106)) if step else ((44, 70), (60, 54), (100, 124), (116, 108))
    for x0, x1 in legs:
        s.line([P(x0 + 8, 100), P(x1, 134)], body, 9 * k)
    s.poly([P(108, 64), P(150, 66), P(170, 84), P(160, 96), P(116, 98)], body)  # head and snout
    s.poly([P(114, 66), P(120, 40), P(132, 64)], body)                         # ear
    s.line([P(50, 72), P(110, 66), P(150, 66)], rim, 2.5 * k)                  # moonlight along the back
    eye = (255, 70, 50, 255) if stage == "near" else (255, 220, 90, 255)
    s.ell([*P(138, 72), *P(146, 80)], eye)
    if stage == "near":                                                        # jaws open, fangs bared
        s.poly([P(140, 90), P(176, 98), P(150, 108)], (120, 20, 30, 255))
        for x in (148, 158, 166):
            s.poly([P(x, 92), P(x + 3, 100), P(x + 6, 93)], (250, 250, 240, 255))
    return s.done()


def wolf_sheet():
    names, frames = [], []
    for stage in ("far", "mid", "near"):
        for side in "rl":
            for st in range(2):
                f = wolf_frame(stage, st)
                frames.append(f if side == "r" else mirror(f))
                names.append("%s_%s%d" % (stage, side, st))
    return frames_sheet(frames), names


def bolt_sheet(w=380, h=110, start=(10, 16)):
    """The crossbow bolt's streak, from the bow down onto the road where the wolves fall (off, then 2 frames)."""
    frames = [blank(w, h)]
    end = (start[0] + WM_NEAR_X - WM_BOW[0] + 20, start[1] - WM_BOW[1] - 40)   # a wolf's shoulder at the near mark
    for k in range(2):
        s = SS(w, h)
        s.line([start, end], (255, 220, 140, 120 if k else 200), 7)
        s.line([start, end], (255, 252, 230, 255), 2.5 if k == 0 else 1.5)
        x, y = end
        s.ell([x - 10, y - 10, x + 10, y + 10], (255, 230, 160, 200 if k == 0 else 120))
        frames.append(s.done())
    return frames_sheet(frames)


def wolf_moon(out):
    doc, _art = K.new_doc("defend", "wolf-moon", "Wolf Moon")
    doc["notes"] = ("A PAD starter: hold the road on one screen. Wolves come from the left and the right; the left "
                    "flipper shoots left, the right flipper right, at the nearest one on that side. Five more bolts "
                    "than wolves. A wolf grows as it comes and pays more the closer it gets; one that reaches you, or a "
                    "flipper pressed with no bolt left, loses it. Won pays a bonus that grows with the level, more for "
                    "every bolt left, and an add-a-ball. Every picture, sound and clip is a placeholder made for PAD; "
                    "swap them for your own.")
    doc["levels"] = {"carry": "player", "max_level": 5, "speed_step_pct": 15, "pay_step_pct": 100}
    a = doc["assets"]
    a["fonts"].append({"id": "small", "face": "card:default", "size": 22})
    scene = moon_bg()
    hsheet, hnames = hunter_sheet()
    wsheet, wnames = wolf_sheet()
    bolt = bolt_sheet()
    bw, bh = bolt.width // 3, bolt.height
    a["pictures"] = [
        pic(out, "night", scene, (0, 0)),
        pic(out, "hunter", hsheet, (0.5, 1.0), frames=len(hnames), hitbox=hbox(-50, -220, 100, 220),
            animations=[{"id": "idle_" + s, "frames": [hnames.index("idle_%s%d" % (s, i)) for i in range(2)], "fps": 3,
                         "loop": True} for s in "rl"]
            + [{"id": "fire_" + s, "frames": [hnames.index("fire_" + s)] * 3 + [hnames.index("idle_%s0" % s)],
                "fps": 12, "loop": False} for s in "rl"]),
        pic(out, "wolf", wsheet, (0.5, 1.0), frames=len(wnames), hitbox=hbox(-60, -120, 120, 120),
            animations=[{"id": stage + "_" + side, "frames": [wnames.index("%s_%s%d" % (stage, side, i)) for i in range(2)],
                         "fps": 6, "loop": True} for stage in ("far", "mid", "near") for side in "rl"]),
        pic(out, "bolt_r", bolt, (10.0 / bw, 16.0 / bh), frames=3,
            animations=[{"id": "off", "frames": [0], "fps": 1, "loop": True},
                        {"id": "shoot", "frames": [1, 2, 1, 0], "fps": 14, "loop": False}]),
        pic(out, "bolt_l", mirror_sheet(bolt, 3), (1 - 10.0 / bw, 16.0 / bh), frames=3,
            animations=[{"id": "off", "frames": [0], "fps": 1, "loop": True},
                        {"id": "shoot", "frames": [1, 2, 1, 0], "fps": 14, "loop": False}]),
        pic(out, "mark", blank(), hitbox=hbox(-4, -400, 8, 400))]
    doc["values"] = [{"id": "bolts", "type": "counter", "start": WM_WOLVES + 5, "min": -1, "max": 99},
                     {"id": "rest_l", "type": "timer", "start": 0, "min": 0, "max": 5},
                     {"id": "rest_r", "type": "timer", "start": 0, "min": 0, "max": 5}]
    marks = [("far_l", 680 - WM_FAR_X), ("mid_l", 680 - WM_MID_X), ("near_l", 680 - WM_NEAR_X),
             ("far_r", 680 + WM_FAR_X), ("mid_r", 680 + WM_MID_X), ("near_r", 680 + WM_NEAR_X)]
    doc["things"] = [
        {"id": "hunter", "picture": "hunter", "animation": "idle_r", "team": "player", "depth": 10},
        {"id": "wolf", "picture": "wolf", "animation": "far_r", "team": "enemy", "health": 1, "points": 100, "depth": 8},
        {"id": "bolt_r", "picture": "bolt_r", "animation": "off", "team": "scenery", "depth": 12, "blend": "add"},
        {"id": "bolt_l", "picture": "bolt_l", "animation": "off", "team": "scenery", "depth": 12, "blend": "add"}]
    doc["things"] += [{"id": "mark_" + m, "picture": "mark", "team": "scenery", "depth": 0} for m, _x in marks]

    def shoot(side):
        other = "l" if side == "r" else "r"
        return {"when": {"event": "pressed", "button": "right" if side == "r" else "left"},
                "then": [{"do": "change_value", "target": "bolts", "value": -1},
                         {"do": "animate", "on": "all", "target": "hunter", "animation": "fire_" + side},
                         {"do": "animate", "on": "all", "target": "bolt_" + side, "animation": "shoot"},
                         {"do": "set_value", "target": "rest_" + side, "value": 0.3},
                         {"do": "set_value", "target": "rest_" + other, "value": 0}]}
    rules = [shoot("l"), shoot("r"),
             {"when": {"event": "timer_ends", "a": "rest_l"}, "then": [{"do": "animate", "on": "all", "target": "hunter", "animation": "idle_l"}]},
             {"when": {"event": "timer_ends", "a": "rest_r"}, "then": [{"do": "animate", "on": "all", "target": "hunter", "animation": "idle_r"}]},
             # a flipper pressed with no bolt left: the pack is on you
             {"when": {"event": "value_crosses", "a": "bolts", "dir": "down", "value": -0.5},
              "then": [{"do": "sound", "target": "click"}, {"do": "lose"}]}]
    for side in "lr":
        face = "r" if side == "l" else "l"           # coming from the left, it runs right
        rules += [{"when": {"event": "touch", "a": "wolf", "b": "mark_far_" + side},
                   "then": [{"do": "animate", "on": "a", "animation": "far_" + face}]},
                  {"when": {"event": "touch", "a": "wolf", "b": "mark_mid_" + side},
                   "then": [{"do": "animate", "on": "a", "animation": "mid_" + face}, {"do": "score", "value": 400},
                            {"do": "animate", "on": "all", "target": "hunter", "animation": "idle_" + side}]},
                  {"when": {"event": "touch", "a": "wolf", "b": "mark_near_" + side},
                   "then": [{"do": "animate", "on": "a", "animation": "near_" + face}, {"do": "score", "value": 500},
                            {"do": "sound", "target": "growl"}]}]
    bx, by = WM_BOW
    doc["phases"] = [{"id": "night", "kind": "defend", "title": "Hold the road",
                      "objective": "Left flipper shoots left. Right shoots right.",
                      "length_s": 24, "music": "night_music", "background": [{"picture": "night", "speed": 0, "y": 0}],
                      "settings": {"enemy": "wolf", "from": "sides", "speed": 170, "every_s": 1.3, "count": WM_WOLVES,
                                   "reach": 520, "let_through": 0},
                      "place": [{"thing": "hunter", "x": 680, "y": WM_GROUND},
                                {"thing": "bolt_r", "x": 680 + bx, "y": WM_GROUND + by},
                                {"thing": "bolt_l", "x": 680 - bx, "y": WM_GROUND + by}]
                      + [{"thing": "mark_" + m, "x": x, "y": WM_GROUND} for m, x in marks],
                      "rules": rules, "win": [{"when": "goal"}], "lose": [{"when": "health_gone"}],
                      # the pack closes in faster and faster: 4 times as fast by the end
                      "ramp": {"speed_from": 1, "speed_to": 4.0, "curve": "in"}}]
    ink, line, hi, blood = "#ffffff", "#100c18", "#ffe0c8", "#ff4a3a"
    doc["hud"] = [
        {"id": "score", "part": "score", "x": 1332, "y": 14, "align": "right", "font": "hud", "count_up": 0.4, "pop": True,
         "colour": ink, "outline": line},
        {"id": "bolts_n", "part": "counter", "x": 28, "y": 14, "value": "bolts", "text": "BOLTS {n}", "align": "left",
         "font": "hud", "colour": "#ffd27a", "outline": line},
        {"id": "progress", "part": "progress", "x": 480, "y": 26, "w": 400, "h": 8, "colour": blood},
        {"id": "warn", "part": "text", "x": 680, "y": 48, "text": "THEY COME FROM BOTH SIDES", "align": "centre",
         "font": "small", "colour": hi, "outline": line},
        {"id": "plus", "part": "popup", "x": 680, "y": 300, "font": "small", "colour": hi, "outline": line},
        {"id": "prompts", "part": "prompts", "x": 0, "y": 728, "w": 1360, "h": 40, "look": "glyphs"},
        {"id": "callout", "part": "callout", "x": 680, "y": 190, "font": "big", "colour": blood, "accent": line}]
    write_ogg(os.path.join(out, "sound", "night.ogg"),
              song(96, 8, [(45, True), (46, False), (45, True), (40, True)], 52, lead=False))
    a["sounds"] = [music_row("night_music", 96)] + effects(out, {
        "twang": (twang(), 0.8, "effect"), "hit": ("boom", 1.0, "effect"), "click": ("miss", 1.0, "effect"),
        "growl": (growl(), 0.8, "effect"), "ouch": ("hurt", 1.0, "effect"), "howl": (howl(), 1.0, "callout"),
        "win": ("go", 1.0, "effect")})
    for s in a["sounds"]:
        if s["id"] == "night_music":
            s["file"] = "sound/night.ogg"
    doc["cues"] = [{"on": "fire", "sound": "twang"}, {"on": "kill", "sound": "hit"}, {"on": "hurt", "sound": "ouch"},
                   {"on": "phase_start", "sound": "howl", "duck_music": True}, {"on": "phase_won", "sound": "win"}]
    with_clips(one_phase(doc, "night"))
    doc["entry"] = dict(ENTRY)
    doc["pays"] = {"multiplier_in": True, "start_score": 250000, "floor": 500000, "score_scale": 1000,
                   "awards": [{"when": "won", "award": "score", "amount": 5000},
                              {"when": "won", "award": "score", "amount": 2000, "per": "bolts"},
                              {"when": "won", "award": "add_a_ball", "amount": 1},
                              {"when": "won", "award": "saved_value", "name": "wolf_moon_best", "amount": 1}]}
    clip(os.path.join(out, "clips", "intro.mp4"), scene, "WOLF MOON", "They come from both sides.", (255, 90, 80))
    clip(os.path.join(out, "clips", "won.mp4"), scene, "DAWN BREAKS", "Not one of them got through.", (255, 220, 90), "won")
    clip(os.path.join(out, "clips", "lost.mp4"), scene, "OVERRUN", "The pack has you.", (255, 110, 90), "lost")
    fw = wsheet.width // len(wnames)
    near_l = wsheet.crop((wnames.index("near_l0") * fw, 0, (wnames.index("near_l0") + 1) * fw, wsheet.height))
    mid_r = wsheet.crop((wnames.index("mid_r1") * fw, 0, (wnames.index("mid_r1") + 1) * fw, wsheet.height))
    hw = hsheet.width // len(hnames)
    preview(os.path.join(out, "preview.png"), scene,
            [(hsheet.crop((hnames.index("idle_r0") * hw, 0, (hnames.index("idle_r0") + 1) * hw, hsheet.height)), (680, 576), 1.0),
             (near_l, (1020, 626), 1.0), (mid_r, (240, 636), 1.0)])
    D.save(os.path.join(out, "video_mode.json"), doc)
    return doc


def mirror_sheet(sheet, n):
    """Each frame of a sheet turned round in its own place."""
    fw = sheet.width // n
    return frames_sheet([mirror(sheet.crop((i * fw, 0, (i + 1) * fw, sheet.height))) for i in range(n)])


STARTERS = [
    ("night-harbour", night_harbour, "Night Harbour", "A boat chase with a boss",
     "Steer between lanes and shoot the drones, hit the warship's weak points as the sight passes, then alternate the "
     "flippers to get away."),
    ("star-hopper", star_hopper, "Star Hopper", "A thrust flight",
     "Hold Action to climb through a rock field while the right flipper fires, knock out the mothership's engines, "
     "then pull away from its tractor beam."),
    ("rooftop-showdown", rooftop_showdown, "Rooftop Showdown", "A rhythm and button-sequence fight",
     "Trade blows on the beat, press a combination back from memory, dodge fast attacks and hold a shield."),
    ("lakeside-gallery", lakeside_gallery, "Lakeside Gallery", "A shooting gallery on rule cards",
     "Boats cross the lake in three rows and any button fires one shot straight up, so lead them: 20 shots, the far "
     "rows pay more, an accuracy bonus, and a golden prize boat that lights an add-a-ball."),
    ("wolf-moon", wolf_moon, "Wolf Moon", "Hold both sides",
     "Wolves come from the left and the right: the left flipper shoots left, the right flipper right. Five bolts to "
     "spare; let one reach you and it is over."),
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
