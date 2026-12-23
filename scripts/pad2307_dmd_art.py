r"""PAD-2307: turn the generated pictures into dot-matrix sprites.

    python scripts/pad2307_dmd_art.py [--src <picks dir>] [--preview <dir>]

The Animal shelters window plays its scenes on a 128x32 amber dot display,
the way a 90s pinball machine does.  The pictures are made with the local
image generator (C:\Users\david\Documents\development\imagegen, prompts and
seeds in docs/plans/animal_shelter_donations.md), on a plain green
background.  This script only converts them: it keys the green out, shrinks
each picture to a few dozen dots, and keeps four brightness steps (off, low,
mid, full), which is what those displays could show.  Each sprite is
written to pinball_decryptor/webui/static/img/donate/<name>.png as a strip
of equal cells, grey + alpha: grey 0/85/170/255 is the dot's step, alpha 0
is "nothing here" (the scene behind shows through).

``--preview`` also writes each sprite blown up as round amber dots, to look
at without the app.
"""

import argparse
import os

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "pinball_decryptor", "webui", "static", "img", "donate")
LCD_K = 6          # the LCD look's pictures: this many pixels to the dot
SRC = r"C:\Users\david\Documents\development\imagegen\pad2307\picks"

#: name -> (source pictures (one per frame), height in dots, options).
#: "floor": cut the painted ground shadow under the feet.  "solid": light
#: the dark marks inside the shape (the generator likes to give a heart eyes).
SPRITES = {
    "pup_walk": (["pupw1.png", "pupw2.png", "pupw3.png"], 19, {"floor": True}),
    "pup_run": (["pupr1.png", "pupr2.png"], 17, {"floor": True}),
    "cat_walk": (["catw1.png", "catw2.png", "catw3.png"], 18, {"floor": True}),
    "pets": (["pets.png"], 28, {}),
    "hug": (["hug.png"], 30, {}),
    "pup_face": (["pupface.png"], 30, {}),
    "cat_face": (["catface.png"], 30, {}),
    "rosette": (["rosette.png"], 32, {"solid": True}),
    "trophy": (["trophy.png"], 28, {}),
    "house": (["house.png"], 26, {}),
    "heart": (["heart.png"], 9, {"solid": True}),
    "paw": (["paw.png"], 9, {"invert": True}),
    "star": (["star.png"], 11, {"solid": True}),
    "bone": (["bone.png"], 6, {"solid": True}),
}


def key_green(im):
    """RGBA array -> (luminance 0..1, alpha 0..1): the green that touches
    the picture's edge is the background (and its painted ground shadow)."""
    a = np.asarray(im.convert("RGB")).astype(np.float32) / 255.0
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    greenish = (g > r * 1.12) & (g > b * 1.12) & (g > 0.25)
    lab, _ = ndimage.label(greenish)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])))
    edge.discard(0)
    bg = np.isin(lab, list(edge))
    bg = ndimage.binary_dilation(bg, iterations=2)       # eat the green fringe
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return lum, (~bg).astype(np.float32)


def shrink(lum, alpha, height, floor=False, solid=False, invert=False):
    """Crop to the subject, shrink to ``height`` dots.  The art is black
    line on white: white is a full dot, grey a mid one, black a low one, so
    a black ear still shows against the dark display."""
    on = alpha > 0.5
    if invert:
        lum = 1.0 - lum
    if solid:
        dark = on & (lum < 0.5)
        lab, _ = ndimage.label(dark)
        rim = np.unique(lab[ndimage.binary_dilation(~on, iterations=3) & dark])
        lum = np.where(dark & ~np.isin(lab, rim), 1.0, lum)
    if floor:
        rows = np.nonzero((on & (lum > 0.8)).any(axis=1))[0]
        on[rows.max() + 3:] = False
    alpha = on.astype(np.float32)
    ys, xs = np.nonzero(on)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    lum, alpha = lum[y0:y1, x0:x1], alpha[y0:y1, x0:x1]
    w = max(1, int(round((x1 - x0) * height / float(y1 - y0))))
    pl = Image.fromarray((lum * alpha * 255).astype(np.uint8)).resize((w, height), Image.BOX)
    pa = Image.fromarray((alpha * 255).astype(np.uint8)).resize((w, height), Image.BOX)
    a = np.asarray(pa).astype(np.float32) / 255.0
    l = np.asarray(pl).astype(np.float32) / 255.0 / np.maximum(a, 1e-3)
    step = np.where(l > 0.62, 3, np.where(l > 0.36, 2, 1)).astype(np.uint8)
    # the same crop at LCD_K times the detail, for the window's LCD look
    big = (w * LCD_K, height * LCD_K)
    hl = Image.fromarray((lum * 255).astype(np.uint8)).resize(big, Image.LANCZOS)
    ha = Image.fromarray((alpha * 255).astype(np.uint8)).resize(big, Image.LANCZOS)
    return step, a > 0.45, np.dstack([np.asarray(hl), np.asarray(ha)])


def sheet(frames):
    """Frames -> one strip of equal cells, each frame standing on the
    cell's floor and centred on its upper body (legs and tails move)."""
    cw = max(f[0].shape[1] for f in frames) + 4
    ch = max(f[0].shape[0] for f in frames)
    out = np.zeros((ch, cw * len(frames), 2), np.uint8)
    hi = np.zeros((ch * LCD_K, cw * len(frames) * LCD_K, 2), np.uint8)
    for i, (step, on, fine) in enumerate(frames):
        h, w = step.shape
        top = on[: max(1, int(h * 0.55))]
        cx = np.nonzero(top.any(axis=0))[0]
        mid = (cx.min() + cx.max()) / 2.0 if len(frames) > 1 else w / 2.0
        x = int(round(cw / 2.0 - mid))
        x = max(0, min(cw - w, x))
        cell = out[ch - h:, i * cw + x:i * cw + x + w]
        cell[..., 0] = step * 85
        cell[..., 1] = on * 255
        K = LCD_K
        hi[(ch - h) * K:, (i * cw + x) * K:(i * cw + x + w) * K] = fine
    return out, cw, ch, hi


def preview(arr, path, pitch=8):
    h, w = arr.shape[:2]
    amber = np.array([[40, 16, 0], [120, 50, 0], [200, 95, 5], [255, 150, 20]], np.float32)
    yy, xx = np.mgrid[0:pitch, 0:pitch]
    dot = np.clip(1.25 - np.hypot(xx - (pitch - 1) / 2.0, yy - (pitch - 1) / 2.0) / (pitch * 0.42), 0, 1)
    step = np.where(arr[..., 1] > 0, arr[..., 0] // 85, 0)
    big = amber[step]
    big = np.kron(big, np.ones((pitch, pitch, 1), np.float32)) * np.tile(dot, (h, w))[..., None]
    Image.fromarray(big.astype(np.uint8)).save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=SRC)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--preview", default="")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    for name, (files, height, opt) in SPRITES.items():
        if args.only and name not in args.only.split(","):
            continue
        if not all(os.path.exists(os.path.join(args.src, f)) for f in files):
            print("skip", name, "(no source)")
            continue
        frames = [shrink(*key_green(Image.open(os.path.join(args.src, f))), height, **opt) for f in files]
        arr, cw, ch, hi = sheet(frames)
        Image.fromarray(arr, "LA").save(os.path.join(args.out, name + ".png"), optimize=True)
        os.makedirs(os.path.join(args.out, "lcd"), exist_ok=True)
        # 32 greys are plenty under a tint, and keep the files small
        hi[..., 0] = (hi[..., 0] // 8) * 8 + 4
        Image.fromarray(hi, "LA").save(os.path.join(args.out, "lcd", name + ".png"), optimize=True)
        print("%-9s %d frame(s) of %dx%d, %d bytes" % (name, len(frames), cw, ch,
                                                        os.path.getsize(os.path.join(args.out, name + ".png"))))
        if args.preview:
            os.makedirs(args.preview, exist_ok=True)
            preview(arr, os.path.join(args.preview, name + ".png"))


if __name__ == "__main__":
    main()
