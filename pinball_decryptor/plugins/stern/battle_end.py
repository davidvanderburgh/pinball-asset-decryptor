"""PAD-2078 round 26 (DoomWalrus666): what the end of a battle's round needs built - the countdown and time-up sounds the
app makes itself, and the tiebreaker's pictures: its four texts, drawn here at build time in any font and color (the
runtime's own fonts would each cost a whole atlas), ATTACK in fire, and the ruined city at sunset behind it.

Everything is made in code: no files, no artwork, no recordings.
"""
from __future__ import annotations

import io
import os
import wave

from . import split_battle as SB

RATE = 44100
#: the runtime plays no tick while the one before it still sounds, so a tick ends inside its second
TICK_MAX_S = 0.9
#: the longest time-up sound of the owner's (a call; the fight has moved on by then)
TIMEUP_MAX_S = 10.0
SCREEN = (1360, 768)
#: battle_mode.c ATT_FRAMES: ATTACK's frames of fire, one under the other in its picture
ATTACK_FRAMES = 4


# ---- the sounds ---------------------------------------------------------------------------------------------------

def _tone(secs, parts, decay, attack=0.004):
    """A struck or held tone: *parts* are ``(hertz, level)``, all falling away at *decay* a second (0: held)."""
    import numpy as np
    t = np.arange(int(RATE * secs)) / RATE
    y = sum(lv * np.sin(2 * np.pi * hz * t) * np.exp(-decay * (0.6 + 0.4 * hz / parts[0][0]) * t) for hz, lv in parts)
    y = y * np.minimum(1.0, t / attack)
    return y * np.minimum(1.0, (secs - t) / 0.02)


def _pad(secs, *at):
    """The sounds of *at* (``(start second, samples)``) in one of *secs*."""
    import numpy as np
    out = np.zeros(int(RATE * secs))
    for s, y in at:
        i = int(RATE * s)
        n = min(len(y), len(out) - i)
        out[i:i + n] += y[:n]
    return out


def _samples(key):
    import numpy as np
    if key == "bell":
        return _tone(0.85, ((880, 1), (1763, .6), (2637, .45), (3530, .22), (4699, .15)), 5)
    if key == "chime":
        return _pad(0.85, (0, _tone(0.8, ((1319, 1), (2638, .3), (3957, .12)), 6)),
                    (0.13, _tone(0.7, ((1047, 1), (2094, .3), (3141, .12)), 6)))
    if key == "alarm":
        a, b = (_tone(0.11, ((hz, 1), (hz * 3, .33), (hz * 5, .2)), 0) for hz in (740, 988))
        return _pad(0.5, (0, a), (0.12, b), (0.24, a), (0.36, b))
    if key == "tick":
        rnd = np.random.RandomState(2078)
        n = int(RATE * 0.09)
        click = rnd.uniform(-1, 1, n) * np.exp(-np.arange(n) / RATE * 260)
        return _pad(0.12, (0, click * .5 + _tone(0.09, ((1900, 1), (3100, .5)), 60, .001)))
    if key == "buzzer":
        return _tone(1.3, tuple((116.5 * k, 1.0 / k) for k in range(1, 16)), 0, .01) \
            + _tone(1.3, tuple((118.9 * k, 1.0 / k) for k in range(1, 16)), 0, .01)
    if key == "gong":
        return _tone(3.2, ((98, 1), (147, .7), (196, .5), (247, .55), (331, .4), (466, .3), (622, .22), (843, .14)), 1.1, .015)
    if key == "horn":
        return _tone(1.8, tuple((hz * k, lv / k ** 1.2) for hz, lv in ((155.6, 1), (196, .8), (233.1, .7))
                                for k in range(1, 10)), 0, .06)
    return _tone(0.16, ((1000, 1), (2000, .15)), 0)                                         # "beep"


def _wav(samples, rate=RATE):
    import numpy as np
    peak = float(np.abs(samples).max()) or 1.0
    data = (samples / peak * 0.8 * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)
    return out.getvalue()


def sound_wav(key):
    """The WAV bytes of the app's own sound *key* (split_battle TICK_SOUNDS, TIMEUP_SOUNDS)."""
    return _wav(_samples(key))


def cut_wav(path, secs):
    """The WAV bytes of the owner's *path*, its first *secs* seconds with a short fade; the file as it is when it is no
    longer than that, or is not plain 16-bit sound (the sound pipeline converts those)."""
    import numpy as np
    with open(path, "rb") as f:
        raw = f.read()
    try:
        with wave.open(io.BytesIO(raw)) as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            keep = int(rate * secs)
            if n <= keep:
                return raw
            data = w.readframes(keep)
    except (wave.Error, EOFError):
        return raw
    if width != 2:                                      # cut only: a fade needs the samples
        body = data
    else:
        y = np.frombuffer(data, "<i2").reshape(-1, ch).astype(float)
        fade = min(len(y), int(rate * 0.03))
        if fade:
            y[-fade:] *= np.linspace(1, 0, fade)[:, None]
        body = y.astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(body)
    return out.getvalue()


#: the settings' sounds: (key, its cue on the code mode, its longest). The last two are the tiebreaker's (PAD-2844)
SOUNDS = (("tick", "tick", TICK_MAX_S), ("timeup", "timeup", TIMEUP_MAX_S),
          ("tieready", "tieready", TIMEUP_MAX_S), ("tieattack", "tieattack", TIMEUP_MAX_S))


def sound_bytes(project, cfg, key):
    """What *key* (one of :data:`SOUNDS`) plays on the machine: the owner's file, else the picked built-in sound."""
    s = cfg[key]
    src = SB.asset_path(project, s["file"])
    most = dict((k, m) for k, _c, m in SOUNDS)[key]
    return cut_wav(src, most) if src else sound_wav(s["sound"])


def louder(raw, db):
    """PAD-2844: the WAV bytes *raw* played *db* dB louder the way the card build does it: scaled, its loudest peaks
    folded under full scale. Sound that is not plain 16-bit is given back as it is."""
    import numpy as np
    if not db:
        return raw
    try:
        with wave.open(io.BytesIO(raw)) as w:
            ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            data = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return raw
    if width != 2:
        return raw
    y = np.frombuffer(data, "<i2").astype(float) / 32768 * 10 ** (db / 20)
    top, knee = 0.97, 0.68
    a = np.abs(y)
    y = np.where(a > knee, np.sign(y) * (knee + (top - knee) * np.tanh((a - knee) / (top - knee))), y)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    return out.getvalue()


def sound_plan(cfg):
    """``[(key, cue)]`` of the end-of-round and tiebreaker sounds the battle has switched on."""
    return [(k, cue) for k, cue, _m in SOUNDS if cfg[k]["on"] and (cfg["tie"]["on"] or not k.startswith("tie"))]


# ---- the tiebreaker's texts ---------------------------------------------------------------------------------------

def _hex(c):
    s = str(c).lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def _fits(words, font_at, px, least, width, lines):
    """*words* in at most *lines* lines no wider than *width*, at the biggest size from *px* down: ``(lines, font)``. At
    *least* the lines may be more, and a word wider than the screen is cut between letters."""
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    while True:
        font = font_at(px)
        out, cur = [], ""
        for w in words.split():
            t = (cur + " " + w) if cur else w
            if cur and d.textlength(t, font=font) > width:
                out.append(cur)
                cur = w
            else:
                cur = t
        out.append(cur)
        wide = max(d.textlength(x, font=font) for x in out)
        if (wide <= width and len(out) <= lines) or px <= least:
            break
        px = max(least, int(px * 0.94))
    if wide > width:
        cut = []
        for ln in out:
            while d.textlength(ln, font=font) > width and len(ln) > 1:
                k = len(ln)
                while k > 1 and d.textlength(ln[:k], font=font) > width:
                    k -= 1
                cut.append(ln[:k])
                ln = ln[k:]
            cut.append(ln)
        out = cut
    return out, font, px


def _balanced(lines, words, font):
    """Two lines of about the same length look better than a long one and a stray word."""
    from PIL import Image, ImageDraw
    ws = words.split()
    if len(lines) != 2 or len(ws) < 3:
        return lines
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    pairs = [(" ".join(ws[:k]), " ".join(ws[k:])) for k in range(1, len(ws))]
    return list(min(pairs, key=lambda p: max(d.textlength(x, font=font) for x in p)))


def _mask(lines, font, px, stroke, edge):
    """The lines' letters and the letters with their rim, as two "L" pictures, *edge* clear round them."""
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    w = int(max(d.textlength(x, font=font) for x in lines)) + 2 * edge
    step = int(px * 1.16)
    h = step * len(lines) + int(px * 0.12) + 2 * edge
    letters, rim = Image.new("L", (w, h), 0), Image.new("L", (w, h), 0)
    for im, s in ((letters, 0), (rim, stroke)):
        d = ImageDraw.Draw(im)
        for i, ln in enumerate(lines):
            d.text((w / 2, edge + step * (i + 0.5)), ln, font=font, fill=255, anchor="mm", stroke_width=s, stroke_fill=255)
    return letters, rim


def _font_at(face):
    from PIL import ImageFont

    def at(px):
        try:
            return ImageFont.truetype(face, px) if face else ImageFont.load_default(px)
        except Exception:                               # noqa: BLE001 - a face that does not load
            return ImageFont.load_default(px)
    return at


def words_picture(words, color, face, px, width, lines, least=20):
    """*words* (RGBA) as a film title's: the color lit from above, a black rim and a soft shadow."""
    from PIL import Image, ImageChops, ImageFilter
    rows, font, px = _fits(words, _font_at(face), px, least, width, lines)
    rows = _balanced(rows, words, font)
    stroke = max(2, px // 16)
    edge = stroke + 14
    letters, rim = _mask(rows, font, px, stroke, edge)
    w, h = letters.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow = ImageChops.offset(rim, 3, 5).filter(ImageFilter.GaussianBlur(5)).point(lambda v: int(v * 0.8))
    out.paste((0, 0, 0, 255), (0, 0), shadow)
    out.alpha_composite(Image.merge("RGBA", [Image.new("L", (w, h), 0)] * 3 + [rim]))
    r, g, b = _hex(color)
    grad = Image.new("RGB", (1, h))
    step = px * 1.16
    for y in range(h):                                  # each line of words runs from light to its own color
        k = ((y - edge) % step) / step if edge <= y < h - edge else 0.5
        m = 0.45 * max(0.0, 1 - k * 2)
        dark = 1 - 0.28 * max(0.0, k * 2 - 1)
        grad.putpixel((0, y), tuple(int((c + (255 - c) * m) * dark) for c in (r, g, b)))
    out.paste(grad.resize((w, h)), (0, 0), letters)
    return out


def _smooth(shape, cell, rnd):
    """Smooth noise 0..1 of *shape* with lumps about *cell* (high, wide) pixels, wrapping from bottom to top."""
    import numpy as np
    from PIL import Image
    h, w = shape
    gh, gw = max(2, h // cell[0]), max(2, w // cell[1])
    g = rnd.uniform(0, 1, (gh, gw))
    g = np.concatenate((g, g, g))
    im = Image.fromarray((g * 255).astype("uint8"), "L").resize((w, h * 3), Image.BICUBIC)
    return np.asarray(im, dtype=float)[h:2 * h] / 255.0


def attack_picture(words, color, face, px=190, width=940):
    """ATTACK on fire (RGBA): :data:`ATTACK_FRAMES` frames, one under the other. The letters burn from white-hot at the
    foot through the owner's color to a dark red top, with flames licking up off them."""
    import numpy as np
    from PIL import Image, ImageFilter
    rows, font, px = _fits(words, _font_at(face), px, 40, width, 2)
    rows = _balanced(rows, words, font)
    lick = int(px * 0.5)                                # room for the flames over the letters
    stroke = max(3, px // 22)
    letters, rim = _mask(rows, font, px, stroke, stroke + 18)
    w, h0 = letters.size
    h = min(h0 + lick, 2048 // ATTACK_FRAMES)
    up = h - h0

    def tall(im):
        t = Image.new("L", (w, h), 0)
        t.paste(im, (0, up))
        return t
    L, R = tall(letters), tall(rim)
    a, ra = np.asarray(L, float) / 255, np.asarray(R, float) / 255
    base = np.array(_hex(color), float)
    hot = np.array((255, 250, 200), float)
    deep = base * np.array((0.62, 0.30, 0.25))
    ys, xs = np.mgrid[0:h, 0:w]
    step = px * 1.16
    k = np.clip(((ys - up - stroke - 18) % step) / step, 0, 1)          # 0 at a line's top, 1 at its foot
    out = Image.new("RGBA", (w, h * ATTACK_FRAMES), (0, 0, 0, 0))
    lumps, fine = (_smooth((h, w), c, np.random.RandomState(s)) for c, s in (((70, 17), 1), ((30, 8), 2)))
    for n in range(ATTACK_FRAMES):
        turn = n / ATTACK_FRAMES                        # the noise climbs once round in the four frames
        n1, n2 = np.roll(lumps, -int(h * turn), 0), np.roll(fine, -int(h * turn), 0)
        noise = 0.6 * n1 + 0.4 * n2
        # the flames: the letters smeared upward, thinner and more broken the higher they get
        flame = np.zeros((h, w))
        steps = 22
        for s in range(steps):
            f = s / steps
            dy = int(lick * 1.15 * f)
            sway = ((n1 - 0.5) * 60 * f + 9 * f * np.sin(ys / 13.0 + xs / 21.0 + 6.283 * turn)).astype(int)
            src = ra[np.clip(ys + dy, 0, h - 1), np.clip(xs + sway, 0, w - 1)] * (ys + dy < h)
            flame = np.maximum(flame, src * np.clip((noise * 1.75 - 0.22 - f * 1.1) * 3.2, 0, 1) * (1 - f) ** 0.8)
        flame = np.asarray(Image.fromarray((flame * 255).astype("uint8"), "L").filter(ImageFilter.GaussianBlur(1.6)), float) / 255
        glow = np.asarray(R.filter(ImageFilter.GaussianBlur(14)), float) / 255
        rgb = np.zeros((h, w, 3))
        al = glow * 0.55                                # a glow of the color round it all
        rgb += (base * 0.8)[None, None]
        heat = np.clip(flame, 0, 1)[..., None]
        tip = np.array((255, 214, 90), float) * 0.6 + base * 0.4        # dark at the tips, the color, near yellow at the letters
        frgb = np.where(heat < 0.5, deep + (base - deep) * (heat * 2), base + (tip - base) * (heat * 2 - 1))
        fa = np.clip(flame * 1.25, 0, 1)
        rgb = rgb * (1 - fa[..., None]) + frgb * fa[..., None]
        al = fa + al * (1 - fa)
        edge = ra[..., None]                            # the dark rim, so the letters read on any picture
        rgb = rgb * (1 - edge) + np.array((34, 4, 0)) * edge
        al = ra + al * (1 - ra)
        kk = np.clip(k + (noise - 0.5) * 0.55, 0, 1)[..., None]
        body = np.where(kk < 0.5, deep + (base - deep) * (kk * 2), base + (hot - base) * (kk * 2 - 1))
        rgb = rgb * (1 - a[..., None]) + body * a[..., None]
        fr = np.dstack((np.clip(rgb, 0, 255), np.clip(al, 0, 1) * 255)).astype("uint8")
        out.paste(Image.fromarray(fr, "RGBA"), (0, n * h))
    return out


#: each text's picture: (size, widest, most lines), sized for where battle_mode.c draw_tie puts it
_LAYOUT = {"title": (112, 1180, 2), "how": (40, 1080, 4), "ready": (130, 1180, 2)}


def tie_picture(project, cfg, key):
    """The picture of the tiebreaker's text *key* (title, how, ready, attack), or None when it has no words."""
    from . import battle_build as BB
    t = cfg["tie"][key]
    words = SB.tie_words(cfg, key)
    if not words:
        return None
    face = BB._font(48, SB.font_file(project, t["font"]))[0]
    if key == "attack":
        return attack_picture(words, t["color"], face)
    px, width, lines = _LAYOUT[key]
    return words_picture(words, t["color"], face, px, width, lines)


def tie_pictures(project, cfg):
    """``[(name, PIL image)]`` the tiebreaker adds to the set; none with it off."""
    if not cfg["tie"]["on"]:
        return []
    out = [("tiebg", background(project, cfg))]
    for key in SB.TIE_TEXTS:
        im = tie_picture(project, cfg, key)
        if im is not None:
            out.append(("tie_" + key, im))
    return out


# ---- the ruined city ----------------------------------------------------------------------------------------------

def background(project, cfg):
    """The tiebreaker's background: the owner's picture filling the screen, else :func:`city_picture`."""
    from PIL import Image
    from . import battle_build as BB
    src = SB.asset_path(project, cfg["tie"]["picture"])
    if src:
        try:
            with Image.open(src) as raw:
                return BB._cover(raw, SCREEN)
        except Exception:                               # noqa: BLE001 - a picture that does not open: the app's
            pass
    return city_picture()


def _wreck(d, rnd, x, w, top, foot, wall, sky, lit):
    """One broken tower: a jagged top, rows of empty windows with the sky through some, bent steel over the break."""
    n = max(5, w // 9)
    jag, y = [], top
    for i in range(n + 1):
        y = min(foot - 20, max(top - 30, y + rnd.uniform(-26, 30)))
        jag.append((x + w * i / n, y))
    d.polygon([(x, foot)] + jag + [(x + w, foot)], fill=wall)
    side = tuple(int(c * 0.62) for c in wall)
    cut = max(4, w // 5)                                # the side away from the sun
    d.polygon([(x, foot)] + [p for p in jag if p[0] <= x + cut] + [(x + cut, foot)], fill=side)
    for px, py in jag[::2]:                             # steel
        d.line((px, py, px + rnd.uniform(-9, 9), py - rnd.uniform(8, 34)), fill=side, width=2)
    fw, fh = max(5, w // 11), max(8, w // 8)
    for wy in range(int(top) + 26, int(foot), int(fh * 1.75)):
        for wx in range(int(x) + 5, int(x + w) - fw - 2, int(fw * 1.7)):
            ceil = max(p[1] for p in jag if abs(p[0] - wx - fw / 2) <= w / n + 2) if jag else top
            if wy < ceil + 8 or rnd.random() < 0.12:
                continue
            r = rnd.random()
            fill = lit if r < 0.022 else sky if r < 0.07 else tuple(int(c * rnd.uniform(.34, .58)) for c in wall)
            d.rectangle((wx, wy, wx + fw, wy + fh), fill=fill)
    for _ in range(max(1, w // 60)):                    # holes blown in it
        hx, hy, r = rnd.uniform(x + 8, x + w - 8), rnd.uniform(top + 60, max(top + 61, foot - 60)), rnd.uniform(10, w / 5)
        pts = [(hx + r * rnd.uniform(.6, 1.1) * c, hy + r * rnd.uniform(.6, 1.2) * s)
               for c, s in ((1, 0), (.7, .7), (0, 1), (-.7, .7), (-1, 0), (-.7, -.7), (0, -1), (.7, -.7))]
        d.polygon(pts, fill=tuple(int(c * 0.35) for c in wall))


def city_picture():
    """The app's own background (RGBA, the whole screen): a wrecked city at sunset, three rows of broken towers going
    into the haze, smoke, fires and a street of rubble in front."""
    import math
    import random
    import numpy as np
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    W, H = SCREEN
    rnd, nrnd = random.Random(26), np.random.RandomState(26)
    ys, xs = np.mgrid[0:H, 0:W].astype(float)
    stops = ((0, (38, 24, 58)), (.28, (112, 42, 68)), (.5, (206, 78, 50)), (.68, (250, 148, 60)), (.82, (255, 196, 110)), (1, (255, 206, 130)))
    v = ys / (H * 0.86)
    sky = np.dstack([np.interp(v, [s[0] for s in stops], [s[1][c] for s in stops]) for c in range(3)])
    cloud = 0.55 * _smooth((H, W), (46, 260), nrnd) + 0.3 * _smooth((H, W), (22, 110), nrnd) + 0.15 * _smooth((H, W), (9, 40), nrnd)
    c = np.clip((cloud - 0.5) * 5, 0, 1)[..., None] * np.clip(1.15 - v, 0, 1)[..., None]
    under = np.clip(v * 1.3, 0, 1)[..., None]           # clouds lit from below by the low sun
    sky = sky * (1 - 0.62 * c) + (np.array((60, 30, 52)) * (1 - under) + np.array((255, 128, 74)) * under) * 0.62 * c
    sx, sy = W * 0.56, H * 0.60
    r = np.hypot(xs - sx, ys - sy)
    glow = np.clip(0.8 * np.exp(-r / 110) + 0.35 * np.exp(-r / 380), 0, 1)[..., None]
    sky = 255 - (255 - sky) * (1 - np.array((255, 176, 84))[None, None] / 255 * glow)       # a screen blend: it never turns green
    disc = np.clip((56 - r) / 3, 0, 1)[..., None]
    sky = sky * (1 - disc) + np.array((255, 240, 200)) * disc
    im = Image.fromarray(np.clip(sky, 0, 255).astype("uint8"), "RGB")

    def smoke(im, at, height, wide, dark, seed):
        """A column of smoke leaning with the wind, from *at* up."""
        rr = random.Random(seed)
        m = Image.new("L", (W // 2, H // 2), 0)
        md = ImageDraw.Draw(m)
        for i in range(90):
            f = i / 90
            x = at[0] + f * f * 210 + rr.gauss(0, 8 + 20 * f)
            y = at[1] - f * height
            q = wide * (0.3 + f * 1.3) * rr.uniform(.7, 1.2)
            md.ellipse(((x - q) / 2, (y - q) / 2, (x + q) / 2, (y + q) / 2), fill=int(150 * (1 - f) ** 0.7) + 30)
        m = m.filter(ImageFilter.GaussianBlur(7)).resize((W, H), Image.BICUBIC)
        grain = Image.fromarray((_smooth((H, W), (24, 24), np.random.RandomState(seed)) * 130 + 125).astype("uint8"), "L")
        im.paste(dark, (0, 0), ImageChops.multiply(m, grain))
    # three rows, the far ones paler (haze) and lower on the sky
    rows = ((0.74, 26, (150, 330), (46, 92), (168, 92, 74)), (0.82, 15, (190, 430), (74, 140), (104, 54, 54)),
            (0.93, 9, (150, 520), (110, 210), (54, 32, 40)))
    for n, (foot, count, tall, wide, wall) in enumerate(rows):
        for i in range(2 + n):
            smoke(im, (W * rnd.choice((rnd.uniform(-.1, .28), rnd.uniform(.7, 1))), H * foot), rnd.uniform(330, 560), 40 + 22 * n, tuple(int(q * 0.55) for q in wall), 10 * n + i)
        d = ImageDraw.Draw(im)
        order = list(range(count))
        rnd.shuffle(order)
        for i in order:
            w = rnd.randint(*wide)
            x = W * (i + rnd.uniform(-.2, .5)) / count - w / 2
            mid = 1 - 0.55 * math.exp(-((x + w / 2 - sx) / 260) ** 2)       # lower round the sun
            shade = rnd.uniform(.86, 1.14)
            base = tuple(int(min(255, q * shade)) for q in wall)
            _wreck(d, rnd, x, w, H * foot - rnd.uniform(*tall) * mid, H * foot + 30, base, (250, 156, 82), (255, 190, 90))
        lum = (_smooth((H, W), (16, 12), nrnd) * 0.5 + _smooth((H, W), (90, 30), nrnd) * 0.5 - 0.5) * (58 + 26 * n)
        body = np.clip(np.asarray(im, float) + lum[..., None], 0, 255)              # soot, dust and wear on the walls
        below = np.clip((ys - H * (foot - 0.36 + 0.06 * n)) / 60, 0, 1)[..., None]
        im = Image.fromarray((np.asarray(im, float) * (1 - below) + body * below).astype("uint8"), "RGB")
        im = im.filter(ImageFilter.GaussianBlur((1.3, 0.8, 0.45)[n]))               # the far rows softer
        haze = Image.new("L", (1, H))
        for y in range(H):
            haze.putpixel((0, y), int((92 - 26 * n) * max(0.0, 1 - abs(y / H - foot + 0.03) / 0.22)))
        im.paste((236, 130, 76), (0, 0), haze.resize((W, H)))
    # fires in the ruins, their light on the haze
    fire = Image.new("RGB", (W, H), (0, 0, 0))
    fd = ImageDraw.Draw(fire)
    for _ in range(12):
        x, y, q = rnd.uniform(20, W - 20), rnd.uniform(H * .74, H * .86), rnd.uniform(8, 24)
        for _i in range(9):
            a, b = rnd.gauss(x, q * .7), rnd.uniform(q, q * 2.6)
            fd.polygon(((a - q * .35, y), (a + rnd.uniform(-6, 6), y - b), (a + q * .35, y)), fill=(255, rnd.randint(110, 200), 40))
    im = ImageChops.screen(im, fire.filter(ImageFilter.GaussianBlur(26)))
    im = ImageChops.screen(im, fire.filter(ImageFilter.GaussianBlur(3)))
    # the street: cracked ground, then slabs, bricks and bent steel heaped in front
    d = ImageDraw.Draw(im)
    ground = int(H * 0.855)
    for y in range(ground, H):
        f = (y - ground) / (H - ground)
        d.line((0, y, W, y), fill=(int(92 - 52 * f), int(56 - 30 * f), int(52 - 24 * f)))
    for _ in range(26):
        x, y = rnd.uniform(0, W), rnd.uniform(ground + 6, H)
        for _i in range(6):
            nx, ny = x + rnd.uniform(-60, 60), y + rnd.uniform(-7, 9)
            d.line((x, y, nx, ny), fill=(34, 20, 24), width=2)
            x, y = nx, ny
    bits = sorted((rnd.uniform(ground - 16, H + 6), rnd.uniform(-20, W + 20)) for _ in range(620))
    for y, x in bits:
        f = max(0.0, (y - ground + 16) / (H - ground + 22))
        edge = abs(x / W - 0.5) * 2                     # heaped at the sides, thin in the middle
        if rnd.random() > 0.3 + 0.7 * edge:
            continue
        q = rnd.uniform(4, 13) * (0.7 + 1.5 * f) * (0.8 + 0.7 * edge)
        ang, flat = rnd.uniform(0, math.pi), rnd.uniform(.35, .8)
        y -= edge * edge * 46 * rnd.random()
        pts = [(x + q * math.cos(ang + t) * rnd.uniform(.8, 1.25), y + q * flat * math.sin(ang + t)) for t in (0, 1.3, 2.5, 3.9, 5.1)]
        tone = rnd.uniform(.75, 1.25) * (1 - .45 * f)
        col = rnd.choice(((112, 78, 70), (96, 70, 68), (126, 70, 52), (84, 66, 70)))
        d.polygon(pts, fill=tuple(int(q2 * tone) for q2 in col))
        top = sorted(pts, key=lambda p: p[1])[:2]       # the edge the sunset catches
        d.line(top[0] + top[1], fill=tuple(int(min(255, q2 * tone * 1.9)) for q2 in (150, 88, 58)), width=2)
        if rnd.random() < 0.035:
            d.line((x, y, x + rnd.uniform(-50, 50), y - rnd.uniform(20, 62)), fill=(38, 26, 30), width=3)
    # film grain, and darker corners
    a = np.asarray(im, float)
    a += nrnd.normal(0, 3.2, (H, W))[..., None]
    a *= (1 - 0.36 * np.clip(np.hypot((xs - W / 2) / (W / 2), (ys - H / 2) / (H / 2)) - 0.55, 0, 1))[..., None]
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"), "RGB").convert("RGBA")


def _file_stamp(project, cfg):
    """The settings' files these pictures and sounds are made of, for the build's stamp."""
    out = [SB.asset_path(project, cfg["tie"]["picture"])]
    out += [SB.font_file(project, cfg["tie"][k]["font"]) for k in SB.TIE_TEXTS]
    out += [SB.asset_path(project, cfg[k]["file"]) for k, _c, _m in SOUNDS]
    return [[os.path.basename(p), os.path.getsize(p), int(os.path.getmtime(p))] if p else None for p in out]


def made_from(project, cfg):
    """What the sounds and pictures here depend on beyond battle.cfg's text."""
    return {"tie": cfg["tie"], "tick": cfg["tick"], "timeup": cfg["timeup"], "files": _file_stamp(project, cfg)}


def preview(project, cfg, key):
    """PNG bytes of the tiebreaker's text *key* over its background, about as the machine shows it."""
    from PIL import Image
    W, H = SCREEN
    canvas = background(project, cfg).convert("RGBA")
    im = tie_picture(project, cfg, key)
    if im is not None:
        if key == "attack":
            im = im.crop((0, 0, im.width, im.height // ATTACK_FRAMES))
        y = {"ready": 240, "attack": 280}.get(key, 190)
        if key == "how":
            pad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            pad.paste((0, 0, 0, 150), (W // 2 - im.width // 2 - 26, y - im.height // 2 - 14, W // 2 + im.width // 2 + 26, y + im.height // 2 + 14))
            canvas = Image.alpha_composite(canvas, pad)
        canvas.alpha_composite(im, (max(0, W // 2 - im.width // 2), max(0, y - im.height // 2)))
    out = io.BytesIO()
    canvas.convert("RGB").resize((W * 5 // 8, H * 5 // 8), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()
