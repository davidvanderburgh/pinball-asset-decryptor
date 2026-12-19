"""Frame-by-frame animations in a Stern scene, and where a picture kept at its own size lands (PAD-2211).

Franken Pinball replaced one picture of Dungeons & Dragons Pro's owlbear hit with a 2400x1350 picture and it
"still never shows".  The picture was one of the 30 frames of ``Owlbear_Hit``, each on screen for 1/15 of a
second, and kept at its own size it was drawn about 3000x1690 from the middle of the 1360x768 screen.

A *flipbook* is a Sprite whose layers each show one Bitmap for one stretch of its timeline, one after the other
(``kf`` ``[[a, 1], [b, 0]]``): :func:`frames_of` names every picture that is a frame of one.
:func:`drawn_box` says where on the glass a picture of a given size lands when it is drawn at its own size from
the original's top-left corner (Simon's keep-size rule, ``radium_grow.shown_scale``).

Scene trees are the Spike 2 radium manifests (``scene_tree.json``); a platform without them has no frames, so
nothing here is gated by platform.
"""
from __future__ import annotations

import collections
import os

#: a Sprite with fewer frame layers than this is not counted as an animation
MIN_FRAMES = 3

#: one frame of a flipbook.  *scene*: the card path of its scene; *name*: the animation's name (the layer that
#: places it, without ``_Instance``); *index*: 1-based, in play order; *count*: pictures in it; *shown*: timeline
#: frames this one is on screen; *length*: the animation's timeline frames; *fps*: the scene's frame rate;
#: *rels*: every frame's picture (``images/...``) in play order; *boxes*: ``{rel: (x, y, w, h)}`` each frame's
#: place in the animation's own units (None when a layer is scaled or turned)
Frame = collections.namedtuple("Frame", "scene name index count shown length fps rels boxes")

_CACHE = {}


def _stamp(assets_dir):
    try:
        st = os.stat(os.path.join(assets_dir, "images", "scene_textures", "scene_tree.json"))
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _window(kf, end):
    """``(on, off)`` of a layer shown for one stretch of the timeline, or None."""
    ons = [e[0] for e in kf if e[1]]
    if len(ons) != 1:
        return None
    a = ons[0]
    offs = [e[0] for e in kf if not e[1] and e[0] > a]
    if any(e[1] for e in kf if e[0] > a):
        return None
    return a, (offs[0] if offs else end)


def _placers(man):
    """``{sprite id: name of the first layer that places it}``."""
    objects = man.get("objects") or {}
    out = {}

    def walk(kids):
        for k in kids or ():
            for c in k.get("comps") or ():
                sid = str(c[1])
                if sid not in out and k.get("name"):
                    out[sid] = k["name"]
    walk((man.get("root") or {}).get("kids"))
    for o in objects.values():
        if o.get("kind") == "Sprite":
            walk(o.get("kids"))
    return out


def man_frames(man, card=""):
    """``{rel: Frame}`` of every flipbook frame in one scene manifest."""
    objects = man.get("objects") or {}
    stage = man.get("stage") or ()
    fps = float(stage[2]) if len(stage) > 2 and stage[2] else 30.0
    names = None
    out = {}
    for sid, o in objects.items():
        if o.get("kind") != "Sprite":
            continue
        length = int(o.get("frames") or 1)
        frames = []
        for k in o.get("kids") or ():
            targets = {str(c[1]) for c in k.get("comps") or ()}
            if len(targets) != 1:
                continue
            bm = objects.get(next(iter(targets))) or {}
            if bm.get("kind") != "Bitmap" or not bm.get("image"):
                continue
            win = _window(k.get("kf") or (), length + 1)
            if win is None:
                continue
            tr = (k.get("tr") or [[1, (1, 0, 0, 1, 0, 0)]])[0][1]
            box = None
            if abs(tr[0] - 1) < 1e-3 and abs(tr[3] - 1) < 1e-3 and abs(tr[1]) < 1e-3 and abs(tr[2]) < 1e-3:
                box = (float(tr[4]), float(tr[5]), int(bm.get("w") or 0), int(bm.get("h") or 0))
            frames.append((win, "images/" + bm["image"], box))
        if len(frames) < MIN_FRAMES:
            continue
        frames.sort(key=lambda f: f[0])
        rels, boxes, shown = [], {}, {}
        for (a, b), rel, box in frames:
            if rel in shown:
                shown[rel] += b - a
                continue
            rels.append(rel)
            shown[rel] = b - a
            boxes[rel] = box
        if len(rels) < MIN_FRAMES:
            continue
        if any(b is None for b in boxes.values()):
            boxes = None
        if names is None:
            names = _placers(man)
        name = o.get("name") or names.get(sid) or "animation"
        if name.endswith("_Instance"):
            name = name[:-len("_Instance")]
        for i, rel in enumerate(rels):
            if rel not in out:
                out[rel] = Frame(card, name, i + 1, len(rels), shown[rel], length, fps, tuple(rels), boxes)
    return out


def frames_of(assets_dir):
    """``{rel (images/...): Frame}`` over every scene of the project (stock layout), cached per scene tree."""
    if not assets_dir:
        return {}
    key = os.path.normcase(os.path.abspath(assets_dir))
    stamp = _stamp(assets_dir)
    got = _CACHE.get(key)
    if got and got[0] == stamp:
        return got[1]
    from . import scene_edit
    out = {}
    for card, man in (scene_edit.trees_of(assets_dir) or {}).items():
        if isinstance(man, dict) and man.get("root"):
            for rel, fr in man_frames(man, card).items():
                out.setdefault(rel, fr)
    _CACHE[key] = (stamp, out)
    return out


def seconds_words(frames, fps):
    """How long *frames* timeline frames last, in words: "1/15 of a second", "2 seconds"."""
    if fps <= 0 or frames <= 0:
        return ""
    t = frames / float(fps)
    if t < 1:
        n = fps / float(frames)
        if abs(n - round(n)) < 1e-6:
            return "1/%d of a second" % int(round(n))
        return "%.2f of a second" % t
    if abs(t - round(t)) < 0.05:
        n = int(round(t))
        return "1 second" if n == 1 else "%d seconds" % n
    return "%.1f seconds" % t


def frame_words(fr):
    """The Images tab's sentence for a picture that is one frame of an animation."""
    return ("This is picture %d of %d in the animation %s, on screen for %s. To change the animation, replace all "
            "%d pictures: Replace animation does it in one go."
            % (fr.index, fr.count, fr.name, seconds_words(fr.shown, fr.fps), fr.count))


def _world(man, rel):
    """The affine on the glass of the first layer that draws picture *rel* (under images/), or None."""
    from . import scene_eval
    objects = man.get("objects") or {}
    want = rel[len("images/"):] if rel.startswith("images/") else rel

    def walk(kids, world, seen):
        for k in kids or ():
            for c in k.get("comps") or ():
                o = objects.get(str(c[1])) or {}
                win = _window(k.get("kf") or (), 1 << 30)
                f = win[0] if win else 1
                m = scene_eval.compose(world, scene_eval.transform_at(k, f))
                if o.get("kind") == "Bitmap" and o.get("image") == want:
                    return m
                if o.get("kind") == "Sprite" and str(c[1]) not in seen:
                    got = walk(o.get("kids"), m, seen | {str(c[1])})
                    if got is not None:
                        return got
        return None
    return walk((man.get("root") or {}).get("kids"), scene_eval.IDENTITY, frozenset())


def drawn_box(assets_dir, rel, size):
    """``(x0, y0, x1, y1, stage w, stage h)``: where a picture of *size* replacing *rel* lands on the glass when
    drawn at its own size from the original's top-left corner, with the Scenes tab's layout on; None when no
    scene draws it."""
    from . import picture_sizes
    for _card, man in picture_sizes.edited_trees(assets_dir):
        m = _world(man, rel)
        if m is None:
            continue
        stage = man.get("stage") or (0, 0)
        a, b, c, d, tx, ty = m
        xs = [a * x + c * y + tx for x, y in ((0, 0), (size[0], 0), (0, size[1]), size)]
        ys = [b * x + d * y + ty for x, y in ((0, 0), (size[0], 0), (0, size[1]), size)]
        return (min(xs), min(ys), max(xs), max(ys), int(stage[0]), int(stage[1]))
    return None


def on_screen_share(box):
    """The share (0..1) of a :func:`drawn_box` that is on the screen."""
    x0, y0, x1, y1, w, h = box
    area = max(1e-6, (x1 - x0) * (y1 - y0))
    ix = max(0.0, min(x1, w) - max(x0, 0))
    iy = max(0.0, min(y1, h) - max(y0, 0))
    return ix * iy / area


def off_screen_words(box):
    """The Images tab's warning for a kept picture that runs off the screen, or "" when it fits well enough."""
    if box is None:
        return ""
    share = on_screen_share(box)
    if share >= 0.9:
        return ""
    x0, y0, x1, y1, w, h = box
    dw, dh = int(round(x1 - x0)), int(round(y1 - y0))
    if share < 0.5:
        text = "At its own size the game draws it about %d×%d (the screen is %d×%d), so most of it is off screen."
    else:
        text = "At its own size the game draws it about %d×%d (the screen is %d×%d), so part of it is off screen."
    return (text % (dw, dh, w, h)) + " Untick Imported size to fit it into the original's place."


def natural_key(name):
    """Sort key putting mouth2 before mouth10."""
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", os.path.basename(name))]


def fit_frames(paths, fr, sizes, out_dir):
    """Fit the user's pictures *paths* (play order) into the frames of *fr*, keeping their shape: each is scaled
    to fit the animation's whole area (every frame's box together) and centred in it, and each frame gets its
    own part of that, so the animation does not jump between frames.  *sizes* ``{rel: (w, h)}`` the originals'
    sizes.  Writes ``out_dir/<n>.png`` and returns ``{rel: path}``."""
    from PIL import Image
    from ...core.image import open_picture
    os.makedirs(out_dir, exist_ok=True)
    rels = fr.rels[:len(paths)]
    boxes = fr.boxes
    if boxes:
        ux0 = min(boxes[r][0] for r in fr.rels)
        uy0 = min(boxes[r][1] for r in fr.rels)
        ux1 = max(boxes[r][0] + boxes[r][2] for r in fr.rels)
        uy1 = max(boxes[r][1] + boxes[r][3] for r in fr.rels)
    out = {}
    for i, (rel, src) in enumerate(zip(rels, paths)):
        w, h = sizes[rel]
        with open_picture(src) as im:
            pic = im.convert("RGBA")
        if boxes:
            area = (int(round(ux1 - ux0)), int(round(uy1 - uy0)))
            at = (int(round(boxes[rel][0] - ux0)), int(round(boxes[rel][1] - uy0)))
        else:
            area, at = (w, h), (0, 0)
        s = min(area[0] / float(pic.width), area[1] / float(pic.height))
        nw, nh = max(1, int(round(pic.width * s))), max(1, int(round(pic.height * s)))
        canvas = Image.new("RGBA", area, (0, 0, 0, 0))
        canvas.paste(pic.resize((nw, nh), Image.LANCZOS), ((area[0] - nw) // 2, (area[1] - nh) // 2))
        piece = canvas.crop((at[0], at[1], at[0] + w, at[1] + h))
        dst = os.path.join(out_dir, "%03d.png" % (i + 1))
        piece.save(dst)
        out[rel] = dst
    return out
