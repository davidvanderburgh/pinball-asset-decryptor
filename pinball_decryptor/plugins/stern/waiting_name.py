"""PAD-2845: the waiting player's name line on the score panel, kept inside its frame.

The score panel's box for a player who is not up (``InActivePlayer_Username_Instance``, one for
each player and layout) is as wide as its frame, and the Text in it neither wraps nor shrinks.
The game writes ``PLAYER 2 - LOG IN`` there, which is wider than the scene's own stand-in words,
so its ends are cut off. A practice game for two players shows that line all the time.

On a card built with practice mode on, the Write turns on the Text's ScaleToBounds (the words
shrink to fit the box; shorter ones are drawn as before) and takes :data:`INSET` px off each end
of the box. PAD-1338 measured the same change, made by hand, on Godzilla.

The scene's own name for the node finds it, so every Spike 2 game with this panel gets it
(Godzilla, Jaws, John Wick, Foo Fighters, Venom, Rush). A line whose box or flow the project
edits itself is left to the project. A line that already shrinks is left alone, so a project
extracted from a card built this way is not narrowed twice.
"""

import json
import os

#: the scene's name of the line
NODE = "InActivePlayer_Username_Instance"
#: px taken off each end of the box: the frame's end caps (player 4's leans in the furthest on Godzilla)
INSET = 16
#: the project's own edits that settle the line's box or flow
OWN_OPS = ("text_rect", "text_flow")


def on(assets_dir):
    """Whether the project's card is built with practice mode."""
    from . import service_menu
    return bool(assets_dir) and service_menu.MSEL_KEY in service_menu.on_keys(assets_dir)


def lines(man):
    """``{node id: rect}``: the waiting players' name lines of scene manifest *man* that do not
    shrink to fit their box."""
    from .score_colours import _nodes
    out = {}
    if not isinstance(man, dict) or "root" not in man:
        return out
    for n in _nodes(man):
        if n.get("name") != NODE:
            continue
        for _s, oid in n.get("comps") or ():
            o = man["objects"].get(str(oid)) or {}
            if o.get("kind") == "Text" and o.get("rect") and not o.get("fit"):
                out[n["id"]] = list(o["rect"])
    return out


_FOUND = {}          # {scene tree file: (its size and time, {card path: lines})}: a Write asks three times


def in_project(assets_dir):
    """``{card path: lines}`` of the project's scenes that have such a line."""
    from . import engine
    path = os.path.join(assets_dir, *engine._TEXTURE_DIR, engine._SCENE_TREE_MANIFEST)
    try:
        st = os.stat(path)
        key = (st.st_size, st.st_mtime_ns)
        if _FOUND.get(path, (None,))[0] != key:
            with open(path, "rb") as f:
                data = f.read()
            trees = json.loads(data) if NODE.encode() in data else {}
            found = {c: lines(man) for c, man in trees.items()}
            _FOUND.clear()
            _FOUND[path] = key, {c: ln for c, ln in found.items() if ln}
    except (OSError, ValueError, AttributeError):
        return {}
    return _FOUND[path][1]


def scene_ops(found, ops=()):
    """The scene edits that keep the lines *found* (:func:`lines`) inside their frames; *ops* are
    the project's own edits of the scene."""
    own = {str(op.get("node")) for op in ops or () if op.get("op") in OWN_OPS}
    out = []
    for nid, (left, top, right, bottom) in sorted((found or {}).items()):
        if str(nid) in own:
            continue
        out.append({"op": "text_flow", "node": nid, "wrap": False, "fit": True})
        if right - left > 4 * INSET:
            out.append({"op": "text_rect", "node": nid,
                        "rect": [left + INSET, top, right - INSET, bottom]})
    return out
