"""A scene's layers as separate pictures, for the Scenes tab's Fan out view (PAD-2354).

Each platform's drawer hands over what it draws, bottom to top, as ``(id, picture, x, y)``;
:func:`pack` turns that into one cropped picture per layer.  The page
(``static/js/core/fan.js``) lays them back at their boxes, so folded flat they are the scene.
"""

import os
from concurrent.futures import ThreadPoolExecutor

BACKGROUND = "Background"
LONGEST = 1400        # px: a bigger scene is saved smaller, as the page never shows it at full size


def pack(drawn, size):
    """``[(id, picture, (x, y, w, h))]`` of *drawn*, an iterable of ``(id, RGBA picture, x, y)``
    bottom to top on a frame of *size*: neighbours with the same id as one layer, each cropped
    to what shows inside the frame.  What shows nothing is left out."""
    from PIL import Image
    W, H = size
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out = []
    for lid, img, x, y in drawn:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(W, x + img.size[0]), min(H, y + img.size[1])
        if x1 <= x0 or y1 <= y0:
            continue
        part = img.crop((x0 - x, y0 - y, x1 - x, y1 - y))
        seen = part.getchannel("A").getbbox()
        if seen is None:
            continue
        part = part.crop(seen)
        x0, y0 = x0 + seen[0], y0 + seen[1]
        if out and out[-1][0] == lid:
            _, under, (ux, uy, uw, uh) = out[-1]
            nx, ny = min(ux, x0), min(uy, y0)
            nw = max(ux + uw, x0 + part.size[0]) - nx
            nh = max(uy + uh, y0 + part.size[1]) - ny
            both = frame.crop((0, 0, nw, nh))
            both.paste(under, (ux - nx, uy - ny))
            both.alpha_composite(part, (x0 - nx, y0 - ny))
            out[-1] = (lid, both, (nx, ny, nw, nh))
        else:
            out.append((lid, part, (x0, y0) + part.size))
    return out


def save(layers, background, size, folder, stem, names=None):
    """Write *layers* (:func:`pack`'s) and the *background* picture as PNGs named *stem* in
    *folder*; returns what the page takes: ``[{"id", "name", "src", "box"}]``, the background
    first (its id is None: it can't be picked).  *names* gives a layer's name by its id.  The
    boxes stay in the scene's own pixels, also when the pictures are saved smaller."""
    f = min(1.0, LONGEST / max(*size, 1))
    rows = [(None, background, (0, 0) + tuple(size))] + list(layers)

    def one(at):
        i, (lid, img, box) = at
        path = os.path.join(folder, "%s_%d.png" % (stem, i))
        if f < 1:
            img = img.resize([max(1, round(n * f)) for n in img.size], reducing_gap=2.0)
        img.save(path, compress_level=1)
        return {"id": lid, "src": path, "box": list(box),
                "name": BACKGROUND if lid is None else str((names or {}).get(lid) or lid)}

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(one, enumerate(rows)))


def forget(folder, stem, but=""):
    """Remove the pictures an earlier fan left in *folder* (names starting *stem*), except those
    starting *but*."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.startswith(stem) and not (but and name.startswith(but)):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
