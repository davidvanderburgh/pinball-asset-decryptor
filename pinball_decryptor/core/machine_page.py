"""The settings page our mode runtimes draw on the machine, laid out as each of them draws it (PAD-2370).

With no game on, both flipper buttons held 5 seconds open it. It shows one row at a time: the row's name in capitals
and its number, the value, and how to work it. The rows come from the same makers the build uses (mkjjpmodes.py, *MJ*);
what differs per runtime is the order of the rows, how a few values are spelled and whether the choices show as a list.
The sources: tools/spooky_emu/modes/unity/PadModes.cs (Rows), godot/pad_modes.gd and proc/padmodes_proc.py (page_rows),
tools/padvm/pbmodes.h (pl_kind, pl_show), tools/padvm/padpage.h (128 x 32 dots, short names: Stern Spike 1, Chicago
Gaming and Pedretti)."""

LOUD = 12                                            # a music mode's loudness: -12 dB to +12 dB
_ONE = "LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE"
_TWO = ("LEFT FLIPPER: NEXT  RIGHT FLIPPER: CHANGE", "BOTH FLIPPERS: SAVE AND CLOSE")
_SPOOKY = ("handicap", "difficulty", "coop", "comp", "idle", "quiet", "saved", "practice")

# PAD-2513: no spoken scores there, so the insert colors are its one accessibility row
_DOTS = {"order": ("handicap", "difficulty", "coop", "idle", "access", "quiet"), "hint": ("L:NEXT R:CHANGE L+R:SAVE",),
         "dots": True, "heading": "%s  %d/%d", "capitals": True, "without": ("spoken",),
         "short": {"difficulty": "MODE DIFFICULTY", "idle": "INACTIVITY PAUSE"}}

#: runtime -> the rows' order, the hint lines, whether it lists the choices, and what it spells its own way
LOOKS = {
    "unity": {"order": _SPOOKY + ("music", "access", "captions"), "hint": _TWO, "numbered": True},
    "proc": {"order": _SPOOKY + ("access", "captions", "music"), "hint": _TWO},
    "godot": {"order": _SPOOKY + ("access", "captions", "music"), "hint": (_ONE,)},
    "freewpc": {"order": ("handicap", "difficulty", "coop", "saved", "comp", "idle", "quiet", "music", "practice",
                          "access", "captions"),
                "hint": (_ONE,), "choices": 7, "loud_practice": True, "plus_zero": True},
    # PAD-2450, PAD-2519: the file with the operator's values is on the game card, so writing the card again starts
    # them over. Pedretti's update goes on from a USB drive and leaves the file alone
    # PAD-2745: its top row picks the mode itself, and Start plays it (padvm/padpage.h pg_draw)
    "spike1": dict(_DOTS, until_card=True, order=("practice",) + _DOTS["order"] + ("captions",), pick=True,
                   hints={"practice": ("R:PICK A MODE", "R:NEXT MODE START:PLAY")}),
    # its inserts light in one color each, so there is no color row
    "cgc": dict(_DOTS, until_card=True, order=tuple(k for k in _DOTS["order"] if k != "access")),
    "pedretti": _DOTS,
}


def has_page(engine):
    """Whether the runtime draws the page at all. pinHeck's does not: its board has no menu of ours."""
    return engine in LOOKS


def until_card(engine):
    """Whether a value the operator saved lasts only until the card is written again."""
    return bool(LOOKS.get(engine, {}).get("until_card"))


def _signed(n, zero):
    return "%+d" % n if n or zero else "0"


def _group(MJ, name, cfg, uses_saved, music, look, parts, picks=()):
    if name in ("handicap", "difficulty"):
        rows = MJ.level_rows({name: cfg.get(name, "")})
        if name == "handicap":
            z = look.get("plus_zero")
            rows = [dict(r, values=[_signed(int(v), z) for v in r["values"]], default=_signed(int(r["default"]), z))
                    for r in rows]
        return rows
    if name == "coop":
        return MJ.coop_rows(cfg)
    if name == "comp":
        return MJ.comp_rows(cfg)
    if name == "idle":
        return MJ.idle_rows(cfg)
    if name == "quiet":
        return MJ.quiet_rows(cfg)
    if name == "captions":
        return [] if parts is None else MJ.caption_rows(cfg, parts)
    if name == "practice" and look.get("pick"):
        return [dict(r, label="Practice", values=["Off"] + list(picks), default="Off") if r["key"] == "practice"
                else dict(r, values=[v if v == "Off" else v + " seconds" for v in r["values"]],
                          default=r["default"] if r["default"] == "Off" else r["default"] + " seconds")
                for r in MJ.practice_rows(cfg)] if picks else []
    if name == "practice":
        return [r if r["key"] == "practice" else dict(
            r, values=[v if v == "Off" else v + " s" for v in r["values"]],
            default=r["default"] if r["default"] == "Off" else r["default"] + " s") for r in MJ.practice_rows(cfg)]
    if name == "access":
        return MJ.access_rows(cfg)
    if name == "saved":
        # the row's own default is Clear; the runtime clears at its first boot and the row then reads Keep
        return [dict(r, default=MJ.SAVED_NAMES[0]) for r in MJ.saved_rows({}, uses_saved)]
    if len(music) < 2:                                # one set of music: nothing to choose
        return []
    names = ["%d %s" % (i + 1, n) for i, n in enumerate(music)] if look.get("numbered") else list(music)
    dbs = [_signed(x, look.get("plus_zero")) + " dB" for x in range(-LOUD, LOUD + 1)]
    return [{"key": "musicmode", "label": "Music Mode", "values": names, "default": names[0]}] + [
        {"key": "loud%d" % (i + 1), "label": "Mode %d Loudness" % (i + 1), "values": dbs, "default": dbs[LOUD]}
        for i in range(len(music))]


def page(MJ, engine, cfg, uses_saved=False, music=(), parts=None, picks=()):
    """``{"rows": [{key, group, heading, values, at}], "hint": [...], "choices": n}`` of a title whose title.cfg is
    *cfg*, on a machine nobody has changed yet; None for a runtime with no page. *choices*: 0 = the screen shows the
    row's value alone, n = a list of up to n choices about it. *dots*: a dot-matrix display. *more*: the runtime also
    has the rows that come with the modes (Saved Progress, Music Mode). *parts*: MJ.caption_parts of the title. *picks*: the names of the modes a
    practice row lists itself (Spike 1)."""
    look = LOOKS.get(engine)
    if look is None:
        return None
    rows = []
    for name in look["order"]:
        for r in _group(MJ, name, cfg, uses_saved, list(music), look, parts, list(picks)):
            if r["key"] in look.get("without", ()):
                continue
            values, at = list(r["values"]), r["values"].index(r["default"])
            if look.get("capitals") or name == "practice" and look.get("loud_practice"):
                values = [v.upper() for v in values]
            rows.append({"key": r["key"], "group": name, "label": r["label"], "values": values, "at": at})
            if r["key"] in look.get("hints", {}):
                rows[-1]["hints"] = list(look["hints"][r["key"]])      # at Off, then on any other value
    for i, r in enumerate(rows):
        r["heading"] = look.get("heading", "%s  (%d of %d)") % (
            look.get("short", {}).get(r["key"], r["label"].upper()), i + 1, len(rows))
    return {"rows": rows, "hint": list(look["hint"]), "choices": look.get("choices", 0),
            "dots": bool(look.get("dots")), "more": "saved" in look["order"] or "music" in look["order"]}
