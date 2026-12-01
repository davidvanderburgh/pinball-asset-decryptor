"""PAD-1757: the starters' "Detailed" look, made from pictures generated on this PC.

    python scripts/make_starter_looks.py <picks dir> [--only <starter id>]

<picks dir> holds one chosen picture per name in scripts/pad1757_art_prompts.json, as <name>.png: generated with the
local image generator (Z-Image-Turbo, Apache 2.0; C:\\Users\\david\\Documents\\development\\imagegen, its gen.py run
on the prompts file) and the best seed of each renamed. Nothing here is from a game or a manufacturer.

For each starter it writes starter_games/<id>/looks/detailed/: look.json (which picture and clip ids the look
changes, and their files), art/ (every picture it changes, the SAME size, frame size and frame count as the drawn
one: so the starter's things, hitboxes and recorded runs are unchanged), clips/ (the intro, win and loss clips made
again on the new backdrop, with the drawn look's titles) and preview.png (the wizard card). Small effects (shots,
sparks, reticles) stay the drawn ones in both looks.

  * a sprite is cut from its flat magenta backdrop and fitted, keeping its shape, into
    the outline of the drawn frame it replaces: what you see is where its hitbox is;
  * an animation's other frames are the same drawing bobbed, stretched, recoiled, shaded or mirrored, as the drawn
    sheet's frames are;
  * a scrolling backdrop that tiles is cross-faded at its seam, so it wraps with no join;
  * a full-screen backdrop is laid over black under the drawn one's own transparency and kept as a JPEG (the stage
    is black beneath it, so it shows the same), which keeps the look small.
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import make_video_mode_starters as MS  # noqa: E402

STARTERS = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "starter_games")
LOOK = "detailed"
TITLE = "Detailed"
BLURB = "Painted pictures made for PAD"

# per frame: (picture name, dx, dy, scale x, scale y, flip, shade); the frame is fitted into frame 0's outline of its
# group (a group: frames that share one fit), then moved and stretched
B = (0, 0, 1, 1, False, 1.0)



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

def fr(name, dx=0, dy=0, sx=1.0, sy=1.0, flip=False, shade=1.0, group=0, flash=False):
    return {"src": name, "dx": dx, "dy": dy, "sx": sx, "sy": sy, "flip": flip, "shade": shade, "group": group,
            "flash": flash}


SPECS = {
    "night-harbour": {
        "backdrops": {"skyline": ("nh_skyline", "tile"), "sea": ("nh_sea", "tile")},
        "sprites": {
            "boat": [fr("nh_boat"), fr("nh_boat", dy=-2), fr("nh_boat", dy=-3), fr("nh_boat", dy=-1)],
            "drone": [fr("nh_drone"), fr("nh_drone", dy=-3)],
            "mine": [fr("nh_mine")], "crate": [fr("nh_crate")], "warship": [fr("nh_warship")],
        },
        "scene": [("skyline", 0, 0), ("sea", 0, 300)],
        "clips": {"intro": ("NIGHT HARBOUR", "Outrun the drones. Sink the warship.", (90, 170, 255), "intro"),
                  "won": ("HARBOUR CLEAR", "The warship is going down.", (255, 200, 80), "won"),
                  "lost": ("SUNK", "The harbour keeps its secrets.", (255, 80, 70), "lost")},
        "preview": [("boat", 0, (420, 640), 1.6), ("drone", 0, (900, 300), 1.6), ("drone", 0, (1100, 220), 1.2)],
    },
    "star-hopper": {
        "backdrops": {"space": ("sh_space", "full"), "nebula": ("sh_nebula", "full")},
        "sprites": {"ship": [fr("sh_ship")], "rock_pillar": [fr("sh_rock")], "drone": [fr("sh_drone")],
                    "fuel_cell": [fr("sh_fuel")], "mothership": [fr("sh_mother")], "gunship": [fr("sh_gunship")]},
        "scene": [("space", 0, 0), ("stars", 0, 0)],
        "scene_won": [("nebula", 0, 0)],
        "clips": {"intro": ("STAR HOPPER", "Thread the rocks. Stop the mothership.", (120, 200, 255), "intro"),
                  "won": ("ESCAPED", "The mothership drifts away in pieces.", (255, 210, 90), "won"),
                  "lost": ("SHOT DOWN", "Lost among the rocks.", (255, 90, 90), "lost")},
        "preview": [("rock_pillar", 0, (980, 640), 1.2), ("ship", 0, (420, 380), 2.0)],
    },
    "rooftop-showdown": {
        # the drawn rooftops have their two fighters painted in (230,400 and 870,400, 260 x 330): so do these
        "backdrops": {"rooftop": ("rt_rooftop", "full", [("rt_fighter_blue", 360, 726, 318),
                                                          ("rt_fighter_red", 1000, 726, 318)]),
                      "rooftop_hot": ("rt_hot", "full", [("rt_fighter_blue", 360, 726, 318),
                                                         ("rt_fighter_red_strike", 1000, 726, 318)])},
        "sprites": {},
        "scene": [("rooftop", 0, 0), ("clouds", 0, 0)],
        "scene_lost": [("rooftop_hot", 0, 0), ("clouds", 0, 0)],
        "clips": {"intro": ("ROOFTOP SHOWDOWN", "Keep the beat. Keep your guard up.", (255, 120, 200), "intro"),
                  "won": ("KNOCKOUT", "The rooftop is yours.", (255, 210, 90), "won"),
                  "lost": ("DOWN AND OUT", "Get up and try again.", (255, 80, 80), "lost")},
        "preview": [],
    },
    "lakeside-gallery": {
        "backdrops": {"lake": ("lg_lake", "full")},
        "sprites": {
            "cannon": [fr("lg_cannon"), fr("lg_cannon", dy=7, sy=0.97, flash=True), fr("lg_cannon", dy=3)],
            "boat_near": [fr("lg_rowboat")], "boat_mid": [fr("lg_sailboat")],
            "boat_mid_left": [fr("lg_sailboat", flip=True)], "boat_far": [fr("lg_tug")], "boat_prize": [fr("lg_prize")],
        },
        "scene": [("lake", 0, 0)],
        "clips": {"intro": ("LAKESIDE GALLERY", "20 shots. 20 seconds. Lead them!", (90, 200, 255), "intro"),
                  "won": ("GALLERY CLOSED", "Step up and collect your prize.", (255, 220, 90), "won"),
                  "lost": ("ALL AT SEA", "The boats sail on.", (255, 110, 90), "lost")},
        "preview": [("boat_near", 0, (420, 520), 1.0), ("boat_mid_left", 0, (930, 400), 1.0),
                    ("boat_far", 0, (300, 340), 1.0), ("boat_prize", 0, (1120, 340), 0.9), ("cannon", 0, (680, 672), 1.0)],
    },
    "wolf-moon": {
        "backdrops": {"night": ("wm_night", "full")},
        "sprites": {
            # idle_r0, idle_r1, fire_r, idle_l0, idle_l1, fire_l
            "hunter": [fr("wm_hunter"), fr("wm_hunter", sy=0.985), fr("wm_hunter_fire", group=1),
                       fr("wm_hunter", flip=True), fr("wm_hunter", sy=0.985, flip=True),
                       fr("wm_hunter_fire", flip=True, group=1)],
            # far r/l, mid r/l, near r/l; each two strides
            "wolf": [fr("wm_wolf", shade=0.62, group=0), fr("wm_wolf", shade=0.62, sx=1.05, sy=0.95, group=0),
                     fr("wm_wolf", shade=0.62, flip=True, group=0), fr("wm_wolf", shade=0.62, sx=1.05, sy=0.95, flip=True, group=0),
                     fr("wm_wolf", shade=0.85, group=1), fr("wm_wolf", shade=0.85, sx=1.05, sy=0.95, group=1),
                     fr("wm_wolf", shade=0.85, flip=True, group=1), fr("wm_wolf", shade=0.85, sx=1.05, sy=0.95, flip=True, group=1),
                     fr("wm_wolf_snarl", group=2), fr("wm_wolf_snarl", sx=1.05, sy=0.95, group=2),
                     fr("wm_wolf_snarl", flip=True, group=2), fr("wm_wolf_snarl", sx=1.05, sy=0.95, flip=True, group=2)],
        },
        "scene": [("night", 0, 0)],
        "clips": {"intro": ("WOLF MOON", "They come from both sides.", (255, 90, 80), "intro"),
                  "won": ("DAWN BREAKS", "Not one of them got through.", (255, 220, 90), "won"),
                  "lost": ("OVERRUN", "The pack has you.", (255, 110, 90), "lost")},
        "preview": [("hunter", 0, (680, 576), 1.0), ("wolf", 10, (1020, 626), 1.0), ("wolf", 5, (240, 636), 1.0)],
    },
}


# ---- pictures ------------------------------------------------------------------------------------------------
def cover(img, w, h):
    """``img`` cropped to the shape of w x h about its middle and resized to it."""
    r = w / float(h)
    if img.width / float(img.height) > r:
        cw = int(round(img.height * r))
        img = img.crop(((img.width - cw) // 2, 0, (img.width - cw) // 2 + cw, img.height))
    else:
        ch = int(round(img.width / r))
        img = img.crop((0, (img.height - ch) // 2, img.width, (img.height - ch) // 2 + ch))
    return img.resize((w, h), Image.LANCZOS)


def seamless(img, frac=0.14):
    """``img`` made to wrap left to right: its right end cross-faded into its left over ``frac`` of the width."""
    a = np.asarray(img.convert("RGBA")).astype(np.float32)
    w = a.shape[1]
    b = int(w * frac)
    t = np.linspace(0.0, 1.0, b, dtype=np.float32)[None, :, None]
    t = t * t * (3 - 2 * t)
    left = a[:, w - b:, :] * (1 - t) + a[:, :b, :] * t
    out = np.concatenate([left, a[:, b:w - b, :]], axis=1)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")


def backdrop(src, kind, w, h, drawn, figures=(), picks=""):
    """A backdrop picture; ``figures``: [(sprite name, middle x, feet y, height)] painted onto it."""
    img = Image.open(src).convert("RGBA")
    if kind == "tile":
        img = seamless(cover(img, int(w * 1.17), h))
        return img.resize((w, h), Image.LANCZOS)
    img = cover(img, w, h)
    for name, x, y, tall in figures:
        s = sprite(picks, name)
        s = s.resize((max(1, int(s.width * tall / s.height)), tall), Image.LANCZOS)
        shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse((x - s.width * 0.45, y - 9, x + s.width * 0.45, y + 7), fill=(0, 0, 0, 120))
        img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(4)))
        img.alpha_composite(s, (int(x - s.width / 2), int(y - s.height)))
    # under the drawn one's own see-through: the stage beneath is black
    al = drawn.convert("RGBA").getchannel("A")
    black = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    return Image.composite(img, black, al).convert("RGB")


_CUT = {}


def cut(path):
    """The sprite of a generated picture on its flat magenta backdrop, see-through where the backdrop was: the backdrop
    joined to the edge, pockets of the same colour shut inside the drawing (between an arm and a
    gun), and the pink the backdrop leaves on the drawing's edge taken out of its colour."""
    import scipy.ndimage as nd
    a = np.array(Image.open(path).convert("RGB"))
    h, sat, v = _hsv(a)
    cand = (h > 285) & (h < 350) & (sat > 0.28) & (v > 0.22)
    bg = _from_border(cand | ((h > 280) & (h < 350) & (sat > 0.25) & (v > 0.06)))   # and the shadow on it
    key = np.median(a[bg], axis=0) if bg.any() else np.array([255, 0, 255])
    lab, n = nd.label(cand & ~bg)
    if n:
        dist = np.abs(a.astype(np.int32) - key.astype(np.int32)).sum(axis=2)
        close = nd.mean(dist, lab, index=range(1, n + 1))
        size = nd.sum(np.ones_like(lab), lab, index=range(1, n + 1))
        bg |= np.isin(lab, [i + 1 for i in range(n) if close[i] < 70 and size[i] >= 12])
    near = nd.binary_dilation(bg, iterations=4)
    bg |= near & (h > 285) & (h < 350) & (sat > 0.14)
    band = nd.binary_dilation(bg, iterations=3) & ~bg
    f = a.astype(np.int32)
    spill = np.clip(np.minimum(f[:, :, 0], f[:, :, 2]) - f[:, :, 1], 0, 255) * band
    f[:, :, 0] -= spill
    f[:, :, 2] -= spill
    alpha = Image.fromarray(((~bg) * 255).astype(np.uint8), "L").filter(ImageFilter.MinFilter(3))
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.6))
    out = Image.fromarray(np.dstack([np.clip(f, 0, 255).astype(np.uint8), np.array(alpha)]), "RGBA")
    box = alpha.point(lambda x: 255 if x > 8 else 0).getbbox()
    return out.crop(box) if box else out


def biggest(img, keep_frac=0.02):
    """``img`` with only its main piece and any piece at least ``keep_frac`` of its size (a mast, a lantern): the
    specks of backdrop the cut leaves go."""
    import scipy.ndimage as nd
    a = np.array(img)
    lab, n = nd.label(a[:, :, 3] > 24)
    if n < 2:
        return img
    sizes = nd.sum(np.ones_like(lab), lab, index=range(1, n + 1))
    keep = [i + 1 for i, v in enumerate(sizes) if v >= max(sizes) * keep_frac]
    a[:, :, 3] = np.where(np.isin(lab, keep), a[:, :, 3], 0)
    return Image.fromarray(a, "RGBA")


def sprite(picks, name):
    if name not in _CUT:
        s = biggest(cut(os.path.join(picks, name + ".png")))
        box = s.getchannel("A").getbbox()
        _CUT[name] = s.crop(box) if box else s
    return _CUT[name]


def _outline(frame):
    box = frame.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()
    return box or (0, 0, frame.width, frame.height)


def _flash(canvas, at_top):
    """A muzzle flash: a soft hot glow over the top of the barrel."""
    x, y = at_top
    for r, col, blur in ((30, (255, 200, 90, 230), 8), (13, (255, 255, 220, 255), 3)):
        g = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((x - r, y - r, x + r, y + r), fill=col)
        canvas.alpha_composite(g.filter(ImageFilter.GaussianBlur(blur)))


def sheet(picks, drawn, frames):
    """The drawn sheet ``drawn`` (frames side by side) made again from generated sprites, frame for frame."""
    n = len(frames)
    fw, fh = drawn.width // n, drawn.height
    cells = [drawn.crop((i * fw, 0, (i + 1) * fw, fh)) for i in range(n)]
    fits = {}
    for i, f in enumerate(frames):                       # each group fits into its first frame's outline
        fits.setdefault(f["group"], _outline(cells[i]))
    out = Image.new("RGBA", (fw * n, fh), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        x0, y0, x1, y1 = fits[f["group"]]
        s = sprite(picks, f["src"])
        if f["flip"]:
            s = ImageOps.mirror(s)
        k = min((x1 - x0) / float(s.width), (y1 - y0) / float(s.height))
        w, h = max(1, int(round(s.width * k * f["sx"]))), max(1, int(round(s.height * k * f["sy"])))
        s = s.resize((w, h), Image.LANCZOS)
        if f["shade"] != 1.0:
            r, g, b, a = s.split()
            s = Image.merge("RGBA", [c.point(lambda v, m=f["shade"]: int(v * m)) for c in (r, g, b)] + [a])
        cell = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        cx = (x0 + x1) // 2 + f["dx"]
        bottom = y1 + f["dy"]
        px, py = int(cx - w / 2), int(bottom - h)
        cell.alpha_composite(s, (max(0, min(fw - w, px)) if w <= fw else 0, max(0, min(fh - h, py)) if h <= fh else 0))
        if f["flash"]:
            _flash(cell, (cx, max(0, py) + 22))
        out.alpha_composite(cell, (i * fw, 0))
    return out


# ---- one starter's look ----------------------------------------------------------------------------------------
def make(sid, picks):
    spec = SPECS[sid]
    src = os.path.join(STARTERS, sid)
    doc = json.load(open(os.path.join(src, "video_mode.json"), encoding="utf-8"))
    pics = {p["id"]: p for p in doc["assets"]["pictures"]}
    out = os.path.join(src, "looks", LOOK)
    os.makedirs(os.path.join(out, "art"), exist_ok=True)
    os.makedirs(os.path.join(out, "clips"), exist_ok=True)
    made, imgs = {}, {}
    for pid, (name, kind, *figures) in spec["backdrops"].items():
        drawn = Image.open(os.path.join(src, pics[pid]["file"]))
        img = backdrop(os.path.join(picks, name + ".png"), kind, drawn.width, drawn.height, drawn,
                       figures[0] if figures else (), picks)
        rel = "art/%s.%s" % (pid, "jpg" if img.mode == "RGB" else "png")
        if img.mode == "RGB":
            img.save(os.path.join(out, rel), quality=88, optimize=True, progressive=True)
        else:
            img.save(os.path.join(out, rel), optimize=True)
        made[pid], imgs[pid] = rel, img.convert("RGBA")
    for pid, frames in spec["sprites"].items():
        drawn = Image.open(os.path.join(src, pics[pid]["file"])).convert("RGBA")
        assert drawn.width % len(frames) == 0, (sid, pid, drawn.size, len(frames))
        img = sheet(picks, drawn, frames)
        assert img.size == drawn.size
        rel = "art/%s.png" % pid
        img.save(os.path.join(out, rel), optimize=True)
        made[pid], imgs[pid] = rel, img

    def pic(pid):
        if pid in imgs:
            return imgs[pid]
        return Image.open(os.path.join(src, pics[pid]["file"])).convert("RGBA")

    def scene(layers):
        img = Image.new("RGBA", (1360, 768), (0, 0, 0, 255))
        for pid, x, y in layers:
            p = pic(pid)
            if p.width < 1360 and pid in spec["backdrops"]:
                p = p.resize((1360, int(p.height * 1360 / p.width)))
            img.alpha_composite(p.crop((0, 0, min(p.width, 1360), min(p.height, 768 - y))), (x, y))
        return img

    calm = scene(spec["scene"])
    clips = {}
    for key, (title, sub, accent, mood) in spec["clips"].items():
        bg = scene(spec.get("scene_" + key) or spec["scene"])
        rel = "clips/%s.mp4" % key
        MS.clip(os.path.join(out, rel), bg, title, sub, accent, mood)
        cid = next(c["id"] for c in doc["assets"]["clips"] if c["file"] == rel)
        clips[cid] = rel
    sprites = []
    for pid, k, xy, scale in spec["preview"]:
        p = pic(pid)
        n = max(1, int(pics[pid].get("frames") or 1))
        fw = p.width // n
        sprites.append((p.crop((k * fw, 0, (k + 1) * fw, p.height)), xy, scale))
    MS.preview(os.path.join(out, "preview.png"), calm, sprites)
    with open(os.path.join(out, "look.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"title": TITLE, "blurb": BLURB, "made_by": "scripts/make_starter_looks.py (PAD-1757)",
                   "pictures": made, "clips": clips}, f, indent=1)
        f.write("\n")
    size = sum(os.path.getsize(os.path.join(r, n)) for r, _, ns in os.walk(out) for n in ns)
    print(sid, "look", LOOK, "pictures", len(made), "clips", len(clips), "bytes", size, flush=True)


def main():
    picks = os.path.abspath(sys.argv[1])
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else list(SPECS)
    for sid in only:
        make(sid, picks)


if __name__ == "__main__":
    main()
