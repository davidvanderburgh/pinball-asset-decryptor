"""When a machine goes on and off by itself (PAD-2601). Pure: times in, times out.

A rule is ``{"days": [0 Monday .. 6 Sunday], "on": "18:00", "off": "23:30"}``; either time may be "" (only off at night,
say). An off at or before its on is on the next day. Where the on times of two rules overlap, the machine stays on until
the last of them ends. Times are the clock on the wall: a day the clocks change keeps them.
"""

import datetime
import time

#: a time PAD could not keep (it was closed, the computer slept) is still kept this long after it, in seconds
LATE = 30 * 60
_AHEAD = 9                                              # days: every rule comes round in 7


def _stamp(day, at, plus=0):
    d = day + datetime.timedelta(days=plus)
    hour, minute = int(at[:2]), int(at[3:])
    return time.mktime((d.year, d.month, d.day, hour, minute, 0, 0, 0, -1))


def _all(rules, start, end):
    """Every ``(when, on)`` of the days from *start* to *end*, in order."""
    spans, single = [], set()
    day = start
    while day <= end:
        for r in rules:
            if day.weekday() not in r["days"]:
                continue
            if r["on"] and r["off"]:
                on, off = _stamp(day, r["on"]), _stamp(day, r["off"], int(r["off"] <= r["on"]))
                if off > on:                            # else the clocks went forward over all of it
                    spans.append((on, off))
            elif r["on"]:
                single.add((_stamp(day, r["on"]), True))
            else:
                single.add((_stamp(day, r["off"]), False))
        day += datetime.timedelta(days=1)
    out = set()
    joined = []
    for on, off in sorted(spans):
        if joined and on <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], off)
        else:
            joined.append([on, off])
    for on, off in joined:
        out |= {(on, True), (off, False)}
    # an on of its own at the very time another rule goes off: on wins, nobody wants the machine to blink
    ons = {when for when, on in out | single if on}
    return sorted((when, on) for when, on in out | single if on or when not in ons)


def events(rules, since, now):
    """What was due after *since*, up to and with *now*: ``[(when, on)]``, in order."""
    if not rules or now <= since:
        return []
    today = datetime.date.fromtimestamp(now)
    # a week back, so a machine that is on for days by rules that meet has no made-up start in here
    return [e for e in _all(rules, today - datetime.timedelta(days=8), today + datetime.timedelta(days=2))
            if since < e[0] <= now]


def upcoming(rules, now):
    """The next ``(when, on)`` after *now*, or None."""
    if not rules:
        return None
    today = datetime.date.fromtimestamp(now)
    week = now + 8 * 86400                              # past it is where the days looked at end, not the machine's time
    return next((e for e in _all(rules, today - datetime.timedelta(days=8), today + datetime.timedelta(days=_AHEAD))
                 if now < e[0] <= week), None)
