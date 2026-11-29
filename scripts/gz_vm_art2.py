"""PAD-1711, third pass: the Godzilla showcase's art from generated pictures, cut out and animated.

The pictures come from an open image model run on the maker's own PC (scripts/pad1711_imagegen.py and its prompts,
scripts/pad1711_art_prompts.json); the chosen ones sit in a folder (``ART``, by default C:/Users/david/Documents/development/imagegen/picks)
that is not part of PAD. This module turns them into what a mode needs:

  cutout(path)            a sprite cut from its flat backdrop (magenta for look A, black for look B)
  Rig(sprite, bones)      the sprite as a soft puppet: each bone a pivot, a reach and a weight; pose(angles...) bends
                          it smoothly, so one drawing gives a breathing, swaying, stepping loop at 12 frames a second
  frame(sprite, w, h)     a sprite stood on a frame's foot line, every pose the same size
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ART = os.environ.get("PAD1711_ART", r"C:\Users\david\Documents\development\imagegen\picks")


def src(name):
    return os.path.join(ART, name + ".png")


def _hsv(a):
    r, g, b = [a[:, :, i].astype(np.float32) / 255.0 for i in range(3)]
    mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    d = mx - mn
    h = np.zeros_like(mx)
    m = d > 1e-6
    rm, gm, bm = m & (mx == r), m & (mx == g) & (mx != r), m & (mx == b) & (mx != r) & (mx != g)
    h[rm] = ((g - b)[rm] / d[rm]) % 6
    h[gm] = (b - r)[gm] / d[gm] + 2
    h[bm] = (r - g)[bm] / d[bm] + 4
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0)
    return h * 60.0, s, mx


def _from_border(cand):
    """The part of ``cand`` (bool) joined to the picture's edge."""
    m = Image.fromarray((cand * 255).astype(np.uint8), "L")
    w, h = m.size
    pad = Image.new("L", (w + 2, h + 2), 255)
    pad.paste(m, (1, 1))
    ImageDraw.floodfill(pad, (0, 0), 128)
    return np.array(pad)[1:-1, 1:-1] == 128


def cutout(path, backdrop="magenta", crop=True, shrink=1):
    """The sprite of a generated picture, its flat backdrop (and the shadow painted on it) made clear."""
    im = Image.open(path).convert("RGB")
    a = np.array(im)
    h, s, v = _hsv(a)
    if backdrop == "magenta":
        cand = (h > 285) & (h < 350) & (s > 0.28) & (v > 0.22)
    elif backdrop == "white":
        cand = (v > 0.92) & (s < 0.08)
    else:
        cand = v < 0.11
    bg = _from_border(cand)
    if backdrop == "magenta":                      # the pink that bleeds into the sprite's edge
        near = np.array(Image.fromarray((bg * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9))) > 0
        bg |= near & (h > 285) & (h < 350) & (s > 0.14)
    alpha = Image.fromarray(((~bg) * 255).astype(np.uint8), "L")
    for _ in range(shrink):
        alpha = alpha.filter(ImageFilter.MinFilter(3))
    out = Image.fromarray(np.dstack([a, np.array(alpha)]), "RGBA")
    # drop specks: keep what is joined to the biggest part
    if crop:
        box = alpha.point(lambda x: 255 if x > 0 else 0).getbbox()
        out = out.crop(box)
    return out


def biggest(sprite, keep=1):
    """Only the sprite's largest joined piece(s) (specks of backdrop detail go)."""
    al = np.array(sprite)[:, :, 3] > 0
    lab = np.zeros(al.shape, np.int32)
    n = 0
    sizes = {}
    img = Image.fromarray((al * 255).astype(np.uint8), "L")
    px = img.load()
    for y in range(0, al.shape[0], 4):
        for x in range(0, al.shape[1], 4):
            if px[x, y] == 255:
                n += 1
                ImageDraw.floodfill(img, (x, y), n % 250 + 1)
                arr = np.array(img)
                m = (arr == n % 250 + 1) & (lab == 0)
                lab[m] = n
                sizes[n] = int(m.sum())
                px = img.load()
    if not sizes:
        return sprite
    top = sorted(sizes, key=sizes.get, reverse=True)[:keep]
    a = np.array(sprite)
    a[:, :, 3] = np.where(np.isin(lab, top), a[:, :, 3], 0)
    out = Image.fromarray(a, "RGBA")
    return out.crop(out.getchannel("A").getbbox())


def scaled(sprite, k):
    return sprite.resize((max(1, int(round(sprite.width * k))), max(1, int(round(sprite.height * k)))), Image.LANCZOS)


def clean_alpha(sprite, cut=128):
    a = np.array(sprite)
    a[:, :, 3] = np.where(a[:, :, 3] >= cut, 255, 0)
    return Image.fromarray(a, "RGBA")


def frame(sprite, w, h, foot=6, cx=None, dx=0):
    """The sprite on a w x h frame, its feet ``foot`` px above the frame's foot, its middle at ``cx`` (the frame's)."""
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = int((cx if cx is not None else w / 2) - sprite.width / 2 + dx)
    out.alpha_composite(sprite, (x, h - foot - sprite.height))
    return out


def sheet(frames, max_w=2048):
    w, h = frames[0].size
    per = max(1, min(len(frames), max_w // w))
    rows = (len(frames) + per - 1) // per
    out = Image.new("RGBA", (w * per, h * rows), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        out.paste(f, ((i % per) * w, (i // per) * h))
    return out


# ---- the puppet ---------------------------------------------------------------------------------------------------
class Rig:
    """A sprite bent smoothly. ``bones``: {name: (pivot x, pivot y, centre x, centre y, reach)}: the part of the picture
    within ``reach`` of the centre turns about the pivot, fading out to nothing at its edge. A pose gives each bone a
    turn in degrees, a shift (dx, dy) and a stretch; the pixel at p moves by the weighted sum of its bones' moves."""

    def __init__(self, sprite, bones, margin=40):
        self.margin = margin
        w, h = sprite.size
        self.im = Image.new("RGBA", (w + 2 * margin, h + 2 * margin), (0, 0, 0, 0))
        self.im.alpha_composite(sprite, (margin, margin))
        self.a = np.array(self.im)
        H, W = self.a.shape[:2]
        self.yy, self.xx = np.mgrid[0:H, 0:W].astype(np.float32)
        self.bones = {}
        for name, (px, py, cx, cy, reach) in bones.items():
            d = np.hypot(self.xx - (cx + margin), self.yy - (cy + margin)) / float(reach)
            wgt = np.clip(1.0 - d, 0, 1)
            wgt = wgt * wgt * (3 - 2 * wgt)                # smooth step
            self.bones[name] = (px + margin, py + margin, wgt)

    def pose(self, **moves):
        """moves: name=(turn degrees, dx, dy, stretch x, stretch y) or just a turn."""
        dx = np.zeros_like(self.xx)
        dy = np.zeros_like(self.yy)
        for name, mv in moves.items():
            if not isinstance(mv, (tuple, list)):
                mv = (mv, 0, 0, 1, 1)
            mv = list(mv)
            ang, tx, ty, sx, sy = mv + [0, 0, 0, 1, 1][len(mv):]
            px, py, wgt = self.bones[name]
            r = math.radians(-ang)                        # inverse map: where each output pixel comes from
            c, s = math.cos(r), math.sin(r)
            ox, oy = (self.xx - px - tx) / sx, (self.yy - py - ty) / sy
            srcx, srcy = px + ox * c - oy * s, py + ox * s + oy * c
            dx += wgt * (srcx - self.xx)
            dy += wgt * (srcy - self.yy)
        sx_, sy_ = self.xx + dx, self.yy + dy
        H, W = self.a.shape[:2]
        x0 = np.clip(np.floor(sx_).astype(np.int32), 0, W - 2)
        y0 = np.clip(np.floor(sy_).astype(np.int32), 0, H - 2)
        fx = np.clip(sx_ - x0, 0, 1)[:, :, None]
        fy = np.clip(sy_ - y0, 0, 1)[:, :, None]
        pre = self.a.astype(np.float32)
        pre[:, :, :3] *= pre[:, :, 3:4] / 255.0           # premultiplied, so edges do not pick up the clear colour
        out = (pre[y0, x0] * (1 - fx) * (1 - fy) + pre[y0, x0 + 1] * fx * (1 - fy)
               + pre[y0 + 1, x0] * (1 - fx) * fy + pre[y0 + 1, x0 + 1] * fx * fy)
        al = out[:, :, 3:4]
        rgb = np.where(al > 0, out[:, :, :3] * 255.0 / np.maximum(al, 1e-3), 0)
        res = np.dstack([np.clip(rgb, 0, 255), np.where(al >= 128, 255, 0)]).astype(np.uint8)
        m = self.margin
        return Image.fromarray(res, "RGBA").crop((m // 2, m // 2, W - m // 2, H - m // 2))


def glow_blue(sprite, gain=1.5, lift=40):
    """The back plates lit: every strongly blue pixel made brighter (the roar's frames pulse between two of these)."""
    a = np.array(sprite).astype(np.float32)
    h, s, v = _hsv(a[:, :, :3].astype(np.uint8))
    m = (h > 180) & (h < 235) & (s > 0.45) & (v > 0.5) & (a[:, :, 3] > 0)
    for k in range(3):
        a[:, :, k] = np.where(m, np.clip(a[:, :, k] * gain + lift, 0, 255), a[:, :, k])
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def gridded(sprite, step=50):
    """For placing bones: the sprite on grey with a labelled grid."""
    out = Image.new("RGBA", sprite.size, (90, 90, 90, 255))
    out.alpha_composite(sprite)
    d = ImageDraw.Draw(out)
    for x in range(0, sprite.width, step):
        d.line([(x, 0), (x, sprite.height)], fill=(255, 255, 0, 110))
        d.text((x + 2, 2), str(x), fill=(255, 255, 0, 255))
    for y in range(0, sprite.height, step):
        d.line([(0, y), (sprite.width, y)], fill=(255, 255, 0, 110))
        d.text((2, y + 2), str(y), fill=(255, 255, 0, 255))
    return out


# ---- what the modes use ------------------------------------------------------------------------------------------
def feet_cx(sprite):
    """The middle of what stands on the ground (the bottom twentieth of the sprite)."""
    al = np.array(sprite)[:, :, 3] > 0
    rows = al[int(al.shape[0] * 0.95):]
    xs = np.nonzero(rows.any(axis=0))[0]
    return float(xs.mean()) if len(xs) else sprite.width / 2.0


def stand(sprite, w, h, foot_x, foot=6):
    """The sprite on a w x h frame: its feet's middle at ``foot_x``, its feet ``foot`` px above the frame's foot."""
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(sprite, (int(round(foot_x - feet_cx(sprite))), h - foot - sprite.height))
    return out


def bright_spot(img):
    """Where a frame is brightest and least coloured (the charged breath in the roar's mouth): (x, y)."""
    a = np.array(img)
    h, s, v = _hsv(a[:, :, :3])
    m = (v > 0.97) & (s < 0.12) & (a[:, :, 3] > 0)
    ys, xs = np.nonzero(m)
    return (float(np.median(xs)), float(np.median(ys))) if len(xs) else (img.width * 0.8, img.height * 0.2)


GA_W, GA_H, GA_K, GA_FOOT_X = 640, 512, 0.6, 300
GA_FRAMES = ["idle0", "idle1", "idle2", "idle3", "idle4", "idle5", "claw", "whip", "roar0", "roar1", "step1", "step2"]
GA_BONES = {"head": (640, 190, 750, 90, 190), "jaw": (730, 105, 810, 140, 70), "tail": (330, 600, 130, 620, 260),
            "tip": (120, 660, 30, 570, 110), "arm": (470, 300, 545, 460, 110), "arm2": (680, 400, 705, 480, 80),
            "chest": (520, 420, 520, 300, 260), "legn": (400, 520, 410, 720, 130), "legf": (570, 620, 590, 740, 110)}


def gz_a_frames2():
    """Look A's monster, twelve frames: a six-frame breathing loop bent from the one standing drawing, the claw and
    the whip as drawn, the roar and the roar with its plates blazing, two steps. Returns ({name: frame}, mouth) where
    mouth is the charged breath's place in the roar's frame."""
    master = cutout(src("a_gz"))
    rig = Rig(master, GA_BONES)
    out = {}

    def put(name, img, k=GA_K):
        out[name] = stand(clean_alpha(scaled(img, k)), GA_W, GA_H, GA_FOOT_X)
    for i in range(6):
        t = 2 * math.pi * i / 6.0
        put("idle%d" % i, rig.pose(head=(2.2 * math.sin(t), 0, 2.5 * math.sin(t)), jaw=2.5 * max(0.0, math.sin(t + 0.6)),
                                    tail=3.5 * math.sin(t + 1.0), tip=9 * math.sin(t + 2.2), arm=4 * math.sin(t + 0.4),
                                    arm2=-4 * math.sin(t), chest=(0, 0, 0, 1 + 0.012 * math.sin(t), 1 + 0.016 * math.sin(t))))
    put("step1", rig.pose(legn=(-9, 10, -16), head=(-2, 0, -4), tail=4, tip=6, arm=6, arm2=-4))
    put("step2", rig.pose(legf=(-8, 10, -14), head=(2, 0, 2), tail=-3, tip=-6, arm=-5, arm2=5))
    put("claw", cutout(src("a_gz_claw")))
    put("whip", cutout(src("a_gz_whip")), 0.555)
    roar = cutout(src("a_gz_roar"))
    put("roar0", roar)
    put("roar1", glow_blue(roar))
    return out, bright_spot(out["roar0"])


def gz_a_sheet2():
    fr, mouth = gz_a_frames2()
    return sheet([fr[n] for n in GA_FRAMES]), mouth


def gz_back2():
    """The monster from behind, 2 frames (its plates pulse): 300 x 244 a frame."""
    b = clean_alpha(scaled(cutout(src("a_gz_back")), 0.34))
    return sheet([frame(b, 300, 244, 0), frame(glow_blue(b, 1.35, 30), 300, 244, 0)])


def heli2():
    """The helicopter head on, 2 frames (the rotor turned over): 240 x 112 a frame."""
    h = clean_alpha(scaled(cutout(src("a_heli")), 0.23))
    f0 = frame(h, 240, 112, 4)
    a = np.array(f0)
    cut = 44                                           # the rotor: the frame's top rows, mirrored for the second frame
    b = a.copy()
    b[:cut] = a[:cut, ::-1]
    return sheet([f0, Image.fromarray(b, "RGBA")])


def missile2():
    """A missile falling nose first, 2 frames of flame: 44 x 150 a frame."""
    m = cutout(src("a_missile"))
    fl = int(m.height * 0.115)                         # the flame is drawn on the nose: lift it off and put it on the tail
    flame, body = m.crop((0, 0, m.width, fl)), m.crop((0, fl, m.width, m.height)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    out = []
    for k in (1.0, 0.72):
        f = flame.resize((flame.width, max(1, int(flame.height * k))), Image.LANCZOS)
        whole = Image.new("RGBA", (m.width, flame.height + body.height), (0, 0, 0, 0))
        whole.alpha_composite(f, (0, flame.height - f.height))
        whole.alpha_composite(body, (0, flame.height))
        out.append(frame(clean_alpha(scaled(whole, 0.17)), 44, 150, 2))
    return sheet(out)


def tower2():
    """The block of flats going over, 4 frames (560 x 560; its foot at the frame's foot, 150 px from the left)."""
    t = scaled(cutout(src("a_tower")), 0.6)
    out = []
    for ang in (0, 5, 11, 20):
        big = Image.new("RGBA", (1000, 1100), (0, 0, 0, 0))
        big.alpha_composite(t, (500 - t.width // 2, 550 - t.height))
        big = big.rotate(-ang, resample=Image.BICUBIC, center=(500, 550))
        fr = big.crop((500 - 150, 0, 500 - 150 + 560, 560))
        out.append(clean_alpha(fr))
    return sheet(out)


MECH_K = 0.55


def mech2(hot=False):
    m = clean_alpha(scaled(cutout(src("a_mech")), MECH_K))
    if hot:
        a = np.array(m).astype(np.float32)
        h, s, v = _hsv(a[:, :, :3].astype(np.uint8))
        red = ((h < 20) | (h > 335)) & (s > 0.5) & (v > 0.5) & (a[:, :, 3] > 0)
        for k, g in enumerate((1.3, 1.6, 1.6)):
            a[:, :, k] = np.where(red, np.clip(a[:, :, k] * g + 50, 0, 255), a[:, :, k])
        m = Image.fromarray(a.astype(np.uint8), "RGBA")
    return m


def city2(mood):
    return Image.open(src("a_city_" + mood)).convert("RGBA").resize((1360, 768), Image.LANCZOS)


# ---- look B: the generated pictures in the home computer's sixteen colours, with its scanlines -------------------
C64 = [(0, 0, 0), (255, 255, 255), (104, 55, 43), (112, 164, 178), (111, 61, 134), (88, 141, 67), (53, 40, 121),
       (184, 199, 111), (111, 79, 37), (67, 57, 0), (154, 103, 89), (68, 68, 68), (108, 108, 108), (154, 210, 132),
       (108, 94, 181), (149, 149, 149)]


def c64ify(img, cell=(4, 4), scan=0.38, palette=False):
    """A picture as the 8-bit machine would show it: cut to wide cells, every colour (with ``palette``) the nearest of its sixteen, the
    last row of each cell darkened (scanlines). The alpha is kept, made hard."""
    cw, ch = cell
    w, h = img.size
    small = img.convert("RGBA").resize((max(1, w // cw), max(1, h // ch)), Image.BOX)
    a = np.array(small).astype(np.int32)
    if palette:
        pal = np.array(C64, np.int32)
        d = ((a[:, :, None, :3] - pal[None, None, :, :]) ** 2 * np.array([3, 4, 2])).sum(axis=3)
        a[:, :, :3] = pal[d.argmin(axis=2)]
    a[:, :, 3] = np.where(a[:, :, 3] >= 128, 255, 0)
    big = Image.fromarray(a.astype(np.uint8), "RGBA").resize((small.width * cw, small.height * ch), Image.NEAREST)
    b = np.array(big).astype(np.float32)
    b[ch - 1::ch, :, :3] *= (1.0 - scan)
    return Image.fromarray(b.astype(np.uint8), "RGBA")


GB_W, GB_H, GB_K, GB_FOOT_X = 512, 400, 0.44, 230
GB_FRAMES = ["idle0", "idle1", "idle2", "idle3", "stepl", "stepr", "roar", "brace"]
GB_BONES = {"head": (640, 230, 760, 110, 200), "tail": (290, 700, 120, 740, 200), "arm": (420, 330, 470, 520, 120),
            "arm2": (720, 520, 740, 590, 70), "chest": (560, 520, 560, 400, 240), "legn": (400, 650, 400, 790, 110),
            "legf": (620, 650, 700, 800, 110)}
B_CELL = (8, 4)


def gz_b_frames2():
    master = cutout(src("b_gz"), "black")
    rig = Rig(master, GB_BONES)
    out = {}

    def put(name, img):
        out[name] = c64ify(stand(clean_alpha(scaled(img, GB_K)), GB_W, GB_H, GB_FOOT_X, 8), B_CELL)
    for i in range(4):                                 # the old machines moved in few frames: four, held longer
        t = 2 * math.pi * i / 4.0
        put("idle%d" % i, rig.pose(head=(2.5 * math.sin(t), 0, 3 * math.sin(t)), tail=5 * math.sin(t + 1.0),
                                    arm=5 * math.sin(t + 0.4), arm2=-5 * math.sin(t)))
    put("stepl", rig.pose(legn=(-10, 12, -22), head=(-3, 0, -5), tail=6, arm=7))
    put("stepr", rig.pose(legf=(-9, 12, -20), head=(3, 0, 3), tail=-5, arm=-6))
    put("brace", rig.pose(head=(-9, -14, 10), arm=(-28, 10, -20), arm2=(-20, 6, -12), tail=-6))
    put("roar", cutout(src("b_gz_roar"), "black"))
    return out


def gz_b_sheet2():
    fr = gz_b_frames2()
    return sheet([fr[n] for n in GB_FRAMES])


def swim_b2():
    """The monster swimming: its head and plates above a wake, 2 frames (448 x 200)."""
    fr = gz_b_frames2()
    out = []
    for k, n in enumerate(("idle0", "idle2")):
        im = Image.new("RGBA", (448, 200), (0, 0, 0, 0))
        im.alpha_composite(fr[n].crop((0, 8, 448, 176)), (0, 0))      # the frame's left 448 px: all of the monster
        d = ImageDraw.Draw(im)
        for x in range(0, 448, 32):
            d.rectangle([x + k * 16, 164, x + 15 + k * 16, 167], fill=(255, 255, 255, 255))
        d.rectangle([0, 172, 447, 179], fill=(108, 94, 181, 255))
        for x in range(16 - k * 8, 448, 48):
            d.rectangle([x, 188, x + 23, 191], fill=(255, 255, 255, 255))
        out.append(im)
    return sheet(out)


def city_b2(dim=False):
    im = Image.open(src("b_city")).convert("RGBA").resize((1360, 768), Image.LANCZOS)
    im = c64ify(im, B_CELL)
    if dim:
        a = np.array(im).astype(np.float32)
        a[:, :, :3] *= 0.4
        im = Image.fromarray(a.astype(np.uint8), "RGBA")
    return im


QUAY_WATER_Y = 520


def quay_b2():
    """(the quay scene, its water's foreground strip: the monster wades behind the strip)."""
    im = c64ify(Image.open(src("b_quay")).convert("RGBA").resize((1360, 768), Image.LANCZOS), B_CELL)
    return im, im.crop((0, QUAY_WATER_Y, 1360, 768))


def bay_b2(split=216):
    """(sky strip, water strip) of the bay, each made to tile sideways by setting it beside its mirror image."""
    im = c64ify(Image.open(src("b_bay")).convert("RGBA").resize((1360, 768), Image.LANCZOS), B_CELL)

    def tile(part):
        out = Image.new("RGBA", (part.width * 2, part.height))
        out.paste(part, (0, 0))
        out.paste(part.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (part.width, 0))
        return out.resize((2040, part.height), Image.NEAREST) if part.width * 2 > 2048 else out
    return tile(im.crop((0, 0, 1360, split))), tile(im.crop((0, split, 1360, 768)))


def flashes_b(tips, w, h):
    """Muzzle flashes at ``tips`` [(x, y)] on a w x h strip, 2 frames (alternate guns)."""
    out = []
    for f in (0, 1):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for i, (x, y) in enumerate(tips):
            if (i + f) % 2 == 0:
                d.rectangle([x - 40, y - 8, x, y + 7], fill=(255, 255, 255, 255))
                d.rectangle([x - 72, y - 12, x - 40, y + 11], fill=(184, 199, 111, 255))
                d.rectangle([x - 96, y - 4, x - 72, y + 3], fill=(154, 103, 89, 255))
        out.append(c64ify(im, B_CELL, palette=False))
    return sheet(out)


def small_b(name, k, w, h, foot=0):
    """A small look B sprite cut from its black backdrop, on a w x h frame."""
    return c64ify(frame(clean_alpha(scaled(cutout(src(name), "black"), k)), w, h, foot), B_CELL)


def gz_top_b2():
    """Look B's monster from behind, its head turned in profile and its arms out to catch: 2 frames (its arms a little
    higher in the second), 304 x 216."""
    b = cutout(src("b_gz_back"), "black")
    b = clean_alpha(scaled(b, min(288.0 / b.width, 208.0 / b.height)))     # the whole of it, head to claws, in the frame
    rig = Rig(b, {"l": (b.width * 0.3, b.height * 0.45, b.width * 0.1, b.height * 0.2, b.width * 0.3),
                  "r": (b.width * 0.7, b.height * 0.45, b.width * 0.9, b.height * 0.2, b.width * 0.3)}, margin=20)
    out = [c64ify(frame(clean_alpha(f), 304, 216, 0), B_CELL) for f in (rig.pose(l=0, r=0), rig.pose(l=8, r=-8))]
    return sheet(out)


def boom2(look):
    """The explosion a burst throws (128 x 128)."""
    b = clean_alpha(scaled(biggest(cutout(src("a_boom" if look == "a" else "b_boom"), "black")), 0.25))
    b = frame(b, 128, 128, (128 - b.height) // 2)
    return b if look == "a" else c64ify(b, B_CELL)


def portrait2(look):
    """The monster's head for the HUD's corner (88 x 88, framed)."""
    if look == "a":
        fr, _ = gz_a_frames2()
        head = fr["idle0"].crop((424, 22, 576, 174))
        back, edge = (30, 70, 150, 255), (240, 240, 250, 255)
    else:
        head = gz_b_frames2()["idle0"].crop((250, 0, 402, 152))
        back, edge = (53, 40, 121, 255), (108, 94, 181, 255)
    box = Image.new("RGBA", (88, 88), back)
    box.alpha_composite(head.resize((80, 80), Image.LANCZOS), (4, 4))
    d = ImageDraw.Draw(box)
    d.rectangle([0, 0, 87, 87], outline=edge, width=3)
    return box
