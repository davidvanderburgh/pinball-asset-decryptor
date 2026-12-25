"""PAD-2440: show every clip of a Spike 2 card's in-game video player at full frame.

DoomWalrus666: "I edited my videos to be seen full frame of the edit, so artificially zooming it in game may not be
ideal."  Godzilla plays its 598 in-game clips on one player, and that player's scene has a labelled frame for each way
to show one: Normal 1.00x, ScoreFrame 1.065x, SquareCrop 1.29x, LetterboxCrop 1.32x.  The game's code picks the label
at every play, so the zoom belongs to the moment and not to the clip: nothing in the scene takes it off one clip (the
program's code can, :mod:`.clip_full_frame`).  It can be taken off the player: every label gets Normal's own place and
size.

The change is one ``look`` edit (:mod:`.scene_edit`) on the player's node, marked :data:`MARK`, kept with the project's
other Scenes edits, so the Scenes tab shows it, the Write builds it, and :mod:`.video_sizes` reads the zoom as gone."""
from __future__ import annotations

from . import scene_edit

MARK = "full_frame"
NORMAL = "Normal"
#: a crop counts as a zoom past this
EPS = 0.01


def _zoomed_node(man):
    """``(node, [(label, zoom)], clips)`` of the root's video player whose labels show it bigger than Normal, or None."""
    root = man.get("root") or {}
    labels = {str(lab): int(f) for lab, f in root.get("labels") or ()}
    if NORMAL not in labels:
        return None
    objs = man.get("objects") or {}
    for n in root.get("kids") or ():
        clips = [c for _s, oid in n.get("comps") or ()
                 for o in (objs.get(str(oid)) or {},) if o.get("kind") == "Video"
                 for c in o.get("clips") or ()]
        tracks = {int(f): m for f, m in n.get("tr") or ()}
        base = tracks.get(labels[NORMAL])
        if not clips or not base or not base[0]:
            continue
        crops = [(lab, tracks[f][0] / base[0]) for lab, f in sorted(labels.items(), key=lambda x: x[1]) if f in tracks]
        if any(z > 1 + EPS for _lab, z in crops):
            return n, crops, clips
    return None


def players(assets_dir):
    """``[(card path, node, crops, clips)]``: the stock players this option is for."""
    out = []
    for card, man in sorted((scene_edit.trees_of(assets_dir) or {}).items()):
        got = _zoomed_node(man) if isinstance(man, dict) else None
        if got:
            out.append((card,) + got)
    return out


def _marked(op):
    return isinstance(op, dict) and bool(op.get(MARK))


def state(assets_dir):
    """``{"clips", "most", "on"}`` for the Video tab, or None when no player of the project zooms its clips."""
    found = players(assets_dir) if assets_dir else []
    edits = scene_edit.load(assets_dir) if assets_dir else {}
    if not found:
        # a card read back after a Write has no zoom left, while the project still asks for full frame
        on = any(_marked(op) for ops in edits.values() for op in ops)
        return {"clips": 0, "most": 1.0, "on": True} if on else None
    return {"clips": sum(len(clips) for _c, _n, _z, clips in found),
            "most": round(max(z for _c, _n, crops, _k in found for _lab, z in crops), 2),
            "on": all(any(_marked(op) for op in edits.get(card) or ()) for card, *_ in found)}


def set_on(assets_dir, on):
    """Turn full frame on or off for the project; the number of clips it is about."""
    found = players(assets_dir)
    edits = scene_edit.load(assets_dir)
    if not on:
        edits = {card: [op for op in ops if not _marked(op)] for card, ops in edits.items()}
    for card, node, _crops, _clips in found:
        ops = [op for op in edits.get(card) or () if not _marked(op)]
        if on:
            labels = {str(lab): int(f) for lab, f in _root_labels(assets_dir, card)}
            tracks = [[int(f), list(m)] for f, m in node["tr"]]
            base = next(m for f, m in tracks if f == labels[NORMAL])
            # first of the scene's edits: a move or resize of the player made in the Scenes tab still goes on top
            ops.insert(0, {"op": "look", "node": node["id"], "tr": [[f, list(base)] for f, _m in tracks],
                           "col": node.get("col") or [], MARK: True})
        if ops:
            edits[card] = ops
        else:
            edits.pop(card, None)
    scene_edit.save(assets_dir, edits)
    return sum(len(clips) for *_x, clips in found)


def _root_labels(assets_dir, card):
    return ((scene_edit.trees_of(assets_dir) or {}).get(card, {}).get("root") or {}).get("labels") or ()
