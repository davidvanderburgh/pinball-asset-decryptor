#!/usr/bin/env python3
"""flipperfit.py - where a playfield picture shows its flippers, to a fraction of a pixel (PAD-2474).

A Stern service drawing prints each bat as a closed outline: a teardrop, wide round the pivot and
narrow at the tip.  `measure` finds that outline near the place the flipper's coil has in the
tables and fits a teardrop to it, which gives the pivot, the tip and the two radii.  A bat with
other parts printed over it has no closed outline: `measure` says None, and the caller keeps the
coil's place (the tables put a flipper's coil on its pivot) with a usual bat's angle.

Only the dev-side commands use this (`ballpath.py draft` / `ballpath.py flippers`); the page draws
from the numbers in the route file.
"""
import math

#: The drawing's lines are dark on a light bat: a pixel this light is inside.  In a small picture
#: the narrow tip is grey, so the lower cut-off is tried first; thin lines leak at it, and then the
#: higher one finds the outline.
LIGHTS = 80, 128
#: What passes for a bat, inches: the fit's error, pivot to tip, the pivot end's radius, and how
#: far the outline's pivot may lie from the coil's place in the tables.  A short outline has to sit
#: right on its coil: one that does not is a full bat with another part printed over its pivot.
MAX_ERR, LENGTH, BASE_R, MAX_OFF = 0.04, (1.35, 2.4), (0.14, 0.36), 0.6
SHORT, SHORT_OFF = 2.0, 0.2


def _regions(px, box, light):
    """The light areas inside the box that do not run out of it, as lists of pixels."""
    x0, y0, x1, y1 = box
    seen, out = set(), []
    for y in range(y0, y1):
        for x in range(x0, x1):
            if (x, y) in seen or px[x, y] < light:
                continue
            seen.add((x, y))
            todo, area, closed = [(x, y)], [], True
            while todo:
                a, b = todo.pop()
                area.append((a, b))
                for c in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                    if not (x0 <= c[0] < x1 and y0 <= c[1] < y1):
                        closed = False
                    elif c not in seen and px[c] >= light:
                        seen.add(c)
                        todo.append(c)
            if closed:
                out.append(area)
    return out


def _outside(p, x):
    """How far p lies outside the teardrop x = (pivot x, y, tip x, y, base radius, tip radius)."""
    ax, ay, bx, by, ra, rb = x
    h = math.hypot(bx - ax, by - ay) or 1e-6
    ux, uy = (bx - ax) / h, (by - ay) / h
    dx, dy = p[0] - ax, p[1] - ay
    along, off = dx * ux + dy * uy, abs(dy * ux - dx * uy)
    s = max(-0.99, min(0.99, (ra - rb) / h))
    c = math.sqrt(1 - s * s)
    k = along * c - off * s                        # how far along the slanted side
    if k < 0:
        return math.hypot(off, along) - ra
    if k > c * h:
        return math.hypot(off, along - h) - rb
    return off * c + along * s - ra


def _least(f, x, step, rounds=1500):
    """The x near the one given where f is least (Nelder-Mead)."""
    n = len(x)
    pts = [(f(x), x)]
    for i in range(n):
        y = list(x)
        y[i] += step[i]
        pts.append((f(y), y))
    for _ in range(rounds):
        pts.sort(key=lambda t: t[0])
        if pts[-1][0] - pts[0][0] < 1e-9:
            break
        mid = [sum(p[1][i] for p in pts[:-1]) / n for i in range(n)]
        worst = pts[-1][1]

        def at(k):
            y = [m + k * (m - w) for m, w in zip(mid, worst)]
            return f(y), y
        r = at(1.0)
        if r[0] < pts[0][0]:
            pts[-1] = min(r, at(2.0), key=lambda t: t[0])
        elif r[0] < pts[-2][0]:
            pts[-1] = r
        else:
            q = at(-0.5)
            if q[0] < pts[-1][0]:
                pts[-1] = q
            else:
                best = pts[0][1]
                pts = [pts[0]] + [(f(y), y) for y in ([(a + b) / 2 for a, b in zip(best, p[1])] for p in pts[1:])]
    return min(pts, key=lambda t: t[0])


def _teardrop(px, area, ppi, light):
    """(error, [pivot x, y, tip x, y, base r, tip r]) in pixels for a light area, or None when it
    is not the size of a bat."""
    n = len(area)
    if not 0.2 * ppi * ppi < n < 2.6 * ppi * ppi:
        return None
    mx, my = sum(p[0] for p in area) / n, sum(p[1] for p in area) / n
    xx = sum((p[0] - mx) ** 2 for p in area)
    yy = sum((p[1] - my) ** 2 for p in area)
    xy = sum((p[0] - mx) * (p[1] - my) for p in area)
    t = 0.5 * math.atan2(2 * xy, xx - yy)
    ux, uy = math.cos(t), math.sin(t)
    al = [(p[0] - mx) * ux + (p[1] - my) * uy for p in area]
    ac = [(p[1] - my) * ux - (p[0] - mx) * uy for p in area]
    wide = max(ac) - min(ac) + 1
    if not (1.6 * ppi < max(al) - min(al) + 1 < 3.6 * ppi and 0.2 * ppi < wide < 0.95 * ppi):
        return None
    inside, rim = set(area), []                    # the rim, between pixels, where the line starts
    for a, b in area:
        for c in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
            if c not in inside:
                k = (px[a, b] - light) / max(1, px[a, b] - px[c])
                rim.append((a + (c[0] - a) * k, b + (c[1] - b) * k))
    mid = (max(al) + min(al)) / 2
    far = [abs(q) for v, q in zip(al, ac) if v > mid]
    near = [abs(q) for v, q in zip(al, ac) if v <= mid]
    s = 1 if sum(far) / len(far) < sum(near) / len(near) else -1       # the narrow end is the tip
    ends = (min(al), max(al)) if s > 0 else (max(al), min(al))
    ra, rb = wide / 2, wide * 0.3
    a, b = ends[0] + s * ra, ends[1] - s * rb

    def cost(x):
        return 1e9 if min(x[4], x[5]) < 0.3 else sum(_outside(p, x) ** 2 for p in rim) / len(rim)
    x = [mx + ux * a, my + uy * a, mx + ux * b, my + uy * b, ra, rb]
    x = _least(cost, x, [1, 1, 1, 1, 0.5, 0.5])[1]
    e, x = _least(cost, x, [0.5, 0.5, 0.5, 0.5, 0.3, 0.3])
    return math.sqrt(e), x


def measure(picture, ppi, near):
    """The bat drawn at `near` (x, y): {"pivot", "tip", "base_r", "tip_r"} in picture pixels, or
    None when the picture shows no clear outline there.  picture: a path or a PIL image."""
    from PIL import Image
    im = (picture if hasattr(picture, "load") and hasattr(picture, "convert") else Image.open(picture)).convert("L")
    reach = int(3.4 * ppi)
    x, y = int(near[0]), int(near[1])
    box = (max(0, x - reach), max(0, y - reach), min(im.width, x + reach), min(im.height, y + reach))
    px = im.load()
    for light in LIGHTS:
        got = _best(px, box, ppi, near, light)
        if got:
            return got
    return None


def _best(px, box, ppi, near, light):
    """The best bat outline in the box at this brightness cut-off, or None."""
    best = None
    for area in _regions(px, box, light):
        if min(math.dist(p, near) for p in area) > MAX_OFF * ppi:
            continue
        got = _teardrop(px, area, ppi, light)
        if got is None:
            continue
        err, (ax, ay, bx, by, ra, rb) = got
        if err > MAX_ERR * ppi or ra - rb < 0.06 * ppi or not BASE_R[0] < ra / ppi < BASE_R[1] \
                or not LENGTH[0] < math.dist((ax, ay), (bx, by)) / ppi < LENGTH[1] \
                or math.dist((ax, ay), near) > MAX_OFF * ppi:
            continue
        if math.dist((ax, ay), (bx, by)) < SHORT * ppi and math.dist((ax, ay), near) > SHORT_OFF * ppi:
            continue
        if best is None or err < best[0]:
            best = (err, {"pivot": [round(ax, 1), round(ay, 1)], "tip": [round(bx, 1), round(by, 1)],
                          "base_r": round(ra, 2), "tip_r": round(rb, 2)})
    return best[1] if best else None
