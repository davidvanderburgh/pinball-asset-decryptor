"""A blocks value or condition in words, for the log line a "Write ... in the log" block writes (PAD-2413).

The compilers name the logged item with these, so the log reads "shots = 4" or "the mode is lit = yes". They are the
Blocks editor's own words (webui modes_views.js valWords / condWords), in plain ASCII: a machine's log is.
"""
#: the longest name a log line gives an item
NAME_MAX = 60
#: the same for a condition: its line is stored whole, so " = yes" has to fit too
COND_NAME_MAX = NAME_MAX - 6

_PLAIN = {
    "scored": "times it has scored", "total": "points so far", "secs_left": "seconds left", "balls": "balls in play",
    "player": "the player up", "women_mult": "the Bond Women multiplier", "combo_chain": "combos in a row",
    "all_played": "the modes the player has played", "weapon_mult": "the weapon multiplier",
    "running": "the mode is running", "stock": "a game mode of its own runs", "can_start": "the mode could start now",
    "lit": "the mode is lit", "ball_save_on": "ball save is on", "shields_away": "the shield targets face away", "video_playing": "its video mode is playing",
}
_ITS_VIDEO = {"won": "whether its video mode was won", "score": "its video mode's score",
              "paid": "what its video mode paid"}


def value_words(e):
    """The value or condition *e* in words, whole."""
    if not isinstance(e, dict):
        return "?"
    k = e.get("k")

    def name(key):
        return str(e.get(key) or "?")
    if k in _PLAIN:
        return _PLAIN[k]
    if k == "num":
        return str(e.get("v"))
    if k == "var":
        return name("name")
    if k == "hits":
        return "hits of " + name("shot")
    if k == "mode_hits":
        return "hits of %s since it started" % name("shot")
    if k == "timer_left":
        return "ms left on " + name("timer")
    if k == "menu_pick":
        return "the item picked from " + name("menu")
    if k == "combo_steps":
        return "shots made of " + name("combo")
    if k == "setting":
        return "the setting " + name("key")
    if k == "played":
        return "the player has played " + name("mode")
    if k == "drops":                                                                 # PAD-2739
        bank = "drop targets" if e.get("what") in (None, "", "*") else "%s drop targets" % name("what").replace("_", " ")
        if e.get("target"):
            return "%s: target %s is %s" % (bank, e["target"], e.get("state") or "down")
        return "%s are %s" % (bank, {"down": "all down", "some": "partly down", "up": "all up"}.get(e.get("state") or "down", "all down"))
    if k == "lamp_fitted":
        return name("lamp") + " is on this machine"
    if k == "video_result":
        what = str(e.get("what") or "")
        if not e.get("video"):
            return _ITS_VIDEO.get(what or "won", what.replace("_", " "))
        what = what or "phases_won"
        nth = " %s" % (e.get("phase") or 1) if what == "phase_won" else ""
        return "%s%s of the video mode %s" % (what.replace("_", " "), nth, e["video"])
    if k == "op":
        return "(%s %s %s)" % (value_words(e.get("a")), e.get("op"), value_words(e.get("b")))
    if k == "cmp":
        return "%s %s %s" % (value_words(e.get("a")), e.get("op"), value_words(e.get("b")))
    if k in ("and", "or"):
        return "%s %s %s" % (value_words(e.get("a")), k, value_words(e.get("b")))
    if k == "not":
        return "not (%s)" % value_words(e.get("a"))
    return "?"


def log_name(b, cap=NAME_MAX):
    """What a log block *b* that writes data calls it: the block's own text, or the item in words."""
    return (str(b.get("text") or "").strip() or value_words(b.get("value")))[:cap]
