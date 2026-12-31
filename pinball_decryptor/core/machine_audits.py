"""The operator's report: what a machine has counted, kept over time (PAD-2603).

A machine's settings backup (:mod:`.machine_backups`) holds its audits: games played, ball times, coins and the rest
of its service menu's list.  Each backup taken, and each look that found nothing changed, adds what it says to a
history of its own, ``machine_audits/<machine>/<game>.json`` beside the app's settings: the backups themselves are
pruned to a handful.  A maker's own part (which file, which names) is its plugin's ``machine_audits`` module::

    read_tar(raw, game)      {title: {key: figure}} of a backup of a machine that runs *game*
    card_tables(image)       {title: names} of a card image's games (a maker whose backups don't say them)
    tar_tables(raw, game)    {title: names} of a backup (a maker whose backups do)
    label(title)             the game's name in words (without it: the title itself)
    LATE                     when the machine saves its counts, where the latest games can be missing
    report(figures, names)   the rows, in the menu's order; works on a difference as well as on totals
    HEADLINE                 the captions at the top of the report

**A reading** is ``{"stamp", "until", "v": {key: figure}, "back"}``: zeros are left out, *until* is the last time the
machine was seen with the same figures, *back* marks one put back from a backup.  Counts only go up, so one that went
down was reset on the machine and has counted from 0 since; what a restore changes was not played and counts nothing.
Averages of a period are worked out from its own time and balls, never from other averages.
"""
import csv
import importlib
import io
import json
import logging
import os
import re
import threading
import time

from .atomic_file import write_json_atomic

log = logging.getLogger(__name__)

DAY = 24 * 3600
#: the periods the report compares over: ``(key, days, words)``; 0 = from the first reading
SPANS = [("week", 7, "Last 7 days"), ("month", 30, "Last 30 days"), ("quarter", 90, "Last 90 days"),
         ("year", 365, "Last 12 months"), ("all", 0, "Since the first reading")]
#: the fewest weeks the chart shows, when there are that many
MIN_WEEKS = 8
#: a gap between two readings longer than this that crosses into another week is said under the chart (s)
GAP = 2 * DAY
#: how a row's figure is printed (the maker's modules use the same numbers)
COUNT, PERCENT, CLOCK, HOURS, MONEY, SCORE, PER_GAME = 1, 2, 3, 4, 5, 6, 7
#: PAD-2628, past Stern's own row types: money in hundredths, a count per game in hundredths, and a figure that is not a
#: running total (a streak), so nothing can be said of a period
CENTS, RATE, LAST = 32, 33, 34

_lock = threading.RLock()


def root():
    from . import machine_backups
    return os.path.join(os.path.dirname(machine_backups.root()), "machine_audits")      # beside the backups


#: PAD-2628: the makers whose machines' counts are read, each by its plugin's ``machine_audits`` module.  The others:
#: parity: Chicago Gaming keeps its counts in a memory chip on the game board, and PAD has no remote access to a
#: Pedretti or a WPC machine, so there is no settings backup to read
MAKERS = ("stern", "jjp", "pb", "bof", "spooky", "ap", "dp")


def maker(mfr_key):
    """The maker's ``machine_audits`` module, or None: its machines' counts can't be read."""
    if mfr_key not in MAKERS:
        return None
    return importlib.import_module("pinball_decryptor.plugins.%s.machine_audits" % mfr_key)


def offered(mfr_key):
    return mfr_key in MAKERS


def label(mfr_key, title):
    """The game's name as the report says it."""
    say = getattr(maker(mfr_key), "label", None)
    return (say(title) if say else "") or title


# ------------------------------------------------------------------ the history
def _file(mid, title):
    return os.path.join(root(), re.sub(r"[^A-Za-z0-9_.-]+", "_", mid), re.sub(r"[^A-Za-z0-9_.-]+", "_", title) + ".json")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def readings(mid, title):
    """The readings of *title* on machine *mid*, oldest first."""
    got = _load(_file(mid, title)).get("readings")
    return [r for r in got if isinstance(r, dict) and isinstance(r.get("v"), dict)] if isinstance(got, list) else []


def titles(mid):
    """The games of a machine that have readings, the one read last first."""
    d = os.path.dirname(_file(mid, "x"))
    try:
        names = [n[:-5] for n in os.listdir(d) if n.endswith(".json")]
    except OSError:
        return []
    at = {n: (readings(mid, n) or [{}])[-1].get("until") or 0 for n in names}
    return sorted((n for n in names if at[n]), key=lambda n: (-at[n], n))


def add(mid, title, figures, stamp, back=False):
    """Keep one reading; True when the figures were new."""
    v = {k: int(n) for k, n in figures.items() if n}
    with _lock:
        got = readings(mid, title)
        last = got[-1] if got else None
        if last is not None and stamp <= last["until"]:
            return False
        if last is not None and last["v"] == v:
            last["until"] = max(last["until"], stamp)
            new = False
        else:
            got.append({"stamp": stamp, "until": stamp, "v": v, **({"back": True} if back else {})})
            new = True
        path = _file(mid, title)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_json_atomic(path, {"game": title, "readings": got})
        return new


def _add_zip(mid, path, stamp, back=False):
    from . import machine_care
    manifest, raw = machine_care.read_backup(path)
    read = maker(machine_care._maker_of(manifest))
    if read is None:
        return 0
    game = manifest.get("game") or ""
    if hasattr(read, "tar_tables"):
        _learned(read.tar_tables(raw, game))
    n = 0
    for title, figures in read.read_tar(raw, game).items():
        n += add(mid, title, figures, stamp, back)
    return n


def seed(mid):
    """The first time, the backups already kept are the history so far."""
    from . import machine_backups
    with _lock:
        if os.path.isdir(os.path.dirname(_file(mid, "x"))):
            return
        for b in sorted(machine_backups.kept(mid), key=lambda b: b["stamp"]):
            try:
                _add_zip(mid, b["path"], b["stamp"])
            except Exception:                       # noqa: BLE001 - one damaged backup doesn't hide the others
                log.warning("audits of %s", b["path"], exc_info=True)


def note(mid, path, stamp, back=False):
    """What a settings backup at *path*, taken (or found still true) at *stamp*, says.  Never raises: a backup is
    never lost over its report."""
    try:
        with _lock:
            seed(mid)
            return _add_zip(mid, path, stamp, back)
    except Exception:                               # noqa: BLE001
        log.warning("audits of %s", path, exc_info=True)
        return 0


# ------------------------------------------------------------------ what was counted
def derived(average, over):
    """The key of a total worked out from an average the machine keeps, times *over*, the count it is an average of."""
    return "~%s|%s" % (average, over)


def _went_down(k, n, a, b):
    """What a count that is lower than before was counted since."""
    if k.startswith("~"):                           # an average's rounding, unless its count was reset too
        over = k.split("|", 1)[1]
        if b["v"].get(over, 0) >= a["v"].get(over, 0):
            return 0
    return n                                        # reset on the machine: it has counted from 0 since


def step(a, b):
    """What was counted between reading *a* and the next one, *b*."""
    if b.get("back"):
        return {}
    old = a["v"]
    out = {}
    for k, n in b["v"].items():
        d = n - old.get(k, 0)
        d = _went_down(k, n, a, b) if d < 0 else d
        if d:
            out[k] = d
    return out


def _sum(steps):
    out = {}
    for s in steps:
        for k, n in s.items():
            out[k] = out.get(k, 0) + n
    return out


def counted(got, days, now):
    """``(figures counted, since)`` over the last *days* (0: all): from the last reading at least that old, else the
    first there is.  *since* is when that reading was last true, so a machine not read for a month says so."""
    if len(got) < 2 and not (got and got[0]["until"] > got[0]["stamp"]):
        return None, 0.0
    start = now - days * DAY if days else got[0]["stamp"]
    i = max([n for n, r in enumerate(got) if r["stamp"] <= start] or [0])
    since = min(max(start, got[i]["stamp"]), got[i]["until"])
    return _sum(step(a, b) for a, b in zip(got[i:], got[i + 1:])), since


def _edges(got):
    """The ends of the weeks, oldest first: 7 days each, back from the last reading.  An edge within a day of a reading
    moves onto it, so a machine read about once a week, or more often, has each week's own count."""
    first, edges = got[0]["stamp"], [got[-1]["until"]]
    while edges[0] > first:
        want = edges[0] - 7 * DAY
        near = min((min(max(want, r["stamp"]), r["until"]) for r in got), key=lambda t: abs(t - want))
        edges.insert(0, near if abs(near - want) <= DAY else want)
    if len(edges) > 2 and edges[0] < first:
        edges[0] = first                        # begun part way through its week: weekly() leaves it out
        return edges, True
    return edges, False


def weekly(got):
    """``[{"week": "2026-12-21", "v": figures, "shared": bool}]``: full weeks up to the last reading, by the day each
    begins.  What was counted between two readings in different weeks is shared out evenly over the time between them."""
    if len(got) < 2 and not (got and got[0]["until"] > got[0]["stamp"]):
        return []
    edges, part_first = _edges(got)
    weeks = [{"week": _day(max(lo, got[0]["stamp"])), "from": lo, "to": hi, "v": {}, "shared": False}
             for lo, hi in zip(edges, edges[1:])]
    weeks[-1]["to"] = float("inf")
    for a, b in zip(got, got[1:]):
        s = step(a, b)
        t0, t1 = a["until"], b["stamp"]
        over = [w for w in weeks if w["from"] < t1 and w["to"] > t0] or [w for w in weeks if w["from"] <= t1 < w["to"]]
        for w in over:
            # the count at each edge, rounded: the shares always add up to what was counted
            lo = 0.0 if w is over[0] else (w["from"] - t0) / (t1 - t0)
            hi = 1.0 if w is over[-1] else (w["to"] - t0) / (t1 - t0)
            for k, n in s.items():
                part = round(n * hi) - round(n * lo)
                if part:
                    w["v"][k] = w["v"].get(k, 0) + part
            w["shared"] = w["shared"] or bool(s and len(over) > 1 and t1 - t0 > GAP)
    return [{"week": w["week"], "v": w["v"], "shared": w["shared"]} for w in weeks[part_first:]]


def plays(mfr_key, mid, day_end=None):
    """The games played on a machine, all its games together, for the service log (PAD-2716), or None when nothing was
    read: ``{"id": mid, "raw": what its counters say, "odo": what was counted since the first reading on top of that one,
    "until": when it was last read}``.  *odo* never goes down.  With *day_end* also ``"then"``, *odo* at that time (the
    first reading's when it is from before that)."""
    read = maker(mfr_key)
    seed(mid)
    all_got = [(names(t), got) for t in titles(mid) for got in [readings(mid, t)] if got] if read is not None else []
    if not all_got:
        return None

    def count(figures, table):
        return max(0, int(read.report(figures, table)["plays"] or 0)) if figures else 0

    def odo(cut=float("inf")):
        n = 0
        for table, got in all_got:
            upto = [r for r in got if r["stamp"] <= cut]
            if upto:
                n += count(upto[0]["v"], table) + count(_sum(step(a, b) for a, b in zip(upto, upto[1:])), table)
        return n
    out = {"id": mid, "raw": sum(count(got[-1]["v"], table) for table, got in all_got), "odo": odo(),
           "until": max(got[-1]["until"] for _t, got in all_got)}
    if day_end is not None:
        out["then"] = odo(max(day_end, min(got[0]["stamp"] for _t, got in all_got)))
    return out


# ------------------------------------------------------------------ the names
def _names_file():
    return os.path.join(root(), "names.json")


def names(title):
    """The title's own list of audits as its game program has it, or None when no card of it was read yet."""
    got = (_load(_names_file()).get("titles") or {}).get(title)
    return got if isinstance(got, list) and got else None


def _learned(tables, **card):
    """Keep the names of these titles (and, from a card image, which image said them)."""
    with _lock:
        data = _load(_names_file())
        before = json.dumps(data, sort_keys=True)
        data.setdefault("cards", {}).update(card)
        data.setdefault("titles", {}).update(tables)
        if json.dumps(data, sort_keys=True) != before:
            os.makedirs(root(), exist_ok=True)
            write_json_atomic(_names_file(), data)


def learn(mfr_key, card):
    """Read the names of a card image's games, once per image (seconds: never on the UI's thread)."""
    read = maker(mfr_key)
    if not hasattr(read, "card_tables") or not card:
        return False
    try:
        st = os.stat(card)
    except OSError:
        return False
    if not os.path.isfile(card):
        return False
    where, sig = os.path.normcase(os.path.abspath(card)), [st.st_size, st.st_mtime_ns]
    if (_load(_names_file()).get("cards") or {}).get(where) == sig:
        return False
    try:
        got = read.card_tables(card)
    except Exception:                               # noqa: BLE001 - not a card this reads: the standard names do
        log.info("audit names of %s", card, exc_info=True)
        got = {}
    _learned(got, **{where: sig})
    return bool(got)


# ------------------------------------------------------------------ the report
def words(value, kind):
    """A figure as the report shows it."""
    if value is None:
        return ""
    if kind in (CENTS, RATE):
        return "%s.%02d" % (format(value // 100, ","), value % 100)
    if kind == PERCENT:
        return "%d%%" % value
    if kind == CLOCK:
        return "%d:%02d" % divmod(value, 60)
    if kind == HOURS:
        return "%d h %d min" % (value // 3600, value % 3600 // 60)
    return format(value, ",")


def is_average(kind):
    """An average or a share: it has no "+3 this week", only its own figure over the week."""
    return kind in (PERCENT, CLOCK, RATE)


def _by_name(rep):
    return {r["name"]: r["value"] for r in rep["rows"]}


def _day(stamp):
    return time.strftime("%Y-%m-%d", time.localtime(stamp)) if stamp else ""


def build(mfr_key, mid, title, span="week", now=None):
    """Everything the report shows of one game on one machine, or None when it was never read."""
    read, got = maker(mfr_key), readings(mid, title)
    if read is None or not got:
        return None
    now = time.time() if now is None else now
    table = names(title)
    days = next((d for k, d, _w in SPANS if k == span), 7)
    total = read.report(got[-1]["v"], table)
    if not total["rows"]:
        return None
    diff, since = counted(got, days, now)
    during = _by_name(read.report(diff, table)) if diff is not None else {}
    played = diff is not None and read.report(diff, table)["plays"]
    rows = []
    for r in total["rows"]:
        d = during.get(r["name"])
        if r["kind"] == LAST or is_average(r["kind"]) and not played:
            d = None                                # no game in the period: no average of it either
        rows.append({"name": r["name"], "kind": r["kind"], "value": r["value"],
                     "text": words(r["value"], r["kind"]) or "-",
                     "period": d, "period_text": words(d, r["kind"])})
    have, head = {r["name"] for r in rows}, {}
    for n, said in read.HEADLINE:                   # one of each: a maker's titles have their own name for it
        if n in have and said not in head:
            head[said] = n
    headline = [[n, said] for said, n in head.items()] or [[rows[0]["name"]] * 2]
    weeks = weekly(got)
    if days:
        weeks = weeks[-max(MIN_WEEKS, -(-days // 7)):]
    out_weeks = []
    for w in weeks:
        rep = read.report(w["v"], table)
        out_weeks.append({"week": w["week"], "shared": w["shared"],
                          "v": {r["name"]: (None if r["kind"] == LAST or is_average(r["kind"]) and not rep["plays"]
                                          else r["value"])
                                for r in rep["rows"]}})
    return {"game": title, "read": time.strftime("%Y-%m-%d %H:%M", time.localtime(got[-1]["until"])),
            "first": _day(got[0]["stamp"]), "count": len(got), "span": span, "since": _day(since), "rows": rows,
            "weeks": out_weeks, "headline": headline, "left_out": total["left_out"],
            "late": getattr(read, "LATE", ""), "label": label(mfr_key, title),
            "unnamed": total["unnamed"], "named": table is not None}


def to_csv(rep):
    """The report as CSV text: a row per audit, its total, what was counted in the period, then week by week."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Audit", "Total on " + rep["read"][:10]] + (["Since " + rep["since"]] if rep["since"] else [])
               + ["Week of " + k["week"] for k in rep["weeks"]])

    def cell(value, kind):
        if value is None:
            return ""
        return "%d.%02d" % divmod(value, 100) if kind in (CENTS, RATE) else value
    unit = {PERCENT: " (%)", CLOCK: " (seconds)", HOURS: " (seconds)"}
    for r in rep["rows"]:
        w.writerow([r["name"] + unit.get(r["kind"], ""), cell(r["value"], r["kind"])]
                   + ([cell(r["period"], r["kind"])] if rep["since"] else [])
                   + [cell(k["v"].get(r["name"]), r["kind"]) for k in rep["weeks"]])
    return out.getvalue()
