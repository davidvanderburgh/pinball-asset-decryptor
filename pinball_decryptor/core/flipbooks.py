"""Animations made of single pictures: what the Images tab says about one, on every maker (PAD-2211, PAD-2499).

Which pictures make an animation, in what order and how fast is the maker's own knowledge
(``Manufacturer.animation_frames``): Stern's scene trees (plugins/stern/flipbooks.py), a Godot game's SpriteFrames
(core/godot_flipbooks.py), American Pinball's asset lists (core/ap_flipbooks.py).  What is the same for all of
them is here: the :class:`Frame` each picture gets, the sentence about it, and fitting a folder of pictures in.
"""
from __future__ import annotations

import collections
import os
import re

#: a run of fewer pictures than this is not counted as an animation
MIN_FRAMES = 3

#: one frame of an animation.  *scene*: the file it comes from; *name*: the animation's name; *index*: 1-based, in
#: play order; *count*: different pictures in it; *shown*: ticks this one is on screen; *length*: the animation's
#: ticks; *fps*: ticks a second; *rels*: every picture once (project-relative, forward slashes) in play order;
#: *boxes*: ``{rel: (x, y, w, h)}`` each picture's place in the animation's own units, or None; *play*:
#: ``((rel, seconds), ...)`` as the game plays it, repeats included; *loop*: does it start over; *also*: how many
#: other animations show this picture
Frame = collections.namedtuple("Frame", "scene name index count shown length fps rels boxes play loop also",
                               defaults=((), True, 0))

#: an animation as a maker's reader finds it.  *steps*: ``[(rel, ticks), ...]`` in play order
Anim = collections.namedtuple("Anim", "scene name fps loop steps")


def frames_from(anims):
    """``{rel: Frame}`` of *anims*.  A picture in several animations is a frame of the first one.  The same run of
    pictures used in two places is one animation."""
    seen, homes, books = set(), collections.Counter(), []
    for a in anims:
        run = tuple(r for r, _t in a.steps)
        rels = tuple(dict.fromkeys(run))
        if len(rels) < MIN_FRAMES or run in seen:
            continue
        seen.add(run)
        homes.update(rels)
        books.append((a, rels))
    named = collections.Counter(a.name for a, _rels in books)
    out = {}
    for a, rels in books:
        ticks = collections.Counter()
        for r, t in a.steps:
            ticks[r] += t
        # two animations with one name: the folder each is in tells them apart
        folder = a.scene.rpartition("/")[0].rpartition("/")[2] if named[a.name] > 1 else ""
        name = "%s (%s)" % (a.name, folder) if folder else a.name
        play = tuple((r, t / a.fps) for r, t in a.steps) if a.fps > 0 else ()
        for i, r in enumerate(rels):
            if r not in out:
                out[r] = Frame(a.scene, name, i + 1, len(rels), ticks[r], sum(ticks.values()), a.fps, rels, None,
                               play, a.loop, homes[r] - 1)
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
    long = seconds_words(fr.shown, fr.fps)
    return ("This is picture %d of %d in the animation %s%s. To change the animation, replace all "
            "%d pictures: Replace animation does it in one go."
            % (fr.index, fr.count, fr.name, ", on screen for " + long if long else "", fr.count))


def also_words(fr):
    """The sentence after it when other animations use the same picture, or "".  Its own text, so the page's
    translation finds each sentence whole."""
    if not fr.also:
        return ""
    if fr.also == 1:
        return "Another animation shows this picture too, so replacing it changes both."
    return "%d other animations show this picture too, so replacing it changes them all." % fr.also


def natural_key(name):
    """Sort key putting mouth2 before mouth10."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", os.path.basename(name))]


def centred_boxes(sizes):
    """``{rel: (x, y, w, h)}`` for pictures of *sizes* ``{rel: (w, h)}`` lying on one middle point, as a game shows
    an animation whose pictures differ in size."""
    return {r: (-w / 2.0, -h / 2.0, w, h) for r, (w, h) in sizes.items()}


def fit_frames(paths, fr, sizes, out_dir):
    """Fit the user's pictures *paths* (play order) into the frames of *fr*, keeping their shape: each is scaled
    to fit the animation's whole area (every frame's box together) and centred in it, and each frame gets its
    own part of that, so the animation does not jump between frames.  *sizes* ``{rel: (w, h)}`` the originals'
    sizes, all of them: without boxes, pictures of different sizes are taken to lie on one middle point.  Writes ``out_dir/<n>.png`` and returns ``{rel: path}``."""
    from PIL import Image
    from .image import open_picture
    os.makedirs(out_dir, exist_ok=True)
    rels = fr.rels[:len(paths)]
    boxes = fr.boxes
    if not boxes and len(set(sizes.values())) > 1 and all(r in sizes for r in fr.rels):
        boxes = centred_boxes(sizes)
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
            area = (max(1, int(round(ux1 - ux0))), max(1, int(round(uy1 - uy0))))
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
