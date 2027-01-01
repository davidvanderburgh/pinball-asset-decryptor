"""Why a block is greyed in the Blocks palette of a Jersey Jack, Pinball Brothers, Spooky, Barrels of Fun, American
Pinball or Dutch Pinball game (PAD-2369).

These makers share one list of blocks (plugins/jjp/block_modes.py). What a game can play is its maker's ``has``
({hats, ops, values, conds}); :func:`explain` adds ``off``, the same four groups holding {block: reason} for every other
block, so the palette shows each block it leaves out together with its reason. A reason is one plain sentence the user
reads as the block's tip.

``engine`` is the runtime that plays the blocks: jjp, pb, proc, unity, godot or pinheck.
"""

GROUPS = (("hats", "HATS"), ("ops", "OPS"), ("values", "VALUES"), ("conds", "CONDS"))

_LAMPS = "PAD has found no lamps in this game that a mode can light."
_BALLS = "This game does not tell PAD how many balls are in play."
_MODES = "This game does not tell PAD which of its own modes are running."
_PLACE = "PAD has found no way to run a mode in place of one of this game's own."
_FLASH = "This game's modes live in its program chip, which has no room for sound or video files."
_CABINET = "This game reads its flipper buttons on a separate board, so a mode cannot use them for a menu."
_VIDEO = "Video modes do not run on this game."

#: the reason for a block, whatever the game
WHY = {
    "score_weapon": "Only The Godfather has a weapon multiplier.",
    "weapon_mult": "Only The Godfather has a weapon multiplier.",
    "lamp_fitted": "Every lamp in this game's list is on the machine, so there is nothing to check.",
    "show": "PAD does not know where this game's lamps are on the playfield, so it cannot draw a show across them.",
    "game_show": "PAD has found no light shows of the game's own that a mode can play.",
    "light_show": "This game has no row of numbered lamps for a show to run along.",
    "light_show_off": "This game has no row of numbered lamps for a show to run along.",
    "jjp_coil": "PAD has found no coils in this game that a mode can fire.",
    "drop": "This game has no drop targets that a coil can move.",
    "drop_hit": "This game has no drop targets that PAD can read.",          # PAD-2789
    "drops": "This game has no drop targets that PAD can read.",             # PAD-2748
    "game_mode": _PLACE, "place_pass": _PLACE,
    "played": _MODES, "stock": _MODES, "all_played": _MODES,
    "drain": _BALLS, "balls": _BALLS, "multiball": _BALLS,
    "ball_save": "PAD has found no ball saver in this game that a mode can start.",
    "ball_save_stop": "PAD has found no way to stop a ball save in this game.",          # PAD-2743
    "ball_save_on": "PAD has found no way to tell whether this game's ball save is on.",
    "ball_saved": "PAD has found no way to tell when this game saves a ball.",
    "music": "PAD has found no way to stop and start this game's music.",
    "flippers": "PAD has found no safe way to switch this game's flippers off and on.",
    "menu_open": "PAD has not found the buttons a menu needs in this game.",
    "menu_close": "PAD has not found the buttons a menu needs in this game.",
    "menu_pick": "PAD has not found the buttons a menu needs in this game.",
    "video_done": _VIDEO, "video_result": _VIDEO, "video_playing": _VIDEO,
}
#: a game with no lamps at all: for every lamp block
LAMP_BLOCKS = ("jjp_lamp", "jjp_lamp_fade", "jjp_lamp_off", "lights_off", "light_mode", "unlight_mode", "light_show",
               "light_show_off", "show", "lit", "lamp_fitted")
#: the reason that is the runtime's
ENGINE_WHY = {
    "pb": {
        "flippers": "This game's board can only switch every coil off at once, not just the flippers.",
    },
    "proc": {
        "clip": "This game's screen is drawn by a program of its own that takes a mode's words but no video.",
    },
    "pinheck": {
        "menu_open": _CABINET, "menu_close": _CABINET, "menu_pick": _CABINET,
        "clip": _FLASH, "sound": _FLASH, "music": _FLASH,
        "hold_ball": "The game's own program kicks the balls out, and a mode cannot stop it.",
        "music_duck": "This game does not tell a mode when a callout ends, so its music cannot be held down.",
        "flippers": "This game's flippers cannot be switched off by a mode.",
        "setting": "This game has no settings page for a mode.",
        "all_played": "This game does not tell PAD which of its own modes were played.",
        "online_add": "This game's board has no network connection.",
    },
}
#: said for a block with no reason above: a test holds that no game shows it
FALLBACK = "This game cannot run this block."


def why(engine, port, block):
    """The reason *block* is left out on a game of this runtime."""
    if block in LAMP_BLOCKS and not has_lamps(port):
        return _LAMPS
    return ENGINE_WHY.get(engine, {}).get(block) or WHY.get(block) or FALLBACK


def has_lamps(port):
    port = port or {}
    return bool(port.get("lamps") or port.get("lamp_ids"))


def explain(names, port, engine, full):
    """*names* (what a maker's ``blocks_names`` made, its ``has`` in it) with ``off``: the reason for each block of
    *full* (a module or object with HATS, OPS, VALUES, CONDS) the game does not play."""
    has = {g: list((names.get("has") or {}).get(g) or ()) for g, _ in GROUPS}
    if not names.get("strips"):
        has["ops"] = [o for o in has["ops"] if o not in ("light_show", "light_show_off")]
    off = {g: {b: why(engine, port, b) for b in getattr(full, attr) if b not in has[g]} for g, attr in GROUPS}
    return {**names, "has": has, "off": off}
