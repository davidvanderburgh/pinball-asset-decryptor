"""This computer's time zone as one line a Linux machine reads as ``TZ`` (PAD-2545).

Some games' cards carry no time zone at all: the machine takes the time from the internet and keeps universal time. What
PAD writes on such a card can carry the zone of the computer it was made on, daylight saving rule included, as in
``EST5EDT,M3.2.0,M11.1.0``.
"""
import re
import sys
import time

_NAME = r"(?:[A-Za-z]{3,8}|<[A-Za-z0-9+-]{3,8}>)"
_OFF = r"[+-]?\d{1,3}(?::\d\d){0,2}"
_DAY = r"(?:M\d{1,2}\.[1-5]\.[0-6]|J?\d{1,3})(?:/%s)?" % _OFF
#: nothing else may reach a machine's start script
RULE = re.compile(r"%s%s(?:%s(?:%s)?(?:,%s,%s)?)?" % (_NAME, _OFF, _NAME, _OFF, _DAY, _DAY))


def _offset(minutes):
    """*minutes* west of universal time, as TZ writes it."""
    h, m = divmod(abs(int(minutes)), 60)
    return "%s%d%s" % ("-" if minutes < 0 else "", h, ":%02d" % m if m else "")


def rule(bias, std=None, dst=None, std_bias=0, dst_bias=-60):
    """The TZ line of a zone as Windows describes it: *bias* minutes west of universal time, *std* and *dst* the
    (month, week 1-5, day 0-6, hour, minute) standard and daylight time begin, None for a zone without the change."""
    line = "PAD" + _offset(bias + std_bias)
    if not (std and dst):
        return line
    days = ["M%d.%d.%d/%d%s" % (*d[:4], ":%02d" % d[4] if d[4] else "") for d in (dst, std)]
    return "%sPADD%s,%s" % (line, _offset(bias + dst_bias), ",".join(days))


def _windows():
    import ctypes
    from ctypes import wintypes as w

    class Day(ctypes.Structure):                             # SYSTEMTIME
        _fields_ = [(n, w.WORD) for n in ("year", "month", "weekday", "week", "hour", "minute", "second", "ms")]

    class Info(ctypes.Structure):
        _fields_ = [("bias", w.LONG), ("std_name", w.WCHAR * 32), ("std", Day), ("std_bias", w.LONG),
                    ("dst_name", w.WCHAR * 32), ("dst", Day), ("dst_bias", w.LONG)]

    def day(t):
        if not t.month or t.year:                            # no change, or one that is only this year's
            return None
        at = t.hour * 60 + t.minute + (1 if t.second == 59 else 0)           # some zones say 23:59:59 for midnight
        return t.month, t.week, t.weekday, at // 60, at % 60

    i = Info()
    if ctypes.windll.kernel32.GetTimeZoneInformation(ctypes.byref(i)) == 0xffffffff:
        return ""
    return rule(i.bias, day(i.std), day(i.dst), i.std_bias, i.dst_bias)


def _unix():
    """The last line of the zone file, where it keeps its rule for the years to come."""
    with open("/etc/localtime", "rb") as f:
        raw = f.read()
    return raw.rsplit(b"\n", 2)[-2].decode("ascii") if raw.startswith(b"TZif") and raw.endswith(b"\n") else ""


def posix_zone():
    """This computer's zone. Where its rule cannot be read, what its clock is off universal time today."""
    try:
        got = _windows() if sys.platform == "win32" else _unix()
    except (OSError, ValueError, IndexError):
        got = ""
    if RULE.fullmatch(got):
        return got
    return "PAD" + _offset(-time.localtime().tm_gmtoff // 60)
