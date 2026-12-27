"""Your year in pinball (PAD-2548): what the games recorded on every machine add up to over one year.

:func:`collect` reads the machines' counted games (:mod:`.play_stats`), :func:`recap` turns them into plain numbers; the
page (webui/static/js/tabs/playstats_year.js) and the video (:mod:`.year_video`) both draw those.  It knows no maker: a
machine with recorded games is in it.
"""
from __future__ import annotations

import collections
import os
import time

from . import machine_history as MH, play_stats as P

#: a night goes on until five in the morning
NIGHT_S = 5 * 3600
#: a game dated before this was recorded with the machine's clock not set
CLOCK_SET = 1_000_000_000
SHOTS = 5
SCORES = 8


def collect(machines, within=None):
    """``(data, left)``: every machine's games and shot names, and how many recordings are still to count.  *machines*:
    ``[(id, label)]``.  *within*: seconds to count for before it answers with what it has."""
    until = time.monotonic() + within if within else None
    data, left = [], 0
    for mid, label in machines:
        recs, more = P.recordings(mid, max(0.01, until - time.monotonic()) if until else None)
        left += more
        games = P._games(mid, recs)
        if not games:
            continue
        shots, every = {}, P.everything(mid, recs)
        for title in {g["title"] for g in games}:
            shots[title] = {P._key(s["made"] or s["enter"]): s for s in P.shot_map(*P._names_now(title, every))}
        data.append({"id": mid, "label": label, "games": games, "shots": shots})
    return data, left


def _year(g):
    return time.localtime(g["start"]).tm_year


def years(data):
    """The years there are games of, the newest first."""
    return sorted({_year(g) for m in data for g in m["games"] if g["start"] >= CLOCK_SET}, reverse=True)


def seen_years(mids):
    """The years the machines *mids* have recordings of, the newest first, read off the files' names: nothing is counted,
    so it costs nothing to ask."""
    starts = []
    for mid in mids:
        try:
            starts += [int(n.split("-")[0]) for n in os.listdir(MH.folder(mid)) if MH.NAME.match(n)]
        except OSError:
            continue
        starts += [g["start"] for c in P.everything(mid, []) for g in c["games"]]
    return sorted({time.localtime(s).tm_year for s in starts if s >= CLOCK_SET}, reverse=True)


def first_year(have, now=None):
    """The year to open with: this one, but in January the one that just ended.  The newest with games when neither has
    any; 0 without games."""
    now = time.localtime(now)
    for y in ([now.tm_year - 1] if now.tm_mon == 1 else []) + [now.tm_year]:
        if y in have:
            return y
    return have[0] if have else 0


def _night(start):
    """The evening a game belongs to, as ``(year, month, day)``."""
    return tuple(time.localtime(start - NIGHT_S)[:3])


def _date(ymd):
    return "%04d-%02d-%02d" % tuple(ymd)


def _top(rows):
    """The best finished score of *rows* ``[(game, player, machine)]`` as the page shows it, or None."""
    best = max(((g["scores"][p - 1], -g["start"], p, g, m) for g, p, m in rows if g["finished"] and g["scores"][p - 1] > 0),
               key=lambda r: r[:3], default=None)
    if not best:
        return None
    score, _, p, g, m = best
    return {"title": P.title_name(g["title"]), "score": score, "player": g["seats"][p - 1][1],
            "date": _date(time.localtime(g["start"])[:3]), "machine": m["label"]}


def recap(data, year=0, player="", now=None):
    """The numbers of *year* (0: :func:`first_year`), for everyone or for one *player* (a ``people`` id)."""
    have = years(data)
    year = year if year in have else first_year(have, now)
    rows = [(g, m) for m in data for g in m["games"] if g["start"] >= CLOCK_SET and _year(g) == year]
    rows.sort(key=lambda r: r[0]["start"])
    played, called = collections.Counter(), {}
    for g, _ in rows:
        for who, name in dict(g["seats"]).items():
            if who:
                played[who] += 1
                called[who] = name
    player = player if player in called else ""

    def mine(g):
        return [p for p, (who, _) in enumerate(g["seats"], 1) if not player or who == player]
    rows = [(g, m) for g, m in rows if mine(g)]
    seats = [(g, p, m) for g, m in rows for p in mine(g)]
    months = [0] * 12
    for g, _ in rows:
        months[time.localtime(g["start"]).tm_mon - 1] += 1
    longest = max((r for r in rows if r[0]["finished"]), key=lambda r: r[0]["seconds"], default=None)
    return {
        "year": year, "years": have, "player": player, "player_name": called.get(player, ""),
        "people": [[who, called[who]] for who, _ in sorted(played.items(), key=lambda r: (-r[1], r[0]))],
        "undated": sum(1 for m in data for g in m["games"] if g["start"] < CLOCK_SET),
        "games": len(rows), "seconds": sum(g["seconds"] for g, _ in rows),
        "balls": sum(1 for g, _ in rows for p, _ms in g["balls"] if not player or p in mine(g)),
        "days": len({_night(g["start"]) for g, _ in rows}), "titles": len({g["title"] for g, _ in rows}),
        "months": months, "busiest": max(range(12), key=lambda i: months[i]) if rows else None,
        "scores": _scores(seats), "shots": _shots(seats, player), "machine": _machine(rows), "night": _best_night(rows, mine),
        "longest": longest and {"title": P.title_name(longest[0]["title"]), "seconds": longest[0]["seconds"],
                                "date": _date(time.localtime(longest[0]["start"])[:3])},
    }


def _scores(seats):
    """The best score on every title, the one played most first."""
    by = collections.defaultdict(list)
    for g, p, m in seats:
        by[P.title_name(g["title"])].append((g, p, m))
    out = [dict(top, games=len({(m["id"], g["id"]) for g, _, m in rows}))
           for rows in by.values() for top in [_top(rows)] if top]
    return sorted(out, key=lambda r: (-r["games"], r["title"]))[:SCORES]


def _shots(seats, player):
    """The shots made most.  ``of``: the tries, where the machine can tell a miss."""
    total, seen = collections.defaultdict(lambda: [0, 0]), set()
    shot = {}
    for g, p, m in seats:
        if not player:                                    # a game's own numbers hold every player's, and what nobody's was
            if (m["id"], g["id"], g["title"]) in seen:
                continue
            seen.add((m["id"], g["id"], g["title"]))
        for k, (made, missed) in (P._part(g, p) if player else g)["shots"].items():
            s = m["shots"][g["title"]].get(k)
            if s:
                at = (P.title_name(g["title"]), s["name"])
                shot[at] = s
                total[at][0] += made
                total[at][1] += missed
    out = [{"title": t, "name": n, "made": made,
            "of": made + missed if shot[t, n]["made"] and shot[t, n]["enter"] else None,
            "reached": not shot[t, n]["made"]} for (t, n), (made, missed) in total.items() if made]
    return sorted(out, key=lambda r: (-r["made"], r["title"], r["name"]))[:SHOTS]


def _machine(rows):
    """The machine with the most games, then the most time."""
    by = {}
    for g, m in rows:
        r = by.setdefault((m["id"], g["title"]), {"title": P.title_name(g["title"]), "label": m["label"], "games": 0,
                                                  "seconds": 0})
        r["games"] += 1
        r["seconds"] += g["seconds"]
    if not by:
        return None
    top = max(by.values(), key=lambda r: (r["games"], r["seconds"], r["label"]))
    twin = sum(r["title"] == top["title"] for r in by.values()) > 1        # two of one title: which of them
    return dict(top, label=top["label"] if twin else "", share=round(100 * top["games"] / len(rows)), machines=len(by))


def _best_night(rows, mine):
    """The night with the most games, then the most time."""
    by = collections.defaultdict(list)
    for g, m in rows:
        by[_night(g["start"])].append((g, m))
    if not by:
        return None
    day, best = max(by.items(), key=lambda r: (len(r[1]), sum(g["seconds"] for g, _ in r[1]), r[0]))
    return {"date": _date(day), "games": len(best), "seconds": sum(g["seconds"] for g, _ in best),
            "top": _top([(g, p, m) for g, m in best for p in mine(g)])}
