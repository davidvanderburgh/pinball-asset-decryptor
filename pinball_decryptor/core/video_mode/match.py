"""The match check (PAD-1669): is what the app's player shows what the machine draws?

The same recorded buttons are played in the app's engine and on the machine; at chosen steps a frame is taken from
both and compared within a small tolerance, and any difference is shown side by side with the differing area marked.
Three places use this module:

* the editor's Match check (vmodes.py): the app's frames come from its own WebGL player, the machine's from the
  emulator (glshot on the rig, plugins/stern/video_mode_match.py);
* the desk check every test run makes (tests/test_pad1669_video_mode_match.py): the machine runtime's own drawing
  calls, captured from the desk harness, are drawn by :func:`render_machine` and compared with the engine's own list
  drawn by :func:`render_engine` - a backend change that moves, recolours or drops anything is caught there, with no
  emulator;
* scripts/proof_pad1669_rig.py, the emulator proof.

The two renderers are references of the two backends, each following its backend's rules (and nothing else):

* :func:`render_engine` draws the engine's canonical list words as the app's WebGL player does (vmodes_play.js
  ``GLStage.draw``): pictures premultiplied before filtering, a quad's colour (tint x alpha) premultiplied, shake an
  offset on every entry, the flash a last full-stage box, the clear colour under everything;
* :func:`render_machine` draws the ``pm_gfx_*`` calls as Spike 2's runtime does (pad_mode_runtime.c ``pm_gfx_quad`` /
  ``pm_gfx_end`` and its shader): sorted by depth with the call order kept among equals, a tint of 0 is no tint,
  colours rounded to bytes, the picture's texel premultiplied after filtering.

Both sample bilinear with clamped edges at pixel centres, and blend normal (ONE, ONE_MINUS_SRC_ALPHA) or add (ONE,
ONE). Nothing here needs a GPU: numpy and PIL only.
"""

import math
import os

FX = 65536.0
STAGE = (1360, 768)
#: what the compare is made at: the stage's own size, so a machine screen of any size and the app's canvas meet on
#: the same pixels (the side-by-side is shown at half of it)
COMPARE_SIZE = (1360, 768)
SHOW_SIZE = (680, 384)
#: a pixel differs when a channel is this far apart (of 255) from every pixel within NEAR px of it in the other frame
#: (both ways): a one-pixel line the two GPUs rasterise half a pixel apart is not a difference, a thing moved or
#: recoloured is (the emulator's first match checks: a 6 px bar's edge and a sight's ring, PAD-1669)
PIXEL_TOL = 40
NEAR = 1
#: the frame passes when its mean difference is at most this (of 255) and no area is marked
MEAN_TOL = 4.0
#: areas are found on a grid of cells this big (COMPARE_SIZE px); a cell is marked when this share of it differs
CELL = 32
CELL_SHARE = 0.03


# ---- pictures --------------------------------------------------------------------------------------------------
class Pictures(dict):
    """``{atlas: straight RGBA float array (h, w, 4) 0..1}``; ``premultiplied``: how the set stored them (the
    machine's shader multiplies a straight set's texel by its alpha AFTER filtering, a premultiplied one not)."""
    premultiplied = False


def pictures_from_padgfx(data):
    """:class:`Pictures` from a built ``.padgfx`` (the runtime names atlas N's picture ``aN``). Straight: each
    renderer premultiplies where its backend does."""
    import numpy as np
    from ...plugins.stern import gfx_set
    out = Pictures()
    for p in gfx_set.read(data)["pictures"]:
        n = p["name"]
        if not (n.startswith("a") and n[1:].isdigit()):
            continue
        a = np.frombuffer(p["rgba"], dtype=np.uint8).reshape(p["h"], p["w"], 4).astype(np.float32) / 255.0
        out.premultiplied = out.premultiplied or p["premultiplied"]
        if p["premultiplied"]:                       # back to straight, so both rules start from the same texels
            al = a[..., 3:4]
            a = a.copy()
            a[..., :3] = np.where(al > 0, a[..., :3] / np.maximum(al, 1e-6), 0)
        out[int(n[1:])] = a
    return out


def _premultiplied(pics):
    import numpy as np
    out = {}
    for k, a in pics.items():
        b = a.copy()
        b[..., :3] *= b[..., 3:4]
        out[k] = np.round(b * 255.0) / 255.0          # uploaded as bytes (UNPACK_PREMULTIPLY_ALPHA_WEBGL)
    return out


# ---- the rasteriser both renderers share ----------------------------------------------------------------------
def _sample(tex, u, v):
    """Bilinear, clamped to the edge, at texture coordinates 0..1 (GL's rule: texel centres at (i + 0.5) / n)."""
    import numpy as np
    h, w = tex.shape[:2]
    x = u * w - 0.5
    y = v * h - 0.5
    x0 = np.floor(x)
    y0 = np.floor(y)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    x0 = x0.astype(np.int64)
    y0 = y0.astype(np.int64)
    xa, xb = np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1)
    ya, yb = np.clip(y0, 0, h - 1), np.clip(y0 + 1, 0, h - 1)
    t = tex[ya, xa] * (1 - fx) + tex[ya, xb] * fx
    b = tex[yb, xa] * (1 - fx) + tex[yb, xb] * fx
    return t * (1 - fy) + b * fy


def _quad(canvas, corners, uv, colour, tex, add, shade=None):
    """One quad: corners A (0,0), B (1,0), C (0,1) of a parallelogram in stage px; uv = (u0, v0, u1, v1); colour the
    premultiplied vertex colour (r, g, b, a); tex None = white. ``shade(texel)`` turns a sampled texel into the
    premultiplied one (the machine premultiplies after filtering)."""
    import numpy as np
    H, W = canvas.shape[:2]
    (ax, ay), (bx, by), (cx, cy) = corners
    ex, ey = bx - ax, by - ay
    fx_, fy_ = cx - ax, cy - ay
    det = ex * fy_ - ey * fx_
    if abs(det) < 1e-9:
        return
    xs = [ax, bx, cx, bx + fx_]
    ys = [ay, by, cy, by + fy_]
    x0 = max(0, int(math.floor(min(xs))))
    x1 = min(W, int(math.ceil(max(xs))))
    y0 = max(0, int(math.floor(min(ys))))
    y1 = min(H, int(math.ceil(max(ys))))
    if x0 >= x1 or y0 >= y1:
        return
    px, py = np.meshgrid(np.arange(x0, x1, dtype=np.float64) + 0.5, np.arange(y0, y1, dtype=np.float64) + 0.5)
    dx, dy = px - ax, py - ay
    s = (dx * fy_ - dy * fx_) / det
    t = (ex * dy - ey * dx) / det
    inside = (s >= 0) & (s < 1) & (t >= 0) & (t < 1)
    if not inside.any():
        return
    col = np.asarray(colour, dtype=np.float64)
    if tex is None:
        src = np.broadcast_to(col, s.shape + (4,)).copy()
    else:
        u0, v0, u1, v1 = uv
        texel = _sample(tex, u0 + s * (u1 - u0), v0 + t * (v1 - v0))
        if shade is not None:
            texel = shade(texel)
        src = texel * col
    dst = canvas[y0:y1, x0:x1]
    m = inside[..., None]
    if add:
        out = dst + src
    else:
        out = src + dst * (1 - src[..., 3:4])
    canvas[y0:y1, x0:x1] = np.where(m, np.clip(out, 0, 1), dst)


def _canvas(W, H, rgb):
    import numpy as np
    c = np.zeros((H, W, 4), dtype=np.float64)
    c[..., 0], c[..., 1], c[..., 2], c[..., 3] = rgb[0], rgb[1], rgb[2], 1.0
    return c


def _image(canvas):
    import numpy as np
    from PIL import Image
    return Image.fromarray(np.round(np.clip(canvas[..., :3], 0, 1) * 255).astype(np.uint8), "RGB")


def _s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


# ---- the app's backend (vmodes_play.js GLStage.draw) ---------------------------------------------------------
def render_engine(words, pics, size=STAGE):
    """The engine's canonical list words (vm_engine.c ``vm_list_words``; vmrun's ``D`` line) drawn by the app's
    player's rules. *pics* as :func:`pictures_from_padgfx`. A PIL RGB image of *size*."""
    W, H = size
    w = [x & 0xFFFFFFFF for x in words]
    n, shx, shy, flash, clear = w[2], _s32(w[3]) / FX, _s32(w[4]) / FX, w[5], w[6]

    def rgba(c):
        a = (c & 255) / 255.0
        return (((c >> 24) & 255) / 255.0 * a, ((c >> 16) & 255) / 255.0 * a, ((c >> 8) & 255) / 255.0 * a, a)

    cc = rgba(clear | 255)
    canvas = _canvas(W, H, cc)
    pm = _premultiplied(pics)
    i = 8
    for _k in range(n):
        if i >= len(w):
            break
        t = w[i]
        tag, blend = t & 255, (t >> 8) & 255
        if tag == 1:
            alpha, atlas = (t >> 16) & 255, w[i + 1] & 0xFFFF
            sx, sy, sw, sh = w[i + 2] & 0xFFFF, w[i + 2] >> 16, w[i + 3] & 0xFFFF, w[i + 3] >> 16
            x, y = _s32(w[i + 4]) / FX + shx, _s32(w[i + 5]) / FX + shy
            ax, ay = _s32(w[i + 6]) / FX, _s32(w[i + 7]) / FX
            kx, ky, turn, tint = _s32(w[i + 8]) / FX, _s32(w[i + 9]) / FX, _s32(w[i + 10]) / FX, w[i + 11]
            i += 12
            tex = pm.get(atlas)
            a = ((tint & 255) / 255.0) * (alpha / 255.0)
            c = (((tint >> 24) & 255) / 255.0 * a, ((tint >> 16) & 255) / 255.0 * a, ((tint >> 8) & 255) / 255.0 * a, a)
            lx0, lx1, ly0, ly1 = -ax * sw * kx, (1 - ax) * sw * kx, -ay * sh * ky, (1 - ay) * sh * ky
            if turn:
                r = turn * math.pi / 180
                cs, sn = math.cos(r), math.sin(r)
                p = lambda lx, ly: (x + lx * cs - ly * sn, y + lx * sn + ly * cs)  # noqa: E731
            else:
                p = lambda lx, ly: (x + lx, y + ly)  # noqa: E731
            if tex is None:                          # no picture: the player draws the white texel, tinted
                uv = (0.5, 0.5, 0.5, 0.5)
            else:
                th, tw = tex.shape[:2]
                uv = (sx / tw, sy / th, (sx + sw) / tw, (sy + sh) / th)
            _quad(canvas, (p(lx0, ly0), p(lx1, ly0), p(lx0, ly1)), uv, c, tex, blend == 1)
        elif tag == 2:
            x, y = _s32(w[i + 1]) / FX + shx, _s32(w[i + 2]) / FX + shy
            bw, bh = _s32(w[i + 3]) / FX, _s32(w[i + 4]) / FX
            col = w[i + 5]
            i += 6
            _quad(canvas, ((x, y), (x + bw, y), (x, y + bh)), None, rgba(col), None, blend == 1)
        else:
            break
    if flash & 255:
        _quad(canvas, ((0, 0), (W, 0), (0, H)), None, rgba(flash), None, False)
    return _image(canvas)


# ---- the machine's backend (pad_mode_runtime.c pm_gfx_quad / pm_gfx_end) --------------------------------------
def parse_machine(lines):
    """The desk harness's capture of one list (``GFXQ`` / ``GFXB`` / ``GFXC`` lines, examples/desk_harness.c) as
    ``{"cover": (on, rgb), "quads": [dict in call order]}``."""
    quads, cover = [], (0, 0)
    for ln in lines:
        p = ln.split()
        if not p:
            continue
        if p[0] == "GFXC":
            cover = (int(p[1]), int(p[2], 16))
        elif p[0] == "GFXQ":
            v = [float(x) for x in p[1:14]]
            quads.append({"pic": int(v[0]), "sx": v[1], "sy": v[2], "sw": v[3], "sh": v[4], "x": v[5], "y": v[6],
                          "ax": v[7], "ay": v[8], "kx": v[9], "ky": v[10], "turn": v[11], "alpha": v[12],
                          "tint": int(p[14], 16), "depth": float(p[15]), "add": p[16] == "1"})
    return {"cover": cover, "quads": quads}


def _byte(v):
    return min(255, max(0, int(v * 255 + 0.5))) / 255.0


def render_machine(cap, pics, size=STAGE, premultiplied=None):
    """A list as the machine's runtime draws it (:func:`parse_machine`'s capture), over the cover's colour (a video
    mode always covers the game: vm_engine.c sets ``cover_game``). *pics* by atlas; the desk harness's picture handle
    is the atlas + 1 (its ``pm_gfx_picture("aN")``). *premultiplied*: the set's own flag (default: *pics*'): a
    premultiplied set is sampled as it is, a straight one multiplied by its alpha after filtering (the dark fringe
    a scaled sprite's edge then has). A PIL RGB image of *size*."""
    import numpy as np
    W, H = size
    on, rgb = cap["cover"]
    base = (((rgb >> 16) & 255) / 255.0, ((rgb >> 8) & 255) / 255.0, (rgb & 255) / 255.0) if on else (0.0, 0.0, 0.0)
    canvas = _canvas(W, H, base)

    def shade(t):                                     # the shader: t.rgb *= t.a (a straight set, u_pm 0)
        t = t.copy()
        t[..., :3] *= t[..., 3:4]
        return t

    if premultiplied is None:
        premultiplied = bool(getattr(pics, "premultiplied", False))
    if premultiplied:
        pics, shade = _premultiplied(pics), None
    order = sorted(range(len(cap["quads"])), key=lambda k: (cap["quads"][k]["depth"], k))
    for k in order:
        q = cap["quads"][k]
        if q["alpha"] <= 0:
            continue
        tex = pics.get(q["pic"] - 1) if q["pic"] else None
        if q["pic"] and tex is None:
            continue                                  # a picture the set does not have is not drawn (pm_gfx_quad)
        if tex is not None:
            th, tw = tex.shape[:2]
            sw = q["sw"] if q["sw"] > 0 else tw
            sh = q["sh"] if q["sh"] > 0 else th
            u0 = (q["sx"] if q["sw"] > 0 else 0) / tw
            v0 = (q["sy"] if q["sh"] > 0 else 0) / th
            uv = (u0, v0, u0 + sw / tw, v0 + sh / th)
        else:
            sw, sh, uv = q["sw"], q["sh"], None
        w = sw * (q["kx"] if q["kx"] != 0 else 1)
        h = sh * (q["ky"] if q["ky"] != 0 else 1)
        sn, cs = (math.sin(math.radians(q["turn"])), math.cos(math.radians(q["turn"]))) if q["turn"] else (0.0, 1.0)
        tint = q["tint"] or 0xFFFFFF
        a = min(1.0, q["alpha"])
        c = (_byte(((tint >> 16) & 255) / 255.0 * a), _byte(((tint >> 8) & 255) / 255.0 * a),
             _byte((tint & 255) / 255.0 * a), _byte(a))

        def p(cx, cy):
            dx, dy = (cx - q["ax"]) * w, (cy - q["ay"]) * h
            return (q["x"] + dx * cs - dy * sn, q["y"] + dx * sn + dy * cs)
        _quad(canvas, (p(0, 0), p(1, 0), p(0, 1)), uv, c, tex, q["add"], shade if tex is not None else None)
    del np
    return _image(canvas)


# ---- the compare ----------------------------------------------------------------------------------------------
def _fit(im):
    from PIL import Image
    im = im.convert("RGB")
    return im if im.size == COMPARE_SIZE else im.resize(COMPARE_SIZE, Image.LANCZOS)


def compare(app, machine, pixel_tol=PIXEL_TOL, mean_tol=MEAN_TOL):
    """``{"mean", "differing", "areas": [(x, y, w, h) in stage px], "ok"}`` for two frames (PIL images or paths). A
    pixel differs only when nothing within NEAR px of it in the other frame is close; an area is a run of grid cells
    where enough of the cell differs."""
    import numpy as np
    from PIL import Image
    A = np.asarray(_fit(Image.open(app) if isinstance(app, str) else app), dtype=np.int16)
    B = np.asarray(_fit(Image.open(machine) if isinstance(machine, str) else machine), dtype=np.int16)
    mean = float(np.abs(A - B).mean())
    bad = (_nearest(A, B) > pixel_tol) | (_nearest(B, A) > pixel_tol)
    H, W = bad.shape
    gh, gw = (H + CELL - 1) // CELL, (W + CELL - 1) // CELL
    cells = np.zeros((gh, gw), dtype=bool)
    for gy in range(gh):
        for gx in range(gw):
            c = bad[gy * CELL:(gy + 1) * CELL, gx * CELL:(gx + 1) * CELL]
            cells[gy, gx] = c.size and c.mean() >= CELL_SHARE
    areas = _areas(cells)
    return {"mean": round(mean, 2), "differing": int(bad.sum()), "areas": areas,
            "ok": mean <= mean_tol and not areas}


def _nearest(A, B, r=NEAR):
    """Per pixel of A: the smallest channel-max difference to any pixel of B within r px (edges repeated)."""
    import numpy as np
    H, W = A.shape[:2]
    P = np.pad(B, ((r, r), (r, r), (0, 0)), mode="edge")
    best = None
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            d = np.abs(A - P[r + dy:r + dy + H, r + dx:r + dx + W]).max(axis=2)
            best = d if best is None else np.minimum(best, d)
    return best


def _areas(cells):
    """Connected marked cells (8-way) as boxes in px, largest first."""
    gh, gw = cells.shape
    seen = set()
    boxes = []
    for gy in range(gh):
        for gx in range(gw):
            if not cells[gy, gx] or (gy, gx) in seen:
                continue
            stack, x0, y0, x1, y1 = [(gy, gx)], gx, gy, gx, gy
            seen.add((gy, gx))
            while stack:
                cy, cx = stack.pop()
                x0, y0, x1, y1 = min(x0, cx), min(y0, cy), max(x1, cx), max(y1, cy)
                for ny in (cy - 1, cy, cy + 1):
                    for nx in (cx - 1, cx, cx + 1):
                        if 0 <= ny < gh and 0 <= nx < gw and cells[ny, nx] and (ny, nx) not in seen:
                            seen.add((ny, nx))
                            stack.append((ny, nx))
            boxes.append((x0 * CELL, y0 * CELL, (x1 - x0 + 1) * CELL, (y1 - y0 + 1) * CELL))
    boxes.sort(key=lambda b: -b[2] * b[3])
    return boxes


def side_by_side(app, machine, result, path, step=None, labels=("The app's player", "The machine")):
    """app | machine | where they differ, with every differing area marked in red on all three; saved to *path*."""
    import numpy as np
    from PIL import Image, ImageDraw
    A = _fit(Image.open(app) if isinstance(app, str) else app)
    B = _fit(Image.open(machine) if isinstance(machine, str) else machine)
    a16, b16 = np.asarray(A, dtype=np.int16), np.asarray(B, dtype=np.int16)
    d = np.maximum(_nearest(a16, b16), _nearest(b16, a16))
    heat = np.zeros(d.shape + (3,), dtype=np.uint8)
    heat[..., 0] = np.clip(d * 3, 0, 255)
    heat[..., 1] = np.clip(d, 0, 255) // 3
    w, h = SHOW_SIZE
    sc = w / float(COMPARE_SIZE[0])
    A, B = A.resize(SHOW_SIZE, Image.LANCZOS), B.resize(SHOW_SIZE, Image.LANCZOS)
    D = Image.fromarray(heat, "RGB").resize(SHOW_SIZE, Image.BOX)
    gap, top = 10, 30
    out = Image.new("RGB", (w * 3 + gap * 2, h + top), (20, 22, 26))
    for k, im in enumerate((A, B, D)):
        out.paste(im, (k * (w + gap), top))
    g = ImageDraw.Draw(out)
    at = "" if step is None else ", step %d" % step
    verdict = "same within tolerance" if result.get("ok") else "%d area(s) differ" % len(result.get("areas") or [])
    for k, t in enumerate((labels[0] + at, labels[1] + at, "Difference: mean %.2f of 255, %s" % (result["mean"], verdict))):
        g.text((k * (w + gap) + 8, 9), t, fill=(230, 230, 230))
    for (x, y, bw, bh) in result.get("areas") or []:
        x, y, bw, bh = int(x * sc), int(y * sc), max(2, int(bw * sc)), max(2, int(bh * sc))
        for j in range(3):
            ox = j * (w + gap)
            g.rectangle([ox + x, top + y, ox + x + bw - 1, top + y + bh - 1], outline=(255, 64, 64), width=2)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    out.save(path)
    return path


def choose_steps(total, n=8, first=60):
    """*n* steps spread over a recording of *total* steps (the first a second in, none in its last half second), so
    a check sees the start, the middle and the end of the play."""
    last = max(first, total - 30)
    if total <= first:
        return [max(1, total // 2)]
    if n <= 1:
        return [first]
    return sorted({int(round(first + (last - first) * k / (n - 1))) for k in range(n)})
