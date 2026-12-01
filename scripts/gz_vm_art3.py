"""PAD-1745: the art of the two classic-video-mode showcases (Torpedo Bay, Blood Moon) from generated pictures.

The pictures come from the same open image model as PAD-1711's (scripts/pad1711_imagegen.py); their prompts and seeds
are in scripts/pad1745_art_prompts.json, and the chosen ones sit beside PAD-1711's in the generator's ``picks`` folder
(gz_vm_art2.ART). Cut out and framed here with gz_vm_art2's tools.
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import gz_vm_art2 as A2

W, H = 1360, 768


def blank(w, h):
    return Image.new("RGBA", (w, h), (0, 0, 0, 0))


def solid(sprite, keep=0.04):
    """The sprite without the specks around it: every joined piece smaller than ``keep`` of the largest goes."""
    from scipy import ndimage
    a = np.array(sprite)
    lab, n = ndimage.label(a[:, :, 3] > 0)
    if n == 0:
        return sprite
    sizes = ndimage.sum(np.ones_like(lab), lab, range(1, n + 1))
    good = [i + 1 for i, sz in enumerate(sizes) if sz >= keep * sizes.max()]
    a[:, :, 3] = np.where(np.isin(lab, good), a[:, :, 3], 0)
    out = Image.fromarray(a, "RGBA")
    return out.crop(out.getchannel("A").getbbox())


def _fit(sprite, w=None, h=None):
    k = min((w or 1e9) / sprite.width, (h or 1e9) / sprite.height)
    return A2.clean_alpha(A2.scaled(sprite, k))


def _bob(img, dy):
    out = blank(*img.size)
    out.alpha_composite(img, (0, dy))
    return out


def _faded(img, k):
    a = np.array(img).astype(np.float32)
    a[:, :, 3] *= k
    return Image.fromarray(a.astype(np.uint8), "RGBA")


def _mirror(img):
    return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)


# ==== Torpedo Bay =====================================================================================================
FT_ROWS = (392, 470, 556)            # far, middle, near: each row's keel line on the bay
FT_GZ_H = 190                        # how much of the monster shows above the water
FT_MOUTH_Y = H - FT_GZ_H + 26        # where a torpedo leaves (the top of its head)
_ROW = {"far": ("f_destroyer", 190), "mid": ("f_gunboat", 210), "near": ("f_patrol", 250), "eb": ("f_tug", 150)}


def ft_bay():
    return Image.open(A2.src("f_bay")).convert("RGBA").resize((W, H), Image.LANCZOS)


def ft_gz_back():
    """The monster from behind, wading: its head, shoulders and plates over a line of foam. 6 frames (4 of a slow bob,
    2 of the plates blazing as it fires): (sheet, 6, frame width)."""
    full = A2.cutout(A2.src("f_gz_back"))
    top = full.crop((0, 0, full.width, int(full.height * 0.6)))
    top = _fit(top, h=FT_GZ_H + 40)
    fw, fh = top.width + 40, FT_GZ_H + 40

    def wade(img, dy):
        f = blank(fw, fh)
        f.alpha_composite(img, (20, dy))
        d = ImageDraw.Draw(f)
        wl = fh - 40                    # the waterline: deep water below, foam on it
        d.rectangle([0, wl, fw, fh], fill=(30, 110, 200, 235))
        for x in range(0, fw, 18):
            d.rectangle([x + (dy % 2) * 9, wl - 4, x + 10 + (dy % 2) * 9, wl + 2], fill=(235, 250, 255, 255))
        for x in range(6, fw, 30):
            d.rectangle([x, wl + 14, x + 14, wl + 17], fill=(150, 210, 255, 255))
        return f
    frames = [wade(top, dy) for dy in (6, 4, 2, 4)]
    hot = A2.glow_blue(top, 1.6, 60)
    frames += [wade(hot, 2), wade(A2.glow_blue(hot, 1.3, 30), 0)]
    return A2.sheet(frames), len(frames), fw


def ft_boat(row, right=True):
    """A boat of a row, heading right (or left): (picture, hitbox)."""
    name, w = _ROW[row]
    b = _fit(solid(A2.cutout(A2.src(name))), w=w)
    if row == "eb":                                   # the tug's flag says EB
        b = b.copy()
        al = np.array(b)[:, :, 3]
        white = (np.array(b)[:, :, :3].min(axis=2) > 225) & (al > 0)
        ys, xs = np.nonzero(white)
        if len(xs):
            x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
            d = ImageDraw.Draw(b)
            size = max(10, int(min((y1 - y0) * 0.75, (x1 - x0) * 0.4)))
            try:
                f = ImageFont.truetype("arialbd.ttf", size)
            except OSError:
                f = ImageFont.load_default()
            d.text(((x0 + x1) / 2, (y0 + y1) / 2), "EB", fill=(220, 30, 30, 255), font=f, anchor="mm")
    wake = blank(b.width + 48, b.height + 6)        # foam at the waterline and a wake trailing behind
    d = ImageDraw.Draw(wake)
    wl = int(b.height * 0.86)
    for i, x in enumerate(range(0, 60, 12)):
        d.rectangle([x, wl - 1 + (i % 2) * 3, x + 8, wl + 2 + (i % 2) * 3], fill=(240, 250, 255, 220 - i * 30 if i < 7 else 40))
    d.rectangle([40, wl, wake.width - 6, wl + 4], fill=(240, 250, 255, 230))
    wake.alpha_composite(b, (48, 0))
    b = wake
    if not right:
        b = _mirror(b)
    hb = {"shape": "box", "x": -int(b.width * 0.42), "y": -int(b.height * 0.75), "w": int(b.width * 0.84), "h": int(b.height * 0.8)}
    return b, hb


def ft_orb():
    """The torpedo: a blue atomic fireball, smaller frame by frame as it runs away up the bay. 4 frames of 72 x 72."""
    o = A2.cutout(A2.src("f_orb"), "black")
    o = solid(o)
    out = []
    for k, fade in ((1.0, 1.0), (0.8, 1.0), (0.6, 0.85), (0.45, 0.6)):
        s = _faded(_fit(o, w=int(64 * k)), fade)
        f = blank(72, 72)
        f.alpha_composite(s, ((72 - s.width) // 2, (72 - s.height) // 2))
        out.append(f)
    return A2.sheet(out)


def ft_splash():
    """A hit: the boat goes up in a column of spray and fire. 5 frames of 220 x 220 (the last one empty)."""
    s = solid(A2.cutout(A2.src("f_splash"), "black"))
    out = []
    for k, fade in ((0.45, 1), (0.8, 1), (1.0, 1), (1.05, 0.55), (0, 0)):
        f = blank(220, 220)
        if k:
            p = _faded(_fit(s, w=int(210 * k)), fade)
            f.alpha_composite(p, ((220 - p.width) // 2, 176 - p.height + int(p.height * 0.2)))
        out.append(f)
    return A2.sheet(out)


def ft_boom():
    s = _fit(solid(A2.cutout(A2.src("f_splash"), "black")), w=120)
    f = blank(128, 128)
    f.alpha_composite(s, ((128 - s.width) // 2, (128 - s.height) // 2))
    return f


def ft_poster():
    im = ft_bay()
    for row, x, right in (("far", 380, True), ("mid", 960, False), ("near", 300, True), ("eb", 1080, True)):
        b, _ = ft_boat(row, right)
        y = FT_ROWS[{"far": 0, "eb": 0, "mid": 1, "near": 2}[row]]
        im.alpha_composite(b, (x - b.width // 2, int(y - b.height * 0.85)))
    sh, n, fw = ft_gz_back()
    per = sh.width // fw
    fh = sh.height // -(-n // per)
    gz = sh.crop(((4 % per) * fw, (4 // per) * fh, (4 % per + 1) * fw, (4 // per + 1) * fh))
    im.alpha_composite(gz, (W // 2 - fw // 2, H - gz.height))
    return im


LIGHTHOUSE = (704, 326)              # the bay's lighthouse: its middle and its foot, on the far shore
LH_BOX = (672, 206, 740, 334)        # the patch of the bay it stands in


def _flames(d, cx, y, w, h, seed):
    rng = np.random.RandomState(seed)
    for k in range(int(w / 6)):
        x = cx - w / 2 + k * 6 + rng.randint(-2, 3)
        hh = h * (0.5 + 0.5 * rng.rand())
        for c, part in (((255, 90, 20, 255), 1.0), ((255, 180, 40, 255), 0.66), ((255, 245, 160, 255), 0.33)):
            d.rectangle([x, y - hh * part, x + 5, y], fill=c)


def ft_lighthouse():
    """The lighthouse as the misses hit it: 4 frames of the patch it stands in (as it is; scorched; burning; its top
    blown off, smoking). Placed over the bay exactly, the first frame is the bay itself."""
    bay = ft_bay()
    x0, y0, x1, y1 = LH_BOX
    whole = bay.crop(LH_BOX)
    sky = bay.crop((x0 - 76, y0, x1 - 76, y1))            # what is behind it: the same sky and sea a little to the left
    w, h = whole.size
    out = [whole]
    a = np.array(whole).astype(np.float32)
    tower = np.abs(a[:, :, :3] - np.array(sky)[:, :, :3].astype(np.float32)).sum(axis=2) > 90    # its own pixels
    tower[:, :12] = False
    tower[:, w - 12:] = False
    tower[int(h * 0.92):] = False                       # not the pier

    def scorch(k, below=0):
        b = a.copy()
        m = tower.copy()
        m[:below] = False
        b[m, :3] *= k
        return b
    burnt = scorch(0.62, int(h * 0.35))
    f1 = Image.fromarray(burnt.astype(np.uint8), "RGBA")
    d = ImageDraw.Draw(f1)
    for bx, by in ((24, 60), (36, 78), (28, 96)):
        d.rectangle([bx, by, bx + 7, by + 5], fill=(30, 24, 22, 255))
    _flames(d, w / 2, int(h * 0.62), 14, 14, 1)
    out.append(f1)
    dark = scorch(0.45)
    f2 = Image.fromarray(dark.astype(np.uint8), "RGBA")
    d = ImageDraw.Draw(f2)
    _flames(d, w / 2, int(h * 0.3), 26, 26, 2)
    _flames(d, w / 2 - 6, int(h * 0.7), 18, 16, 3)
    out.append(f2)
    cut = int(h * 0.55)                                  # the top half gone: sky behind, a burning stump, smoke
    st = np.array(sky).copy()
    st[cut:][tower[cut:]] = dark.astype(np.uint8)[cut:][tower[cut:]]
    st[int(h * 0.92):] = a.astype(np.uint8)[int(h * 0.92):]
    f3 = Image.fromarray(st, "RGBA")
    d = ImageDraw.Draw(f3)
    _flames(d, w / 2, cut + 8, 30, 18, 4)
    for k, (sx, sy, r) in enumerate(((34, cut - 14, 9), (28, cut - 34, 11), (38, cut - 56, 13), (30, cut - 80, 12))):
        g = 70 + 12 * k
        d.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(g, g, g + 6, 200 - 30 * k))
    out.append(f3)
    return A2.sheet(out)


def ft_fizzle():
    """A miss going out at the horizon: a little spray, 4 frames of 72 x 72 (the last empty)."""
    s = solid(A2.cutout(A2.src("f_splash"), "black"))
    out = []
    for k, fade in ((0.35, 0.9), (0.6, 0.7), (0.75, 0.35), (0, 0)):
        f = blank(72, 72)
        if k:
            p = _faded(_fit(s, w=int(70 * k)), fade)
            f.alpha_composite(p, ((72 - p.width) // 2, 60 - p.height))
        out.append(f)
    return A2.sheet(out)


# ==== Blood Moon ======================================================================================================
DR_GROUND = 696                      # the road the monster stands on
DR_GZ_H = 300
DR_GZ_W = 440


def dr_castle():
    return Image.open(A2.src("d_castle")).convert("RGBA").resize((W, H), Image.LANCZOS)


def dr_gz():
    """The monster, side on in the middle of the road, either way: (sheet, frame names, frame width, mouth) where
    mouth is (dx, dy) of its jaws from its feet's middle, facing right."""
    stand = A2.cutout(A2.src("d_gz"))
    roar = A2.cutout(A2.src("d_gz_roar"))
    k = DR_GZ_H / float(stand.height)
    w, h = stand.size
    rig = A2.Rig(stand, {"head": (0.62 * w, 0.32 * h, 0.82 * w, 0.14 * h, 0.3 * w),
                         "tail": (0.35 * w, 0.72 * h, 0.1 * w, 0.82 * h, 0.4 * w),
                         "chest": (0.55 * w, 0.55 * h, 0.55 * w, 0.45 * h, 0.45 * w)})
    fh = DR_GZ_H + 30

    def put(img, kk=k):
        return A2.stand(A2.clean_alpha(A2.scaled(img, kk)), DR_GZ_W, fh, DR_GZ_W / 2.0, 4)
    frames, names = [], []
    idle = []
    for i in range(4):
        t = 2 * math.pi * i / 4.0
        idle.append(put(rig.pose(head=(2.5 * math.sin(t), 0, 2 * math.sin(t)), tail=5 * math.sin(t + 1.0),
                                 chest=(0, 0, 0, 1 + 0.01 * math.sin(t), 1 + 0.015 * math.sin(t)))))
    fire = put(A2.glow_blue(roar, 1.5, 50), DR_GZ_H / float(roar.height))
    for i, f in enumerate(idle):
        frames.append(f), names.append("idle_r%d" % i)
    frames.append(fire), names.append("fire_r")
    for i, f in enumerate(idle):
        frames.append(_mirror(f)), names.append("idle_l%d" % i)
    frames.append(_mirror(fire)), names.append("fire_l")
    al = np.array(fire)[:, :, 3] > 0                  # the jaws: the farthest right of the head's rows
    rows = al[: int(fh * 0.35)]
    ys, xs = np.nonzero(rows)
    mx = int(xs.max()) - 6 if len(xs) else int(DR_GZ_W * 0.8)
    my = int(np.median(ys[xs > xs.max() - 30])) if len(xs) else int(fh * 0.15)
    mouth = (mx - DR_GZ_W // 2, my - (fh - 4))
    return A2.sheet(frames), names, DR_GZ_W, mouth


WOLF_W, WOLF_H = 300, 180


def dr_wolf():
    """A beast in three sizes as it comes in (far, middle, near with its fangs bared), two steps each, facing right
    or left: 12 frames of 300 x 180, its feet on the frame's foot."""
    prowl = A2.cutout(A2.src("d_wolf"))
    bite = A2.cutout(A2.src("d_wolf_bite"))
    frames, names = [], []
    for stage, src, wpx in (("far", prowl, 140), ("mid", prowl, 200), ("near", bite, 280)):
        s = _fit(src, w=wpx)
        steps = [A2.stand(s, WOLF_W, WOLF_H, WOLF_W / 2.0, 2), _bob(A2.stand(s, WOLF_W, WOLF_H, WOLF_W / 2.0, 2), -3)]
        for side in "rl":
            for kk, f in enumerate(steps):
                frames.append(f if side == "r" else _mirror(f))
                names.append("%s_%s%d" % (stage, side, kk))
    return A2.sheet(frames), names, WOLF_W


BEAM_W, BEAM_H, BEAM_S = 290, 330, (14, 14)   # the breath's picture, and where in it the jaws are


def dr_beam(right=True, reach=(223, 273)):
    """The breath, from the jaws down onto the road where the beasts fall (``reach``: the road's point from the
    jaws), with a pool of fire where it lands: 3 frames of 290 x 330 (none, the beam, the beam at its widest)."""
    yy, xx = np.mgrid[0:BEAM_H, 0:BEAM_W].astype(np.float32)
    sx, sy = BEAM_S
    ex, ey = sx + reach[0], sy + reach[1]
    vx, vy = ex - sx, ey - sy
    ln = math.hypot(vx, vy)
    ux, uy = vx / ln, vy / ln
    along = (xx - sx) * ux + (yy - sy) * uy                  # how far down the beam, and how far off it
    off = np.abs((xx - sx) * -uy + (yy - sy) * ux)
    out = [blank(BEAM_W, BEAM_H)]
    for wide in (0.75, 1.0):
        r = (11 + 5 * np.sin(along / 19.0) + 2.5 * np.sin(along / 6.0)) * wide * (0.5 + 0.5 * np.clip(along / 70.0, 0, 1))
        inside = (along >= 0) & (along <= ln + 6)
        d = off / np.maximum(r, 1)
        glow = np.where(inside, np.clip(1.4 - d, 0, 1), 0)
        core = np.where(inside, np.clip(1.0 - d * 2.2, 0, 1), 0)
        pool = np.clip(1.0 - np.hypot((xx - ex) / (46 * wide), (yy - ey) / (16 * wide)), 0, 1)
        glow, core = np.maximum(glow, pool), np.maximum(core, pool * pool)
        a = np.zeros((BEAM_H, BEAM_W, 4), np.float32)
        a[:, :, 0] = 80 + 175 * core
        a[:, :, 1] = 170 + 85 * core
        a[:, :, 2] = 255
        a[:, :, 3] = 255 * glow
        out.append(Image.fromarray(a.astype(np.uint8), "RGBA"))
    return A2.sheet(out if right else [_mirror(x) for x in out])


def dr_boom():
    s = _fit(solid(A2.cutout(A2.src("d_poof"), "black")), w=124)
    f = blank(128, 128)
    f.alpha_composite(s, ((128 - s.width) // 2, (128 - s.height) // 2))
    return f


def dr_poster():
    im = dr_castle()
    sh, names, fw, _ = dr_gz()
    fh = sh.height // (-(-len(names) // (sh.width // fw)))
    per = sh.width // fw

    def frame(n):
        i = names.index(n)
        return sh.crop(((i % per) * fw, (i // per) * fh, (i % per + 1) * fw, (i // per + 1) * fh))
    ws, wn, ww = dr_wolf()
    wper = ws.width // ww

    def wolf(n):
        i = wn.index(n)
        return ws.crop(((i % wper) * ww, (i // wper) * WOLF_H, (i % wper + 1) * ww, (i // wper + 1) * WOLF_H))
    im.alpha_composite(wolf("mid_r0"), (300 - ww // 2, DR_GROUND - WOLF_H))
    im.alpha_composite(wolf("near_l0"), (960 - ww // 2, DR_GROUND - WOLF_H))
    g = frame("fire_r")
    im.alpha_composite(g, (680 - fw // 2, DR_GROUND - g.height))
    return im


def growl():
    """A low snarl: rough noise through a falling, wobbling band."""
    rate = 32000
    n = int(0.7 * rate)
    t = np.arange(n) / rate
    rng = np.random.RandomState(1745)
    x = rng.uniform(-1, 1, n)
    f = 90 + 40 * np.sin(2 * np.pi * 7 * t)
    saw = ((t * f) % 1.0) * 2 - 1
    sig = 0.6 * saw * (0.6 + 0.4 * np.sign(np.sin(2 * np.pi * 23 * t))) + 0.4 * x
    k = np.exp(-np.arange(64) / 10.0)
    sig = np.convolve(sig, k / k.sum(), "same")
    env = np.minimum(1, t / 0.05) * np.exp(-np.maximum(0, t - 0.35) / 0.15)
    return np.tanh(sig * env * 2.2) * 0.8
