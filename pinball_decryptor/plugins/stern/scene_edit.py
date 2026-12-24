"""Edits to a Spike 2 scene's TREE, kept per project and applied twice (PAD-251).

The Scenes window records what the user does to a scene - move, resize, hide, re-order,
add a picture or a line of text - as a list of operations per scene in
``images/scene_textures/scene_edits.json``.  The same list is applied

* to the scene's preview manifest (:mod:`scene_eval`), so the window draws the edit at once,
* to the scene read off the card (:mod:`scene_tree`) when the Write builds, so the card gets it.

Operations name nodes by their id in the file (unique, and the same on every copy of that
scene); a node a card does not have, or has under another name, is left alone and reported -
an edit made on one code version is never applied to a different node on another.

Operations (``op`` and its fields)::

    move    node, dx, dy          add dx, dy to every track of the node (its parent's units)
    scale   node, s, px, py[, sy] scale by s about the node-local point (px, py); with sy, s is
                                  the width's factor and sy the height's (a picture stretched)
    tint    node, mul             multiply the node's colour transform by *mul* (r g b a): its
                                  colour track, which the game applies to pictures and text
                                  alike (a Text's own rgba is ignored by a styled game font)
    visible node, on              on=False: the node's timeline never shows it (code can hide a
                                  node but never reveal one its timeline hides, so this is
                                  final); on=True puts the stock keyframes back
    order   node, index           move the node to position *index* among its siblings (later
                                  siblings draw on top)
    add_picture  parent, index, id, name, image, w, h, x, y[, tr][, kf][, col]
                                  a new Bitmap node under *parent* (a node whose component is a
                                  Sprite; None = the root) showing *image* (a PNG rel under
                                  ``images/``), top-left at (x, y); with *tr* / *kf* / *col*
                                  (a part :func:`look_plan` brings from a saved scene) it gets
                                  that whole timeline instead
    look    node[, tr][, kf][, col]
                                  SET the node's tracks ``[[frame, [a, b, c, d, tx, ty]]]``,
                                  keyframes ``[[frame, shown]]`` and colour track to the ones a
                                  saved scene has (:func:`look_plan`, Simon 2026-12-21: a file
                                  loaded on another card looks as it did where it was saved)
    add_text     parent, index, id, name, text, x, y, like, rgba
                                  a new Text node, a copy of the Text node *like* (its font and
                                  size) with *text*, *rgba*, at (x, y)
    rotate  node, deg, px, py     turn the node's content *deg* degrees clockwise on the screen
                                  about its local point (px, py)
    shadow  node, id, dx, dy, mul a drop shadow for a Text node: a copy of the node drawn just
                                  beneath it (sharing its Text, as the game's own outline and
                                  fill pairs do), moved (dx, dy) and its colour multiplied by
                                  *mul* (black, part see-through)
    parent  node, parent, index, m
                                  move an ADDED node into another group (*parent*, a node
                                  whose component is a Sprite; None = the root), at *index*
                                  among its kids, every track of it multiplied by the affine
                                  *m* (a, b, c, d, tx, ty) so it stays where it was on the
                                  glass (PAD-391; the game's own nodes stay in their group:
                                  its code finds them by their path)
    remove  node                  drop a node an add_* made (stock nodes are hidden instead:
                                  the game's code finds them by name and must still find them)
    line_colour node[, rgb][, col]
                                  SET a line of text's colours: its Text's rgb (alpha kept) and
                                  its node's whole colour track ``[[frame, mul, add], ...]``.
                                  Never stored: :mod:`text_colour` makes them from the colour
                                  switches each time the scene is drawn or written (PAD-438)
    line_font node, profile, mul, art | node, off
                                  a line of text in a font whose letters carry their own colours
                                  drawn with ITS OWN COPY of its font size, *profile* (a profile
                                  dict) and *mul* (its colour, or None) baked into the copy's
                                  pictures, *art* ``{char: picture rel}`` naming them; *off*: back
                                  to the game's own font (:mod:`font_copy`, PAD-451).  Never
                                  stored either
    text_font   node, font, s[, style][, px]
                                  a line of text in another of the font sizes its scene carries
                                  (*font*, the size's id, as a Text names it; None keeps its
                                  own) with its words *s* times the size they were, its box left
                                  where it is on the glass (PAD-452): every node drawing its
                                  Text is scaled by *s* about the rect's top-left corner and the
                                  rect shrinks by 1/*s* (a Text has no size of its own; the game
                                  scales a line as it scales its node).  *style* and *px* (its
                                  font's name, its size on the glass) only name it
    text_spacing node[, line][, letter][, line_px][, letter_px]
                                  SET a Text's LineSpacing (more pixels between its lines) and
                                  LetterSpacing (more after each letter), in its own pixels;
                                  the *_px* values (on the glass) only name it
    text_flow   node[, multiline][, wrap][, fit]
                                  SET a Text's Multiline and WordWrap bytes (PAD-412: line
                                  breaks kept; words wrapped at the box's width) and
                                  ScaleToBounds (the words shrink to fit the box)
    text_slant  node, t, py       the words slanted (italic, DragonRR PAD-452): every node
                                  drawing the Text sheared ``x -= t * (y - py)`` in its own
                                  units (*t* the tangent of the slant, clockwise; *py* the
                                  middle of the rect, which stays put).  Spike 2 fonts have no
                                  italic of their own; the node's matrix carries the slant
    text_stretch node, sx         the letters *sx* times as wide, their box left where it is:
                                  every node drawing the Text scaled (sx, 1) about the rect's
                                  top-left, the rect's width shrunk by 1/*sx*

    anim    node[, follow, track][, start][, end][, fade_in][, fade_out][, pulse, period]
            [, images, every]
                                  an ADDED picture animated (DragonRR, PAD-1278).  On its
                                  group's timeline: *follow* (a node of the game's) - it shows
                                  and fades as that node does on the glass, *track*
                                  ``[[frame, visible, alpha], ...]`` (:func:`follow_track`,
                                  its groups' fades in it; without one, the node's own
                                  keyframes and alpha); else it shows from frame *start*
                                  to *end* (None: to the end), fading in over its first
                                  *fade_in* frames and out over its last *fade_out*.  And on a
                                  loop of its own that runs as long as it shows (the scene
                                  resting on its last frame included): *pulse* (its lowest
                                  alpha) every *period* frames, and/or *images*
                                  (``[{image, w, h}, ...]``, more PNG rels) shown in turn after
                                  its own, *every* frames each.  A loop is written as a nested
                                  Sprite (no labels, so the game plays it round and round) in
                                  the picture's place (the preview draws it as the one layer).
                                  The last anim of a node wins

``id`` of an added node is the one it has in the preview; the writer gives it a fresh id in
the card's own id space.
"""
from __future__ import annotations

import copy
import json
import marshal
import math
import os
import re
from ...core.hidden_data import tidy as _tidy

RELDIR = ("images", "scene_textures")
FILENAME = "scene_edits.json"
BUILT_FILENAME = "scene_edits_built.json"   # the edits as the last successful Write built them
FIRST_ADDED_ID = 0x7F000000          # preview ids of added nodes (never a stock id)
#: the edits made to a line of text's own Text (and every node drawing it): PAD-452
TEXT_OPS = ("text_font", "text_spacing", "text_flow", "text_slant", "text_stretch")
#: a Text's alignment word (across) and VerticalAlignment (up and down), by value (PAD-433)
ALIGN_NAMES = ("left", "centre", "right")
VALIGN_NAMES = ("top", "middle", "bottom")


class SceneEditError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------
# the file
# ---------------------------------------------------------------------------------------------
def path_of(assets_dir):
    return os.path.join(assets_dir, *RELDIR, FILENAME)


#: in the file of a version that draws a picture kept at its own size in the original's place
#: and size (PAD-865): its moves and resizes were made over the fitted picture.  A file
#: without it was laid out over the picture at its own size (PAD-981)
FIT_KEY = "_fit"
#: ``{card: [node, ...]}``: the nodes laid out over a kept picture at its own size, so they
#: keep drawing it so (PAD-981)
OWN_KEY = "_own"
#: ``{card: {node: [w, h]}}``: PAD-1301, the size of the picture each of those nodes was laid
#: out over, kept from the moment another picture took its place: the new one is fitted into
#: that box instead of drawn at its own size (DoomWalrus666: DragonRR's 4000x2860 Battle Select
#: cards, on his own-size card nodes, drew six times too big)
OWN_BOX_KEY = "_own_box"


class ThemeDir(str):
    """PAD-2256: the project folder as one theme (2 and up) sees it. Every function here that takes the project
    folder takes one of these too, and then reads and writes the scene edits of that theme (kept in its own record,
    ``scene_variants.scene_edits``), never theme 1's ``scene_edits.json``. It is the folder's path in every other way:
    joined to a file name it is a plain path, so the pictures and the scenes are the project's."""

    def __new__(cls, project, n):
        self = super().__new__(cls, project)
        self.project, self.theme = str(project), int(n)
        return self

    def scene_looks(self):
        """The theme's own colors for added pictures and lines of text (``core.colour_profile`` asks)."""
        from . import scene_variants
        return scene_variants.scene_looks(self.project, self.theme)


def project_of(assets_dir):
    """The project folder itself, for a :class:`ThemeDir` too."""
    return assets_dir.project if isinstance(assets_dir, ThemeDir) else assets_dir


def theme_dir(assets_dir, n):
    """*assets_dir* as theme *n* sees it (theme 1 is the project itself)."""
    return ThemeDir(project_of(assets_dir), n) if assets_dir and int(n or 1) >= 2 else project_of(assets_dir)


def has_own(assets_dir, card):
    """Does the theme *assets_dir* (:class:`ThemeDir`) have its own version of scene *card*?"""
    from . import scene_variants
    return isinstance(assets_dir, ThemeDir) and card in scene_variants.scene_edits(assets_dir.project,
                                                                                    assets_dir.theme)


def own_copy(theme, card):
    """Give *theme* (:class:`ThemeDir`) its own version of scene *card*, as theme 1 has it now: from then on each is
    edited alone. False when it has one already."""
    from . import scene_variants
    if has_own(theme, card):
        return False
    first = _raw(theme.project) or {}
    src = {"edits": copy.deepcopy(first.get(card) or [])}
    for key, name in ((OWN_KEY, "own"), (OWN_BOX_KEY, "own_box")):
        if src["edits"] and (first.get(key) or {}).get(card):
            src[name] = copy.deepcopy(first[key][card])
    scenes = dict(scene_variants.scene_edits(theme.project, theme.theme))
    scenes[card] = src
    scene_variants.put_scene_edits(theme.project, theme.theme, scenes)
    was = _carried_load(theme.project)
    now = _carried_load(theme)
    for k in ("carried", "states"):
        if card in was[k]:
            now[k][card] = copy.deepcopy(was[k][card])
    for k in ("trees", "rev"):
        if k in was and k not in now:
            now[k] = was[k]
    _carried_save(theme, now)
    return True


def _whose(assets_dir, card):
    """Whose edits scene *card* is drawn and built with in *assets_dir*: a theme's own where it has its own copy of
    the scene, else theme 1's."""
    if isinstance(assets_dir, ThemeDir):
        from . import scene_variants
        if card not in scene_variants.scene_edits(assets_dir.project, assets_dir.theme):
            return assets_dir.project
    return assets_dir


def _put_raw(assets_dir, data):
    """Keep *data* (:func:`_raw`'s shape, or None: nothing) as *assets_dir*'s edits."""
    path = path_of(assets_dir)
    if data is None:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)


def _raw(assets_dir):
    if isinstance(assets_dir, ThemeDir):
        from . import scene_variants
        return _theme_raw(scene_variants.scene_edits(assets_dir.project, assets_dir.theme))
    try:
        with open(path_of(assets_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _own(ops):
    """The caller's own copy of *ops* (JSON data), as deepcopy makes and some twenty times faster: a theme's scenes
    are copied several times for every click on the Scenes tab (PAD-2312)."""
    return marshal.loads(marshal.dumps(ops))


def _theme_raw(own):
    """A theme's own scenes (``scene_variants.scene_edits``) as the file of theme 1's holds its."""
    if not own:
        return None
    data = {FIT_KEY: 1, OWN_KEY: {}, OWN_BOX_KEY: {}}
    for card, src in own.items():
        data[card] = _own(src.get("edits") or [])
        if src.get("own"):
            data[OWN_KEY][card] = list(src["own"])
        if src.get("own_box"):
            data[OWN_BOX_KEY][card] = dict(src["own_box"])
    return data


def load(assets_dir):
    """``{card path: [op, ...]}`` (``{}`` when there is none or it is unreadable)."""
    data = _raw(assets_dir)
    if data is None:
        return {}
    return {k: [op for op in v if isinstance(op, dict) and op.get("op")]
            for k, v in data.items() if isinstance(v, list) and v}


def _laid_out(ops):
    """The nodes *ops* move or resize."""
    return {op["node"] for op in ops or ()
            if isinstance(op, dict) and op.get("op") in ("move", "scale")
            and isinstance(op.get("node"), int)}


def _own_of(data):
    """``{card: [node]}`` of the file *data*: what it records, or, written before PAD-865,
    every node its edits move or resize (each was placed over its picture's own size)."""
    if not isinstance(data, dict):
        return {}
    if FIT_KEY in data:
        own = data.get(OWN_KEY)
        return {k: list(v) for k, v in own.items() if isinstance(v, list) and v} \
            if isinstance(own, dict) else {}
    return {k: sorted(_laid_out(v)) for k, v in data.items()
            if isinstance(v, list) and _laid_out(v)}


def own_size_nodes(assets_dir, card):
    """The nodes of *card* whose moves and resizes were made over a picture kept at its own
    size, before PAD-865 fitted such a picture into the original's box: they keep drawing it
    at its own size, so the layout stays as it was built (PAD-981: DoomWalrus666's Battle
    Select grid and portraits, centred by hand, came out shrunk and shifted).  A node whose
    edits are reset is fitted like any other."""
    data = _raw(_whose(assets_dir, card))
    own = set(_own_of(data).get(card) or ())
    return frozenset(own & _laid_out((data or {}).get(card))) if own else frozenset()


def own_boxes(assets_dir, card):
    """``{node: (w, h)}``: of :func:`own_size_nodes`, the ones whose picture was replaced since
    their layout was made, each with the size of the picture it was made over (PAD-1301,
    :data:`OWN_BOX_KEY`): a picture of another size is fitted and centred in that box, the way
    the layout's own picture filled it."""
    assets_dir = _whose(assets_dir, card)
    data = _raw(assets_dir) or {}
    got = data.get(OWN_BOX_KEY) if isinstance(data.get(OWN_BOX_KEY), dict) else {}
    boxes = got.get(card) if isinstance(got.get(card), dict) else {}
    if not boxes:
        return {}
    own = own_size_nodes(assets_dir, card)
    out = {}
    for k, v in boxes.items():
        try:
            nid, w, h = int(k), int(v[0]), int(v[1])
        except (TypeError, ValueError, IndexError):
            continue
        if nid in own and w > 0 and h > 0:
            out[nid] = (w, h)
    return out


#: the Images tab's sidecar key (``.staged_changes.json``): the pictures picked since Simon's 2026-11-21 decision,
#: each placed pixel for pixel from the original's origin, not fitted into its box (PAD-865): "when artwork is
#: loaded we should assume the user knows what they are doing - so ... we located their full sized artwork at the
#: same origin point but leave them full size".  A pick made before keeps the fit its layout was made over.
PLACE_KEY = "image_place_own"


def placed_rels(assets_dir):
    """The pictures (``images/...`` rels) placed pixel for pixel (:data:`PLACE_KEY`)."""
    try:
        from ...core import staged_changes
        data = staged_changes.peek(assets_dir) or {}
    except Exception:                                   # noqa: BLE001
        return frozenset()
    got = data.get(PLACE_KEY)
    rels = frozenset(r for r in got if isinstance(r, str)) if isinstance(got, list) else frozenset()
    if isinstance(assets_dir, ThemeDir):                # PAD-2256: and those a loaded file placed in the theme
        from . import scene_variants
        project, n = assets_dir.project, assets_dir.theme
        # Simon (2026-12-22): less the ones it fitted, which drew far too big under theme 1's mark
        rels = (rels - scene_variants.fitted_pictures(project, n)) | scene_variants.placed_pictures(project, n)
    return rels


def texture_offsets(assets_dir, card, rels):
    """The stock ``data_off`` of each picture of *rels* (``images/scene_textures/...``) in the scene *card*
    (``radium_images.txt``)."""
    want = {r[len("images/"):] if r.startswith("images/") else r for r in rels or ()}
    out = set()
    if not want:
        return out
    path = os.path.join(assets_dir, "images", "scene_textures", "radium_images.txt")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) >= 3 and not line.startswith("#") and cols[0] in want and cols[1] == card:
                    try:
                        out.add(int(cols[2]))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def placed_nodes(assets_dir, card, scene, rels=None):
    """The nodes of *scene* (parsed, *card*'s) that draw a picture placed pixel for pixel (:func:`placed_rels`,
    or *rels*): they draw it at its own size, like a layout made over it (PAD-981)."""
    offs = texture_offsets(assets_dir, card, placed_rels(assets_dir) if rels is None else rels)
    if not offs:
        return frozenset()
    tids = {tid for tid, t in scene.textures.items() if t.get("data_off") in offs}
    return frozenset(n.id for n, _s in _tree_index(scene).values()
                     if any(c.obj.kind == "Bitmap" and c.obj.body.get("tex") in tids for c in n.components))


def pin_own_boxes(assets_dir, boxes):
    """Keep ``{card: {node: (w, h)}}`` as the boxes of those own-size nodes (:func:`own_boxes`),
    each only the first time: the size of the picture the layout was made over."""
    data = _raw(assets_dir)
    if not isinstance(data, dict) or not boxes:
        return
    have = data.get(OWN_BOX_KEY) if isinstance(data.get(OWN_BOX_KEY), dict) else {}
    have = {k: dict(v) for k, v in have.items() if isinstance(v, dict)}
    changed = False
    for card, nodes in boxes.items():
        cur = have.setdefault(card, {})
        for nid, (w, h) in nodes.items():
            if str(nid) not in cur and w and h:
                cur[str(nid)] = [int(w), int(h)]
                changed = True
    if not changed:
        return
    data[OWN_BOX_KEY] = {k: v for k, v in have.items() if v}
    if isinstance(assets_dir, ThemeDir):
        _theme_save(assets_dir, {k: v for k, v in data.items() if not k.startswith("_")},
                    data.get(OWN_KEY) or {}, data[OWN_BOX_KEY])
    else:
        _put_raw(assets_dir, data)


def mark_own(man, nodes, boxes=None):
    """Preview manifest *man* with each of *nodes* marked ``own`` (its kept picture drawn at
    its own size, :func:`own_size_nodes`), and ``own_box`` where *boxes* (:func:`own_boxes`)
    has one; *man* itself is changed and returned."""
    if nodes:
        for n, _sibs in _man_index(man).values():
            if n.get("id") in nodes:
                n["own"] = True
                if boxes and n["id"] in boxes:
                    n["own_box"] = list(boxes[n["id"]])
    return man


def mark_own_of(man, assets_dir, card):
    """:func:`mark_own` with *card*'s own-size nodes and their boxes in *assets_dir*."""
    return mark_own(man, own_size_nodes(assets_dir, card) | placed_man_nodes(man, assets_dir),
                    own_boxes(assets_dir, card))


def placed_man_nodes(man, assets_dir, rels=None):
    """The preview manifest *man*'s nodes that draw a picture placed pixel for pixel (:func:`placed_rels`, or
    *rels*): the preview draws it at its own size from the original's origin, as the Write does
    (:func:`placed_nodes`)."""
    want = {r[len("images/"):] if r.startswith("images/") else r
            for r in (placed_rels(assets_dir) if rels is None else rels)}
    if not want or not isinstance(man, dict):
        return frozenset()
    objs = man.get("objects") or {}
    out = set()
    for n, _sibs in _man_index(man).values():
        for _start, oid in n.get("comps") or ():
            o = objs.get(str(oid)) or {}
            if o.get("kind") == "Bitmap" and o.get("image") in want:
                out.add(n.get("id"))
    return frozenset(out)


def _theme_save(theme, edits, own, boxes):
    """Keep *edits* (``{card: ops}``) as the theme's own scenes. A scene the theme has a copy of stays its own when
    its edits are all taken off (``[]``: the game's own scene, whatever theme 1 does to it): only
    ``scene_variants.drop_scene_edits`` gives it back to theme 1."""
    from . import scene_variants
    got = {}
    for card in set(edits) | set(scene_variants.scene_edits(theme.project, theme.theme)):
        src = {"edits": edits.get(card) or []}
        if src["edits"] and own.get(card):
            src["own"] = list(own[card])
            if boxes.get(card):
                src["own_box"] = {str(k): list(v) for k, v in boxes[card].items()}
        got[card] = src
    scene_variants.put_scene_edits(theme.project, theme.theme, got)


def save(assets_dir, edits):
    edits = {k: v for k, v in (edits or {}).items() if isinstance(v, list) and v}
    raw = _raw(assets_dir)
    own = {k: v for k, v in _own_of(raw).items() if k in edits}
    boxes = (raw or {}).get(OWN_BOX_KEY) if isinstance((raw or {}).get(OWN_BOX_KEY), dict) else {}
    boxes = {k: v for k, v in boxes.items() if k in own and isinstance(v, dict) and v}
    if isinstance(assets_dir, ThemeDir):
        return _theme_save(assets_dir, edits, own, boxes)
    if not edits:
        return _put_raw(assets_dir, None)
    data = dict(edits)
    data[FIT_KEY] = 1
    if own:
        data[OWN_KEY] = own
    if boxes:
        data[OWN_BOX_KEY] = boxes
    _put_raw(assets_dir, data)


def ops_for(assets_dir, card):
    assets_dir = _whose(assets_dir, card)
    return list(load(assets_dir).get(card) or ())


def add(assets_dir, card, op):
    """Append *op* to *card*'s list, folding it into the previous op when both move (or both
    scale about the same point) the same node, so a drag is one entry."""
    assets_dir = _whose(assets_dir, card)
    edits = load(assets_dir)
    ops = edits.setdefault(card, [])
    last = ops[-1] if ops else None
    if last and ("group" in last or _carries(assets_dir, card, ops)):
        # a group's edit stays one undo step; one the scene already shows stays as it is
        # (PAD-403: folded into, it would be told apart from the scene's and applied whole)
        ops.append(op)
    elif last and last.get("node") == op.get("node") and last["op"] == op["op"] == "move":
        last["dx"] = round(last["dx"] + op["dx"], 3)
        last["dy"] = round(last["dy"] + op["dy"], 3)
        if not last["dx"] and not last["dy"]:
            ops.pop()
    elif (last and last.get("node") == op.get("node") and last["op"] == op["op"] == "scale"
          and (last.get("px"), last.get("py")) == (op.get("px"), op.get("py"))
          # Simon (2026-11-20): Show pixel for pixel is a toggle - its edit stays one of its own, to take back alone
          and not last.get("one_to_one") and not op.get("one_to_one")):
        if "sy" in last or "sy" in op:
            last["sy"] = round(last.get("sy", last["s"]) * op.get("sy", op["s"]), 6)
        last["s"] = round(last["s"] * op["s"], 6)
        if abs(last["s"] - 1.0) < 1e-6 and abs(last.get("sy", 1.0) - 1.0) < 1e-6:
            ops.pop()
    elif last and last.get("node") == op.get("node") and last["op"] == op["op"] == "anim":
        ops[-1] = op                     # PAD-1278: the box changed again: one entry
    elif last and last.get("node") == op.get("node") and last["op"] == op["op"] == "text_align":
        last["align"], last["valign"] = op["align"], op["valign"]
    elif (last and last.get("node") == op.get("node")
          and last["op"] == op["op"] and op["op"] in ("text_spacing", "text_flow")):
        last.update({k: v for k, v in op.items() if k not in ("op", "node")})
    elif (last and last.get("node") == op.get("node") and last["op"] == op["op"] == "text_slant"
          and last.get("py") == op.get("py")):
        last["t"] = round(last["t"] + op["t"], 6)
        if abs(last["t"]) < 1e-6:
            ops.pop()
    elif last and last.get("node") == op.get("node") and last["op"] == op["op"] == "text_stretch":
        # (about the same corner, as a text_font is)
        last["sx"] = round(last["sx"] * op["sx"], 6)
        if abs(last["sx"] - 1.0) < 1e-6:
            ops.pop()
    elif last and last.get("node") == op.get("node") and last["op"] == op["op"] == "text_font":
        # (about the same corner: a text_font keeps its rect's top-left where it was)
        last["s"] = round(float(last.get("s") or 1.0) * float(op.get("s") or 1.0), 6)
        for f in ("font", "style", "px"):
            if op.get(f) is not None:
                last[f] = op[f]
    elif last and last.get("node") == op.get("node") and last["op"] == op["op"] == "text_rect":
        last["rect"] = op["rect"]
        if op.get("wrap"):
            last["wrap"] = True
    elif (last and last.get("node") == op.get("node") and last["op"] == op["op"] == "rotate"
          and (last.get("px"), last.get("py")) == (op.get("px"), op.get("py"))):
        last["deg"] = round(last["deg"] + op["deg"], 4)
        if abs(last["deg"] % 360.0) < 1e-6:
            ops.pop()
    else:
        ops.append(op)
    save(assets_dir, edits)
    return ops


def add_group(assets_dir, card, group):
    """Append the ops of one edit made to several nodes at once (PAD-279: a multiple selection
    moved or hidden together) as one undo step.  A move of the same nodes straight after the
    last one folds into it, so a drag or a run of arrow keys is still one step."""
    assets_dir = _whose(assets_dir, card)
    group = [dict(op) for op in group]
    if len(group) == 1:
        return add(assets_dir, card, group[0])
    edits = load(assets_dir)
    ops = edits.setdefault(card, [])
    tail = ops[-len(group):] if len(ops) >= len(group) else []
    gid = tail[0].get("group") if tail else None
    if (gid is not None and not _carries(assets_dir, card, ops)
            and all(o.get("group") == gid for o in tail)
            and (len(ops) == len(group) or ops[-len(group) - 1].get("group") != gid)
            and all(o["op"] == "move" for o in tail + group)
            and [o["node"] for o in tail] == [o["node"] for o in group]):
        for last, op in zip(tail, group):
            last["dx"] = round(last["dx"] + op["dx"], 3)
            last["dy"] = round(last["dy"] + op["dy"], 3)
        if all(not o["dx"] and not o["dy"] for o in tail):
            del ops[-len(group):]
    else:
        gid = max([o.get("group", 0) for o in ops] + [0]) + 1
        for op in group:
            op["group"] = gid
            ops.append(op)
    save(assets_dir, edits)
    return ops


def reset_node(assets_dir, card, node):
    """Drop every op on *node* (and, when it was ADDED, the node itself)."""
    assets_dir = _whose(assets_dir, card)
    edits = load(assets_dir)
    ops = edits.get(card) or []
    edits[card] = [op for op in ops if op.get("node") != node and op.get("id") != node]
    save(assets_dir, edits)


def drop(assets_dir, card, node, kind):
    """Remove *node*'s ops of *kind* (showing a hidden node again = dropping its hide)."""
    assets_dir = _whose(assets_dir, card)
    edits = load(assets_dir)
    edits[card] = [op for op in edits.get(card) or ()
                   if not (op.get("node") == node and op["op"] == kind)]
    save(assets_dir, edits)


def without(ops, index):
    """*ops* less the one at *index* (PAD-540: one edit Reset from the list of them), and the
    ones that would be left with nothing to act on: an edit of a node an add or a drop shadow
    made goes with it, and so does whatever was then added inside it."""
    ops = [dict(op) for op in ops or ()]
    if not 0 <= index < len(ops):
        return ops
    gone = ops.pop(index)
    made = {gone["id"]} if gone.get("id") is not None and gone["op"] in _MAKES else set()
    while made:
        keep, more = [], set()
        for op in ops:
            if op.get("node") in made or (op["op"] in _MAKES and op.get("parent") in made):
                if op.get("id") is not None and op["op"] in _MAKES:
                    more.add(op["id"])
            else:
                keep.append(op)
        ops, made = keep, more
    return ops


#: the edits that make a node of their own (its id is the op's ``id``)
_MAKES = ("add_picture", "add_text", "shadow")


def undone(ops):
    """*ops* without its last edit (a group's ops go together)."""
    ops = list(ops or ())
    if ops:
        gid = ops.pop().get("group")
        while gid is not None and ops and ops[-1].get("group") == gid:
            ops.pop()
    return ops


def undo(assets_dir, card):
    assets_dir = _whose(assets_dir, card)
    edits = load(assets_dir)
    if edits.get(card):
        edits[card] = undone(edits[card])
        save(assets_dir, edits)


def set_ops(assets_dir, card, ops):
    """*card*'s whole list, as an undo or redo puts it back."""
    assets_dir = _whose(assets_dir, card)
    edits = load(assets_dir)
    edits[card] = [dict(op) for op in ops or ()]
    save(assets_dir, edits)


def clear(assets_dir, card=None):
    if card is not None:
        assets_dir = _whose(assets_dir, card)
    edits = load(assets_dir)
    if card is None:
        edits = {}
    else:
        edits.pop(card, None)
    save(assets_dir, edits)


def load_shown(assets_dir):
    """``{card: ops}`` as every scene is drawn and built: theme 1's edits, and for a :class:`ThemeDir` its own in
    their place for each scene it has its own version of."""
    if not isinstance(assets_dir, ThemeDir):
        return load(assets_dir)
    from . import scene_variants
    out = load(assets_dir.project)
    out.update({c: _own(src["edits"]) for c, src in
                scene_variants.scene_edits(assets_dir.project, assets_dir.theme).items()})
    return {c: ops for c, ops in out.items() if ops}


def save_shown(assets_dir, edits):
    """Keep the ops of *edits* (some scenes of :func:`load_shown`, changed), each where it is kept: a scene the theme
    has its own version of in that one, any other in theme 1's."""
    own = {c: ops for c, ops in edits.items() if has_own(assets_dir, c)}
    first = {c: ops for c, ops in edits.items() if c not in own}
    for where, some in ((assets_dir, own), (project_of(assets_dir), first)):
        if some:
            save(where, dict(load(where), **some))


def count(assets_dir):
    return sum(len(v) for v in load_shown(assets_dir).values())


# ---------------------------------------------------------------------------------------------
# a file of edits to share or keep (PAD-281)
# ---------------------------------------------------------------------------------------------
SHARE_MANIFEST = "pad_scene_edits.json"
SHARE_KIND = "pad-scene-edits"


def _safe_rel(rel):
    """*rel* (``a/b.png``) when it stays inside the folder it names a file in; else None."""
    rel = (rel or "").replace("\\", "/")
    parts = rel.split("/")
    if (not rel or rel.startswith("/") or ":" in parts[0]
            or any(p in ("", ".", "..") for p in parts)):
        return None
    return rel


def export_edits(assets_dir, zip_path, cards=None):
    """Write the edits of *cards* (None: every edited scene) to a zip anyone can load into a
    project of the same card: the ops, and every picture an ``add_picture`` shows.  Returns
    the number of scenes written; raises :class:`SceneEditError` when there is nothing."""
    import zipfile
    edits = load_shown(assets_dir)
    if cards is not None:
        edits = {c: edits[c] for c in cards if edits.get(c)}
    if not edits:
        raise SceneEditError("there are no scene edits to save")
    pictures = sorted({rel for ops in edits.values() for rel, _c in picture_rels(ops)
                       if _safe_rel(rel)})
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        doc = {"format": 1, "kind": SHARE_KIND, "scenes": edits}
        trees = trees_of(assets_dir)
        states = states_to_save(assets_dir, edits, trees)
        if states:
            doc["states"] = states                   # PAD-403
        looks = scene_looks(assets_dir, edits, trees)       # Simon (2026-12-21)
        if looks:
            write_looks(z, assets_dir, looks)
            doc["looks"] = looks
        z.writestr(SHARE_MANIFEST, json.dumps(doc, indent=1, sort_keys=True))
        for rel in pictures:
            src = os.path.join(assets_dir, "images", *rel.split("/"))
            if os.path.isfile(src):
                z.write(src, "images/" + rel)
    return len(edits)


def trees_of(assets_dir):
    """The project's scene trees (``scene_tree.json``: ``{card: preview manifest}``)."""
    try:
        with open(os.path.join(assets_dir, *RELDIR, "scene_tree.json"), "r",
                  encoding="utf-8") as f:
            trees = json.load(f)
    except (OSError, ValueError):
        return {}
    return trees if isinstance(trees, dict) else {}


def read_states(zip_path):
    """``{card: states}`` a file :func:`export_edits` or a full save wrote (PAD-403; ``{}``
    for a file saved before)."""
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            data = json.loads(z.read(SHARE_MANIFEST).decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}
    states = data.get("states") if isinstance(data, dict) else None
    out = {c: s for c, s in states.items() if isinstance(s, dict)} if isinstance(
        states, dict) else {}
    # PAD-1320 (round 3): a file saved before its states kept the pictures' sizes (``pics``)
    # names each picture it replaced as the extract did, its size in the name
    pictures = data.get("pictures") if isinstance(data, dict) else None
    named = {}
    for rel, p in (pictures.items() if isinstance(pictures, dict) else ()):
        m = _SIZED_NAME.search(os.path.basename(str(rel)))
        if not m or not isinstance(p, dict):
            continue
        for got in p.get("drawn") or ():
            if (isinstance(got, (list, tuple)) and len(got) == 2 and got[0] in out
                    and not isinstance(out[got[0]].get("pics"), dict)):
                named.setdefault(got[0], {})[str(got[1])] = [int(m.group(1)), int(m.group(2))]
    for card, pics in named.items():
        out[card] = dict(out[card], pics=pics, pics_named=True)
    return out


#: An extracted scene picture's name: ``radimg_<name>_<w>x<h>_<hash>.png``
_SIZED_NAME = re.compile(r"_(\d+)x(\d+)_[0-9a-f]{6,}\.png$", re.I)


def read_share(zip_path):
    """``{card: [op, ...]}`` of a file :func:`export_edits` wrote; raises
    :class:`SceneEditError` for anything else."""
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            data = json.loads(z.read(SHARE_MANIFEST).decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise SceneEditError("%s is not a file of scene edits saved by PAD"
                             % os.path.basename(zip_path)) from None
    if not isinstance(data, dict):
        data = {}
    scenes = data.get("scenes")
    if data.get("kind") != SHARE_KIND or not isinstance(scenes, dict):
        raise SceneEditError("%s is not a file of scene edits saved by PAD"
                             % os.path.basename(zip_path))
    if data.get("format", 1) > 1:
        raise SceneEditError("%s was saved by a newer PAD: update to load it"
                             % os.path.basename(zip_path))
    return {c: [op for op in v if isinstance(op, dict) and op.get("op")]
            for c, v in scenes.items() if isinstance(v, list) and v}


def card_finder(cards_here):
    """A function naming the card here that a card path of a file stands for, or None: the
    same path here, else the one path here that differs only in the game folder
    (``/godzilla_le/`` and ``/godzilla_pro/`` share a scene the scene id names)."""
    here = set(cards_here)
    by_rest = {}
    for c in here:
        by_rest.setdefault(c.lstrip("/").split("/", 1)[-1], []).append(c)

    def find(card):
        if card in here:
            return card
        same = by_rest.get(card.lstrip("/").split("/", 1)[-1], [])
        return same[0] if len(same) == 1 else None
    return find


def match_cards(scenes, cards_here):
    """``({card here: ops}, [card of the file with no scene here])``, each card matched by
    :func:`card_finder`."""
    if cards_here is None:
        return dict(scenes), []
    find = card_finder(cards_here)
    got, missing = {}, []
    for card, ops in scenes.items():
        mine = find(card)
        if mine is not None:
            got[mine] = ops
        else:
            missing.append(card)
    return got, missing


def import_edits(assets_dir, zip_path, cards_here=None, renamed=None, skip=()):
    """Load a file :func:`export_edits` wrote: each scene in it that this project has
    (*cards_here*, None: take every one) gets the file's edits in place of its own, and the
    pictures they add are copied in (under a new name when one of the same name is already
    here and differs; *renamed*, a dict, is filled with ``{rel in the file: rel here}``).
    A scene here in *skip* (PAD-402: the user kept their own) is left as it is.
    Returns ``({card: [op, ...]} as loaded, [card of the file not here])``."""
    import zipfile
    scenes, missing = match_cards(read_share(zip_path), cards_here)
    scenes = {c: ops for c, ops in scenes.items() if c not in set(skip)}
    renamed = {} if renamed is None else renamed
    with zipfile.ZipFile(zip_path) as z:
        copy_added(assets_dir, z, scenes, renamed)
    if scenes:
        edits = load(assets_dir)
        edits.update(scenes)
        save(assets_dir, edits)
    return scenes, missing


def copy_added(assets_dir, z, scenes, renamed, folder=""):
    """Copy the pictures *scenes* (``{card: ops}``) add out of the open zip *z* (kept there under *folder*) into the
    project and name them in the edits as they are called here; *renamed* is filled."""
    members = set(z.namelist())
    for ops in scenes.values():
        for rel, _c in picture_rels(ops):
            rel = _safe_rel(rel)
            if rel is None or rel in renamed or folder + "images/" + rel not in members:
                continue
            data = z.read(folder + "images/" + rel)
            stem, ext = os.path.splitext(rel)
            new, n = rel, 2
            while True:
                dest = os.path.join(assets_dir, "images", *new.split("/"))
                if not os.path.exists(dest):
                    break
                with open(dest, "rb") as f:
                    if f.read() == data:
                        break
                new, n = "%s_%d%s" % (stem, n, ext), n + 1
            if not os.path.exists(dest):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(data)
                _tidy(dest)  # Simon (2026-12-04): no hidden personal data
            renamed[rel] = new
    for ops in scenes.values():
        for op in ops:
            if op["op"] == "add_picture" and op.get("image") in renamed:
                op["image"] = renamed[op["image"]]
            elif op["op"] == "anim":
                for im in op.get("images") or ():
                    if isinstance(im, dict) and im.get("image") in renamed:
                        im["image"] = renamed[im["image"]]


# ---------------------------------------------------------------------------------------------
# the last Write: edits are kept the moment they are made, so "the last saved state" a user can
# go back to is what the last successful Write (image build or direct SD) put on a card
# ---------------------------------------------------------------------------------------------
def _built_path(assets_dir):
    return os.path.join(assets_dir, *RELDIR, BUILT_FILENAME)


def mark_built(assets_dir):
    """Record the current edits as the ones the last Write built (called when a Write run from
    this project folder succeeds).  A project with no scene edits at all records nothing."""
    assets_dir = project_of(assets_dir)
    edits = load(assets_dir)
    colours = colour_marks(assets_dir)
    path = _built_path(assets_dir)
    if not edits and not colours and not os.path.isfile(path):
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"edits": edits, "colours": colours}, f, indent=1, sort_keys=True)
    # PAD-403: the card built now shows every one of them; a project extracted from it knows so
    try:
        keep_states(assets_dir, states_to_save(assets_dir, edits, trees_of(assets_dir)))
    except Exception:                                # noqa: BLE001 - the Write is done anyway
        pass
    return True


def built_all(assets_dir):
    """Every scene's ops as the last Write built them (``{card: [op]}``), or ``None`` when no
    Write has been recorded."""
    if isinstance(assets_dir, ThemeDir):                # the record is theme 1's
        return None
    try:
        with open(_built_path(assets_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    edits = data.get("edits") if isinstance(data, dict) else None
    return edits if isinstance(edits, dict) else None


def scene_states(assets_dir):
    """``{card: "edited" | "all" | "written"}`` for every scene with edits now or at the last
    Write: *edited* = its edits differ from what the last Write put on the card (not written
    yet), *written* = the last Write put exactly these edits on the card.  A scene as shipped
    both now and then is absent.  *all* is *edited* where the only difference is one font
    color given to its lines that many scenes got alike (PAD-528: the Font bar's Apply to all
    lines of text, as :func:`scene_colour_states` tells the profile on all apart)."""
    if isinstance(assets_dir, ThemeDir):            # PAD-2256: a theme's own scenes are "edited" (no last Write kept)
        from . import scene_variants
        out = scene_states(assets_dir.project)
        for card, src in scene_variants.scene_edits(assets_dir.project, assets_dir.theme).items():
            out.pop(card, None)
            if src["edits"]:
                out[card] = "edited"
        return out
    now = load(assets_dir)
    built = built_all(assets_dir)
    out = {}
    alike = {}
    for card in set(now) | set(built or {}):
        ops = now.get(card) or []
        was = [op for op in ((built or {}).get(card) or ()) if isinstance(op, dict)]
        if built is not None and ops == was:
            if ops:
                out[card] = "written"
        else:
            out[card] = "edited"
            change = _font_colour_change(ops, was)
            if change and len(set(change.values())) == 1:
                alike[card] = next(iter(change.values()))
    if alike:
        counts = {}
        for v in alike.values():
            counts[v] = counts.get(v, 0) + 1
        for card, v in alike.items():
            if counts[v] >= ALL_SCENES_MIN and counts[v] * 2 > len(alike):
                out[card] = "all"
    return out


def _font_colour_change(ops, was):
    """``{node: (pick, brightness) or None}``: the lines whose own font color (PAD-514) *ops*
    change from *was* (``None``: Default, none of its own) when that is all they change, else
    ``None``."""
    from . import text_colour

    def rest(lst):
        return [op for op in lst if op.get("op") != "text_colour"]
    if rest(ops) != rest(was):
        return None
    a, b = text_colour.own_colours(ops), text_colour.own_colours(was)

    def colour(op):
        return None if op is None else (op.get("pick"), op.get("bright"))
    return {n: colour(a.get(n)) for n in set(a) | set(b) if colour(a.get(n)) != colour(b.get(n))}


def scene_dir(card):
    """The scene a card path belongs to, as the Scenes list names it."""
    card = (card or "").replace("\\", "/")
    if "/scene.assets/" in card:
        return card.rsplit("/scene.assets/", 1)[0]
    return card.rsplit("/", 1)[0] or card


def colour_marks(assets_dir, identity=False):
    """``{scene dir: [[rel, profile key]]}``: the pictures and lines of text of each scene the
    next Write bakes a color profile into, each with the profile's numbers (DragonRR, PAD-524:
    a scene whose only change is a line's yellow profile showed as not changed).  A scene
    with none is absent.  *identity*: the ones switched on with No change too, under
    :func:`no_change_key` (PAD-528)."""
    from ...core import colour_profile as cp, staged_changes
    from . import scene_render
    out = {}

    def add(card, rel, prof):
        out.setdefault(scene_dir(card), set()).add((rel, prof.key()))
    try:
        pending = scene_render.pending_pictures(assets_dir, paths=False, identity=identity)
    except Exception:                                    # noqa: BLE001
        pending = {}
    coloured = {rel: v["colour"] for rel, v in pending.items()
                if isinstance(v, dict) and v.get("colour") is not None}
    if coloured:
        for name in ("radium_images.txt", "manifest.txt"):
            try:
                with open(os.path.join(assets_dir, *RELDIR, name), "r", encoding="utf-8",
                          errors="replace") as f:
                    rows = [ln.rstrip("\r\n").split("\t") for ln in f
                            if ln.strip() and not ln.startswith("#")]
            except OSError:
                continue
            for cols in rows:
                rel = cols[0].replace("\\", "/") if len(cols) >= 2 else ""
                if rel in coloured:
                    add(cols[1], "images/" + rel, coloured[rel])
        for card, ops in load(assets_dir).items():
            for rel, _c in picture_rels(ops):
                if rel in coloured:
                    add(card, "images/" + rel, coloured[rel])
    data = staged_changes.peek(assets_dir)
    lines = cp.text_lines_on(assets_dir, data)
    for card, ops in load(assets_dir).items():
        lines.update(cp.text_rel(card, op["id"]) for op in ops
                     if op.get("op") == "add_text" and op.get("color")
                     and op.get("id") is not None)
    if lines:
        resolve = cp.asset_resolver(assets_dir, data, identity=identity)
        for rel in lines:
            prof = resolve("text", rel)
            if prof is not None:
                add(rel.rsplit("#", 1)[0], rel, prof)
    return {d: sorted([list(m) for m in marks]) for d, marks in out.items()}


def built_colours(assets_dir):
    """:func:`colour_marks` as the last Write built them, or ``None`` when no Write has been
    recorded (a Write recorded before PAD-524 kept none: ``{}``)."""
    try:
        with open(_built_path(assets_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    colours = data.get("colours")
    return colours if isinstance(colours, dict) else {}


#: a profile on files in at least this many scenes, and in more than half the scenes with one,
#: is one applied to all (an Apply to all from a file's own profile)
ALL_SCENES_MIN = 3



def no_change_key():
    """:meth:`Profile.key` of No change (every profile that changes nothing has its numbers)."""
    from ...core import colour_profile as cp
    return cp.Profile().key()


def all_profile_keys(assets_dir, marks):
    """The profiles applied to all of a project's files, by :meth:`Profile.key`, from *marks*
    (:func:`colour_marks`): the individual files profile (what All images and All text give
    every file), and one a file's Apply to all gave the rest, seen as reaching more than half
    the scenes with a profile on them (DragonRR, PAD-524: with every file Black and white,
    every scene was orange, and the few he had colored on their own were lost among them)."""
    from ...core import colour_profile as cp
    keys = set()
    # No change too (PAD-528, DragonRR: "NO CHANGE does something"): with every picture Black
    # and white on the card, All images with No change made every dot orange
    keys.add(cp.asset_profile(assets_dir).key())
    scenes = {}
    for d, ms in marks.items():
        for _rel, key in ms:
            scenes.setdefault(key, set()).add(d)
    keys.update(key for key, ds in scenes.items()
                if len(ds) >= ALL_SCENES_MIN and len(ds) * 2 > len(marks))
    return keys


def scene_colour_states(assets_dir):
    """``{scene dir: "edited" | "all" | "written"}`` for every scene with a color profile baked
    into one of its pictures or lines now or at the last Write, as :func:`scene_states` for
    edits: *edited* = not what the last Write baked, *written* = exactly that.  *all* is
    *edited* where every difference is the profile applied to all (:func:`all_profile_keys`):
    a picture or line that has it now, or had it and has no profile now (PAD-524)."""
    full = colour_marks(assets_dir, identity=True)
    none = no_change_key()
    # what the next Write bakes: No change bakes nothing
    now = {d: ms for d, ms in ((d, [m for m in ms if m[1] != none])
                               for d, ms in full.items()) if ms}
    built = built_colours(assets_dir)
    every = all_profile_keys(assets_dir, full)
    out = {}
    for d in set(now) | set(built or {}):
        marks = now.get(d) or []
        if built is not None and marks == (built.get(d) or []):
            if marks:
                out[d] = "written"
            continue
        was = dict((built or {}).get(d) or [])
        # a file the last Write baked a profile into that has No change now is a change, as
        # any other profile is (PAD-528); one that never had one changes nothing
        mine = {rel: key for rel, key in full.get(d) or [] if key != none or rel in was}
        own = any((mine[rel] if rel in mine else was[rel]) not in every
                  for rel in set(mine) | set(was) if mine.get(rel) != was.get(rel))
        out[d] = "edited" if own else "all"
    return out


def built_ops(assets_dir, card):
    """*card*'s ops as the last Write built them, or ``None`` when no Write has been recorded."""
    assets_dir = _whose(assets_dir, card)
    if isinstance(assets_dir, ThemeDir):                # the record is theme 1's
        return None
    try:
        with open(_built_path(assets_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    edits = data.get("edits") if isinstance(data, dict) else None
    if not isinstance(edits, dict):
        return None
    return [op for op in edits.get(card) or () if isinstance(op, dict) and op.get("op")]


def restore_built(assets_dir, card):
    """Put *card*'s edits back to the last Write's; False when there is no recorded Write."""
    assets_dir = _whose(assets_dir, card)
    ops = built_ops(assets_dir, card)
    if ops is None:
        return False
    edits = load(assets_dir)
    edits[card] = copy.deepcopy(ops)
    save(assets_dir, edits)
    return True


def describe(op):
    k = op["op"]
    if k == "move":
        return "moved %+g,%+g" % (op["dx"], op["dy"])
    if k == "scale":
        if "sy" in op and abs(op["sy"] - op["s"]) > 1e-6:
            return "%d x %d %%" % (round(op["s"] * 100), round(op["sy"] * 100))
        return "%d %%" % round(op["s"] * 100)
    if k == "visible":
        return "shown" if op["on"] else "hidden in game"
    if k == "tint":
        return "tinted #%02x%02x%02x" % tuple(int(round(c * 255)) for c in op["mul"][:3])
    if k == "order":
        return "layer %d" % op["index"]
    if k == "add_picture":
        return "added picture %s%s" % (os.path.basename(op["image"]),
                                       " (colors corrected)" if op.get("color") else "")
    if k == "add_text":
        return 'added text "%s"' % op["text"]
    if k == "look":
        if op.get("full_frame"):                # PAD-2440: the Video tab's Full frame tick
            return "clips shown at full frame"
        if set(op) <= {"op", "node", "kf"} and _look_hides(op):
            return "hidden: the saved scene does not have it"
        return "placed as in the saved scene"
    if k == "anim":
        bits = []
        if op.get("follow") is not None:
            bits.append("shows and fades like a game layer")
        else:
            if op.get("fade_in"):
                bits.append("fades in over %d frames" % op["fade_in"])
            if op.get("fade_out") and op.get("end"):
                bits.append("fades out over %d frames" % op["fade_out"])
            if op.get("start") or op.get("end"):
                bits.append("shows frames %s-%s" % (op.get("start") or 1, op.get("end") or "end"))
        if op.get("pulse") is not None:
            bits.append("pulses every %d frames" % int(op.get("period") or 30))
        if op.get("images"):
            bits.append("%d pictures in turn" % (len(op["images"]) + 1))
        return "animated: " + (", ".join(bits) or "no animation")
    if k == "rotate":
        return "turned %+g°" % op["deg"]
    if k == "shadow":
        return "added a drop shadow"
    if k == "parent":
        return "put in another group"
    if k == "remove":
        return "removed"
    if k == "text_rect":
        return "box resized" if op.get("wrap") else "box fitted"
    if k == "text_align":
        return "aligned %s %s" % (VALIGN_NAMES[op["valign"]], ALIGN_NAMES[op["align"]])
    if k in ("line_colour", "line_font"):
        return "colors corrected"
    if k == "text_colour":
        return "colored #%02x%02x%02x" % tuple(int(round(min(1.0, max(0.0, c)) * 255))
                                              for c in op["rgb"][:3])
    if k == "text_font":
        return ", ".join((["font %s" % op["style"]] if op.get("style") else [])
                         + (["%g px" % op["px"]] if op.get("px") else [])) or "font changed"
    if k == "text_spacing":
        return ", ".join("%s spacing %g px" % (f, op.get(f + "_px", op[f]))
                         for f in ("letter", "line") if f in op)
    if k == "text_slant":
        return "slanted %+g°" % round(math.degrees(math.atan(op["t"])), 1)
    if k == "text_stretch":
        return "letters %d %% wide" % round(op["sx"] * 100)
    if k == "text_flow":
        words = {"multiline": ("line breaks kept", "line breaks dropped"),
                 "wrap": ("wraps in its box", "does not wrap"),
                 "fit": ("shrinks to fit its box", "does not shrink to fit")}
        return ", ".join(words[f][0 if op[f] else 1] for f in ("multiline", "wrap", "fit")
                         if f in op)
    return k


def new_id(man, ops=()):
    """A preview id for a node an edit adds: above every id the manifest and *ops* use."""
    used = [FIRST_ADDED_ID - 1]
    for op in ops:
        if op.get("id"):
            used.append(int(op["id"]))
    return max(used) + 2      # +2: the node and its component object


# ---------------------------------------------------------------------------------------------
# an added picture animated (PAD-1278)
# ---------------------------------------------------------------------------------------------
#: the longest loop of its own an animated picture gets, in frames (a pulse and a flipbook
#: of lengths with no small common multiple loop on the flipbook's length instead)
ANIM_MAX_LOOP = 3600


def picture_rels(ops):
    """``[(rel, color), ...]``: every PNG the edits *ops* draw from ``images/`` (an added
    picture's, and the more pictures an ``anim`` shows in turn, under the picture's own
    ``color`` choice)."""
    colour = {}
    out = []
    for op in ops or ():
        if not isinstance(op, dict):
            continue
        if op.get("op") == "add_picture" and op.get("image"):
            colour[op.get("id")] = op.get("color")
            out.append((op["image"], op.get("color")))
        elif op.get("op") == "anim":
            for im in op.get("images") or ():
                if isinstance(im, dict) and im.get("image"):
                    out.append((im["image"], colour.get(op.get("node"))))
    return out


def _anim_timing(op, follow, kf0, col0):
    """``(keyframes, colours)`` of an animated picture on its group's timeline, as plain
    lists.  *follow* is ``(keyframes, colours)`` of the node it follows (as the card had them,
    before any edit) or None; *kf0* / *col0* are its own before the anim."""
    mul0 = [float(v) for v in (col0[0][1] if col0 else (1.0, 1.0, 1.0, 1.0))]
    add0 = [float(v) for v in (col0[0][2] if col0 else (0.0, 0.0, 0.0, 0.0))]
    if kf0 and all(not v for _f, v in kf0):
        kf = [[int(f), int(v)] for f, v in kf0]           # hidden by the user: stays hidden
    else:
        kf = None

    def key(f, a):
        return [int(f), mul0[:3] + [round(mul0[3] * max(0.0, min(1.0, a)), 5)], list(add0)]

    if op.get("track"):
        # PAD-1278: what the game draws of the layer it follows, frame by frame (its groups'
        # timelines in it: a line of text fades as the sprite holding it does)
        tr = [(int(f), int(v), float(a)) for f, v, a in op["track"]]
        if kf is None:
            kf = [[f, v] for f, v, _a in tr] or [[1, 1]]
        return kf, [key(f, a) for f, _v, a in tr]
    if follow is not None:
        fkf, fcol = follow
        if kf is None:
            kf = [[int(f), int(v)] for f, v in fkf] or [[1, 1]]
        # only its ALPHA: a red line's red is not the picture's
        col = [key(f, float(m[3])) for f, m, _a in fcol]
        return kf, (col or [list(c) for c in col0])
    start = max(1, int(op.get("start") or 1))
    end = int(op["end"]) if op.get("end") else None
    if end is not None and end < start:
        end = None
    if kf is None:
        kf = [[start, 1]] + ([[end + 1, 0]] if end is not None else [])
    fi = max(0, int(op.get("fade_in") or 0))
    fo = max(0, int(op.get("fade_out") or 0)) if end is not None else 0
    alpha = {}
    if fi:
        for i in range(fi + 1):
            alpha[start + i] = i / float(fi)
    if fo:
        for i in range(fo + 1):
            f = end - fo + i
            if f >= start:
                alpha[f] = min(alpha.get(f, 1.0), 1.0 - i / float(fo))
    if not alpha:
        return kf, [list(c) for c in col0]
    if start not in alpha:
        alpha[start] = 1.0
    return kf, [key(f, alpha[f]) for f in sorted(alpha)]


def follow_track(man, node, frames=None):
    """``[[frame, visible, alpha], ...]`` (a key where either changes): how the layer *node*
    of manifest *man* shows on the glass over the scene, PLAYING (its groups' timelines and
    fades in it), for an ``anim`` that follows it.  None when it never shows."""
    from . import scene_eval
    frames = int(frames or man["root"].get("frames") or 1)
    out, last, seen = [], None, False
    settled = {}
    for f in range(1, frames + 1):
        alphas = [d["mul"][3] for d in scene_eval.draw_list(man, f, play=True,
                                                             _settled=settled)
                  if d["node"] == node]
        now = (1, round(max(alphas), 3)) if alphas else (0, 0.0)
        seen = seen or bool(alphas)
        if now != last:
            out.append([f, now[0], now[1]])
            last = now
    return out if seen else None


def anim_loop(op):
    """The loop of its own an ``anim`` op gives its picture, or None:
    ``{"frames": L, "every": e, "count": n, "alpha": [per frame] | None, "images": [...]}``.
    Frame *f* (1..L) of it shows picture ``((f - 1) // e) % n`` (0: the picture's own, then
    *images*) at ``alpha[f - 1]`` of its alpha.  A pulse starts bright."""
    imgs = [im for im in (op.get("images") or ()) if isinstance(im, dict) and im.get("image")]
    pulse = op.get("pulse")
    if not imgs and pulse is None:
        return None
    n = len(imgs) + 1
    every = max(1, int(op.get("every") or 1)) if imgs else 0
    period = max(2, int(op.get("period") or 30)) if pulse is not None else 0
    flip = every * n
    if imgs and period:
        both = flip * period // math.gcd(flip, period)
        frames = both if both <= ANIM_MAX_LOOP else flip
    else:
        frames = flip if imgs else period
    frames = max(1, min(ANIM_MAX_LOOP, frames))
    alpha = None
    if pulse is not None:
        lo = max(0.0, min(1.0, float(pulse)))
        alpha = [round(lo + (1.0 - lo) * (0.5 + 0.5 * math.cos(2 * math.pi * (f % period)
                                                               / period)), 4)
                 for f in range(frames)]
    return {"frames": frames, "every": every or frames, "count": n, "alpha": alpha,
            "images": [{"image": im["image"], "w": int(im.get("w") or 0),
                        "h": int(im.get("h") or 0)} for im in imgs]}


def _loop_children(loop):
    """Per picture of a loop: ``(keyframes, colours)`` on the loop's own timeline (frame 1 =
    the loop's first), so a nested Sprite plays it."""
    frames, every, n = loop["frames"], loop["every"], loop["count"]
    out = []
    for i in range(n):
        kf, last = [], None
        for s in range(1, frames + 1, every):
            v = 1 if ((s - 1) // every) % n == i else 0
            if v != last:
                kf.append([s, v])
                last = v
        if kf and kf[0][0] != 1:
            kf.insert(0, [1, 0])
        col = ([[f + 1, [1.0, 1.0, 1.0, a], [0.0, 0.0, 0.0, 0.0]]
                for f, a in enumerate(loop["alpha"])] if loop["alpha"] else [])
        out.append((kf, col))
    return out


# ---------------------------------------------------------------------------------------------
# the affine arithmetic (a, b, c, d, tx, ty) shared by both sides
# ---------------------------------------------------------------------------------------------
def _moved(m6, dx, dy):
    a, b, c, d, tx, ty = m6
    return (a, b, c, d, tx + dx, ty + dy)


def _scaled(m6, s, px, py, sy=None):
    """Scale the node's content by *s* (width) and *sy* (height, default *s*) about its local
    point (px, py): the point stays where it was on the glass."""
    a, b, c, d, tx, ty = m6
    sy = s if sy is None else sy
    kx, ky = 1.0 - s, 1.0 - sy
    return (a * s, b * s, c * sy, d * sy,
            tx + kx * a * px + ky * c * py, ty + kx * b * px + ky * d * py)


def _rotated(m6, deg, px, py):
    """Turn the node's content *deg* degrees clockwise on the screen (y points down) about its
    local point (px, py): the point stays where it was on the glass."""
    a, b, c, d, tx, ty = m6
    r = math.radians(deg)
    cs, sn = math.cos(r), math.sin(r)
    rx, ry = cs * px - sn * py, sn * px + cs * py
    return (a * cs + c * sn, b * cs + d * sn, -a * sn + c * cs, -b * sn + d * cs,
            tx + a * (px - rx) + c * (py - ry), ty + b * (px - rx) + d * (py - ry))


def _composed(p, m):
    """Affine *p* applied after *m* (both a, b, c, d, tx, ty)."""
    a, b, c, d, tx, ty = p
    a2, b2, c2, d2, tx2, ty2 = m
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2,
            a * tx2 + c * ty2 + tx, b * tx2 + d * ty2 + ty)


def _tint_steps(steps):
    """A colour track to multiply: the node's own steps, or one neutral step at frame 1."""
    steps = [(f, list(m), list(a)) for f, m, a in steps or ()]
    return steps or [(1, [1.0, 1.0, 1.0, 1.0], [0.0, 0.0, 0.0, 0.0])]


def _m6_of16(m):
    return (m[0], m[1], m[4], m[5], m[12], m[13])


def _rect4(rect):
    return [float(v) for v in (list(rect or (0, 0, 0, 0)) + [0, 0, 0, 0])[:4]]


def _boxed_rect(rect, s, px, py):
    """A Text's rect for words *s* times their size whose box stays put on the glass: its
    node scaled by *s* about (px, py) (the first Text's top-left corner), the rect shrunk by
    1/*s* about the same point."""
    L, T, R, B = _rect4(rect)
    return [round(px + (L - px) / s, 3), round(py + (T - py) / s, 3),
            round(px + (R - px) / s, 3), round(py + (B - py) / s, 3)]


def _text_shape(op, rect):
    """``(affine -> affine, rect -> rect or None)``: what a ``text_font`` / ``text_stretch`` /
    ``text_slant`` edit does to every node drawing a Text whose (first) rect is *rect*, and to
    each of its Texts' rects, so the box stays where it is on the glass; None when it changes
    neither."""
    L, T, _R, B = _rect4(rect)
    k = op["op"]
    if k == "text_slant":
        t, py = float(op["t"]), float(op.get("py", (T + B) / 2.0))
        if abs(t) < 1e-9:
            return None
        # x -= t * (y - py) in the node's own units: the line at py stays put, the tops of
        # the letters lean right (y points down)
        shear = (1.0, 0.0, -t, 1.0, t * py, 0.0)
        return (lambda m: _composed(m, shear)), None
    if k == "text_stretch":
        sx = float(op["sx"])
        if sx <= 0:
            raise ValueError("a width of %g" % sx)
        if abs(sx - 1.0) < 1e-9:
            return None
        return ((lambda m: _scaled(m, sx, L, T, 1.0)),
                lambda r: [round(L + (v - L) / sx, 3) if i in (0, 2) else round(v, 3)
                           for i, v in enumerate(_rect4(r))])
    s = float(op.get("s") or 1.0)
    if s <= 0:
        raise ValueError("a size of %g" % s)
    if abs(s - 1.0) < 1e-9:
        return None
    return (lambda m: _scaled(m, s, L, T)), (lambda r: _boxed_rect(r, s, L, T))


def font_table(man):
    """``{font size id: {font, font_px, ascent, line, variant, face}}``: the font sizes scene
    manifest *man* carries (PAD-452), each named the way a line of text in it is drawn
    (``font``: :mod:`fontrender`'s key, ``variant``: its style, "" for the font's plain sizes).
    A manifest written before the table has the sizes its lines of text are drawn in."""
    out = {}
    for k, f in (man.get("fonts") or {}).items():
        try:
            out[int(k)] = dict(f)
        except (TypeError, ValueError):
            continue
    for o in man["objects"].values():
        if not o or o.get("kind") != "Text" or o.get("font_id") is None:
            continue
        sid = int(o["font_id"])
        if sid not in out:
            out[sid] = {"font": o.get("font") or "", "font_px": o.get("font_px") or 0,
                        "ascent": o.get("ascent") or 0, "line": o.get("line") or 0,
                        "variant": (o.get("font_name") or "") if o.get("styled") else "",
                        "face": ""}
    return out


def _m16_with(m, m6):
    m = list(m)
    m[0], m[1], m[4], m[5], m[12], m[13] = m6
    return m


# ---------------------------------------------------------------------------------------------
# applying to the PREVIEW manifest (scene_eval)
# ---------------------------------------------------------------------------------------------
def _man_index(man):
    """``{node id: (node dict, the kids list holding it)}`` over the whole manifest."""
    out = {}

    def run(kids):
        for n in kids:
            out[n["id"]] = (n, kids)
            for _s, oid in n["comps"]:
                o = man["objects"].get(str(oid)) or {}
                if o.get("kids") is not None and not o.get("_seen"):
                    o["_seen"] = True
                    run(o["kids"])

    run(man["root"]["kids"])
    for o in man["objects"].values():
        o.pop("_seen", None)
    return out


def _man_kids_of(man, index, parent):
    if parent is None:
        return man["root"]["kids"]
    got = index.get(parent)
    if got is None:
        return None
    for _s, oid in got[0]["comps"]:
        o = man["objects"].get(str(oid)) or {}
        if o.get("kind") in ("Sprite", "StreamingFlipbook"):
            return o["kids"]
    return None


def apply_manifest(man, ops):
    """A copy of manifest *man* with *ops* applied; ``(manifest, [skipped op notes])``."""
    man0 = man
    man = copy.deepcopy(man)
    notes = []
    stock = None                     # PAD-1278: every node's timeline before the edits
    for op in ops or ():
        index = _man_index(man)
        k = op.get("op")
        try:
            if k in ("move", "scale", "visible", "order", "remove", "tint", "rotate", "shadow",
                     "text_rect", "text_align", "parent", "line_colour", "line_font",
                     "text_font", "text_spacing", "text_flow", "text_slant", "text_stretch",
                     "look"):
                got = index.get(op["node"])
                if got is None:
                    notes.append("%s: node %s is not in this scene" % (k, op["node"]))
                    continue
                n, sibs = got
                if k == "look":
                    _man_look(n, op)
                elif k in TEXT_OPS:
                    texts = [(str(oid), man["objects"].get(str(oid)) or {})
                             for _s, oid in n["comps"]]
                    texts = [(oid, o) for oid, o in texts if o.get("kind") == "Text"]
                    if not texts:
                        notes.append("%s: node %s draws no text" % (k, op["node"]))
                        continue
                    _man_text_op(man, index, op, texts, notes)
                elif k == "tint":
                    n["col"] = [[f, [m[i] * op["mul"][i] for i in range(4)], a]
                                for f, m, a in _tint_steps(n["col"])]
                elif k == "move":
                    n["tr"] = [[f, list(_moved(m, op["dx"], op["dy"]))] for f, m in n["tr"]] or \
                        [[1, [1, 0, 0, 1, op["dx"], op["dy"]]]]
                elif k == "scale":
                    base = n["tr"] or [[1, [1, 0, 0, 1, 0, 0]]]
                    n["tr"] = [[f, list(_scaled(m, op["s"], op.get("px", 0), op.get("py", 0),
                                                op.get("sy")))]
                               for f, m in base]
                elif k == "rotate":
                    base = n["tr"] or [[1, [1, 0, 0, 1, 0, 0]]]
                    n["tr"] = [[f, list(_rotated(m, op["deg"], op.get("px", 0),
                                                 op.get("py", 0)))]
                               for f, m in base]
                elif k == "shadow":
                    base = n["tr"] or [[1, [1, 0, 0, 1, 0, 0]]]
                    sh = {"id": int(op["id"]), "name": n["name"] + "_Shadow",
                          "kf": copy.deepcopy(n["kf"]),
                          "col": [[f, [m[i] * op["mul"][i] for i in range(4)], a]
                                  for f, m, a in _tint_steps(n["col"])],
                          "tr": [[f, list(_moved(m, op["dx"], op["dy"]))] for f, m in base],
                          "comps": copy.deepcopy(n["comps"]), "added": True}
                    sibs.insert(sibs.index(n), sh)
                elif k == "visible":
                    if not op["on"]:
                        n.setdefault("_kf", n["kf"])
                        n["kf"] = [[1, 0]]
                    elif "_kf" in n:
                        n["kf"] = n.pop("_kf")
                    elif n["kf"] and all(not v for _f, v in n["kf"]):
                        n["kf"] = [[1, 1]]        # hidden on the card it came from (PAD-535)
                elif k == "order":
                    sibs.remove(n)
                    sibs.insert(max(0, min(len(sibs), int(op["index"]))), n)
                elif k == "parent":
                    kids = _man_kids_of(man, index, op.get("parent"))
                    if kids is None or not n.get("added"):
                        notes.append("parent: node %s cannot go into %s"
                                     % (op["node"], op.get("parent")))
                        continue
                    m = tuple(op["m"])
                    n["tr"] = [[f, list(_composed(m, t))] for f, t in n["tr"]] or [[1, list(m)]]
                    sibs.remove(n)
                    kids.insert(max(0, min(len(kids), int(op["index"]))), n)
                elif k == "remove":
                    sibs.remove(n)
                elif k == "text_rect":
                    texts = [o for o in (man["objects"].get(str(oid)) or {}
                                         for _s, oid in n["comps"]) if o.get("kind") == "Text"]
                    if not texts:
                        notes.append("text_rect: node %s draws no text" % op["node"])
                    for o in texts:
                        o["rect"] = [float(v) for v in op["rect"]]
                        if op.get("wrap"):
                            # Multiline and WordWrap: the words re-flow in the box on the
                            # machine too (PAD-412: the first byte alone keeps the breaks)
                            o["flags"] = [1, 1]
                elif k == "text_align":
                    texts = [o for o in (man["objects"].get(str(oid)) or {}
                                         for _s, oid in n["comps"]) if o.get("kind") == "Text"]
                    if not texts:
                        notes.append("text_align: node %s draws no text" % op["node"])
                    for o in texts:
                        o["align"] = int(op["align"])
                        if not o.get("game_layout"):
                            # (one the game lays out stays in the middle: PAD-433)
                            o["valign"] = int(op["valign"])
                elif k == "line_colour":
                    if "col" in op:
                        n["col"] = [[int(f), [float(v) for v in m], [float(v) for v in a]]
                                    for f, m, a in op["col"]]
                    if "rgb" in op:
                        for o in (man["objects"].get(str(oid)) or {}
                                  for _s, oid in n["comps"]):
                            if o.get("kind") == "Text":
                                rgba = list(o.get("rgba") or (1.0, 1.0, 1.0, 1.0))
                                o["rgba"] = [float(v) for v in op["rgb"][:3]] + [rgba[3]]
                                # a Text tab recolour is in it already (PAD-438)
                                o["profiled"] = True
                elif k == "line_font":
                    # PAD-451: its letters drawn as its own copy of the font has them
                    for o in (man["objects"].get(str(oid)) or {} for _s, oid in n["comps"]):
                        if o.get("kind") == "Text":
                            if op.get("off"):
                                o.pop("art", None)
                            else:
                                o["art"] = {"profile": op["profile"], "mul": op.get("mul")}
            elif k == "anim":
                got = index.get(op["node"])
                if got is None or not got[0].get("added"):
                    notes.append("anim: node %s is not a picture added in this scene"
                                 % op["node"])
                    continue
                n = got[0]
                pic = [(st, oid) for st, oid in n["comps"]
                       if (man["objects"].get(str(oid)) or {}).get("kind") == "Bitmap"]
                if not pic:
                    notes.append("anim: node %s is not a picture" % op["node"])
                    continue
                if stock is None:
                    stock = {i: (copy.deepcopy(m["kf"]), copy.deepcopy(m["col"]))
                             for i, (m, _s) in _man_index(copy.deepcopy(man0)).items()}
                n.setdefault("_anim0", (copy.deepcopy(n["kf"]), copy.deepcopy(n["col"])))
                fol = op.get("follow")
                follow = stock.get(int(fol)) if fol not in (None, "") else None
                if fol not in (None, "") and follow is None:
                    notes.append("anim: the layer to follow (%s) is not in this scene" % fol)
                n["kf"], n["col"] = _anim_timing(op, follow, *n["_anim0"])
                loop = anim_loop(op)
                if loop is None:
                    n.pop("loop", None)
                else:
                    first = man["objects"].get(str(pic[0][1])) or {}
                    loop["images"].insert(0, {"image": first.get("image"),
                                              "w": first.get("w"), "h": first.get("h")})
                    n["loop"] = loop
            elif k in ("add_picture", "add_text"):
                kids = _man_kids_of(man, index, op.get("parent"))
                if kids is None:
                    notes.append("%s: parent %s is not a group in this scene"
                                 % (k, op.get("parent")))
                    continue
                oid = int(op["id"]) + 1
                if k == "add_picture":
                    obj = {"kind": "Bitmap", "w": op["w"], "h": op["h"], "tex": None,
                           "image": op["image"]}
                else:
                    like = index.get(op["like"])
                    src = None
                    if like:
                        for _s, lo in like[0]["comps"]:
                            cand = man["objects"].get(str(lo)) or {}
                            if cand.get("kind") == "Text":
                                src = cand
                    if src is None:
                        notes.append("add_text: the text to copy (%s) is not in this scene"
                                     % op["like"])
                        continue
                    obj = dict(copy.deepcopy(src), text=op["text"])
                    if op.get("rgba"):
                        obj["rgba"] = list(op["rgba"])
                    if op.get("flags"):
                        obj["flags"] = list(op["flags"])
                man["objects"][str(oid)] = obj
                node = {"id": int(op["id"]), "name": op["name"], "kf": [[1, 1]], "col": [],
                        "tr": [[1, [1, 0, 0, 1, op["x"], op["y"]]]], "comps": [[1, oid]],
                        "added": True}
                _man_look(node, op)
                kids.insert(max(0, min(len(kids), int(op.get("index", len(kids))))), node)
            elif k == "text_colour":
                pass        # PAD-514: drawn by text_colour.line_ops, as the profile's are
            else:
                notes.append("unknown edit %r" % k)
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as e:
            notes.append("%s: %s" % (k, e))
    return man, notes


def _man_text_op(man, index, op, texts, notes):
    """A :data:`TEXT_OPS` edit on the manifest's Texts *texts* (``[(object id, object)]``) of
    ``op["node"]``."""
    k = op["op"]
    if k == "text_spacing":
        for _oid, o in texts:
            sp = list(o.get("spacing") or (0.0, 0.0)) + [0.0, 0.0]
            o["spacing"] = [float(op.get("line", sp[0])), float(op.get("letter", sp[1]))]
        return
    if k == "text_flow":
        for _oid, o in texts:
            flags = list(o.get("flags") or (0, 0)) + [0, 0]
            o["flags"] = [int(bool(op.get("multiline", flags[0]))),
                          int(bool(op.get("wrap", flags[1])))]
            if "fit" in op and not o.get("game_layout"):
                # (one the game lays out itself always shrinks to fit: PAD-433)
                o["fit"] = int(bool(op["fit"]))
        return
    shape = _text_shape(op, texts[0][1].get("rect"))
    sid = op.get("font") if k == "text_font" else None
    f = None
    if sid is not None:
        f = font_table(man).get(int(sid))
        if f is None:
            notes.append("text_font: font %s is not in this scene" % sid)
            return
    for _oid, o in texts:
        if f is not None:
            o.update(font_id=int(sid), font=f.get("font") or "", font_px=f.get("font_px") or 0,
                     ascent=f.get("ascent") or 0, line=f.get("line") or 0,
                     styled=bool(f.get("variant")), font_name=f.get("variant") or "")
    if shape is None:
        return
    node_m, rect_of = shape
    if rect_of is not None:
        for _oid, o in texts:
            o["rect"] = rect_of(o.get("rect"))
    # every node drawing these Texts (an outline and fill pair, a drop shadow) changes with
    # them, about the same point, so they stay together
    oids = {oid for oid, _o in texts}
    for n2, _sibs in index.values():
        if any(str(c) in oids for _st, c in n2["comps"]):
            base = n2["tr"] or [[1, [1, 0, 0, 1, 0, 0]]]
            n2["tr"] = [[fr, list(node_m(m))] for fr, m in base]


# ---------------------------------------------------------------------------------------------
# applying to the CARD's scene (scene_tree), for the Write
# ---------------------------------------------------------------------------------------------
def _tree_index(scene):
    out = {}
    seen = set()

    def run(kids):
        for n in kids:
            out[n.id] = (n, kids)
            for c in n.components:
                if c.obj.kind in ("Sprite", "StreamingFlipbook") and c.obj.id not in seen:
                    seen.add(c.obj.id)
                    run(c.obj.body["kids"])

    run(scene.root["kids"])
    return out


def _tree_kids_of(index, fresh, parent, scene):
    """The kids list of group *parent* (a preview id; None = the root) on the card's scene."""
    if parent is None:
        return scene.root["kids"]
    got = index.get(fresh.get(parent, parent))
    if got is not None:
        for c in got[0].components:
            if c.obj.kind in ("Sprite", "StreamingFlipbook"):
                return c.obj.body["kids"]
    return None


def _max_id(scene):
    ids = [0]
    for n, _p, _d in scene.walk(library=True):
        ids.append(n.id)
    ids += list(scene.objects) + list(scene.textures) + list(scene.clips)
    ids += list(scene.assets) + list(scene.markers)
    return max(ids)


def _texture_from_png(path, premultiply=True, colour=None):
    """``(w, h, fmt, BC3 blob)`` of the PNG at *path*, padded to the block grid, premultiplied
    as the card's own art is.  (The display-wide color profile reaches it on the machine
    through the game's drawing shaders, PAD-305, like everything else it draws; *colour*, the
    chosen-files profile, is baked in here when the picture is switched on, PAD-312.)"""
    import numpy as np
    from PIL import Image
    from . import dds as _dds
    img = Image.open(path).convert("RGBA")
    if colour is not None:
        img = colour.apply_image(img)
    w, h = img.size
    pw, ph = (w + 3) // 4 * 4, (h + 3) // 4 * 4
    arr = np.zeros((ph, pw, 4), np.uint8)
    arr[:h, :w] = np.asarray(img)
    if premultiply:
        a = arr[..., 3:4].astype(np.float32) / 255.0
        arr[..., :3] = (arr[..., :3].astype(np.float32) * a + 0.5).astype(np.uint8)
    return w, h, 5, _dds.encode_bc3(arr)


def _class(scene, name):
    cid = scene.class_id(name)
    if cid is None:
        cid = max(list(scene.classes) + [0]) + 1
        scene.classes[cid] = name
    return cid


def _symbol_of(scene, kind):
    """A symbol key this scene's own objects of *kind* use (a new object copies it, as
    :mod:`scene_write` does)."""
    for o in scene.objects.values():
        if o.kind == kind and isinstance(o.body, dict) and "sym" in o.body:
            return o.body["sym"]
    return None


def apply_scene(scene, ops, assets_dir=None, names=None):
    """Apply *ops* to the :class:`scene_tree.Scene` *scene* in place.  *names*
    ``{node id: name}`` (from the manifest the edits were made on) guards against a card whose
    node of that id is a different node.  Returns ``(applied, [notes])``."""
    from . import scene_tree as T
    notes = []
    applied = 0
    names = names or {}
    fresh = {}                               # preview id of an added node -> id on this card
    nxt = [_max_id(scene) + 1]
    made = {}                                # PAD-451: the font copies made, by size and look
    if any(op.get("op") == "line_font" for op in ops or ()):
        from . import font_copy
        try:
            nxt[0] = max(nxt[0], font_copy.max_id(scene) + 1)
        except font_copy.FontCopyError as e:
            notes.append("line_font: the scene's fonts do not walk (%s); its lines keep the "
                         "game's own font" % e)
            ops = [op for op in ops if op.get("op") != "line_font"]

    def alloc():
        v = nxt[0]
        nxt[0] += 1
        return v

    anim0 = {}                               # PAD-1278: an animated picture as it was added
    stock_tl = {}                            # ... and every node's timeline before the edits
    if any(op.get("op") == "anim" for op in ops or ()):
        stock_tl = {i: (list(m.keyframes), list(m.colors), m.name)
                    for i, (m, _s) in _tree_index(scene).items()}

    for op in ops or ():
        k = op.get("op")
        index = _tree_index(scene)
        try:
            if k in ("move", "scale", "visible", "order", "remove", "tint", "rotate", "shadow",
                     "text_rect", "text_align", "parent", "line_colour", "line_font",
                     "text_font", "text_spacing", "text_flow", "text_slant", "text_stretch",
                     "look"):
                nid = fresh.get(op["node"], op["node"])
                got = index.get(nid)
                want = names.get(op["node"])
                if got is None or (want is not None and got[0].name != want):
                    notes.append("%s: node %s (%s) is not on this card's scene; left alone"
                                 % (k, op["node"], want or "?"))
                    continue
                n, sibs = got
                if k == "look":
                    _tree_look(n, op)
                elif k in TEXT_OPS:
                    texts = [c.obj for c in n.components if c.obj.kind == "Text"]
                    if not texts:
                        notes.append("%s: node %s draws no text; left alone" % (k, op["node"]))
                        continue
                    if not _tree_text_op(scene, index, op, texts, notes):
                        continue
                elif k == "tint":
                    n.colors = [(f, [m[i] * op["mul"][i] for i in range(4)], list(a))
                                for f, m, a in _tint_steps(n.colors)]
                elif k == "move":
                    if not n.tracks:
                        n.tracks = [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
                    n.tracks = [(f, _m16_with(m, _moved(_m6_of16(m), op["dx"], op["dy"])))
                                for f, m in n.tracks]
                elif k == "scale":
                    if not n.tracks:
                        n.tracks = [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
                    n.tracks = [(f, _m16_with(m, _scaled(_m6_of16(m), op["s"],
                                                         op.get("px", 0), op.get("py", 0),
                                                         op.get("sy"))))
                                for f, m in n.tracks]
                elif k == "rotate":
                    if not n.tracks:
                        n.tracks = [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
                    n.tracks = [(f, _m16_with(m, _rotated(_m6_of16(m), op["deg"],
                                                          op.get("px", 0), op.get("py", 0))))
                                for f, m in n.tracks]
                elif k == "shadow":
                    base = n.tracks or [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
                    sh = T.Node(alloc(), n.name + "_Shadow", n.flag, list(n.keyframes),
                                [(f, [m[i] * op["mul"][i] for i in range(4)], list(a))
                                 for f, m, a in _tint_steps(n.colors)],
                                [(f, _m16_with(m, _moved(_m6_of16(m), op["dx"], op["dy"])))
                                 for f, m in base],
                                # the same Text object: the game draws its outline and fill
                                # pairs from one Text the same way
                                [T.Component(c.start, c.cls, c.obj) for c in n.components])
                    fresh[int(op["id"])] = sh.id
                    sibs.insert(sibs.index(n), sh)
                elif k == "visible":
                    if not op["on"]:
                        n.keyframes = [(1, 0)]
                    elif n.keyframes and all(not v for _f, v in n.keyframes):
                        # an earlier Write hid it on this card (PAD-535): shown again, as
                        # every layer the game draws whenever its group is
                        n.keyframes = [(1, 1)]
                elif k == "order":
                    sibs.remove(n)
                    sibs.insert(max(0, min(len(sibs), int(op["index"]))), n)
                elif k == "parent":
                    kids = _tree_kids_of(index, fresh, op.get("parent"), scene)
                    if op["node"] not in fresh or kids is None:
                        notes.append("parent: node %s cannot go into the group %s on this "
                                     "card's scene; left where it was"
                                     % (op["node"], op.get("parent")))
                        continue
                    m = tuple(op["m"])
                    base = n.tracks or [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
                    n.tracks = [(f, _m16_with(t, _composed(m, _m6_of16(t)))) for f, t in base]
                    sibs.remove(n)
                    kids.insert(max(0, min(len(kids), int(op["index"]))), n)
                elif k == "remove":
                    if op["node"] not in fresh:
                        notes.append("remove: only an added node can be removed (%s is the "
                                     "game's; it is hidden instead)" % op["node"])
                        n.keyframes = [(1, 0)]
                    else:
                        sibs.remove(n)
                elif k == "text_rect":
                    texts = [c.obj for c in n.components if c.obj.kind == "Text"]
                    if not texts:
                        notes.append("text_rect: node %s draws no text; left alone" % op["node"])
                        continue
                    for o in texts:
                        o.body["rect"] = tuple(float(v) for v in op["rect"])
                        if op.get("wrap"):
                            # Multiline + WordWrap: the words re-flow at the rect's width
                            # (PAD-412, emulator: the first byte alone only keeps the breaks)
                            o.body["flags"] = (1, 1)
                elif k == "text_align":
                    texts = [c.obj for c in n.components if c.obj.kind == "Text"]
                    if not texts:
                        notes.append("text_align: node %s draws no text; left alone" % op["node"])
                        continue
                    for o in texts:
                        # the alignment word, and VerticalAlignment: the record's last u32
                        # (PAD-412, emulator: 0 top, 1 middle, 2 bottom of the rect)
                        o.body["align"] = int(op["align"])
                        o.body["tail"] = (tuple(o.body.get("tail") or (0, 0))[0],
                                          int(op["valign"]))
                elif k == "line_colour":
                    if "col" in op:
                        n.colors = [(int(f), [float(v) for v in m], [float(v) for v in a])
                                    for f, m, a in op["col"]]
                    if "rgb" in op:
                        texts = [c.obj for c in n.components if c.obj.kind == "Text"]
                        if not texts:
                            notes.append("line_colour: node %s draws no text; left alone"
                                         % op["node"])
                            continue
                        for o in texts:
                            rgba = list(o.body.get("rgba") or (1.0, 1.0, 1.0, 1.0))
                            o.body["rgba"] = [float(v) for v in op["rgb"][:3]] + [rgba[3]]
                elif k == "line_font":
                    from . import font_copy
                    texts = [c.obj for c in n.components if c.obj.kind == "Text"]
                    note = (font_copy.give(scene, texts, op, assets_dir, alloc, made) if texts
                            else "line_font: node %s draws no text" % op["node"])
                    if note:
                        notes.append(note)
                        continue
                applied += 1
            elif k == "anim":
                nid = fresh.get(op["node"])
                got = index.get(nid) if nid is not None else None
                if got is None:
                    notes.append("anim: the added picture %s is not on this card's scene; "
                                 "left alone" % op["node"])
                    continue
                n = got[0]
                if nid not in anim0:
                    bmp = [c for c in n.components if c.obj.kind == "Bitmap"]
                    if not bmp:
                        notes.append("anim: node %s is not a picture; left alone" % op["node"])
                        continue
                    anim0[nid] = (list(n.keyframes), list(n.colors), bmp[0])
                kf0, col0, bmp = anim0[nid]
                fol = op.get("follow")
                follow = None
                if fol not in (None, ""):
                    follow = stock_tl.get(int(fol))
                    want = names.get(int(fol))
                    if follow is None or (want is not None and follow[2] != want):
                        notes.append("anim: the layer to follow (%s) is not on this card's "
                                     "scene; the picture shows all the time" % (want or fol))
                        follow = None
                    else:
                        follow = follow[:2]
                kf, col = _anim_timing(op, follow, kf0, col0)
                n.keyframes = [(int(f), int(v)) for f, v in kf]
                n.colors = [(int(f), [float(v) for v in m], [float(v) for v in a])
                            for f, m, a in col]
                loop = anim_loop(op)
                if loop is None:
                    n.components = [bmp]
                else:
                    src = next((o for o in ops if o.get("op") == "add_picture"
                                and o.get("id") == op["node"]), {})
                    from ...core import colour_profile
                    pics = [bmp.obj]
                    for im in loop["images"]:
                        w, h, fmt, blob = _texture_from_png(
                            os.path.join(assets_dir, "images", *im["image"].split("/")),
                            colour=colour_profile.added_picture_colour(
                                assets_dir, {"image": im["image"], "color": src.get("color")}))
                        tid = alloc()
                        scene.textures[tid] = dict(w=w, h=h, fmt=fmt, name="", blob=blob,
                                                   data_off=None)
                        pics.append(T.Obj(alloc(), "Bitmap",
                                          dict(sym=bmp.obj.body["sym"], name="", w=w, h=h,
                                               tex=tid)))
                    kids = []
                    for i, (ckf, ccol) in enumerate(_loop_children(loop)):
                        kids.append(T.Node(
                            alloc(), "%s_%d" % (n.name, i + 1), 1,
                            [(int(f), int(v)) for f, v in ckf],
                            [(int(f), list(m), list(a)) for f, m, a in ccol],
                            [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])],
                            [T.Component(1, bmp.cls, pics[i])]))
                    sym = _symbol_of(scene, "Sprite")
                    if sym is None:
                        sym = scene.root.get("sym", 0)
                    spr = T.Obj(alloc(), "Sprite", dict(sym=sym, name="",
                                                        frames=loop["frames"], kids=kids,
                                                        labels=[]))
                    n.components = [T.Component(1, _class(scene, "Sprite"), spr)]
                applied += 1
            elif k in ("add_picture", "add_text"):
                parent = op.get("parent")
                kids = _tree_kids_of(index, fresh, parent, scene)
                if kids is None:
                    notes.append("%s: the group %s is not on this card's scene"
                                 % (k, parent))
                    continue
                if k == "add_picture":
                    # PAD-1278: a scene of words only (143 of Godzilla's 194) has no Bitmap
                    # to copy the symbol key from: 0, the key every scene's root has
                    sym = _symbol_of(scene, "Bitmap")
                    if sym is None:
                        sym = 0
                    if not assets_dir:
                        notes.append("add_picture: no project folder to take the picture "
                                     "from; not added")
                        continue
                    from ...core import colour_profile
                    w, h, fmt, blob = _texture_from_png(
                        os.path.join(assets_dir, "images", *op["image"].split("/")),
                        colour=colour_profile.added_picture_colour(assets_dir, op))
                    tid = alloc()
                    scene.textures[tid] = dict(w=w, h=h, fmt=fmt, name="", blob=blob,
                                               data_off=None)
                    obj = T.Obj(alloc(), "Bitmap", dict(sym=sym, name="", w=w, h=h, tex=tid))
                    cid = _class(scene, "Bitmap")
                else:
                    like = index.get(fresh.get(op["like"], op["like"]))
                    src = None
                    if like:
                        for c in like[0].components:
                            if c.obj.kind == "Text":
                                src = c.obj
                    if src is None:
                        notes.append("add_text: the text to copy is not on this card's scene")
                        continue
                    body = dict(copy.deepcopy(src.body), text=op["text"].encode("utf-8"))
                    if op.get("rgba"):
                        body["rgba"] = list(op["rgba"])
                    if op.get("flags"):
                        body["flags"] = tuple(int(x) for x in op["flags"])
                    obj = T.Obj(alloc(), "Text", body)
                    cid = _class(scene, "Text")
                scene.objects[obj.id] = obj
                nid = alloc()
                fresh[int(op["id"])] = nid
                node = T.Node(nid, op["name"], 1, [(1, 1)], [],
                              [(1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, op["x"], op["y"], 0, 1])],
                              [T.Component(1, cid, obj)])
                _tree_look(node, op)
                kids.insert(max(0, min(len(kids), int(op.get("index", len(kids))))), node)
                applied += 1
            elif k == "text_colour":
                pass        # PAD-514: its line_colour edits (text_colour.line_ops) set it
            else:
                notes.append("unknown edit %r" % k)
        except (KeyError, TypeError, ValueError, OSError, ZeroDivisionError) as e:
            notes.append("%s: %s" % (k, e))
    if made or any(op.get("op") == "line_font" for op in ops or ()):
        # PAD-451: a copy no line draws with any more (switched off, or made again) goes
        from . import font_copy
        try:
            if font_copy.prune(scene):
                applied += 1
        except font_copy.FontCopyError as e:
            notes.append("line_font: %s" % e)
    return applied, notes


def _tree_text_op(scene, index, op, texts, notes):
    """A :data:`TEXT_OPS` edit on the card scene's Texts *texts* (:class:`scene_tree.Obj`) of
    ``op["node"]``; False when it is left alone."""
    k = op["op"]
    if k == "text_spacing":
        for o in texts:
            sp = list(o.body.get("spacing") or (0.0, 0.0)) + [0.0, 0.0]
            # the Text's LineSpacing and LetterSpacing (the game's names, PAD-412)
            o.body["spacing"] = (float(op.get("line", sp[0])), float(op.get("letter", sp[1])))
        return True
    if k == "text_flow":
        for o in texts:
            flags = list(o.body.get("flags") or (0, 0)) + [0, 0]
            o.body["flags"] = (int(bool(op.get("multiline", flags[0]))),
                               int(bool(op.get("wrap", flags[1]))))
            if "fit" in op:
                # ScaleToBounds, the record's second-last field (PAD-412)
                o.body["tail"] = (int(bool(op["fit"])),
                                  int((tuple(o.body.get("tail") or (0, 0)) + (0, 0))[1]))
        return True
    shape = _text_shape(op, texts[0].body.get("rect"))
    sid = op.get("font") if k == "text_font" else None
    if sid is not None:
        sid = int(sid)
        size = scene.font_sizes.get(sid)
        if size is None:
            notes.append("text_font: this card's scene has no font size %d; the line keeps "
                         "its font and size" % sid)
            return False
        variant = size.get("variant") or ""
        for o in texts:
            b = o.body
            lines = len(b.get("used") or ()) or (bytes(b.get("text") or b"").count(b"\n") + 1)
            b["font"] = sid
            # a styled size is named by its style and listed once per line of the text (every
            # stock Text, PAD-452 census of Godzilla's 2,541); a plain size by neither
            b["fonts"] = [(variant, sid)] if variant else []
            b["used"] = [sid] * lines if variant else []
    if shape is not None:
        node_m, rect_of = shape
        if rect_of is not None:
            for o in texts:
                o.body["rect"] = tuple(rect_of(o.body.get("rect")))
        ident = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        for n2, _sibs in index.values():
            if any(c.obj in texts for c in n2.components):
                n2.tracks = [(fr, _m16_with(m, node_m(_m6_of16(m))))
                             for fr, m in (n2.tracks or [(1, ident)])]
    return True


def names_of(man):
    """``{node id: name}`` of a manifest, for :func:`apply_scene`'s guard."""
    return {nid: n["name"] for nid, (n, _k) in _man_index(man).items()}



# ---------------------------------------------------------------------------------------------
# edits the scene already shows (PAD-403): a project extracted from a card a Write built with
# its edits, or a file loaded into the project of the card built from it, has a scene that
# already carries some of its edits.  Every edit is relative (a move adds dx, a resize scales),
# so applying them again on top moves and grows the node twice.  The leading edits a scene
# already shows are found once per scene and left out wherever the edits are applied
# ---------------------------------------------------------------------------------------------
CARRIED_FILENAME = "scene_edits_carried.json"


def _carried_path(assets_dir):
    return os.path.join(assets_dir, *RELDIR, CARRIED_FILENAME)


def _carried_load(assets_dir):
    """``{"carried": {card: {ops, base, names}}, "states": {card: {ops, before, after}}}``."""
    if isinstance(assets_dir, ThemeDir):
        from . import scene_variants
        data = scene_variants.scene_carried(assets_dir.project, assets_dir.theme)
    else:
        try:
            with open(_carried_path(assets_dir), "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    for k in ("carried", "states"):
        if not isinstance(data.get(k), dict):
            data[k] = {}
    return data


def _carried_save(assets_dir, data):
    if isinstance(assets_dir, ThemeDir):
        from . import scene_variants
        return scene_variants.put_scene_carried(assets_dir.project, assets_dir.theme, data)
    path = _carried_path(assets_dir)
    if not data.get("carried") and not data.get("states"):
        try:
            os.remove(path)
        except OSError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)


def _r(v):
    return round(float(v), 3)


def _shadows_before(sibs, n, name_of):
    """How many shadows (PAD-452: a node named ``<name>_Shadow`` just before it) node *n* of
    the kids list *sibs* has."""
    i = next((i for i, s in enumerate(sibs) if s is n), 0)
    k = 0
    while k < i and name_of(sibs[i - k - 1]) == name_of(n) + "_Shadow":
        k += 1
    return k


class _Base:
    """What a scene shows of the nodes edits touch, read off a preview manifest or off a card's
    scene tree: a node's *fingerprint* (its tracks' affines, its text box, hidden or not, its
    colour track and its shadows) and how many nodes carry a name."""

    def __init__(self, fps, names, pics=None):
        self._fps, self._names, self._pics = fps, names, pics

    def fp(self, nid):
        return self._fps(nid)

    def pic(self, nid):
        """``(bitmap id, w, h)`` of the one picture node *nid* draws (every part of it a
        Bitmap of the same texture: the nodes a Write fits a picture kept at its own size
        into, :func:`radium_grow.keep_boxes`), else None."""
        return self._pics(nid) if self._pics else None

    def count(self, name):
        return self._names.get(name, 0)

    @classmethod
    def of_manifest(cls, man):
        index = _man_index(man)
        names = {}
        for n, _k in index.values():
            names[n["name"]] = names.get(n["name"], 0) + 1

        def fps(nid):
            got = index.get(nid)
            if got is None:
                return None
            n, sibs = got
            rect = None
            for _s, oid in n["comps"]:
                o = man["objects"].get(str(oid)) or {}
                if o.get("kind") == "Text" and o.get("rect") is not None:
                    rect = [_r(v) for v in o["rect"]]
            return {"m": [[_r(v) for v in m[:6]] for _f, m in n["tr"] or ()],
                    "r": rect, "h": [list(k) for k in n["kf"] or ()] == [[1, 0]],
                    "c": _col_fp(n["col"]),
                    "s": _shadows_before(sibs, n, lambda x: x.get("name"))}

        def pics(nid):
            got = index.get(nid)
            objs = [(oid, man["objects"].get(str(oid)) or {}) for _s, oid in got[0]["comps"]] \
                if got else []
            return _one_picture([(oid, o.get("kind"), o.get("tex"), o.get("w"), o.get("h"))
                                 for oid, o in objs])
        return cls(fps, names, pics)

    @classmethod
    def of_tree(cls, scene):
        index = _tree_index(scene)
        names = {}
        for n, _k in index.values():
            names[n.name] = names.get(n.name, 0) + 1

        def fps(nid):
            got = index.get(nid)
            if got is None:
                return None
            n, sibs = got
            rect = None
            for c in n.components:
                if c.obj.kind == "Text" and c.obj.body.get("rect") is not None:
                    rect = [_r(v) for v in c.obj.body["rect"]]
            return {"m": [[_r(v) for v in _m6_of16(m)] for _f, m in n.tracks or ()],
                    "r": rect, "h": [list(k) for k in n.keyframes or ()] == [[1, 0]],
                    "c": _col_fp(n.colors), "s": _shadows_before(sibs, n, lambda x: x.name)}

        def pics(nid):
            got = index.get(nid)
            return _one_picture([(c.obj.id, c.obj.kind, c.obj.body.get("tex"),
                                  c.obj.body.get("w"), c.obj.body.get("h"))
                                 for c in got[0].components]) if got else None
        return cls(fps, names, pics)


def _one_picture(comps):
    """``(bitmap id, w, h)`` when *comps* (``(id, kind, tex, w, h)`` each) are all Bitmaps of
    one texture, else None."""
    if not comps or any(k != "Bitmap" for _i, k, _t, _w, _h in comps):
        return None
    if len({t for _i, _k, t, _w, _h in comps}) != 1:
        return None
    oid, _k, _t, w, h = comps[0]
    return (int(oid), w, h) if w and h else None


def _fit_of(base, nid, st, want=None, near=()):
    """PAD-1320 (DragonRR, round 3): the fit (``a, b, c, d, tx, ty``) a Write put inside node
    *nid*'s tracks on the scene *base*, against where *st* (a file's states) was made, or None.

    A picture kept at its own size is written at twice the box it shows in (PAD-1200) and
    fitted into that box by the node that draws it (:func:`radium_grow.keep_boxes`): his
    Battle Select cards, built into his 2.3 card, read back at half the size his file's edits
    left them, so each looked moved and resized, and a resize of 200 % went on every one of
    them.  Only a node drawing one picture the file has a size for (*st*'s ``pics``,
    ``{bitmap id: [w, h]}``) is looked at.  With the look *want* (a fingerprint) the node
    should have, the fit is what takes *want* to what the scene shows, when that is a fit: one
    scale, the picture centred in a box, flush on one side, the box the file's size (a size
    read off a picture's name, ``pics_named``, is its texture's, a few pixels over) or the
    picture twice the box.  Else (a node the user changed since) the scale read off the
    nearest of the looks *near* it shows but for a move, centred in the file's size (read off
    a name, a pixel or two out); else the fit into that size, when the picture is another."""
    sizes = (st or {}).get("pics") if isinstance(st, dict) else None
    if not sizes or base is None:
        return None
    if isinstance(st.get("fits"), dict) and nid in st["fits"]:
        return st["fits"][nid]          # worked out on the card as read (:func:`_card_fits`)
    got = base.pic(nid)
    if got is None or str(got[0]) not in sizes:
        return None
    try:
        bw, bh = float(sizes[str(got[0])][0]), float(sizes[str(got[0])][1])
    except (TypeError, ValueError, IndexError):
        return None
    w, h = float(got[1]), float(got[2])
    named = bool(st.get("pics_named"))
    fp = base.fp(nid)
    wm = (want or {}).get("m") if isinstance(want, dict) else None
    if wm and isinstance(fp, dict) and fp.get("m"):
        fit = _fit_between(wm[0], fp["m"][0], w, h)
        if fit is not None and abs(fit[0] - 1.0) < 1e-3 and not (fit[4] or fit[5]):
            return None                 # it shows the look as it is: no fit inside it
        if fit is not None:
            k, _b, _c, _d, tx, ty = fit
            fw, fh = k * w + 2 * tx, k * h + 2 * ty
            slack = 6.0 if named else 1.0
            if ((abs(fw - bw) <= slack and abs(fh - bh) <= slack)
                    or abs(k * _keep_headroom() - 1.0) <= 0.01):
                return fit
    slack = 6.0 if named else 0.5
    if (abs(w - bw) <= slack and abs(h - bh) <= slack) or bw <= 0 or bh <= 0:
        return None
    gm = fp.get("m") if isinstance(fp, dict) else None
    for look in near:
        lm = (look or {}).get("m") if isinstance(look, dict) else None
        if not gm or not lm:
            continue
        k = _scale_between(lm[0], gm[0])
        if k is None or not (abs(k * _keep_headroom() - 1.0) <= 0.01 or (
                k * w <= bw + slack and k * h <= bh + slack
                and min(bw - k * w, bh - k * h) <= slack)):
            continue
        ox, oy = max(0.0, (bw - k * w) / 2.0), max(0.0, (bh - k * h) / 2.0)
        return (k, 0.0, 0.0, k, 0.0 if ox <= oy else ox, 0.0 if oy < ox else oy)
    from . import radium_grow
    return radium_grow.fit_box(w, h, bw, bh)


def _keep_headroom():
    """How many texture pixels a Write keeps per box pixel of a picture kept at its own size
    (:data:`radium_grow.KEEP_HEADROOM`)."""
    from . import radium_grow
    return radium_grow.KEEP_HEADROOM


def _scale_between(want, got):
    """The one scale ``k`` with which the affine *got* is *want* scaled inside (a move aside),
    or None."""
    a, b, c, d = (float(v) for v in want[:4])
    det = a * d - b * c
    if abs(det) < 1e-9:
        return None
    ga, gb, gc, gd = (float(v) for v in got[:4])
    la, lb = (d * ga - c * gb) / det, (-b * ga + a * gb) / det
    lc, ld = (d * gc - c * gd) / det, (-b * gc + a * gd) / det
    k = (la + ld) / 2.0
    if k <= 0 or abs(lb) > 2e-3 or abs(lc) > 2e-3 or abs(la - ld) > 2e-3 * max(1.0, k):
        return None
    return k


def _fit_between(want, got, w, h):
    """The fit ``(k, 0, 0, k, tx, ty)`` with ``want`` then the fit giving ``got`` (affines), when
    it is one :func:`radium_grow.fit_box` gives a *w* x *h* picture: one positive scale, the
    picture centred, flush on one side; else None."""
    a, b, c, d, tx, ty = (float(v) for v in want[:6])
    det = a * d - b * c
    if abs(det) < 1e-9:
        return None
    ia, ib, ic, idd = d / det, -b / det, -c / det, a / det
    inv = (ia, ib, ic, idd, -(ia * tx + ic * ty), -(ib * tx + idd * ty))
    g = _composed(inv, tuple(float(v) for v in got[:6]))
    k = (g[0] + g[3]) / 2.0
    if k <= 0 or abs(g[1]) > 2e-3 or abs(g[2]) > 2e-3 or abs(g[0] - g[3]) > 2e-3 * max(1.0, k):
        return None
    ox, oy = g[4], g[5]
    if min(ox, oy) < -0.75 or min(abs(ox), abs(oy)) > 0.75:
        return None
    return (k, 0.0, 0.0, k, ox if abs(ox) > 0.75 else 0.0, oy if abs(oy) > 0.75 else 0.0)


def _card_fits(base, ops, st):
    """``{node: fit or None}`` (:func:`_fit_of`) of the nodes *ops* edit, on the scene *base* as
    read off the card, each against the look of *st*'s it shows: what judges that scene with
    edits on it too (a doubled project's 200 % resizes undo the fit, not show the file)."""
    kinds, steps, out = _kinds(ops), {}, {}
    for i, op in enumerate(ops):
        if op.get("node") in kinds:
            steps.setdefault(op["node"], []).append(i)
    for nid, idx in steps.items():
        if base.fp(nid) is None:
            continue
        looks = [st["before"].get(str(nid))] + [st["after"][i] for i in idx
                                                if i < len(st["after"])]
        j = next((j for j in range(len(looks) - 1, -1, -1)
                  if looks[j] is not None and _close(
                      _fp_for(_seen(base, nid, st, looks[j]), kinds[nid]), looks[j])), None)
        out[nid] = (_fit_of(base, nid, st, looks[j]) if j is not None
                    else _fit_of(base, nid, st, near=looks[::-1]))
    return out


def _unfit(m6, fit):
    """Affine *m6* with *fit* (a uniform scale and a shift) taken back out on its right."""
    s, _b, _c, _d, tx, ty = fit
    return _composed(tuple(m6), (1.0 / s, 0.0, 0.0, 1.0 / s, -tx / s, -ty / s))


def _seen(base, nid, st, want=None):
    """Node *nid*'s fingerprint on *base* as the edits of *st* would see it (looking for the
    look *want*): a picture kept at its own size has its fit (:func:`_fit_of`) taken out."""
    fp = base.fp(nid)
    fit = _fit_of(base, nid, st, want) if isinstance(fp, dict) and fp.get("m") else None
    if fit is None:
        return fp
    return dict(fp, m=[[_r(v) for v in _unfit(m[:6], fit)] for m in fp["m"]])


def _into_fit(op, fit):
    """Op *op* (one of a node a fit is inside) as it does the same on the scene: a resize's
    point is in the node's own units, which the fit changed; a move is the parent's."""
    if fit is None or op.get("op") != "scale":
        return op
    s, _b, _c, _d, tx, ty = fit
    return dict(op, px=round((op["px"] - tx) / s, 3), py=round((op["py"] - ty) / s, 3))


def _pic_sizes(base, nids):
    """``{bitmap id: [w, h]}`` of the pictures the nodes *nids* draw on *base*."""
    out = {}
    for nid in nids:
        got = base.pic(nid)
        if got is not None:
            out[str(got[0])] = [got[1], got[2]]
    return out


def _near(x, y):
    return abs(x - y) <= 0.01 + 1e-5 * abs(y)


def _near_px(x, y):
    """Two positions the same to well under a pixel.  PAD-1320 (DragonRR): a card's 32-bit
    floats, and a scale kept to 3 decimals in a fingerprint, times a pivot hundreds of pixels
    away, put a node a Write built 0.02 px off its fingerprint, past :func:`_near`; that one
    node made the whole scene read as not built, and all 136 edits went on a second time.
    Edits applied twice are off by their own moves, a pixel and more."""
    return abs(x - y) <= 0.25 + 1e-4 * abs(y)


def _near_affine(p, q):
    """Two affines ``[a, b, c, d, tx, ty]`` the same: their linear parts by :func:`_near`,
    their positions by :func:`_near_px`."""
    return len(p) == len(q) and all(
        (_near_px if i >= 4 else _near)(x, y) for i, (x, y) in enumerate(zip(p, q)))


def _col_fp(steps):
    return [[int(f), [_r(v) for v in m], [_r(v) for v in a]] for f, m, a in _tint_steps(steps)]


#: PAD-502: the parts of a fingerprint only these edits change, kept for the nodes they touch
#: alone (a line's colour track is also what a colour profile writes, PAD-438, which must not
#: make a moved line look unlike its move)
_FP_ONLY = {"c": ("tint",), "s": ("shadow",)}


def _fp_for(fp, kinds):
    """Fingerprint *fp* with the parts none of the edit *kinds* change left out."""
    if not isinstance(fp, dict):
        return fp
    return {k: v for k, v in fp.items()
            if k not in _FP_ONLY or any(x in kinds for x in _FP_ONLY[k])}


def _kinds(ops):
    """``{node: {op kinds}}`` of the game's own nodes *ops* edit."""
    out = {}
    for op in ops:
        if _stock_node(op):
            out.setdefault(op["node"], set()).add(op["op"])
    return out


def _close(a, b):
    """Two fingerprints the same within what the card's 32-bit floats keep (a part only one
    of them has, as a file saved before PAD-502 has no colour track, is left out)."""
    if a is None or b is None:
        return a is b
    if a.get("h") != b.get("h") or (a.get("r") is None) != (b.get("r") is None):
        return False
    if "s" in a and "s" in b and a["s"] != b["s"]:
        return False
    if "c" in a and "c" in b and (len(a["c"]) != len(b["c"]) or not all(
            p[0] == q[0] and all(_near(x, y) for x, y in zip(p[1] + p[2], q[1] + q[2]))
            for p, q in zip(a["c"], b["c"]))):
        return False
    if a.get("r") is not None and (len(a["r"]) != len(b["r"]) or
                                   not all(_near(x, y) for x, y in zip(a["r"], b["r"]))):
        return False
    ma, mb = a.get("m") or [], b.get("m") or []
    if not ma or not mb:                      # no track = the identity
        ma = ma or [[1, 0, 0, 1, 0, 0]] * max(1, len(mb))
        mb = mb or [[1, 0, 0, 1, 0, 0]] * max(1, len(ma))
    return len(ma) == len(mb) and all(_near_affine(p, q) for p, q in zip(ma, mb))


def _stock_node(op):
    nid = op.get("node")
    return isinstance(nid, int) and not isinstance(nid, bool) and nid < FIRST_ADDED_ID


def _added_names(ops):
    """``{name: nodes of that name the adds in *ops* leave}`` (an add, less a remove of it)."""
    names, ids = {}, {}
    for op in ops:
        if op["op"] in ("add_picture", "add_text") and op.get("name"):
            ids[op.get("id")] = op["name"]
            names[op["name"]] = names.get(op["name"], 0) + 1
        elif op["op"] == "remove" and op.get("node") in ids:
            names[ids[op["node"]]] -= 1
    return names


def states_of(man, ops):
    """What each of *ops* leaves its node looking like on the preview manifest *man* (the
    scene they were made on): ``{"ops", "before": {node: fp}, "after": [fp or None]}``, saved
    beside the edits so a scene that already shows some of them is told exactly."""
    ops = [dict(op) for op in ops or ()]
    base = _Base.of_manifest(man)
    kinds = _kinds(ops)
    before = {}
    for op in ops:
        if _stock_node(op) and str(op["node"]) not in before:
            before[str(op["node"])] = _fp_for(base.fp(op["node"]), kinds[op["node"]])
    after, cur = [], man
    for op in ops:
        cur, _n = apply_manifest(cur, [op])
        after.append(_fp_for(_Base.of_manifest(cur).fp(op["node"]), kinds[op["node"]])
                     if _stock_node(op) else None)
    return {"ops": ops, "before": before, "after": after, "pics": _pic_sizes(base, kinds)}


def _shows(base, ops, k, states=None):
    """Whether *base* looks like the scene with ``ops[:k]`` applied.  With *states*
    (:func:`states_of` of these ops) every node they touch is checked; without, only what
    tells for sure: a text box's last rect and the nodes an add made (the game ships none
    named PAD_...), and at least one of them must be in ``ops[:k]``."""
    names = _added_names(ops[:k])
    for name in _added_names(ops):
        if base.count(name) != names.get(name, 0):
            return False
    if states is not None:
        # PAD-1301: and a node an add made that the states know (:func:`_as_mine`)
        for nid in {op["node"] for op in ops if _stock_node(op) or (
                isinstance(op.get("node"), int) and str(op["node"]) in states["before"])}:
            want = states["before"].get(str(nid))
            for i in range(k):
                if ops[i].get("node") == nid and states["after"][i] is not None:
                    want = states["after"][i]
            if want is not None and not _close(_seen(base, nid, states, want), want):
                return False
        return True
    told = bool(names)
    rects = {}
    for op in ops[:k]:
        if op["op"] == "text_rect" and _stock_node(op):
            rects[op["node"]] = [_r(v) for v in op["rect"]]
    for nid, rect in rects.items():
        got = base.fp(nid)
        if got is None or got.get("r") is None or len(got["r"]) != len(rect) or not all(
                _near(x, y) for x, y in zip(got["r"], rect)):
            return False
        told = True
    return told


def _states_for(states, ops):
    """*states* cut to the leading ops they were made for that *ops* still has, or None."""
    if (not isinstance(states, dict) or not isinstance(states.get("after"), list)
            or not isinstance(states.get("before"), dict)):
        return None
    was = states.get("ops") or []
    n = 0
    while n < min(len(was), len(ops), len(states["after"])) and was[n] == ops[n]:
        n += 1
    if n == 0:
        return None
    out = {"ops": ops[:n], "before": states["before"], "after": states["after"][:n]}
    if isinstance(states.get("pics"), dict):
        out["pics"] = states["pics"]
        out["pics_named"] = bool(states.get("pics_named"))
        if isinstance(states.get("fits"), dict):
            out["fits"] = states["fits"]
    return out


def _told(states, i):
    """Whether the *i*-th of *states*' ops changes what its node shows, so that a scene
    showing it can be told from one that does not (PAD-502: a shadow or a tint saved before
    their fingerprint parts were, a re-order, a Text's spacing, cannot)."""
    after = states["after"][i]
    if after is None:
        return True
    ops = states["ops"]
    nid = ops[i].get("node")
    was = states["before"].get(str(nid))
    for j in range(i):
        if ops[j].get("node") == nid and states["after"][j] is not None:
            was = states["after"][j]
    return was is None or not _close(after, was)


def shown_count(base, ops, states=None):
    """How many leading *ops* the scene *base* (:class:`_Base`) already shows: 0 for a scene
    as shipped.  Exact with *states* (:func:`states_of`), as far as the scene tells: the last
    op counted is one it can tell (PAD-502: a stock scene "showed" a file's shadows, its
    nodes looking the same with them, and they were never drawn); else the most leading ops
    nothing on the scene goes against, when something on it tells (a text box, a node an add
    made)."""
    ops = list(ops or ())
    st = _states_for(states, ops)
    if st is not None:
        n = len(st["ops"])
        for k in range(n, -1, -1):
            if (k == 0 or _told(st, k - 1)) and _shows(base, ops[:n], k, st):
                return k
    for k in range(len(ops), 0, -1):
        if _shows(base, ops, k):
            return k
    return 0


def starts_elsewhere(man, ops, states):
    """Whether the scene *man* (a preview manifest) neither looks as it did where *ops* were
    made (*states*, :func:`states_of`) nor shows some of them: a project of another card, one
    a Write built with other changes (PAD-552, DragonRR: a file saved from the project of his
    own built card, loaded on a PC with a project of another card, put his moves in other
    places).  False when *states* cannot tell (a file saved before PAD-403)."""
    ops = list(ops or ())
    st = _states_for(states, ops)
    if st is None or man is None:
        return False
    base = _Base.of_manifest(man)
    n = len(st["ops"])
    return not any(_shows(base, ops[:n], k, st) for k in range(n + 1))


def on_top_of(man, mine, theirs, states):
    """PAD-552 (DragonRR, computer B): the edits of a file (*theirs*, made on a project of a
    card a Write built with *mine*) still to add after *mine* on the scene *man* here, or None
    when they were not made on top of *mine*.  The scene as shipped starts out otherwise than
    where the file was saved, the scene with *mine* applied does not: the file carries only
    what was changed since, so it goes after *mine* rather than in place of it.  ``[]`` when
    *mine* already ends with all of it (the same file loaded again)."""
    theirs = list(theirs or ())
    st = _states_for(states, theirs)
    if not mine or st is None or man is None or not starts_elsewhere(man, theirs, states):
        return None
    # PAD-1301: the card it was saved from gave the nodes mine adds ids of its own
    theirs, states = _as_mine(man, mine, theirs, states)
    st = _states_for(states, theirs)
    if st is None:
        return None
    tries = [states]
    if st.get("pics"):
        # PAD-1320 (round 3): a picture kept at its own size has its fit in the card's scene.
        # PAD-1439 (DoomWalrus666): on a project of the stock card there is no such fit (the
        # scene draws the game's own pictures, smaller than the file's), and a fit guessed
        # from the sizes put his Battle Select cards 0.88x and 2x off: Simon's file, made on
        # top of his edits, replaced all 190 of them.  So where no picture here is bigger
        # than the file's (a Write keeps one at twice its box), the scene as it reads too
        base = _Base.of_manifest(man)
        fitted = dict(states, fits=_card_fits(base, theirs, st))
        tries = [fitted] + ([states] if not _kept_here(base, theirs, st) else [])
    for states in tries:
        rest = _on_top_with(man, mine, theirs, states)
        if rest is not None:
            return rest
    return None


def _on_top_with(man, mine, theirs, states):
    """:func:`on_top_of` with the file's node ids already *mine*'s and its *states* read as
    they are (fits worked out or not)."""
    st = _states_for(states, theirs)
    for k in range(len(mine) + 1):
        # the same file loaded before: mine ends with (some of) its edits, applied after mine[:k]
        head, tail = list(mine[:k]), list(mine[k:])
        if tail and tail == theirs[:len(tail)]:
            built, _n = apply_manifest(man, head)
            if not starts_elsewhere(built, theirs, states):
                return theirs[len(tail):]
    built, _n = apply_manifest(man, list(mine))
    if starts_elsewhere(built, theirs, states):
        return None
    n = len(st["ops"])
    base = _Base.of_manifest(built)
    k = 0
    for j in range(n, -1, -1):
        if (j == 0 or _told(st, j - 1)) and _shows(base, theirs[:n], j, st):
            k = j
            break
    return _renumbered(theirs[k:], mine)



def _kept_here(base, ops, st):
    """PAD-1439: whether a node *ops* edit draws, on the scene *base*, a picture bigger than
    the size *st* (a file's states, ``pics``) has for it: one a Write kept at its own size
    (twice its box), so the node may hold a fit (:func:`_fit_of`).  A scene drawing only
    pictures the file's size or smaller (the stock card's, where the file's were replaced
    with bigger ones) holds none."""
    sizes = st.get("pics") if isinstance(st, dict) else None
    if not isinstance(sizes, dict):
        return False
    slack = 6.0 if st.get("pics_named") else 1.0
    for nid in {op["node"] for op in ops if isinstance(op.get("node"), int)}:
        got = base.pic(nid)
        want = sizes.get(str(got[0])) if got is not None else None
        try:
            if want and (got[1] > float(want[0]) + slack or got[2] > float(want[1]) + slack):
                return True
        except (TypeError, ValueError, IndexError):
            continue
    return False

#: the fields of an op that name a node
_NODE_KEYS = ("node", "parent", "like", "follow")


def _as_mine(man, mine, theirs, states):
    """PAD-1301 (DragonRR and DoomWalrus666): *theirs* and its *states* with the nodes the card
    they were made on had in place of the ones *mine* adds named as *mine* names them.

    A Write puts each picture, text or shadow *mine* adds on the card as a node of the game's
    own, numbered after the scene's last (``1247``, ``1250``, ...: three ids a picture); here
    the same node is still the add's (``FIRST_ADDED_ID`` and up).  A node the file's states
    know that the scene as shipped does not have is matched to the next node *mine* makes, in
    the order mine makes them (a Write numbers them in that order), that looks as the file says
    it did.  Unmatched, *theirs* and *states* come back as they were."""
    before = (states or {}).get("before") if isinstance(states, dict) else None
    if not isinstance(before, dict):
        return theirs, states
    base = _Base.of_manifest(man)
    unknown = sorted(int(k) for k in before
                     if str(k).lstrip("-").isdigit() and base.fp(int(k)) is None)
    if not unknown:
        return theirs, states
    kinds = _kinds(theirs)
    mine = list(mine)
    # all of mine, else mine less what the same file added when loaded before (at its end)
    for k in [len(mine)] + list(range(len(mine) - 1, max(-1, len(mine) - len(theirs) - 1), -1)):
        remap = _made_as(man, mine[:k], unknown, before, kinds)
        if remap is not None:
            break
    else:
        return theirs, states
    out = []
    for op in theirs:
        op = dict(op)
        for key in _NODE_KEYS:
            v = op.get(key)
            if isinstance(v, int) and not isinstance(v, bool) and v in remap:
                op[key] = remap[v]
        out.append(op)
    st = dict(states)
    st["before"] = {str(remap.get(int(k), k)) if str(k).lstrip("-").isdigit() else k: v
                    for k, v in before.items()}
    if isinstance(states.get("ops"), list):
        n = len(theirs)
        st["ops"] = [out[i] if i < n and states["ops"][i] == theirs[i] else op
                     for i, op in enumerate(states["ops"])]
    return out, st


def _made_as(man, mine, unknown, before, kinds):
    """``{node of the file: node *mine* adds}`` for every one of *unknown* (ascending), each
    the next node mine makes that looks as *before* says it did, or None."""
    made = []
    for op in mine:
        nid = op.get("id") if op.get("op") in _MAKES else None
        if isinstance(nid, int) and nid not in made:
            made.append(nid)
    if len(made) < len(unknown):
        return None
    mbase = _Base.of_manifest(apply_manifest(man, mine)[0])
    remap, j = {}, 0
    for nid in unknown:
        want = before[str(nid)]
        while j < len(made):
            cand = made[j]
            j += 1
            got = mbase.fp(cand)
            if got is not None and (want is None or _close(
                    _fp_for(got, kinds.get(nid, ())), want)):
                remap[nid] = cand
                break
        else:
            return None
    return remap


def _renumbered(ops, mine):
    """*ops* with every node an add of theirs makes given an id no op of *mine* uses."""
    used = {op["id"] for op in mine if isinstance(op.get("id"), int)}
    used |= {op["node"] for op in mine if isinstance(op.get("node"), int)
             and op["node"] >= FIRST_ADDED_ID}
    clash = sorted({op["id"] for op in ops if isinstance(op.get("id"), int)} & used)
    if not clash:
        return [dict(op) for op in ops]
    nxt = max(used | {op["id"] for op in ops if isinstance(op.get("id"), int)}
              | {FIRST_ADDED_ID - 1}) + 2
    remap = {}
    for old in clash:
        remap[old], nxt = nxt, nxt + 2
    out = []
    for op in ops:
        op = dict(op)
        for key in ("id", "node"):
            if isinstance(op.get(key), int) and op[key] in remap:
                op[key] = remap[op[key]]
        out.append(op)
    return out


def start_differences(man, ops, states):
    """What of the nodes *ops* edit looks otherwise on the scene *man* than where they were
    made (*states*), for the load report (PAD-552): ``[{"node", "name", "what"}]``, *what* in
    a few words (``not in this scene``, ``off by -12.0,+30.5 px``, ``118 % of the size``,
    ``hidden``, ``shown``, ``another text box``, ``another color``, ``looks otherwise``)."""
    st = _states_for(states, list(ops or ()))
    if st is None or man is None:
        return []
    base = _Base.of_manifest(man)
    index = _man_index(man)
    out = []
    for nid, want in sorted(st["before"].items(), key=lambda kv: int(kv[0])):
        got = _seen(base, int(nid), st, want)
        if want is None or _close(got, want):
            continue
        name = (index.get(int(nid)) or ({"name": ""}, None))[0].get("name") or ""
        words = []
        if got is None:
            words.append("not in this scene")
        else:
            gm, wm = got.get("m") or [], want.get("m") or []
            if gm and wm and len(gm[0]) == 6 and len(wm[0]) == 6:
                dx, dy = gm[0][4] - wm[0][4], gm[0][5] - wm[0][5]
                if not (_near_px(gm[0][4], wm[0][4]) and _near_px(gm[0][5], wm[0][5])):
                    words.append("off by %+.1f,%+.1f px" % (dx, dy))
                ws = (wm[0][0] ** 2 + wm[0][1] ** 2) ** 0.5
                gs = (gm[0][0] ** 2 + gm[0][1] ** 2) ** 0.5
                if ws and not _near(gs, ws):
                    words.append("%d %% of the size" % round(100.0 * gs / ws))
            elif len(gm) != len(wm):
                words.append("other movement")
            if got.get("h") != want.get("h") and "h" in want:
                words.append("hidden" if got.get("h") else "shown")
            if want.get("r") is not None and (got.get("r") is None or len(got["r"]) != len(
                    want["r"]) or not all(_near(x, y) for x, y in zip(got["r"], want["r"]))):
                words.append("another text box")
            if "c" in want and "c" in got and got["c"] != want["c"]:
                words.append("another color")
        out.append({"node": int(nid), "name": name,
                    "what": ", ".join(words) or "looks otherwise"})
    return out


def _placed_fix(nid, got, want):
    """PAD-1320 (DragonRR, round 2): a move and a resize that take node *nid* from the place
    the scene shows it in (*got*, a fingerprint) to the one a file's edits leave it in
    (*want*), or None when its look differs otherwise (another text box, colour, hidden) or a
    turn or a skew would be needed."""
    if got is None or want is None:
        return None
    rest = {k: v for k, v in want.items() if k != "m"}
    if not _close(dict(got, m=want.get("m") or []), dict(rest, m=want.get("m") or [])):
        return None
    ident = [[1, 0, 0, 1, 0, 0]]
    gm, wm = got.get("m") or ident, want.get("m") or ident
    if len(gm) != len(wm):
        gm = gm * len(wm) if len(gm) == 1 else gm
        if len(gm) != len(wm):
            return None
    a, b, c, d = gm[0][:4]
    det = a * d - b * c
    if abs(det) < 1e-9:
        return None
    # the local scale that takes the first keyframe's linear part to the wanted one
    wa, wb, wc, wd = wm[0][:4]
    la, lb = (d * wa - c * wb) / det, (-b * wa + a * wb) / det
    lc, ld = (d * wc - c * wd) / det, (-b * wc + a * wd) / det
    if abs(lb) > 1e-4 or abs(lc) > 1e-4 or la <= 0 or ld <= 0:
        return None
    s, sy = round(la, 6), round(ld, 6)
    scaled = abs(s - 1.0) > 1e-6 or abs(sy - 1.0) > 1e-6
    # the local offset of the first keyframe's wanted place from its own
    ex, ey = wm[0][4] - gm[0][4], wm[0][5] - gm[0][5]
    ltx, lty = (d * ex - c * ey) / det, (-b * ex + a * ey) / det

    def scale(px, py):
        op = {"op": "scale", "node": nid, "px": round(px, 3), "py": round(py, 3), "s": s}
        if abs(sy - s) > 1e-6:
            op["sy"] = sy
        return op

    def then_move(ops):
        m0 = tuple(gm[0])
        for op in ops:
            m0 = _scaled(m0, op["s"], op["px"], op["py"], op.get("sy"))
        dx, dy = round(wm[0][4] - m0[4], 3), round(wm[0][5] - m0[5], 3)
        return ops + ([{"op": "move", "node": nid, "dx": dx, "dy": dy}] if dx or dy else [])

    tries = []
    if scaled and abs(1.0 - s) > 1e-6 and abs(1.0 - sy) > 1e-6:
        # about the node's own point, as the Scenes window resizes it
        tries.append(then_move([scale(ltx / (1.0 - s), lty / (1.0 - sy))]))
    tries.append(then_move([scale(0.0, 0.0)] if scaled else []))
    for ops in tries:
        if all(_near_affine([_r(v) for v in _ops_on(g, ops)], w) for g, w in zip(gm, wm)):
            return ops
    return None


def _ops_on(m6, ops):
    """Affine *m6* with :func:`_placed_fix`'s moves and resizes applied."""
    m = tuple(m6)
    for op in ops:
        m = (_scaled(m, op["s"], op["px"], op["py"], op.get("sy")) if op["op"] == "scale"
             else _moved(m, op["dx"], op["dy"]))
    return m


def rebased(man, ops, states):
    """PAD-1320 (DragonRR, round 2): *ops* (a loaded file's, with its *states*) as edits to the
    scene *man* that already shows a version of them, or None.

    A card built with a file, whose file was then changed (his map dragged on: the drag folds
    into the edit it follows, so the file still has 136), shows no run of the file's edits
    from its first: :func:`shown_count` found none, and all 136 went on a second time, doubled
    in place and size.  Here each node is looked at on its own: the edits of it the scene
    already shows are left out; one it shows in another place or size than any of the file's
    steps gets the move and resize that take it to where the file's last step leaves it.  The
    scene must show at least one node as the file's edits changed it (else it is a scene of
    another card, PAD-552); a node of the file's that this scene does not have, or one of an
    add, leaves it to that."""
    ops = [dict(op) for op in ops or ()]
    st = _states_for(states, ops)
    if man is None or st is None or len(st["ops"]) != len(ops):
        return None
    if not ops or not all(_stock_node(op) for op in ops):
        return None
    base = _Base.of_manifest(man)
    kinds = _kinds(ops)
    steps = {}
    for i, op in enumerate(ops):
        steps.setdefault(op["node"], []).append(i)
    keep, extra, built, fits = set(), {}, 0, {}
    for nid, idx in steps.items():
        if base.fp(nid) is None:
            return None
        looks = [st["before"].get(str(nid))] + [st["after"][i] for i in idx]
        j = next((j for j in range(len(looks) - 1, -1, -1)
                  if looks[j] is not None and _close(
                      _fp_for(_seen(base, nid, st, looks[j]), kinds[nid]), looks[j])), None)
        fits[nid] = (_fit_of(base, nid, st, looks[j]) if j is not None
                     else _fit_of(base, nid, st, near=looks[::-1]))
        got = _fp_for(_seen(base, nid, dict(st, fits=fits)), kinds[nid])
        if j is not None:
            keep.update(idx[j:])
            if j and not _close(looks[j], looks[0]):
                built += 1
            continue
        fix = (_placed_fix(nid, got, looks[-1])
               if kinds[nid] <= {"move", "scale"} and looks[-1] is not None else None)
        if fix is None:
            keep.update(idx)
        else:
            extra[idx[-1]] = fix
    if not built:
        return None
    out = []
    for i, op in enumerate(ops):
        fit = fits.get(op.get("node"))
        if i in keep:
            out.append(_into_fit(op, fit))
        out.extend(_into_fit(x, fit) for x in extra.get(i, ()))
    return None if out == ops else out


def _base_info(base, ops):
    """What *base* shows of the nodes *ops* touch, to know the same scene again."""
    kinds = _kinds(ops)
    return ({str(nid): _fp_for(base.fp(nid), ks) for nid, ks in kinds.items()},
            {name: base.count(name) for name in _added_names(ops)})


def _same_base(base, rec):
    fps, names = rec.get("base") or {}, rec.get("names") or {}
    return (all(_close(base.fp(int(nid)), fp) for nid, fp in fps.items())
            and all(base.count(name) == n for name, n in names.items()))


def _pending(ops, shown):
    """*ops* without the leading ones in *shown* (the list the scene already carries)."""
    k = 0
    while k < min(len(ops), len(shown)) and ops[k] == shown[k]:
        k += 1
    return list(ops[k:])


def _tellable(ops, states=None):
    """Whether a scene's own edits can tell if it shows them (:func:`_shows`)."""
    return states is not None or any(
        (op["op"] == "text_rect" and _stock_node(op)) or op["op"] in ("add_picture", "add_text")
        for op in ops)


def note_shown(assets_dir, mans, states=None, edits=None):
    """Find (again) which leading edits of each scene in *mans* (``{card: preview manifest}``)
    it already shows, keep it, and return ``{card: how many}``.  *states* (``{card: states}``,
    a loaded file's) are kept for those scenes.

    A scene whose edits are moves and resizes alone cannot tell: it is taken to show them all
    when every scene looked at together that can tell shows all of its own, and one does (a
    project extracted from the card built with them, or the file that card was built from)."""
    data = _carried_load(assets_dir)
    data["states"].update(states or {})
    edits = load(assets_dir) if edits is None else edits
    found, untold, told = {}, [], []
    for card, man in mans.items():
        ops = list(edits.get(card) or ())
        st = _states_for(data["states"].get(card), ops)
        base = _Base.of_manifest(man)
        k = shown_count(base, ops, st)
        found[card] = [base, ops, k]
        (told if _tellable(ops, st) else untold).append(card)
    if (told and untold and all(found[c][2] == len(found[c][1]) for c in told)
            and any(found[c][2] for c in told)):
        for c in untold:
            found[c][2] = len(found[c][1])
    for card, (base, ops, k) in found.items():
        fps, names = _base_info(base, ops)
        data["carried"][card] = {"ops": ops[:k], "base": fps, "names": names}
    _carried_save(assets_dir, data)
    return {card: f[2] for card, f in found.items()}


def _trees_stamp(assets_dir):
    try:
        st = os.stat(os.path.join(assets_dir, *RELDIR, "scene_tree.json"))
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


#: What a project's finding of the edits its scenes already show was worked out with: one
#: older (none = before PAD-1320, whose too-tight positions found a built scene showing none
#: of them; 2 = before :func:`rebased`) is worked out again once
CARRIED_REV = 3


def _look_again(assets_dir):
    """The project's scenes read (again) off a card since they were last looked at, or looked
    at by an older :data:`CARRIED_REV`: every edited scene is looked at together
    (:func:`note_shown`)."""
    stamp = _trees_stamp(assets_dir)
    data = _carried_load(assets_dir)
    if stamp is None or (data.get("trees") == stamp and data.get("rev") == CARRIED_REV):
        return
    trees = trees_of(assets_dir)
    edits = load(assets_dir)
    found = note_shown(assets_dir, {c: trees[c] for c in edits if c in trees}, edits=edits)
    # PAD-1320 (round 2): a scene a loaded file's edits went on whole, that already showed a
    # version of them (a card built with the file before it was changed), gets only what it
    # lacked: the project heals itself
    states, healed = _carried_load(assets_dir)["states"], {}
    for c, k in found.items():
        st = states.get(c)
        if k or not st or not starts_elsewhere(trees[c], edits[c], st):
            continue
        ops = rebased(trees[c], edits[c], st)
        if ops:
            edits[c] = ops
            healed[c] = states_of(trees[c], ops)
    if healed:
        save(assets_dir, edits)
        note_shown(assets_dir, {c: trees[c] for c in healed}, states=healed, edits=edits)
    data = _carried_load(assets_dir)
    data["trees"] = stamp
    data["rev"] = CARRIED_REV
    _carried_save(assets_dir, data)


def _carries(assets_dir, card, ops):
    """Whether *ops*' last is one of the leading edits *card*'s scene already shows."""
    shown = shown_ops(assets_dir, card)
    return bool(ops) and len(ops) <= len(shown) and ops == shown[:len(ops)]


def shown_ops(assets_dir, card):
    """The leading edits of *card* its scene in this project already shows (``[]``: none)."""
    assets_dir = _whose(assets_dir, card)
    rec = _carried_load(assets_dir)["carried"].get(card) or {}
    return list(rec.get("ops") or ())


def to_apply(assets_dir, card, man, ops=None):
    """*card*'s edits (or *ops*) less the leading ones its preview manifest *man* already
    shows.  The first look at the project's scenes, or at scenes read again off a card, finds
    them; a scene first edited after that is looked at on its own."""
    from ...core import staged_changes
    staged_changes.look_again()         # PAD-2312: the list read here can be saved below
    assets_dir = _whose(assets_dir, card)
    if man is not None:
        _look_again(assets_dir)        # PAD-1320: it can change the list (:func:`rebased`)
    ops = ops_for(assets_dir, card) if ops is None else list(ops)
    if not ops or man is None:
        return ops
    rec = _carried_load(assets_dir)["carried"].get(card)
    if rec is None or not _same_base(_Base.of_manifest(man), rec):
        note_shown(assets_dir, {card: man}, edits={card: ops})
        rec = _carried_load(assets_dir)["carried"].get(card) or {}
    return _pending(ops, rec.get("ops") or [])


def to_apply_on_card(assets_dir, card, scene, ops):
    """*ops* less the leading ones the card's own scene tree *scene* already shows (a Write
    from a card built with them).  The project's finding holds when the card shows what the
    project's scene does; else the card is looked at on its own, and nothing is kept."""
    assets_dir = _whose(assets_dir, card)
    ops = list(ops or ())
    if not ops or not assets_dir:
        return ops
    _look_again(assets_dir)            # PAD-1320: a finding of an older rev is redone first
    data = _carried_load(assets_dir)
    base = _Base.of_tree(scene)
    rec = data["carried"].get(card)
    if rec is not None and _same_base(base, rec):
        return _pending(ops, rec.get("ops") or [])
    return ops[shown_count(base, ops, data["states"].get(card)):]


def keep_states(assets_dir, cards_states):
    """Keep ``{card: states}`` (:func:`states_of`) of scenes a Write built: a project extracted
    from that card again shows them all, and is told so exactly."""
    if not cards_states:
        return
    data = _carried_load(assets_dir)
    data["states"].update(cards_states)
    _carried_save(assets_dir, data)


def states_to_save(assets_dir, edits, trees):
    """``{card: states}`` of *edits* on this project's *trees* (:func:`states_of`): worked out
    on the scene when it shows none of them, else the ones kept for them; none when neither."""
    data = _carried_load(assets_dir)
    out = {}
    for card, ops in (edits or {}).items():
        man = (trees or {}).get(card)
        if not ops or man is None:
            continue
        try:                                         # a save never fails on it
            to_apply(assets_dir, card, man, ops)     # the scene looked at first
            mine = not shown_ops(assets_dir, card)
            if mine:
                out[card] = states_of(man, ops)
        except Exception:                            # noqa: BLE001
            continue
        if not mine:
            st = _states_for(data["states"].get(card), ops)
            if st is not None and len(st["ops"]) == len(ops):
                out[card] = st
    return out


# ---------------------------------------------------------------------------------------------
# the whole look of a saved scene (Simon, 2026-12-21)
# ---------------------------------------------------------------------------------------------
# "are we saving all scene asset info? Yes.. Are we loading it all in and placing it correctly?
# YES.... And it goes wrong again and again and again."  His Kaiju Battle Select, saved from a
# project of the Heisei card (Nathan's build: a title and seven name pictures of his own, the
# cards drawn bigger, the game's EBIRAH line hidden) and loaded on a project of the stock 1.17
# card, had no title, the game's padlocks and line back and every card off by 26,52 px at 88 %:
# a file carried the edits made on top of the scene, never the scene they were made on.
#
# So a save also carries the scene as it looks with its edits (:func:`look_of`: every part's
# place, timeline and colour, the picture it draws), and a load onto a scene that looks
# otherwise (:func:`look_plan`) adds after the file's edits what makes it look the same: each
# part placed as saved (a ``look`` edit), each part the card here lacks added with its picture
# and timeline, each picture that differs picked, the parts in the saved order.  A load onto the
# scene it was saved from finds nothing to add.

#: where a file keeps the pictures of the parts its saved scenes draw
LOOK_DIR = "looks"


def _look_walk(man):
    """``[(node, parent id or None, its index among its siblings)]`` of manifest *man*, parents
    before their kids, in draw order."""
    out, seen = [], set()

    def run(kids, parent):
        for i, n in enumerate(kids):
            out.append((n, parent, i))
            for _s, oid in n["comps"]:
                o = man["objects"].get(str(oid)) or {}
                if o.get("kids") is not None and id(o) not in seen:
                    seen.add(id(o))
                    run(o["kids"], n["id"])
    run(man["root"]["kids"], None)
    return out


def _look_pic(man, n):
    """``(picture rel, w, h)`` of the one picture node *n* draws, else None."""
    objs = [man["objects"].get(str(oid)) or {} for _s, oid in n["comps"]]
    if len(objs) != 1 or objs[0].get("kind") != "Bitmap":
        return None
    o = objs[0]
    if not o.get("image") or not o.get("w") or not o.get("h"):
        return None
    return str(o["image"]), float(o["w"]), float(o["h"])


def _look_rect(man, n):
    for _s, oid in n["comps"]:
        o = man["objects"].get(str(oid)) or {}
        if o.get("kind") == "Text" and o.get("rect") is not None:
            return [_r(v) for v in o["rect"]]
    return None


def _img_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return tuple(int(v) for v in im.size)
    except Exception:                                # noqa: BLE001
        return None


def _drawn_map(img, want, pick, keep, w, h, own=False, own_box=None):
    """``((pw, ph), F)``: the size a bitmap of *w* x *h* draws its picture at (*img*, the file's
    own size; *pick* whether it is the Images tab's pick, *keep* its Keep size tick) and the
    affine *F* taking that picture's pixels into the bitmap's own units, by the rules the
    Scenes preview and the Write share (scene_render._picture / _kept_box, PAD-865/981/1301)."""
    from . import radium_grow, scene_render
    want = tuple(int(v) for v in want) if want else None
    img = tuple(int(v) for v in img)
    if pick:
        drawn = img if (keep or not want or img == want) else want
    else:
        drawn = img if (not want or img == want or scene_render.own_size(img, want)) else want
    box = scene_render._kept_box({"kind": "bitmap", "w": w, "h": h, "own": own,
                                  "own_box": own_box}, drawn, want)
    f = radium_grow.fit_box(drawn[0], drawn[1], *box) if box else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return drawn, tuple(float(v) for v in f)


def _pixel_rules(assets_dir):
    """A function ``(node, picture rel, w, h) -> ((pw, ph), F) or None`` for the pictures the
    project folder *assets_dir* draws now (:func:`_drawn_map`)."""
    from . import scene_render
    try:
        picks = scene_render.pending_pictures(assets_dir, bake=False) or {}
    except Exception:                                # noqa: BLE001
        picks = {}
    sizes = scene_render.picture_sizes(assets_dir)

    def rule(n, rel, w, h, incoming=None):
        own = bool(n.get("own"))
        if incoming is not None:
            size, keep, pick = incoming[0], incoming[1], True
            if len(incoming) > 2:                    # Simon (2026-12-22): placed as the file has it, not as mine was
                own = n["id"] in incoming[3] or bool(incoming[2])
        else:
            p = picks.get(rel) or {}
            path = p.get("path") or os.path.join(assets_dir, "images", *rel.split("/"))
            size, keep, pick = _img_size(path), bool(p.get("keep")), bool(p.get("path"))
        if not size:
            return None
        return _drawn_map(size, sizes.get(rel), pick, keep, w, h, own,
                          n.get("own_box"))
    return rule


def look_of(man, assets_dir=None):
    """What scene *man* (a preview manifest, its edits applied, :func:`mark_own_of` marked)
    shows: ``{"nodes": [{"id", "name", "parent", "i", "tr", "kf", "col"[, "pic": {"rel", "w",
    "h"[, "px", "pf"]}][, "rect"]}]}`` - with *assets_dir*, each picture's drawn size (``px``)
    and the fit into its bitmap (``pf``, :func:`_drawn_map`), so a load places its pixels."""
    rule = _pixel_rules(assets_dir) if assets_dir else None
    nodes = []
    for n, parent, i in _look_walk(man):
        rec = {"id": int(n["id"]), "name": n.get("name") or "", "parent": parent, "i": i,
               "tr": [[int(f), [_r(v) for v in m[:6]]] for f, m in n.get("tr") or ()],
               "kf": [[int(f), int(v)] for f, v in n.get("kf") or ()],
               "col": _col_fp(n.get("col")) if n.get("col") else []}
        pic = _look_pic(man, n)
        if pic:
            rec["pic"] = {"rel": pic[0], "w": pic[1], "h": pic[2]}
            got = rule(n, pic[0], pic[1], pic[2]) if rule else None
            if got:
                rec["pic"]["px"] = list(got[0])
                rec["pic"]["pf"] = [round(float(v), 7) for v in got[1]]
        rect = _look_rect(man, n)
        if rect is not None:
            rec["rect"] = rect
        nodes.append(rec)
    return {"nodes": nodes}


def scene_looks(assets_dir, edits, trees):
    """``{card: look}`` (:func:`look_of`) of the scenes *edits* edit, as this project shows them."""
    out = {}
    for card, ops in (edits or {}).items():
        man = (trees or {}).get(card)
        if not ops or not isinstance(man, dict):
            continue
        try:                                         # a save never fails on it
            shown = apply_manifest(man, to_apply(assets_dir, card, man, ops))[0]
            mark_own_of(shown, assets_dir, card)
            out[card] = look_of(shown, assets_dir)
        except Exception:                            # noqa: BLE001
            continue
    return out


def write_looks(z, assets_dir, looks, replaced=None):
    """Put each picture the parts of *looks* draw into the zip *z* (``looks/<rel>``); each
    part's ``pic`` names its member as ``file``.  One the file carries a replacement of
    (*replaced*, ``{images/... rel: {"file": member, ...}}``) names that member instead."""
    done = {}
    replaced = dict(replaced or {})
    # the Images tab's picks: a file that carries none of its own (Save edits) still carries
    # the picture each part DRAWS, so its size (``px``) and its picture agree
    from . import scene_render
    try:
        picks = scene_render.pending_pictures(assets_dir, bake=False) or {}
    except Exception:                                # noqa: BLE001
        picks = {}
    for look in looks.values():
        for rec in look["nodes"]:
            pic = rec.get("pic")
            rel = _safe_rel(pic["rel"]) if pic else None
            if rel is None:
                continue
            got = replaced.get("images/" + rel)
            if isinstance(got, dict) and got.get("file"):
                pic["file"], pic["replaced"] = got["file"], True
                continue
            pick = picks.get(rel) or {}
            src = pick.get("path") or os.path.join(assets_dir, "images", *rel.split("/"))
            if not os.path.isfile(src):
                continue
            if pick.get("path"):
                pic["keep"], pic["picked"] = bool(pick.get("keep")), True
                member = "%s/picks/%d/%s" % (LOOK_DIR, len(done),
                                             re.sub(r"[\\/:*?\"<>|]+", "_",
                                                    os.path.basename(src)) or "picture.png")
            else:
                member = LOOK_DIR + "/" + rel
            if src not in done:
                done[src] = member
                z.write(src, member)
            pic["file"] = done[src]


def read_looks(zip_path):
    """``{card: look}`` a file carries (``{}`` for a file saved before 2026-12-21)."""
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            data = json.loads(z.read(SHARE_MANIFEST).decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}
    looks = data.get("looks") if isinstance(data, dict) else None
    if not isinstance(looks, dict):
        return {}
    return {c: v for c, v in looks.items()
            if isinstance(v, dict) and isinstance(v.get("nodes"), list)}


def _man_look(n, op):
    """A ``look`` edit (or an added part's timeline) on manifest node *n*."""
    if op.get("tr"):
        n["tr"] = [[int(f), [float(v) for v in m]] for f, m in op["tr"]]
    if op.get("kf"):
        n["kf"] = [[int(f), int(v)] for f, v in op["kf"]]
    if "col" in op and op.get("op") == "look" or op.get("col"):
        n["col"] = [[int(f), [float(v) for v in m], [float(v) for v in a]]
                    for f, m, a in op.get("col") or ()]


def _tree_look(n, op):
    """A ``look`` edit (or an added part's timeline) on the card's scene node *n*."""
    if op.get("tr"):
        base = n.tracks[0][1] if n.tracks else [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        n.tracks = [(int(f), _m16_with(base, [float(v) for v in m])) for f, m in op["tr"]]
    if op.get("kf"):
        n.keyframes = [(int(f), int(v)) for f, v in op["kf"]]
    if "col" in op and op.get("op") == "look" or op.get("col"):
        n.colors = [(int(f), [float(v) for v in m], [float(v) for v in a])
                    for f, m, a in op.get("col") or ()]


def _boxed(tr, fx, fy):
    """Tracks *tr* with each picture's box *fx* times as wide and *fy* times as tall: the place a
    picture of another size takes to cover the box the saved one covered."""
    return [[f, [_r(m[0] * fx), _r(m[1] * fx), _r(m[2] * fy), _r(m[3] * fy), m[4], m[5]]]
            for f, m in tr]


def _same_tracks(a, b):
    ident = [[1, [1, 0, 0, 1, 0, 0]]]
    a, b = a or ident, b or ident
    return len(a) == len(b) and all(
        int(p[0]) == int(q[0]) and _near_affine([_r(v) for v in p[1][:6]], [_r(v) for v in q[1][:6]])
        for p, q in zip(a, b))


def _same_col(a, b):
    a, b = _col_fp(a), _col_fp(b)
    return len(a) == len(b) and all(
        p[0] == q[0] and all(_near(x, y) for x, y in zip(p[1] + p[2], q[1] + q[2]))
        for p, q in zip(a, b))


def _bytes_of(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _blob_size(blob):
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(blob)) as im:
            return tuple(int(v) for v in im.size)
    except Exception:                                # noqa: BLE001
        return None


def _inverse(m):
    a, b, c, d, tx, ty = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * tx + ic * ty), -(ib * tx + id_ * ty))


def _pixel_tracks(rec, drawn, fit):
    """The tracks that put the pixels of a picture drawn at *drawn* (``(pw, ph)``) and fitted
    by *fit* where the saved part *rec* put its own: saved track . saved fit . the scale from
    these pixels to the saved ones . this fit, inverted.  None when it cannot be worked out."""
    pic = rec.get("pic") or {}
    px, pf = pic.get("px"), pic.get("pf")
    inv = _inverse(fit)
    if not px or not pf or not drawn or inv is None:
        return None
    if [int(v) for v in px] == [int(v) for v in drawn] and all(abs(a - b) < 0.00051 for a, b in zip(pf, fit)):
        # the same picture fitted the same way: a file from before 2026-12-22 has the fit to 3 places only, and a
        # 4000 px wide card came back a pixel larger
        return [[int(f), [_r(v) for v in m]] for f, m in rec["tr"] or [[1, [1, 0, 0, 1, 0, 0]]]]
    sc = (px[0] / float(drawn[0]), 0.0, 0.0, px[1] / float(drawn[1]), 0.0, 0.0)
    tail = _composed(sc, inv)
    out = []
    for f, m in rec["tr"] or [[1, [1, 0, 0, 1, 0, 0]]]:
        full = _composed(_composed(tuple(m), tuple(pf)), tail)
        out.append([int(f), [_r(v) for v in full]])
    return out


def look_plan(assets_dir, zip_path, trees, card, look, replaced=None):
    """What makes scene *card* here (its edits as the project now has them) look like *look*
    (:func:`look_of`, saved in *zip_path*): ``{"ops": [edit, ...], "pictures": {images/rel here:
    {"file", "name", "keep"}}, "added": [names], "placed": n, "left": [(name, why)]}``.
    *replaced* (``{images/... rel here: {"file", "keep"}}``) are the pictures the file's own
    replacements pick here.  The pictures of the added parts are copied into ``images/`` (new
    names, nothing overwritten).  Nothing is changed when the scene already looks the same."""
    import zipfile
    man0 = (trees or {}).get(card)
    out = {"ops": [], "pictures": {}, "colors": {}, "added": [], "placed": 0, "left": [],
           "fresh": [], "hidden": []}
    if not isinstance(man0, dict) or not look:
        return out
    ops = ops_for(assets_dir, card)
    man = apply_manifest(man0, to_apply(assets_dir, card, man0, ops))[0]
    mark_own_of(man, assets_dir, card)
    here = {n["id"]: (n, parent) for n, parent, _i in _look_walk(man)}
    replaced = dict(replaced or {})
    rule = _pixel_rules(assets_dir)
    laid_own = own_size_nodes(assets_dir, card)
    idmap, new = {}, []
    with zipfile.ZipFile(zip_path) as z:
        members = set(z.namelist())
        sizes = {}

        def size_of(member):
            if member not in sizes:
                sizes[member] = _blob_size(z.read(member)) if member in members else None
            return sizes[member]

        # a part the scene here has under another id (PAD-1301: a node one of my adds made
        # is a node of the card's own in a project of the card built with it): the one part
        # of that name in the same group that no part of the file has the id of
        saved_ids = {rec["id"] for rec in look["nodes"]}
        spare = {}
        for hid, (n, parent) in here.items():
            if hid not in saved_ids and n.get("name"):
                spare.setdefault(n["name"], []).append(hid)
        for rec in look["nodes"]:
            nid, name = rec["id"], rec.get("name") or ""
            got = here.get(nid)
            pic = rec.get("pic") or None
            if got is None or (got[0].get("name") or "") != name:
                same = spare.get(name) or []
                want_parent = idmap.get(rec.get("parent")) if rec.get("parent") is not None \
                    else None
                same = [h for h in same if here[h][1] == want_parent]
                if len(same) == 1 and name:
                    spare[name].remove(same[0])
                    if here[same[0]][0].get("added"):
                        # one of my adds: what it draws is PAD-1301's (scene_share
                        # _swap_added), and it stays as my edits place it
                        idmap[nid] = same[0]
                        continue
                    got = here[same[0]]
            if got is not None and (got[0].get("name") or "") == name:
                hid = got[0]["id"]
                idmap[nid] = hid
                nid = hid
                n = got[0]
                hp = _look_pic(man, n)
                incoming = None
                if pic and hp:
                    mine = replaced.get("images/" + hp[0])
                    if isinstance(mine, dict) and mine.get("file") in members:
                        incoming = (size_of(mine["file"]), bool(mine.get("keep")), bool(mine.get("place_own")),
                                    laid_own)
                    elif pic.get("file") in members and not pic.get("replaced"):
                        # the picture it draws: the saved one, when it differs from this one
                        blob = z.read(pic["file"])
                        if ((pic.get("picked") or os.path.basename(hp[0]) != os.path.basename(
                                pic["rel"])) and _bytes_of(
                                os.path.join(assets_dir, "images", *hp[0].split("/"))) != blob):
                            keep = (bool(pic["keep"]) if "keep" in pic
                                    else size_of(pic["file"]) != (int(hp[1]), int(hp[2])))
                            out["pictures"]["images/" + hp[0]] = {
                                "file": pic["file"], "name": os.path.basename(
                                    pic["file"] if pic.get("picked") else pic["rel"]),
                                "keep": keep}
                            incoming = (size_of(pic["file"]), keep, False, laid_own)
                tr = rec["tr"]
                if pic and hp:
                    drawn = rule(n, hp[0], hp[1], hp[2],
                                 incoming if incoming and incoming[0] else None)
                    placed = _pixel_tracks(rec, drawn[0], drawn[1]) if drawn else None
                    if placed is not None:
                        tr = placed
                    elif abs(hp[1] - pic["w"]) > 0.5 or abs(hp[2] - pic["h"]) > 0.5:
                        tr = _boxed(tr, pic["w"] / hp[1], pic["h"] / hp[2])
                op = {"op": "look", "node": nid}
                if not _same_tracks(n.get("tr"), tr):
                    op["tr"] = tr
                if [list(k) for k in n.get("kf") or ()] != rec["kf"] and rec["kf"]:
                    op["kf"] = rec["kf"]
                if not _same_col(n.get("col"), rec["col"]):
                    op["col"] = rec["col"]
                if len(op) > 2:
                    new.append(op)
                    out["placed"] += 1
                rect = rec.get("rect")
                hr = _look_rect(man, n)
                if rect is not None and hr is not None and (
                        len(rect) != len(hr) or not all(_near(x, y) for x, y in zip(rect, hr))):
                    new.append({"op": "text_rect", "node": nid, "rect": list(rect)})
                continue
            # a part this scene does not have: added with its picture and its whole timeline
            parent = rec.get("parent")
            if parent is not None and parent not in idmap:
                out["left"].append((name or str(nid), "its group is not on this card"))
                continue
            if not pic or pic.get("file") not in members:
                out["left"].append((name or str(nid), "it is not a single picture"))
                continue
            blob = z.read(pic["file"])
            size = size_of(pic["file"])
            if not size:
                out["left"].append((name or str(nid), "its picture cannot be read"))
                continue
            rel = _copy_in(assets_dir, blob, pic["rel"] if not pic.get("replaced") else
                           "scene_textures/" + os.path.basename(pic["file"]))
            tr = _pixel_tracks(rec, size, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
            if tr is None:
                tr = _boxed(rec["tr"], pic["w"] / size[0], pic["h"] / size[1])
            aid = new_id(man, ops + new)
            idmap[nid] = aid
            out["fresh"].append(nid)
            add = {"op": "add_picture", "parent": idmap.get(parent) if parent is not None
                   else None, "index": rec["i"], "id": aid, "name": name or "Part",
                   "image": rel, "w": size[0], "h": size[1], "x": 0, "y": 0,
                   "tr": tr, "kf": rec["kf"] or [[1, 1]], "col": rec["col"]}
            # the file's replacement of it keeps its color switch and profile
            theirs = replaced.get("images/" + pic["rel"]) if pic.get("replaced") else None
            if isinstance(theirs, dict) and theirs.get("color"):
                add["color"] = True
                out["colors"][rel] = {"color": True, "profile": theirs.get("profile")}
            new.append(add)
            out["added"].append(name or str(nid))
    # PAD-2237: a part this card has that the saved scene does not (a card built with a part
    # of its own, Heisei's title on a scene saved from a stock project) is hidden, or the load
    # looks otherwise.  Not one of my own adds (my edits draw those), not one inside a part
    # that is hidden with it, not one hidden already.
    matched = set(idmap.values())
    for hid, (n, parent) in here.items():
        if hid in matched or n.get("added") or (parent is not None and parent not in matched):
            continue
        if n.get("kf") and _look_hides({"kf": n["kf"]}):
            continue
        new.append({"op": "look", "node": hid, "kf": [[1, 0]]})
        out["hidden"].append(n.get("name") or str(hid))
    # the parts in the saved order, each among the ones its group has here
    cur = apply_manifest(man, new)[0]
    order = {}
    for rec in look["nodes"]:
        if rec["id"] in idmap:
            order.setdefault(idmap.get(rec["parent"]) if rec["parent"] is not None else None,
                             []).append(idmap[rec["id"]])
    for parent, want in order.items():
        kids = _man_kids_of(cur, _man_index(cur), parent)
        if kids is None:
            continue
        have = [k["id"] for k in kids]
        slots = [i for i, k in enumerate(have) if k in set(want)]
        target = list(have)
        for i, k in zip(slots, [w for w in want if w in set(have)]):
            target[i] = k
        for i, k in enumerate(target):
            if have[i] != k:
                op = {"op": "order", "node": k, "index": i}
                new.append(op)
                cur = apply_manifest(cur, [op])[0]
                kids = _man_kids_of(cur, _man_index(cur), parent)
                have = [x["id"] for x in kids]
    out["ops"] = new
    return out


def _look_hides(op):
    """Whether a ``look`` edit's keyframes keep its node hidden all the way through."""
    kf = op.get("kf") or ()
    return bool(kf) and all(int(v) == 0 for _f, v in kf)


def _copy_in(assets_dir, blob, rel):
    """*blob* put in the project under ``images/`` as *rel*, or a new name beside it when one of
    that name holds other bytes; returns the rel used."""
    rel = _safe_rel(rel) or "scene_textures/look.png"
    stem, ext = os.path.splitext(rel)
    new, n = rel, 2
    while True:
        dest = os.path.join(assets_dir, "images", *new.split("/"))
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(blob)
            _tidy(dest)
            return new
        if _bytes_of(dest) == blob:
            return new
        new, n = "%s_%d%s" % (stem, n, ext), n + 1


def load_looks(assets_dir, zip_path, trees, cards=None, replaced=None):
    """After a file's edits are loaded: each scene of *cards* (cards here; None: every one the
    file has a look of) made to look as the file saved it (:func:`look_plan`), its edits kept.
    Returns ``({card here: plan}, {images/rel: picture to pick}, {added picture rel: its color
    switch and profile})``: both go in with the file's own (:func:`scene_share.import_extras`,
    its ``pictures`` and ``added``)."""
    looks = read_looks(zip_path)
    if not looks:
        return {}, {}, {}
    find = card_finder(looks.keys())
    edits = load(assets_dir)
    plans, pictures, colors = {}, {}, {}
    for card in (cards if cards is not None else list(trees or {})):
        src = find(card)
        if src is None or card not in (trees or {}) or not edits.get(card):
            continue
        plan = look_plan(assets_dir, zip_path, trees, card, looks[src], replaced)
        if plan["ops"] or plan["pictures"]:
            plans[card] = plan
            pictures.update(plan["pictures"])
            colors.update(plan["colors"])
            if plan["ops"]:
                # the file's own edits of a part this card lacks did nothing here: the part is
                # added as it looked instead
                gone = set(plan["fresh"])
                edits[card] = [op for op in edits[card] if not (
                    op.get("node") in gone and op.get("op") not in _MAKES)] + plan["ops"]
    if any(p["ops"] for p in plans.values()):
        save(assets_dir, edits)
        note_shown(assets_dir, {c: trees[c] for c in plans}, edits=edits)
    return plans, pictures, colors
