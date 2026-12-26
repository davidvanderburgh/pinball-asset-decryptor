"""PAD-2041: what the Modes tab's views of a Jersey Jack, Pinball Brothers or Spooky blocks mode ask the app for.

Spike 2's views (Rule cards, Story, Playfield, Shot table, Timeline, Node graph, Script) draw the program the page
already holds; only the Script text and the playfield come from the app. Each maker's tab mixin answers them
(``<ns>_blocks_script``, ``<ns>_blocks_read_script``, ``<ns>_blocks_playfield``) through these, over its own block
catalogue (a block_modes module: JJP's, or the copy PB and Spooky extend).
"""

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


def lamp_playfield(xy, why):
    """PAD-2369: the Light shows page's field from a port's ``lamp_xy``: each lamp at its place, any colour; no
    picture of the playfield."""
    return dict(plain_playfield(why), inserts=[
        {"name": n, "x": p[0], "y": p[1], "mono": False, "own": "", "shots": []} for n, p in sorted(xy.items())])
