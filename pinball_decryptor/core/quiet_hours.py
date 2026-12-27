"""Quiet hours: between a start and an end time the machine plays no louder than a night volume, with the knocker and
the shaker off (PAD-2339 Stern Spike 2, PAD-2415 Spike 3, PAD-2488 JJP, Spooky, Pinball Brothers, Barrels of Fun,
American Pinball, Dutch Pinball, PAD-2545 Stern Spike 1, Chicago Gaming, Pedretti).

This module is the setting itself, for any maker: the two times and the volume a project keeps, and what they mean. A
plugin puts them on its machines (Stern: ``plugins/stern/quiet_hours.py``). The other makers keep it as title.cfg's
``quiet_hours`` (``tools/jjp_emu/mkjjpmodes.py`` ``parse_quiet``), and each mode runtime reads it. The machine's own
switch is an Off / On row in its operator menu, Off by default."""

STAGED_KEY = "quiet_hours"
DEFAULT_START, DEFAULT_END = "22:00", "08:00"
#: the volume a machine's own menu counts in: 0 to 63
VOLUME_MAX = 63
DEFAULT_VOLUME = 10

#: makers whose mode runtime keeps the quiet hours from title.cfg's ``quiet_hours`` (the mode-file format)
MODE_FILE_MAKERS = ("jjp", "spooky", "pb", "bof", "ap", "dp", "cgc", "pedretti")


def offered(mfr):
    """Whether *mfr*'s current platform can have quiet hours."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    if key == "stern":      # parity: dispatch, Stern goes by its era
        # parity: the rest are Stern's Whitestar and SAM games, whose boards PAD puts no code of its own on
        return getattr(mfr, "_era", "") in ("spike1", "spike2", "spike3")
    return key in MODE_FILE_MAKERS


def minutes(text):
    """``"22:30"`` as minutes after midnight; ValueError for anything that is not a time of day."""
    hour, colon, minute = str(text).strip().partition(":")
    if not (colon and hour.isdigit() and minute.isdigit() and len(hour) <= 2 and len(minute) == 2
            and int(hour) < 24 and int(minute) < 60):
        raise ValueError("%r is not a time of day" % (text,))
    return int(hour) * 60 + int(minute)


def clock_text(minute):
    return "%02d:%02d" % divmod(int(minute) % 1440, 60)


def clean(raw):
    """``{"start", "end", "volume"}`` from whatever a project holds, the defaults for what is missing or wrong."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key, default in (("start", DEFAULT_START), ("end", DEFAULT_END)):
        try:
            out[key] = clock_text(minutes(raw.get(key, default)))
        except ValueError:
            out[key] = default
    try:
        out["volume"] = max(0, min(VOLUME_MAX, int(raw.get("volume", DEFAULT_VOLUME))))
    except (TypeError, ValueError):
        out["volume"] = DEFAULT_VOLUME
    return out


def inside(now, start, end):
    """Whether minute *now* is in the hours from *start* up to *end* (they may pass midnight; the same = never)."""
    return start <= now < end if start <= end else now >= start or now < end


def load(project):
    from . import staged_changes
    return clean(staged_changes.load(project).get(STAGED_KEY)) if project else clean(None)


def save(project, start, end, volume):
    """Keep the times and the volume in *project*; ValueError for a time that is not one."""
    from . import staged_changes
    spec = {"start": clock_text(minutes(start)), "end": clock_text(minutes(end)),
            "volume": max(0, min(VOLUME_MAX, int(volume)))}
    data = staged_changes.load(project)
    data[STAGED_KEY] = spec
    staged_changes.save(project, data)
    return spec
