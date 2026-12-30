"""The play options a title's ``title.cfg`` holds, as data (PAD-2370): one entry an option, for the Play options and
Service menu tabs of every maker that keeps its modes in a title's mode folder.

Each option puts rows on the machine's own menu page and is read by the maker's mode runtime. An empty value is off:
the key is left out of the file. The values' grammar is tools/jjp_emu/mkjjpmodes.py's (its ``parse_*``), handed in as
*MJ*; nothing here reads them a second way."""

#: key -> name, what it does, what the operator's row starts at ("" = the option's own value sets it), its rows
OPTIONS = (
    {"key": "handicap", "name": "Handicap", "rows": "Player 1 to 4 Handicap",
     "does": "Makes custom modes easier or harder for each player, so players of different skill can compete. "
             "Plus is easier, minus is harder."},
    {"key": "difficulty", "name": "Custom mode difficulty", "rows": "Custom Mode Difficulty",
     "does": "Makes every custom mode easier or harder for all players: more or less time, and fewer or more shots "
             "to finish."},
    {"key": "coop", "name": "Co-op play", "rows": "Co-op Play",
     "does": "Lets 2 to 4 players play one game as a team, or as two teams (players 1 and 3 against 2 and 4). They "
             "share custom mode progress, and the team's score shows at each ball."},
    {"key": "awards", "name": "Co-op awards", "rows": "", "needs": "coop",
     "does": "Shows who did best at the end of a co-op or team game, one award at a time: most points, most custom "
             "modes finished, longest ball."},
    {"key": "characters", "name": "Co-op characters", "rows": "", "needs": "coop",
     "does": "Lets each player of a co-op or team game pick a character at their first ball. Each character has its "
             "own ability, like longer custom modes or a longer ball save."},
    {"key": "competition", "name": "Prolonged Competition", "rows": "Prolonged Competition", "starts": "Off",
     "does": "Makes every game a fair competition game, with no handicap and no co-op. The operator turns it on at "
             "the machine, and it lasts until the machine is switched off."},
    {"key": "practice", "name": "Practice mode",
     "rows": "Practice Mode, Practice Ball Save and Practice Auto Quit", "starts": "On",
     "does": "Lets a player pick one mode before a game (hold both flippers) and play just that mode. Practice "
             "scores stay off the high score tables."},
    {"key": "idle_pause", "name": "Inactivity pauses timers", "rows": "Inactivity Pauses Timers", "starts": "On",
     "does": "Holds the game's timers and hurry-ups when nobody hits a switch for 6 seconds. They run again when the "
             "ball is played."},
    {"key": "colour_blind", "name": "Color blind inserts", "rows": "Color Blind",
     "does": "Recolors the lit inserts so players with red-green or blue-yellow color blindness can tell the shots "
             "apart."},
    {"key": "lamp_colours", "name": "Lamp colors", "rows": "",
     "does": "Shows each color the game lights its inserts in as a color you pick. The inserts of your custom modes "
             "keep the colors you gave them."},
    {"key": "spoken_scores", "name": "Spoken scores", "rows": "Spoken Scores", "starts": "Off",
     "does": "Says the player and their score at the end of each ball, in this computer's voice."},
    {"key": "quiet_hours", "name": "Quiet hours", "rows": "Quiet Hours", "starts": "Off",
     "does": "Turns the machine down at night. Between the two times it plays no louder than the volume you pick, and "
             "the knocker and shaker stay off. It goes by the machine's own clock."},
    {"key": "captions", "name": "Captions", "rows": "Captions", "starts": "Off",
     "does": "Shows the words of each callout on the machine's screen while it plays, for players who can't hear it."},
)
KEYS = tuple(o["key"] for o in OPTIONS)
#: PAD-2496: the title.cfg lines an option keeps besides its own, each set the same way
PARTS = dict({"handicap_levels": "handicap", "handicap_ball_save": "handicap"},
             **{"character%d" % n: "characters" for n in range(1, 9)})
#: what ticking an option's row writes
TICKED = {"colour_blind": "red_green"}
#: a title whose runtime has no settings page (pinHeck): the option is fixed when the update is made
FIXED = {
    "handicap": "Makes custom modes easier or harder for each player. Plus is easier, minus is harder.",
    "coop": "Makes games of 2 to 4 players a team game: everyone together, or players 1 and 3 against 2 and 4.",
    "idle_pause": "Holds your custom modes' timers when nobody hits a switch for 6 seconds. They run again when the "
                  "ball is played. The game's own timers keep running.",
    "quiet_hours": "Turns the machine down at night. Between the two times it plays no louder than the volume you "
                   "pick. It goes by the machine's own clock.",
    "captions": "Shows the words of each callout on the machine's screen while it plays, for players who can't hear "
                "it. They always show on a machine with this update.",
}
#: quiet hours on a machine that keeps universal time: what goes on it carries this computer's zone (core/clock_zone.py)
ZONED = ("Turns the machine down at night. Between the two times it plays no louder than the volume you pick, and the "
         "knocker and shaker stay off. The times are in this computer's time zone. The machine gets the time from the "
         "internet, so it must be online.")
#: runtimes that cannot hold the game's own timers, only the custom modes' (FIXED's words for the pause)
# parity: these programs have no call that holds the game's own timers (PAD-2513)
OWN_TIMERS_ONLY = ("cgc", "pedretti")


def problem(MJ, key, value):
    """Why *value* is not one *key* takes, or "". The runtime's own reader decides."""
    parse = {"handicap": MJ.parse_handicap, "difficulty": MJ.parse_difficulty, "coop": MJ.parse_coop,
             "colour_blind": MJ.parse_colour_blind, "lamp_colours": MJ.parse_lamp_colours, "spoken_scores": MJ.parse_spoken,
             "quiet_hours": MJ.parse_quiet, "captions": MJ.parse_captions, "awards": MJ.parse_awards,
             "handicap_levels": MJ.parse_handicap_levels, "handicap_ball_save": MJ.parse_handicap_ball_save,
             }.get(key, MJ.parse_character if PARTS.get(key) == "characters" else MJ.parse_practice)
    return parse(value or "")[0] or ""


#: PAD-2745: practice on Spike 1, where the mode is picked on the settings page itself
ON_THE_PAGE = {
    "rows": "Practice, Practice Ball Save and Practice Auto Quit", "starts": "",
    "does": "Lets a player pick one mode before a game and play one ball of just that mode. With no game on, hold both "
            "flippers for 5 seconds, pick the mode with the right flipper and press Start. Practice scores stay off "
            "the high score tables."}


def is_on(MJ, key, value):
    """Whether *value* turns *key* on (a value the runtime refuses does not)."""
    if problem(MJ, key, value):
        return False
    if key == "lamp_colours":                               # "off, red ff8800" is an unticked one's kept colors
        return MJ.parse_lamp_colours(value)[1]
    return str(value or "").strip().lower() not in ("", "off", "no")


def levels(MJ, form, title_cfg):
    """What each handicap level does, as the rows of a grid (PAD-2496): ``[{key, name, unit, lo, hi, step, values,
    stock}]``, six numbers a row for -3 to +3 without 0; the ball save row only on a title that has it."""
    out = []
    for key, name, unit, step, lim, got, stock in (
            ("handicap_levels", "Custom mode time", "%", 5, MJ.HANDICAP_SHARE, MJ.level_shares, MJ.level_shares({})),
            ("handicap_ball_save", "Game's own ball save", "s", 1, MJ.HANDICAP_SAVE, MJ.level_saves, (0,) * 7)):
        if key in form:
            v = list(got(title_cfg))
            out.append({"key": key, "name": name, "unit": unit, "step": step, "lo": lim[0], "hi": lim[1],
                        "values": v[:3] + v[4:], "stock": list(stock[:3] + stock[4:])})
    return out


def awards(MJ, value):
    """Every award, ticked or not, with its words: ``[{key, words, on, stock, stock_on, counts}]``. An award that is
    off shows the words it comes with."""
    got = dict(MJ.parse_awards(value)[1] or MJ.parse_awards("on")[1])
    return [{"key": k, "on": k in got, "words": got.get(k, words), "stock": words, "stock_on": on, "counts": counts}
            for k, words, on, counts in MJ.AWARDS]


def characters(MJ, title_cfg):
    """What the Characters window shows: the ones the title has (or comes with), the abilities to pick from and the
    longest name and line."""
    got = MJ.characters_of(dict(title_cfg, characters="on", coop="on"))
    return {"rows": [{"name": n, "ability": a, "line": x} for n, a, x in got],
            "stock": [{"name": n, "ability": a, "line": x} for n, a, x in MJ.CHARACTERS],
            "abilities": [{"value": k, "label": name, "does": does} for k, name, does in MJ.ABILITIES],
            "max": MJ.MAX_CHARACTERS, "name_max": MJ.CHARACTER_NAME, "line_max": MJ.CHARACTER_LINE}


def quiet(MJ, value, volume):
    """The two times and the volume *value* (title.cfg's quiet_hours) means on a game whose own volume setting is
    *volume* (MJ.quiet_volume's): ``{start, end, volume, volume_max, percent}``, the defaults for a value that is off.
    *percent*: the volume counts as a percent of what the machine is set to (MJ.QUIET_PERCENT)."""
    top, stock, night = volume
    got = MJ.parse_quiet(value)[1] or MJ.parse_quiet("on")[1]
    return {"start": "%02d:%02d" % divmod(got[0], 60), "end": "%02d:%02d" % divmod(got[1], 60),
            "volume": night if got[2] is None else min(got[2], top), "volume_max": top,
            "percent": (top, stock) == MJ.QUIET_PERCENT}


def caption_look(MJ, value, parts):
    """The parts of the captions' look *value* (title.cfg's captions) means, for a game that can draw *parts*:
    ``[{part, name, choices: [{value, name}], at, stock}]``; the defaults for a value that is off."""
    look = MJ.parse_captions(value)[1] or MJ.parse_captions("on")[1]
    return [{"part": p, "name": row[1], "choices": [{"value": w, "name": n} for w, n in zip(row[4], row[3])],
             "at": look[p], "stock": row[5]} for p, row in MJ.CAPTION_PARTS.items() if p in parts or p + "_built" in parts]


def offered(MJ, form, title_cfg, page=True, engine="", volume=None, zoned=False, captions=None):
    """The options a title takes, in this file's order: ``[{key, name, does, rows, starts, value, on, problem,
    ticked}]``. *form*: the title.cfg keys its maker's runtime reads; *page*: whether its machine has the page;
    *engine*: its mode runtime; *volume*: MJ.quiet_volume of the title, None where quiet hours are not on it; *zoned*:
    MJ.quiet_zoned of it; *captions*: MJ.caption_parts of the title, None where nothing can show them."""
    out = []
    for o in OPTIONS:
        k = o["key"]
        if k not in form or (k == "quiet_hours" and volume is None) or (k == "captions" and captions is None):
            continue
        v = str(title_cfg.get(k) or "").strip()
        plain = not page or (k == "idle_pause" and engine in OWN_TIMERS_ONLY)
        if k == "practice" and engine == "spike1":        # parity: Spike 1's menu is the settings page's top line
            o = dict(o, **ON_THE_PAGE)
        out.append({"key": k, "name": o["name"], "does": FIXED.get(k, o["does"]) if plain else o["does"],
                    "rows": o["rows"] if page else "", "starts": o.get("starts", ""), "value": v,
                    "on": is_on(MJ, k, v), "problem": problem(MJ, k, v), "ticked": TICKED.get(k, "on")})
        if k == "quiet_hours":                              # its two times and volume, and what a tick writes
            q = out[-1]["quiet"] = quiet(MJ, v, volume)
            if zoned:
                out[-1]["does"] = ZONED
            out[-1]["ticked"] = "%(start)s %(end)s %(volume)d" % q
        if k == "lamp_colours":                             # PAD-2635: the colors picked, kept while it is off
            from . import lamp_colours
            out[-1]["map"] = lamp_colours.title_map(MJ, v)[1]
            out[-1]["said"] = "" if not out[-1]["on"] else (
                "Nothing is changed yet. Pick a color below." if not out[-1]["map"] else
                "While Color Blind is on at the machine, it shows the color-blind colors instead of these."
                if page and is_on(MJ, "colour_blind", title_cfg.get("colour_blind")) else
                "The color-blind colors win while Color blind inserts is ticked too."
                if is_on(MJ, "colour_blind", title_cfg.get("colour_blind")) else "")
        if k == "handicap":
            out[-1]["levels"] = levels(MJ, form, title_cfg)
        if k == "awards":
            out[-1]["awards"] = {"max": MJ.AWARD_WORDS, "rows": awards(MJ, v)}
        if k == "characters":
            out[-1]["characters"] = characters(MJ, title_cfg)
        if o.get("needs"):                                  # it does nothing without that other option
            out[-1]["needs"] = "" if is_on(MJ, o["needs"], title_cfg.get(o["needs"])) else o["needs"]
        bad = [(p, problem(MJ, p, title_cfg.get(p))) for p in PARTS if PARTS[p] == k and p in form]
        out[-1]["part_problem"] = next(("%s in title.cfg: %s" % b for b in bad if b[1]), "")
        if k == "captions":                                 # the parts of the look this game draws
            look = out[-1]["look"] = caption_look(MJ, v, captions)
            if page and look:
                out[-1]["rows"] = ", ".join([o["rows"]] + [x["name"] for x in look if x["part"] in captions])
    return out


def put(MJ, form, title_cfg, key, value):
    """*title_cfg* with *key* set to *value* ("" = off). ValueError for a key the title does not take or a value the
    runtime refuses, so a bad one never reaches the file."""
    if (key not in KEYS and key not in PARTS) or key not in form:
        raise ValueError("this game does not take %s" % key)
    value = str(value or "").strip()
    bad = problem(MJ, key, value)
    if bad:
        raise ValueError("%s %s" % (key, bad))
    out = dict(title_cfg)
    if key in PARTS:                                        # a level row the same as the app's is not kept
        same = [r for r in levels(MJ, form, {key: value}) if r["key"] == key and r["values"] == r["stock"]]
        out[key] = "" if same else value
        return out
    if key == "lamp_colours":                               # its picks outlive the tick; "on" over an on one clears them
        from . import lamp_colours
        was_on, kept = lamp_colours.title_map(MJ, title_cfg.get(key))
        on, picks = lamp_colours.title_map(MJ, value)
        out[key] = lamp_colours.title_text(on, picks or ({} if on and was_on else kept))
        return out
    out[key] = value if is_on(MJ, key, value) else ""
    return out
