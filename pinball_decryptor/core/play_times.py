"""Play times: outside the hours an owner picks, or once a day's minutes are used up, a game only starts with a PIN
(PAD-2470).

This module is the setting itself, for any maker: the two times, the PIN and the minutes a day a project keeps, and
what they mean. A plugin puts them on its machines (Stern: ``plugins/stern/play_times.py``). The machine's own switch is
an Off / On row in its operator menu, Off by default."""
from .quiet_hours import clock_text, inside, minutes

STAGED_KEY = "play_times"
DEFAULT_OPEN, DEFAULT_CLOSE = "08:00", "22:00"
PIN_DIGITS = 4
DEFAULT_PIN = "0" * PIN_DIGITS
#: the most minutes a day: a whole day
MINUTES_MAX = 1440


def offered(mfr):
    """Whether *mfr*'s current platform can have play times."""
    # parity: it needs an Off / On row in the machine's own menu and code of ours running in its game that can hold the
    # Start button back; only Stern's Spike 2 and Spike 3 cards have both
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3")


def pin_text(pin):
    """*pin* as its four digits; ValueError for anything else."""
    text = str(pin).strip()
    if len(text) != PIN_DIGITS or not (text.isascii() and text.isdigit()):
        raise ValueError("a PIN is %d digits" % PIN_DIGITS)
    return text


def _allowance(value):
    return max(0, min(MINUTES_MAX, int(value)))


def clean(raw):
    """``{"open", "close", "pin", "minutes"}`` from whatever a project holds, the defaults for what is missing or
    wrong. ``minutes`` 0 is no daily limit."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key, default in (("open", DEFAULT_OPEN), ("close", DEFAULT_CLOSE)):
        try:
            out[key] = clock_text(minutes(raw.get(key, default)))
        except ValueError:
            out[key] = default
    try:
        out["pin"] = pin_text(raw.get("pin", DEFAULT_PIN))
    except ValueError:
        out["pin"] = DEFAULT_PIN
    try:
        out["minutes"] = _allowance(raw.get("minutes", 0))
    except (TypeError, ValueError):
        out["minutes"] = 0
    return out


def allowed(now, spec, used=0):
    """Whether a game starts without the PIN at minute *now* of the day, *used* seconds already played that day. The
    same two times are no hours at all."""
    if spec["open"] != spec["close"] and not inside(now, minutes(spec["open"]), minutes(spec["close"])):
        return False
    return not spec["minutes"] or used < spec["minutes"] * 60


def load(project):
    from . import staged_changes
    return clean(staged_changes.load(project).get(STAGED_KEY)) if project else clean(None)


def save(project, open_, close, pin, minutes_a_day):
    """Keep the times, the PIN and the minutes a day in *project*; ValueError for one that is not right."""
    from . import staged_changes
    spec = {"open": clock_text(minutes(open_)), "close": clock_text(minutes(close)), "pin": pin_text(pin),
            "minutes": _allowance(minutes_a_day)}
    data = staged_changes.load(project)
    data[STAGED_KEY] = spec
    staged_changes.save(project, data)
    return spec
