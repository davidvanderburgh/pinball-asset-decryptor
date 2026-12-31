"""PAD-611: a blocks program in plain words - what every view mockup writes on its cards.

One sentence per block, value, condition and hat, for every kind the blocks have (tests/test_pad611_mode_script.py
checks none falls through to the catch-all), so a view built on these never meets a block it cannot show.
"""
from pinball_decryptor.core import ball_save as BS
from pinball_decryptor.plugins.stern import block_modes as BM

COLOR_NAMES = {"#ffd000": "yellow", "#00a0ff": "blue", "#ff0000": "red", "#00c040": "green", "#ffffff": "white",
               "#ff7800": "orange", "#a040ff": "purple"}
PATTERN_WORDS = {"solid": "solid", "blink": "blinking", "pulse": "pulsing", "chase": "chasing",
                 "hurry": "blinking faster as time runs out", "off": "dark"}


def colour(c):
    return COLOR_NAMES.get(str(c or "").lower(), str(c or ""))


def points(v):
    if isinstance(v, dict) and v.get("k") == "num" and isinstance(v.get("v"), int):
        return "{:,}".format(v["v"])
    return val(v)


def val(e):
    """A value in words."""
    if not isinstance(e, dict):
        return "?" if e is None else str(e)
    k = e.get("k")
    if k == "num":
        v = e.get("v")
        return "{:,}".format(v) if isinstance(v, int) and abs(v) >= 10000 else str(v)
    if k == "var":
        return str(e.get("name") or "?")
    if k == "hits":
        return "hits of %s this ball" % (e.get("shot") or "?")
    if k == "mode_hits":                                                     # PAD-721
        return "hits of %s since it started" % (e.get("shot") or "?")
    if k == "scored":
        return "shots scored in the mode"
    if k == "total":
        return "points so far"
    if k == "secs_left":
        return "seconds left"
    if k == "balls":
        return "balls in play"
    if k == "player":
        return "the player up"
    if k == "women_mult":                                                    # PAD-889
        return "the Bond Women multiplier"
    if k == "timer_left":
        return "ms left on %s" % (e.get("timer") or "?")
    if k == "menu_pick":                                             # PAD-1404
        return "the item picked from %s" % (e.get("menu") or "?")
    if k == "video_result":                                          # PAD-1668
        what = str(e.get("what") or "phases_won").replace("_", " ")
        if e.get("what") == "phase_won":
            what += " %s" % (e.get("phase") or 1)
        return "%s of the video mode %s" % (what, e.get("video") or "?")
    if k == "combo_chain":                                           # PAD-708
        return "combos in a row"
    if k == "combo_steps":
        return "shots made of the combo %s" % (e.get("combo") or "?")
    if k == "op":
        bits = {"&": "AND", "|": "OR", "^": "XOR", "&~": "AND NOT", "<<": "shift left", ">>": "shift right"}
        if e.get("op") in bits:                                                     # PAD-2267
            return "(%s %s %s)" % (val(e.get("a")), bits[e.get("op")], val(e.get("b")))
        sym = {"*": "×", "/": "÷", "-": "−"}.get(e.get("op"), e.get("op"))
        return "%s %s %s" % (val(e.get("a")), sym, val(e.get("b")))
    return cond(e)


def cond(e):
    """A condition in words."""
    if not isinstance(e, dict):
        return "?"
    k = e.get("k")
    if k == "cmp":
        a, b = e.get("a") or {}, e.get("b") or {}
        if (a.get("k") == "op" and a.get("op") in ("&", "|", "^", "&~") and e.get("op") in ("!=", "=")
                and b.get("k") == "num" and b.get("v") == 0):                      # PAD-2267
            return "%s is %s" % (val(a), "true" if e["op"] == "!=" else "false")
        sym = {">=": "≥", "<=": "≤", "!=": "≠", "=": "="}.get(e.get("op"), e.get("op"))
        return "%s %s %s" % (val(e.get("a")), sym, val(e.get("b")))
    if k == "and":
        return "%s and %s" % (cond(e.get("a")), cond(e.get("b")))
    if k == "or":
        return "%s or %s" % (cond(e.get("a")), cond(e.get("b")))
    if k == "not":
        return "not (%s)" % cond(e.get("a"))
    if k == "running":
        return "the mode is running"
    if k == "stock":
        return "one of the game's own modes runs"
    if k == "can_start":
        return "the mode could start now"
    if k == "lit":
        return "the mode is lit"
    if k == "ball_save_on":                                          # PAD-2743
        return "ball save is on"
    if k == "shields_away":
        return "the shield targets face away"
    if k == "drops":                                                                # PAD-2739
        bank = "drop targets" if e.get("what") in (None, "", "*") else "%s drop targets" % str(e["what"]).replace("_", " ")
        if e.get("target"):
            return "%s: target %s is %s" % (bank, e["target"], e.get("state") or "down")
        return "%s are %s" % (bank, {"down": "all down", "some": "partly down", "up": "all up"}.get(e.get("state") or "down", "all down"))
    return val(e)


def _ms(v):
    if isinstance(v, dict) and v.get("k") == "num" and isinstance(v.get("v"), int):
        ms = v["v"]
        return ("%g s" % (ms / 1000.0)) if ms >= 1000 else "%d ms" % ms
    return val(v) + " ms"


def _my(b):
    """PAD-2711: a block of the user's own: its name as its id has it, and what it is given."""
    name = str(b.get("block") or "?").rsplit("_", 1)[0].replace("_", " ")
    given = [b["in%d" % n] for n in range(1, 10) if b.get("in%d" % n) is not None]
    return "%s%s" % (name[:1].upper() + name[1:],
                     " (%s)" % ", ".join(val(v) if isinstance(v, dict) else str(v) for v in given) if given else "")


#: op -> words (b -> str); every op in block_modes.STATEMENTS but "if" (a branch, not a sentence)
def _disc(b):
    """PAD-2742: the spinning disc block in words."""
    what = b.get("what") or "both"
    if b.get("to") == "stop":
        return {"disc": "Stop the disc", "magnet": "Turn off the disc's magnet"}.get(what, "Stop the disc and its magnet")
    said = {"disc": "Spin the disc", "magnet": "Turn on the disc's magnet"}.get(what, "Spin the disc with its magnet on")
    if what != "magnet":
        said += {"cw": " clockwise", "ccw": " counterclockwise"}.get(b.get("dir") or "", "")
    said += " for %s" % _ms(b.get("ms"))
    if b.get("pulse") == "pulses":
        said += ", in pulses of %s on, %s off" % (_ms(b.get("on")), _ms(b.get("off")))
    return said


SAY = {
    "start_mode": lambda b: "Start the mode",
    "end_mode": lambda b: "End the mode",
    "place_pass": lambda b: "Let the game's mode run",   # PAD-2005
    "light_mode": lambda b: "Light the mode at %s (%s, %s)" % (b.get("shot") or b.get("insert") or "?",
                                                               colour(b.get("color")), PATTERN_WORDS.get(b.get("pattern"), "")),
    "unlight_mode": lambda b: "Put out the light of %s" % (b.get("mode") or "this mode"),
    "add_time": lambda b: "Add %s s to the clock" % val(b.get("seconds")),
    "set_time": lambda b: ("Keep at least %s s on the clock" if b.get("at_least") else "Set the clock to %s s")
    % val(b.get("seconds")),
    "multiball": lambda b: "%s-ball multiball, ball save %s s" % (
        val(b["balls"]) if isinstance(b.get("balls"), dict) else b.get("balls"), b.get("save", 0)),   # PAD-1668: worked out
    "ball_save": lambda b: BS.words(b),
    "ball_save_stop": lambda b: "Stop the ball save",                                      # PAD-2743
    "drain_to_one": lambda b: "Take the extra balls away (flippers off until they drain, one ball back)",
    "flippers": lambda b: "Flippers back on" if b.get("to") == "on" else "Flippers off",   # PAD-1406
    "disc": lambda b: _disc(b),                                                            # PAD-2742
    "pop_power": lambda b: "Set %s %s" % (
        "all pop bumpers" if b.get("which", "all") == "all" else b["which"],
        "back to normal" if b.get("to") == "normal" else "to %s%% power" % val(b.get("percent"))),   # PAD-2682
    "sling_power": lambda b: "Set %s %s" % (
        "all slingshots" if b.get("which", "all") == "all" else b["which"],
        "back to normal" if b.get("to") == "normal" else "to %s%% power" % val(b.get("percent"))),   # PAD-2741
    "pulse": lambda b: "Fire the %s once" % (b.get("what") or "device"),                  # PAD-1406
    "toy": lambda b: ("Move the %s %s" % (b.get("what") or "toy", b.get("action") or "")).strip(),   # PAD-1406
    "drop": lambda b: "%s the %sdrop targets" % ("Knock down" if b.get("to") == "down" else "Reset", "" if b.get("what") in
                                                 (None, "", "*") else str(b["what"]).replace("_", " ") + " "),   # PAD-2681
    "kickback": lambda b: "Kickbacks off" if b.get("to") == "off" else "Kickbacks on",     # PAD-1406
    "device": lambda b: ("The %s lets its balls go" if b.get("keep") == "let_go" else "The %s keeps every ball")
    % (b.get("what") or "device"),                                                         # PAD-1406
    "game_wizard": lambda b: "%s the game's %s" % ("Start" if b.get("how") == "start" else "Light", b.get("name") or "mini-wizard"),
    "hold": lambda b: "Hold the %s for %s" % (b.get("what") or "magnet", _ms(b.get("ms"))),
    "scoop_hold": lambda b: "Hold %s in the scoop for %s" % (BM.SCOOP_WHICH.get(b.get("which"), "the ball"), _ms(b.get("ms"))),
    "let_go": lambda b: "Let go of %s" % ("everything" if b.get("what") == "*" else b.get("what")),
    "shield": lambda b: "Turn the shield %s" % BM.SHIELD_WHERE.get(b.get("where"), "?"),
    "building": lambda b: "Move the building to %s" % BM.BUILDING_FLOOR.get(str(b.get("floor")), "?"),
    "shake": lambda b: "Shake the cabinet %s for %s" % (b.get("strength") or "", _ms(b.get("ms"))),
    "shake_game": lambda b: "The game's %s shake" % (b.get("shake") or "?"),
    "spare_drive": lambda b: "Spare output on board %s output %s: power %s for %s, then hold at %s for %s" % (   # PAD-826
        b.get("node"), b.get("output"), b.get("power"), _ms(b.get("ms")), b.get("hold_power"), _ms(b.get("hold_ms"))),
    "score": lambda b: "Score %s" % points(b.get("points")),
    "set": lambda b: "Set %s to %s" % (b.get("var"), val(b.get("value"))),
    "change": lambda b: {"sub": "Take %s from %s", "mul": "Multiply %s by %s", "div": "Divide %s by %s (dropping any fraction)",   # PAD-2235
                         "and": "Change %s AND %s", "or": "Change %s OR %s", "xor": "Change %s XOR %s",       # PAD-2267
                         "clear": "Change %s AND NOT %s", "shl": "Change %s shift left %s", "shr": "Change %s shift right %s"}.get(
        b.get("how"), "Add %s to %s") % ((b.get("var"), val(b.get("by"))) if b.get("how") not in (None, "", "add", "sub") else (val(b.get("by")), b.get("var"))),
    "my": _my,                                                                                     # PAD-2711
    "online_add": lambda b: "Add %s to the online count %s" % (val(b.get("by")), b.get("count")),   # PAD-1479
    "set_hits": lambda b: "Set the hits of %s to %s" % (b.get("shot"), val(b.get("value"))),
    "timer_start": lambda b: "Start the %s timer: %s" % (b.get("timer"), _ms(b.get("ms"))),
    "timer_stop": lambda b: "Stop the %s timer" % b.get("timer"),
    "callout": lambda b: "Callout: “%s”" % BM.CALLOUT_ROLES.get(b.get("role"), "sound %s" % b.get("id")),
    "words": lambda b: "Show “%s”" % (b.get("text") or ""),
    "light_shot": lambda b: "Light %s %s %s" % (b.get("shot") or b.get("insert"), colour(b.get("color")),
                                                  PATTERN_WORDS.get(b.get("pattern"), "")),
    "lights_off": lambda b: "Hand back %s" % ("every light" if b.get("shot") == "*" else "the %s lights" % (b.get("shot") or b.get("insert"))),
    "gi": lambda b: "Turn the GI %s" % BM.GI_HOLD.get(b.get("gi"), "?"),           # PAD-767
    "show": lambda b: "Light show: %s" % (("the mode's %s" % (b.get("name") or "?")) if b.get("show") == "mine"
                                          else BM.SHOWS.get(b.get("show"), ("its own steps",))[0]),
    "game_show": lambda b: "The game's show %s" % (b.get("name") or "?"),
    "log": lambda b: ("Log %s%s" % ((cond if (b.get("value") or {}).get("k") in BM.BOOL_KINDS else val)(b.get("value")),
                                    " as “%s”" % b["text"] if b.get("text") else "")
                      if b.get("what") == "data" else "Log “%s”" % (b.get("text") or "")),
    "clip": lambda b: "Play clip %s (%s)" % (b.get("clip"), BM.CLIP_WHERE.get(b.get("where"), "")),
    "sound": lambda b: "Play sound %s" % b.get("sound"),
    "music": lambda b: "Play the music %s" % (b.get("bed") or "(its own)"),   # PAD-658
    "hud_text": lambda b: "HUD %s: “%s”" % ("title" if b.get("which") == "title" else "line", b.get("text") or ""),
    "hud_counter": lambda b: "HUD counter %s = %s" % (b.get("counter"), val(b.get("value"))),
    "hud_gauge": lambda b: "HUD gauge = %s" % val(b.get("value")),
    "fade": lambda b: "Fade the screen to %s%s: %s%% over %s ms" % (b.get("color") or "#000000",
                                                                  " at its edges" if b.get("style") == "glow" else "",
                                                                  val(b.get("to")), val(b.get("ms"))),   # PAD-1405
    "hud_progress": lambda b: "Progress panel shows %s" % val(b.get("value")),
    "roster_progress": lambda b: "Its selection screen tile shows %s of %s" % (val(b.get("done")), val(b.get("of"))),
    "hud_award": lambda b: "Award on the HUD: “%s”" % (b.get("text") or ""),
    "menu_open": lambda b: "Open the menu %s" % (b.get("menu") or "?"),                  # PAD-1404
    "video_play": lambda b: "Play the video mode %s" % (b.get("video") or "?"),            # PAD-1668
    "menu_close": lambda b: "Close the menu %s" % (b.get("menu") or "?"),
}
#: the block's family, as the page colours it (modes_blocks.js STMT_CLASS)
FAMILY = {"my": "my", "start_mode": "mode", "place_pass": "mode", "light_mode": "mode", "unlight_mode": "mode", "set_hits": "var", "online_add": "var", "end_mode": "mode",
          "add_time": "mode", "set_time": "mode", "multiball": "mode", "ball_save": "mode", "ball_save_stop": "mode", "drain_to_one": "mode", "game_wizard": "mode", "score": "score",
          "drop": "mech", "flippers": "mech", "pop_power": "mech", "sling_power": "mech", "disc": "mech", "pulse": "mech", "device": "mech", "kickback": "mech", "toy": "mech",
          "set": "var", "change": "var", "if": "flow", "callout": "show", "words": "show", "fade": "show", "light_shot": "show",
          "lights_off": "show", "gi": "show", "show": "show", "game_show": "show", "log": "show", "clip": "own", "sound": "own", "music": "own",
          "timer_start": "timer", "timer_stop": "timer", "hud_text": "hud", "hud_counter": "hud", "hud_gauge": "hud", "hud_progress": "hud", "roster_progress": "hud",
          "hud_award": "hud", "hold": "mech", "scoop_hold": "mech", "let_go": "mech", "shield": "mech",
          "building": "mech", "shake": "mech", "shake_game": "mech", "spare_drive": "mech",
          "menu_open": "show", "menu_close": "show",                                       # PAD-1404
          "video_play": "mode"}                                                            # PAD-1668
FAMILY_COLOUR = {"hat": "#c28a12", "mode": "#8b5bd6", "score": "#2f9a5b", "var": "#c8553a", "timer": "#b0457e",
                 "flow": "#d77a21", "show": "#3a78c9", "hud": "#a8457a", "own": "#b8458f", "my": "#1d8a8a", "mech": "#5d6b7e"}


def say(b):
    if not isinstance(b, dict):
        return "?"
    f = SAY.get(b.get("op"))
    return f(b) if f else "(%s)" % b.get("op")


def hat(h):
    """A hat in words."""
    k = h.get("kind")
    when = {"idle": " (not running)", "running": " (running)"}.get(h.get("when"), "")
    if k == "mode_start":
        return "When the mode starts"
    if k == "mode_end":
        return "When the mode ends"
    if k == "shot":
        return "When %s is made%s" % (h.get("shot") or "?", when)
    if k == "any_shot":
        return "When any shot is made%s" % when
    if k == "switch":
        return "When any playfield switch is hit%s" % when
    if k == "every":
        return "Every %s s while it runs" % h.get("seconds")
    if k == "seconds_left":
        return "When %s s are left" % h.get("seconds")
    if k == "ball_end":
        return "When the ball drains"
    if k == "ball_saved":                                            # PAD-2743
        return "When a ball is saved%s" % when
    if k == "drop_hit":                                              # PAD-2789
        what = str(h.get("what") or "*")
        return "When %s is hit%s" % ("any drop target" if what == "*" else "a %s drop target" % what.replace("_", " "), when)
    if k == "drain":
        return "When a ball goes into the trough%s" % when
    if k == "event":
        return "When the game: %s%s" % (h.get("event") or "?", when)
    if k == "timer_done":
        return "When %s runs out" % (h.get("timer") or "a timer")
    if k == "var_changed":                                           # PAD-2234
        return "When %s %s%s" % (h.get("var") or "a variable",
                                 "changes" if h.get("test") == "any" else "becomes %s" % h.get("value"), when)
    if k == "menu_pick":                                             # PAD-1404
        return "When the player picks from %s" % (h.get("menu") or "a menu")
    if k == "video_done":                                            # PAD-1668
        return "When the video mode %s is over" % (h.get("video") or "?")
    if k == "challenge":
        return "When the player picks the challenge %s" % (h.get("challenge") or "?")
    if k == "combo":                                                 # PAD-708
        steps = [" or ".join(x) if isinstance(x, list) else {"lit": "a lit shot", "*": "any shot"}.get(x, x or "?")
                 for x in h.get("shots") or []]
        return "When %s within %s s%s" % (", then ".join(steps) or "?", h.get("seconds"), when)
    if k == "battle":                                                       # PAD-706
        return "When the player picks the battle %s" % BM.battle_name(h)
    if k == "game_mode":                                                    # PAD-710
        return "When the game starts its %s" % BM.place_name(h)
    if k == "completed":                                                    # PAD-747
        return "When the player has completed %s of %d of the game's modes" % (h.get("count"), len(BM.done_hat_ids(h)))
    if k == "spare_switch":                                                 # PAD-826
        return "When the spare switch on board %s input %s closes, it %s%s" % (
            h.get("node"), h.get("input"), BM.SPARE_CLOSED.get(h.get("closed") or "low", "?"), when)
    return "(%s)" % k


def lines(stack, depth=0):
    """The blocks of a stack as (depth, family, words), an If as its condition and its branches."""
    out = []
    for b in stack or []:
        if isinstance(b, dict) and b.get("op") == "if":
            out.append((depth, "flow", "If %s" % cond(b.get("cond"))))
            out += lines(b.get("then"), depth + 1)
            if b.get("else") is not None:
                out.append((depth, "flow", "Otherwise"))
                out += lines(b.get("else"), depth + 1)
        else:
            out.append((depth, FAMILY.get(b.get("op"), "show") if isinstance(b, dict) else "show", say(b)))
    return out
