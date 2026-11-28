"""Placeholder art for the game kinds' starters (PAD-1662).

``kinds.py`` names a drawing per starter picture (``{"shape", "fill", "edge"}``); ``draw`` makes it at the
picture's frame size, and ``write_all`` puts every one of a starter's pictures into a mode's folder. All of
it is plain shapes made here: PAD ships no game content.
"""

import math
import os
import random

from PIL import Image, ImageDraw


def _rgba(c, a=255):
    c = c.lstrip("#")
    if len(c) == 8:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4, 6))
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(4))


def _lighter(c, t=0.35):
    return _mix(c, (255, 255, 255, c[3]), t)


def _darker(c, t=0.35):
    return _mix(c, (0, 0, 0, c[3]), t)


def draw(spec, w, h, seed=0):
    """One picture: an RGBA image of w x h."""
    w, h = max(1, int(w)), max(1, int(h))
    shape = spec.get("shape", "box")
    fill, edge = _rgba(spec.get("fill", "#9aa0a6")), _rgba(spec.get("edge", "#e9eae7"))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rng = random.Random(seed or hash(shape) & 0xffff)
    lw = max(2, min(w, h) // 22)
    m = lw  # a margin so the outline is not cut

    if shape == "gradient":
        for y in range(h):
            d.line([(0, y), (w, y)], fill=_mix(fill, edge, y / max(1, h - 1)))
    elif shape == "waves":
        for y in range(h):
            d.line([(0, y), (w, y)], fill=_mix(fill, _darker(fill, 0.6), y / max(1, h - 1)))
        for row in range(int(h / 34) + 1):
            y0 = 14 + row * 34
            pts = [(x, y0 + 5 * math.sin((x + row * 37) / 38.0)) for x in range(0, w + 8, 8)]
            d.line(pts, fill=_mix(edge, fill, 0.55 + 0.3 * row / max(1, h / 34)), width=2)
    elif shape == "stars":
        for _ in range(int(w * h / 4000)):
            x, y = rng.randrange(w), rng.randrange(h)
            r = rng.choice([1, 1, 1, 2])
            d.ellipse([x - r, y - r, x + r, y + r], fill=_mix(fill, edge, rng.random()))
    elif shape in ("hills", "ground", "tiles"):
        d.rectangle([0, 0, w, h], fill=fill)
        if shape == "hills":
            pts = [(0, h)] + [(x, 14 + 12 * math.sin(x / 90.0) + 8 * math.sin(x / 31.0)) for x in range(0, w + 10, 10)] + [(w, h)]
            d.polygon(pts, fill=_lighter(fill, 0.15))
            d.line(pts[1:-1], fill=edge, width=3)
        elif shape == "ground":
            d.line([(0, 2), (w, 2)], fill=edge, width=4)
            for x in range(0, w, 64):
                d.line([(x, 14), (x + 30, 14)], fill=_lighter(fill, 0.2), width=3)
        else:
            for x in range(0, w, 80):
                d.line([(x, 0), (x, h)], fill=edge, width=2)
            for y in range(0, h, 40):
                d.line([(0, y), (w, y)], fill=edge, width=2)
    elif shape in ("box", "crate"):
        d.rounded_rectangle([m, m, w - m, h - m], radius=min(w, h) // 8, fill=fill, outline=edge, width=lw)
        if shape == "crate":
            d.line([(m * 3, m * 3), (w - m * 3, h - m * 3)], fill=_darker(fill), width=lw)
            d.line([(w - m * 3, m * 3), (m * 3, h - m * 3)], fill=_darker(fill), width=lw)
    elif shape == "bar":
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=min(w, h) // 2, fill=fill)
        d.rounded_rectangle([w // 4, h // 4, w - w // 4, h - h // 4], radius=min(w, h) // 4, fill=(255, 255, 255, 230))
    elif shape == "capsule":
        d.rounded_rectangle([m, m, w - m, h - m], radius=(h - 2 * m) // 2, fill=fill, outline=edge, width=lw)
        d.polygon([(w - m, h // 2), (w - h // 2 - m, m), (w - h // 2 - m, h - m)], fill=_darker(fill))
    elif shape == "pillar":
        d.rectangle([m, 0, w - m, h], fill=fill, outline=edge, width=lw)
        for y in range(0, h, 26):
            d.line([(m, y), (w - m, y)], fill=_darker(fill), width=2)
    elif shape in ("ring", "orb"):
        if shape == "ring":
            d.ellipse([m, m, w - m, h - m], outline=edge, width=lw * 2)
            d.line([(w // 2, m), (w // 2, h // 2 - h // 6)], fill=edge, width=lw)
            d.line([(w // 2, h - m), (w // 2, h // 2 + h // 6)], fill=edge, width=lw)
            d.line([(m, h // 2), (w // 2 - w // 6, h // 2)], fill=edge, width=lw)
            d.line([(w - m, h // 2), (w // 2 + w // 6, h // 2)], fill=edge, width=lw)
        else:
            d.ellipse([m, m, w - m, h - m], fill=fill, outline=edge, width=lw)
            d.ellipse([w // 4, h // 4, w // 2, h // 2], fill=_lighter(fill, 0.6))
    elif shape in ("diamond", "star"):
        cx, cy = w / 2, h / 2
        n = 4 if shape == "diamond" else 5
        r1, r2 = min(w, h) / 2 - m, (min(w, h) / 2 - m) * (0.55 if shape == "diamond" else 0.45)
        pts = []
        for i in range(n * 2):
            r = r1 if i % 2 == 0 else r2
            a = -math.pi / 2 + i * math.pi / n
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        d.polygon(pts, fill=fill, outline=edge)
    elif shape == "heart":
        r = w / 4
        d.ellipse([m, m, w / 2 + 1, h / 2 + 2], fill=fill)
        d.ellipse([w / 2 - 1, m, w - m, h / 2 + 2], fill=fill)
        d.polygon([(m + 1, h / 3), (w - m - 1, h / 3), (w / 2, h - m)], fill=fill)
        del r
    elif shape in ("boat", "lander", "cart", "basket"):
        if shape == "boat":
            d.polygon([(m, h * 0.45), (w - m, h * 0.45), (w * 0.82, h - m), (w * 0.18, h - m)], fill=fill, outline=edge)
            d.rectangle([w * 0.35, h * 0.18, w * 0.62, h * 0.45], fill=_lighter(fill), outline=edge)
        elif shape == "lander":
            d.ellipse([w * 0.22, m, w * 0.78, h * 0.62], fill=fill, outline=edge, width=lw)
            d.line([(w * 0.3, h * 0.55), (m, h - m)], fill=edge, width=lw)
            d.line([(w * 0.7, h * 0.55), (w - m, h - m)], fill=edge, width=lw)
            d.ellipse([w * 0.4, h * 0.18, w * 0.6, h * 0.38], fill=_lighter(fill, 0.6))
        elif shape == "cart":
            d.polygon([(m, h * 0.2), (w - m, h * 0.2), (w * 0.85, h * 0.72), (w * 0.15, h * 0.72)], fill=fill, outline=edge)
            for cx in (w * 0.28, w * 0.72):
                d.ellipse([cx - h * 0.14, h * 0.7, cx + h * 0.14, h - m], fill=_darker(fill), outline=edge)
        else:
            d.polygon([(m, m), (w - m, m), (w * 0.85, h - m), (w * 0.15, h - m)], fill=fill, outline=edge)
            for x in range(int(w * 0.2), int(w * 0.85), max(8, w // 8)):
                d.line([(x, m * 2), (x, h - m * 2)], fill=_darker(fill), width=2)
    elif shape in ("plane", "rocket", "saucer"):
        if shape == "plane":
            d.polygon([(m, h / 2), (w * 0.8, h * 0.38), (w - m, h / 2), (w * 0.8, h * 0.62)], fill=fill, outline=edge)
            d.polygon([(w * 0.45, h / 2), (w * 0.62, m), (w * 0.7, m), (w * 0.6, h / 2)], fill=_darker(fill))
            d.polygon([(w * 0.45, h / 2), (w * 0.62, h - m), (w * 0.7, h - m), (w * 0.6, h / 2)], fill=_darker(fill))
        elif shape == "rocket":
            d.polygon([(m, h * 0.3), (w * 0.72, h * 0.3), (w - m, h / 2), (w * 0.72, h * 0.7), (m, h * 0.7)], fill=fill, outline=edge)
            d.polygon([(m, h * 0.3), (w * 0.22, m), (w * 0.32, h * 0.3)], fill=_darker(fill))
            d.polygon([(m, h * 0.7), (w * 0.22, h - m), (w * 0.32, h * 0.7)], fill=_darker(fill))
            d.ellipse([w * 0.5, h * 0.4, w * 0.64, h * 0.6], fill=_lighter(fill, 0.6))
        else:
            d.ellipse([m, h * 0.4, w - m, h - m], fill=fill, outline=edge, width=lw)
            d.ellipse([w * 0.3, m, w * 0.7, h * 0.66], fill=_lighter(fill, 0.45), outline=edge, width=lw)
    elif shape == "fortress":
        d.polygon([(m, h * 0.55), (w - m, h * 0.55), (w * 0.9, h - m), (w * 0.1, h - m)], fill=_darker(fill), outline=edge)
        d.rectangle([w * 0.12, h * 0.3, w * 0.88, h * 0.56], fill=fill, outline=edge, width=lw)
        for x in (0.2, 0.42, 0.64):
            d.rectangle([w * x, h * 0.12, w * (x + 0.12), h * 0.3], fill=fill, outline=edge, width=lw)
    elif shape == "figure":
        d.ellipse([w * 0.3, m, w * 0.7, h * 0.3], fill=fill, outline=edge, width=lw)
        d.rounded_rectangle([w * 0.22, h * 0.3, w * 0.78, h * 0.75], radius=w // 6, fill=fill, outline=edge, width=lw)
        d.rectangle([w * 0.28, h * 0.72, w * 0.44, h - m], fill=_darker(fill))
        d.rectangle([w * 0.56, h * 0.72, w * 0.72, h - m], fill=_darker(fill))
    elif shape in ("blob", "rock"):
        pts = []
        for i in range(14):
            a = i * 2 * math.pi / 14
            r = 0.82 + 0.18 * rng.random()
            pts.append((w / 2 + (w / 2 - m) * r * math.cos(a), h / 2 + (h / 2 - m) * r * math.sin(a)))
        d.polygon(pts, fill=fill, outline=edge)
        if shape == "blob":
            d.ellipse([w * 0.3, h * 0.32, w * 0.42, h * 0.46], fill=(255, 255, 255, 255))
            d.ellipse([w * 0.58, h * 0.32, w * 0.7, h * 0.46], fill=(255, 255, 255, 255))
    else:
        d.rectangle([m, m, w - m, h - m], fill=fill, outline=edge, width=lw)
    if shape in ("plane", "capsule"):   # they come from the right: nose first
        img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return img


def write_all(mode_dir, doc, art):
    """Draw every picture ``art`` names into ``mode_dir`` at its document frame size. Returns the paths."""
    pics = {p["id"]: p for p in doc.get("assets", {}).get("pictures", [])}
    out = []
    for pid, spec in art.items():
        if pid.startswith("_"):   # not a picture (kinds.write_files makes those)
            continue
        pc = pics.get(pid)
        if not pc or not pc.get("file"):
            continue
        path = os.path.join(mode_dir, pc["file"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        draw(spec, pc.get("frame_w", 64), pc.get("frame_h", 64), seed=sum(map(ord, pid))).save(path)
        out.append(path)
    return out
