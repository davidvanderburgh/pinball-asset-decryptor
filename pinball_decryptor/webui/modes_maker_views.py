"""PAD-2041: what the Modes tab's views of a Jersey Jack, Pinball Brothers or Spooky blocks mode ask the app for.

Spike 2's views (Rule cards, Story, Playfield, Shot table, Timeline, Node graph, Script) draw the program the page
already holds; only the Script text and the playfield come from the app. Each maker's tab mixin answers them
(``<ns>_blocks_script``, ``<ns>_blocks_read_script``, ``<ns>_blocks_playfield``) through these, over its own block
catalogue (a block_modes module: JJP's, or the copy PB and Spooky extend).
"""

from ..core import shot_places as SP
from ..plugins.stern import mode_script as MS


def script_text(bm, program):
    """The Script page's text: ``program`` as a script over ``bm``'s blocks, its settings left at their defaults left
    out. ``{"text"}``."""
    return {"text": MS.to_script(bm.normalize(program or {}), defaults=bm.normalize({}), kit=bm)}


def read_script(bm, text):
    """The program typed script text is: ``{"program"}``, or ``{"error", "line"}`` saying what is wrong and where."""
    try:
        return {"program": bm.normalize(MS.from_script(str(text or ""), kit=bm))}
    except MS.ScriptError as e:
        return {"error": str(e), "line": e.line}
    except (ValueError, TypeError, RecursionError, MemoryError) as e:   # literal_eval on something odd
        return {"error": "this text could not be read: %s" % e, "line": 0}


def plain_playfield(why):
    """A playfield with no picture and no lamp places: the Playfield page lists the game's switches beside it."""
    return {"art": "", "w": 300, "h": 600, "plain": True, "game": "", "lens": {}, "look": "rgb", "cvd": "",
            "why": why, "inserts": []}


def shot_playfield(port, own, why):
    """PAD-2574: the Playfield page's field: the game's lamps and shots where core/shot_places.py has them, and the flippers
    a picked shot's path starts from. *own*: title.cfg's ``shot_lamp`` lines; *why*: what to say when nothing is placed.
    No picture of the playfield."""
    got = SP.field(port, own)
    if not got["inserts"]:
        return plain_playfield(why)
    return dict(plain_playfield(SP.why(got)), w=got["w"], h=got["h"], inserts=got["inserts"], aim=got["aim"],
                why_lights=SP.why_lights(got))


def lamp_playfield(port, none):
    """PAD-2635: the lights a title's Lamp colors show on: :func:`shot_playfield`'s with ``full`` on the ones that change
    colour. *none*: the sentence for a game whose lights have no place."""
    out = shot_playfield(port, "", "")
    own = (port or {}).get("rgb_lamps")                     # None = every light of the game's
    rgb = None if own is None else {str(n) for n in own}
    out["inserts"] = [dict(i, full=rgb is None or i["name"] in rgb) for i in out["inserts"] if not i.get("sw")]
    return dict(out, no_lights=none)
