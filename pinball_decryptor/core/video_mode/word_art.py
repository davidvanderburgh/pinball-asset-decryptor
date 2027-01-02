"""The painted pictures and made sounds of a mode from a sentence (PAD-2783): each picture of :func:`.from_words.build`
painted by :mod:`..picture_maker`, cut out by :mod:`..cutout`, trimmed, brought to its size and put where the drawn
shape was. A picture that does not come out keeps its drawn shape, and the person is told."""
from __future__ import annotations

import os
import shutil

from . import art as A
from . import from_words as F

STYLE = "painted arcade video game art, bold clear shapes, natural colours"
#: The long side a thing is painted at; it is brought down to its size on the stage after it is cut out.
PAINT_SIDE = 768
#: What the cutter must keep of a picture, as shares of it: less is nothing found, more is no cutting at all.
LEAST, MOST = 0.03, 0.93


def words(pic, plan):
    """What the painter is asked for."""
    style = plan.get("style") or STYLE
    if pic["role"] == "PLACE":
        sky = "the sky and the far distance, wide view, " if plan["kind"] == "chase" else "wide view, "
        return "%s, %sempty scenery, no people, no text, %s" % (pic["text"], sky, style)
    look = (", " + pic["facing"]) if pic["facing"] else ""
    return ("%s%s, one single subject, the whole subject in view, centered, %s, on a plain light gray background, "
            "no text, no shadow" % (pic["text"], look, style))


def paint_size(pic):
    w, h = pic["box"]
    if pic["role"] == "PLACE":
        return w, h
    k = PAINT_SIDE / float(max(w, h))
    return max(256, int(w * k)), max(256, int(h * k))


def cut(im, mask):
    """*im* as the cutter's *mask* leaves it, trimmed, or None when that is nothing or everything."""
    import numpy as np
    from ..cutout import matte, settled
    mask = settled(mask)
    share = float(np.mean(mask > 0.5))
    if not LEAST <= share <= MOST:
        return None
    out = matte(im, mask)
    box = out.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    return out.crop(box) if box else None


def fitted(im, box):
    """*im* as large as *box* lets it; a long thin thing in a small box may stick out of it, so it can still be seen."""
    from PIL import Image
    k = min(box[0] / float(im.width), box[1] / float(im.height))
    if max(box) <= 200:
        k = max(k, min(1.35 * k, (0.55 * box[0] * box[1] / (im.width * im.height)) ** 0.5))
    size = max(2, int(round(im.width * k))), max(2, int(round(im.height * k)))
    # the edge keeps its own colour when it is made smaller: alpha first
    return im.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")


def behind(im):
    """Scenery a little darker, softer and greyer than it was painted, so that what moves in front of it stands out."""
    from PIL import ImageEnhance, ImageFilter
    im = im.convert("RGB").filter(ImageFilter.GaussianBlur(1.2))
    return ImageEnhance.Brightness(ImageEnhance.Color(im).enhance(0.8)).enhance(0.72).convert("RGBA")


def steps(im, scales, anchor):
    """*im* at each of *scales* in frames of its full size, standing on *anchor*."""
    from PIL import Image
    out = []
    for k in scales:
        w, h = max(2, int(round(im.width * k))), max(2, int(round(im.height * k)))
        frame = Image.new("RGBA", im.size, (0, 0, 0, 0))
        small = im.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA") if k != 1 else im
        frame.paste(small, (int(round((im.width - w) * anchor[0])), int(round((im.height - h) * anchor[1]))))
        out.append(frame)
    return out


def place(mode_dir, doc, plan, pic, im):
    """The finished picture *im* (cut out, or the scenery) into the mode: its file, its entry and what goes with its
    size. The document is changed in place, not written."""
    entry = next(p for p in doc["assets"]["pictures"] if p["id"] == pic["id"])
    if pic["role"] == "PLACE":
        im = im.convert("RGBA")
        if im.size != tuple(pic["box"]):
            from PIL import Image
            im = im.resize(pic["box"], Image.LANCZOS)
        im = behind(im)
        A.save_sprite(mode_dir, doc, pic["id"], A.Sprite([im]), [0, 0])
        if plan["kind"] == "chase":
            F.redraw_ground(mode_dir, doc, plan, _ground_colours(im))
        return
    im = fitted(im, pic["box"])
    anchor = pic["anchor"] or entry.get("anchor") or [0.5, 0.5]
    frames = steps(im, {"grow": F.GROW, "pulse": F.PULSE}[pic["frames"]], anchor) if pic["frames"] else [im]
    w, h, k = im.width, im.height, pic["hitbox"]
    hit = None if pic["frames"] else {"shape": "box", "x": int(round(-w * anchor[0] + w * (1 - k) / 2)),
                                      "y": int(round(-h * anchor[1] + h * (1 - k) / 2)),
                                      "w": max(2, int(round(w * k))), "h": max(2, int(round(h * k)))}
    entry = A.save_sprite(mode_dir, doc, pic["id"], A.Sprite(frames), list(anchor), hit)
    if pic["frames"]:
        F.animate(doc, pic["id"], entry)
    if plan["kind"] == "boss" and pic["role"] == "ENEMY":
        _weak_points(doc["phases"][0]["settings"]["weak_points"], im)


def _ground_colours(im):
    """(fill, edge) for the ground under a painting: the colours along its bottom."""
    low = im.convert("RGB").crop((0, int(im.height * 0.8), im.width, im.height)).resize((1, 1))
    r, g, b = low.getpixel((0, 0))
    return "#%02x%02x%02x" % tuple(int(v * 0.55) for v in (r, g, b)), \
           "#%02x%02x%02x" % tuple(min(255, int(v * 1.25) + 26) for v in (r, g, b))


def _weak_points(points, im):
    """Each weak point onto the painted boss: spread over its width, where it is solid."""
    import numpy as np
    a = np.asarray(im.getchannel("A")) > 128
    h, w = a.shape
    for i, wp in enumerate(points):
        want = w * (0.5 if len(points) == 1 else 0.2 + 0.6 * i / (len(points) - 1))
        high = h * (0.5 if i % 2 == 0 else 0.36)
        r, best = max(4, min(wp["r"], h // 4, w // 4)), None
        for x in range(r, w - r, 8):
            for y in range(r, h - r, 8):
                solid = a[y - r:y + r:4, x - r:x + r:4].mean()
                far = (abs(x - want) + abs(y - high)) / float(w)
                score = solid - far
                if best is None or score > best[0]:
                    best = (score, x, y)
        if best:
            wp["x"], wp["y"] = int(best[1] - w / 2), int(best[2] - h / 2)


def paint(mode_dir, doc, plan, pictures, tmp, make, mask, seed=1, progress=None, done=None, cancel=None):
    """Paint *pictures* one after the other into the mode folder *mode_dir*. *make(words, size, folder, seed, progress,
    cancel)* paints one and returns its file; *mask(im)* is the cutter's. *progress(n, share of this one)*; *done(n, file
    shown, why not)* comes after each, *why not* being "" when it is in. Stopping raises *make*'s own Cancelled: what is
    done by then is in *doc*. Returns the pictures that kept their drawn shape."""
    from PIL import Image
    kept = []
    for n, pic in enumerate(pictures):
        why, shown = "", ""
        for turn in range(1 if pic["role"] == "PLACE" else 2):  # a picture that cannot be cut out is painted once more
            folder = os.path.join(tmp, "%d-%d" % (n, turn))
            os.makedirs(folder, exist_ok=True)
            path = make(words(pic, plan), paint_size(pic), folder, seed + 101 * n + 7 * turn,
                        (lambda share, n=n: progress(n, share)) if progress else None, cancel)
            with Image.open(path) as im:
                im = im.convert("RGB")
            if pic["role"] != "PLACE":
                im = cut(im, mask(im))
            if im is not None:
                place(mode_dir, doc, plan, pic, im)
                shown = os.path.join(tmp, "done-%d.png" % n)
                small = im.copy()
                small.thumbnail((360, 240))
                small.save(shown)
                why = ""
                break
            why = "could not be cut out of its picture, so it stays a drawn shape"
        if why:
            kept.append(pic)
        if done:
            done(n, shown, why)
    return kept


def put_sound(mode_dir, doc, plan, which, wav):
    """A made sound's file into the mode, and what plays it."""
    rel = "sound/made_%s.wav" % which
    os.makedirs(os.path.join(mode_dir, "sound"), exist_ok=True)
    shutil.copyfile(wav, os.path.join(mode_dir, *rel.split("/")))
    F.add_sound(doc, plan, which, rel)
