"""THEMES BY DATE (PAD-2550): a theme with dates is worn on those days, every year, and the usual look comes back after.

The shared half, with no maker in it: what a theme's dates are, which theme a day shows, and the line the machine reads.
A theme's dates are ``{"from": "MM-DD", "to": "MM-DD"}``, both days included; a "to" before the "from" runs over New Year
(12-20 to 01-05). When two themes have dates on one day, the one with FEWER days is worn, so a birthday shows inside
a December of Christmas; the lower theme number settles a tie. 29 February counts as the 28th in a year without one.

The machine does the same sum when the game starts (Stern: pad_mode_runtime.c ``scnv_run_began``; the other makers: their
mode runtimes, PAD-2577); :func:`showing` is the reference they are all tested against, day by day.
"""
from __future__ import annotations

import datetime

#: the days of each month in a leap year: every day a theme can be given
MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def offered(mfr):
    """Whether *mfr*'s current platform can wear a theme by date."""
    key = getattr(mfr, "key", "") if mfr is not None else ""
    from ..plugins import mode_themes
    if mode_themes.by_page(mfr):
        return True
    # parity: no themes on Pedretti, Spike 1, SAM, Chicago Gaming or the ROM machines, so nothing to put dates on.
    # Pedretti: an update to Tales of the Arabian Nights brings only the program and three data files, with no place for
    # a second set of pictures, and on Funhouse 2.0 our code sees the switches and lights, not the files the game opens
    return key == "stern" and getattr(mfr, "_era", "") in ("spike2", "spike3")


def day(text):
    """``"12-01"`` as 1201; ValueError for anything that is not a day of the year."""
    month, dash, dom = str(text).strip().partition("-")
    if not (dash and month.isdecimal() and dom.isdecimal() and len(month) <= 2 and len(dom) <= 2
            and 1 <= int(month) <= 12 and 1 <= int(dom) <= MONTH_DAYS[int(month) - 1]):
        raise ValueError("%r is not a day of the year" % (text,))
    return int(month) * 100 + int(dom)


def clean(raw):
    """*raw* as ``{"from", "to"}`` in two digits each, ``None`` when it holds no dates."""
    if not isinstance(raw, dict):
        return None
    try:
        return {k: "%02d-%02d" % divmod(day(raw.get(k)), 100) for k in ("from", "to")}
    except ValueError:
        return None


def _name(text):
    month, dom = divmod(day(text), 100)
    return "%d %s" % (dom, MONTHS[month - 1])


def text(dates):
    """*dates* in words: ``"14 March"`` or ``"1 December to 31 December"``."""
    a, b = _name(dates["from"]), _name(dates["to"])
    return a if a == b else "%s to %s" % (a, b)


def _in_year(mmdd, year):
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return 228 if mmdd == 229 and not leap else mmdd


def began(dates, date):
    """The day the run of *dates* that *date* falls in began, ``None`` when *date* is outside them."""
    a, b = (_in_year(day(dates[k]), date.year) for k in ("from", "to"))
    now = date.month * 100 + date.day
    if a <= b:
        year = date.year if a <= now <= b else 0
    else:
        year = date.year if now >= a else date.year - 1 if now <= b else 0
    if not year:
        return None
    month, dom = divmod(_in_year(day(dates["from"]), year), 100)
    return datetime.date(year, month, dom)


def days(dates):
    """How many days of a leap year *dates* covers."""
    a, b = (sum(MONTH_DAYS[:v // 100 - 1]) + v % 100 for v in (day(dates["from"]), day(dates["to"])))
    return (b - a) % 366 + 1


def order(by_theme):
    """``[(theme, dates), ...]`` of ``{theme: dates}``, the one that is worn first when several fit a day."""
    return sorted(by_theme.items(), key=lambda kv: (days(kv[1]), kv[0]))


def showing(by_theme, date):
    """The theme ``{theme: dates}`` puts on for *date*, 0 for the usual one."""
    return next((n for n, d in order(by_theme) if began(d, date)), 0)


def clashes(by_theme):
    """``{theme: [the themes worn instead of it on some of its days]}``."""
    ranked, out = order(by_theme), {}
    year = [datetime.date(2024, 1, 1) + datetime.timedelta(days=i) for i in range(366)]
    covers = {n: {d for d in year if began(dates, d)} for n, dates in ranked}
    for i, (n, _d) in enumerate(ranked):
        over = [m for m, _x in ranked[:i] if covers[m] & covers[n]]
        if over:
            out[n] = over
    return out
