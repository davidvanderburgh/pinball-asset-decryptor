"""A machine's service log (PAD-2716): what was done to it and when, and what is due again.

One file per machine of My machines, ``service_log/<machine>.json`` beside the app's settings::

    {"key": the machine's key, "who": a found machine's identity or None,
     "jobs": {job: {"plays", "months", "from": {"day", "total"}, "told"}},
     "log": [{"id", "job", "day", "total", "note"}],
     "count": {"total", "src", "odo", "raw", "at", "day", "before"}}

A key is what the smart plug uses (core/machine_power.py): a row's id, ``net:<address>`` or ``own:<id>``.

**total** is PAD's own count of the machine's plays and never goes down, so a count that was reset on the machine or put
back from a backup neither hides a job that is due nor makes one due.  It is fed by the machine's readings
(:func:`.machine_audits.plays`) or by what the owner types.  A baseline from before any count is known has the total None
and takes the first count that comes.

A job is due when it was last done that many plays or months ago, whichever comes first; one never logged counts from the
day its reminder was set.
"""
import calendar
import datetime
import json
import logging
import os
import re
import threading
import time
import uuid

from .atomic_file import write_json_atomic

log = logging.getLogger(__name__)

#: ``(job, name, words when it is due, usual plays, usual months)``: the usual figures are only shown as an example
JOBS = [("clean", "Clean the playfield", "Clean due", 500, 3),
        ("wax", "Wax the playfield", "Wax due", 1000, 6),
        ("rubbers", "Change the rubbers", "New rubbers due", 5000, 24),
        ("balls", "Change the balls", "New balls due", 3000, 12)]
NAMES = {j[0]: j[1] for j in JOBS}
#: in the log: what was done
DONE = {"clean": "Cleaned", "wax": "Waxed", "rubbers": "New rubbers", "balls": "New balls", "repair": "Repair"}
MOST_PLAYS, MOST_MONTHS, MOST_COUNT = 1000000, 120, 100000000

_lock = threading.RLock()


class Unreadable(Exception):
    """The machine's file is there and can't be opened now: nothing is written over it."""


def root():
    from . import config
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "service_log")


def _file(key):
    return os.path.join(root(), re.sub(r"[^A-Za-z0-9_.-]+", "_", key) + ".json")


def _whole(n, most):
    return n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= most else None


def day_of(text):
    """``"2026-12-31"`` as a date, or None."""
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _clean(data, key):
    """What a file says, with whatever is not as it should be left out."""
    out = {"key": key, "who": data.get("who"), "jobs": {}, "log": [], "count": None}
    jobs, entries, count = data.get("jobs"), data.get("log"), data.get("count")
    for job, one in (jobs.items() if isinstance(jobs, dict) else ()):
        since = one.get("from") if isinstance(one, dict) else None
        if job in NAMES and isinstance(since, dict) and day_of(since.get("day")):
            out["jobs"][job] = {"plays": _whole(one.get("plays"), MOST_PLAYS) or 0, "told": one.get("told") is True,
                                "months": _whole(one.get("months"), MOST_MONTHS) or 0,
                                "from": {"day": since["day"], "total": _whole(since.get("total"), 1 << 53)}}
    for e in (entries if isinstance(entries, list) else ()):
        if isinstance(e, dict) and e.get("job") in DONE and day_of(e.get("day")):
            out["log"].append({"id": str(e.get("id") or uuid.uuid4().hex[:12]), "job": e["job"], "day": e["day"],
                               "total": _whole(e.get("total"), 1 << 53), "note": str(e.get("note") or "")})
    if isinstance(count, dict) and _whole(count.get("total"), 1 << 53) is not None \
            and _whole(count.get("raw"), 1 << 53) is not None:
        out["count"] = dict(count, odo=_whole(count.get("odo"), 1 << 53) or 0, src=str(count.get("src") or "typed"),
                            at=count["at"] if isinstance(count.get("at"), (int, float)) else 0)
    return out


def load(key):
    """The machine's log, empty when it has none.  Raises :class:`Unreadable`."""
    with _lock:
        try:
            with open(_file(key), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            data = {}
        except OSError as e:
            raise Unreadable("PAD can't open this machine's service log now (%s)." % e) from e
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):                  # damaged: kept beside the new one, never written over
            aside = "%s.damaged-%d" % (_file(key), time.time())
            log.warning("service log of %s is damaged: kept as %s", key, aside)
            try:
                os.replace(_file(key), aside)
            except OSError as e:
                raise Unreadable("PAD can't open this machine's service log now (%s)." % e) from e
            data = {}
        return _clean(data, key)


def _save(data):
    os.makedirs(root(), exist_ok=True)
    write_json_atomic(_file(data["key"]), data)


def has(key):
    """Something was logged or set for the machine."""
    try:
        data = load(key)
    except Unreadable:
        return True
    return bool(data["log"] or data["jobs"])


def keys():
    """Every machine with a log."""
    out = []
    try:
        names = [n for n in os.listdir(root()) if n.endswith(".json")]
    except OSError:
        return []
    for n in names:
        try:
            with open(os.path.join(root(), n), encoding="utf-8") as f:
                key = json.load(f).get("key")
        except (OSError, ValueError, AttributeError, RecursionError):
            continue
        if isinstance(key, str) and _file(key) == os.path.join(root(), n):
            out.append(key)
    return out


# ------------------------------------------------------------------ the count
def _baselines(data):
    return [e for e in data["log"]] + [j["from"] for j in data["jobs"].values()]


def _counted(data, count):
    """*count* is the machine's count now: what was waiting for one starts from it."""
    data["count"] = count
    for b in _baselines(data):
        b["total"] = count["total"] if b["total"] is None else min(b["total"], count["total"])


def _read(data, got):
    """The machine's own readings (:func:`.machine_audits.plays`); True when they changed the count."""
    src, now = "auto:" + got["id"], data["count"]
    if now is None:
        total = got["raw"]
    elif now["src"] == src and got["odo"] >= now["odo"]:
        total = now["total"] + got["odo"] - now["odo"]
    elif now["src"] == "typed" and got["until"] <= now["at"]:
        return False                                    # what was typed is newer
    else:                                               # typed before, or another machine's readings
        total = now["total"] + max(0, got["raw"] - now["raw"])
    new = {"total": total, "src": src, "odo": got["odo"], "raw": got["raw"], "at": got["until"]}
    if now == new:
        return False
    _counted(data, new)
    return True


def _typed(data, plays, today):
    """The owner read *plays* off the machine.  Fewer than last time means its counter was reset, unless the last
    number was typed today too: then that one was a mistake."""
    now = data["count"]
    if now is not None and plays < now["raw"] and now["src"] == "typed" and now.get("day") == today.isoformat():
        before = now.get("before")                      # as if the wrong number had never been typed
        now = before if isinstance(before, dict) and "raw" in before and "total" in before else None
    if now is None:
        total = plays
    else:
        total = now["total"] + (plays - now["raw"] if plays >= now["raw"] else plays)
    before = {"total": now["total"], "raw": now["raw"]} if now else None
    _counted(data, {"total": total, "src": "typed", "odo": 0, "raw": plays, "at": time.time(), "day": today.isoformat(),
                    "before": before})


def read(key, got, today=None):
    """The machine's log, with its own count taken in when it has one."""
    with _lock:
        data = load(key)
        if not (data["log"] or data["jobs"] or data["count"]):
            return data                                 # nothing kept for it: no file made for looking
        new = bool(got) and _read(data, got)
        for job, one in data["jobs"].items():           # due no more (a corrected number): news again when it is
            if one["told"] and not state(data, job, today)["due"]:
                one["told"], new = False, True
        if new:
            _save(data)
        return data


def typed(key, plays, today=None):
    with _lock:
        data = load(key)
        _typed(data, _count(plays), today or datetime.date.today())
        _save(data)


def _number(value, most, what):
    text = re.sub(r"[\s,.]", "", str(value if value is not None else ""))
    if not text:
        return 0
    if not text.isdecimal() or int(text) > most:
        raise ValueError("Type %s as a whole number, up to %s." % (what, format(most, ",")))
    return int(text)


def _count(value):
    if not str(value if value is not None else "").strip():
        raise ValueError("Type the number of plays the machine shows.")
    return _number(value, MOST_COUNT, "the plays")


# ------------------------------------------------------------------ what the owner does
def done(key, job, day=None, note="", plays=None, got=None, today=None):
    """Log *job* as done on *day* (``"2026-12-31"``, None: today).  *got*: the machine's own count
    (:func:`.machine_audits.plays` of that day's end, its ``then``); *plays*: what the owner read off the machine then."""
    today = today or datetime.date.today()
    when = day_of(day) if day else today
    note = " ".join(str(note or "").split())[:500]
    if job not in DONE:
        raise ValueError("PAD doesn't know this job.")
    if when is None:
        raise ValueError("Pick the day it was done.")
    if when > today:
        raise ValueError("That day hasn't come yet. Pick today or an earlier day.")
    if job == "repair" and not note:
        raise ValueError("Write what was repaired.")
    said = None if plays is None or not str(plays).strip() else _count(plays)
    with _lock:
        data = load(key)
        if got:
            _read(data, got)
        count = data["count"]
        earlier = when < today and said is not None and count is not None and said < count["raw"]
        if said is not None and not earlier:
            _typed(data, said, today)
            count = data["count"]
        total = count["total"] if count else None
        if earlier:
            total = max(0, count["total"] - (count["raw"] - said))
        elif got and when < today and count["src"] == "auto:" + got["id"] and "then" in got:
            total = max(0, count["total"] - (got["odo"] - got["then"]))
        entry = {"id": uuid.uuid4().hex[:12], "job": job, "day": when.isoformat(), "total": total, "note": note}
        data["log"].append(entry)
        if job in data["jobs"]:
            data["jobs"][job]["told"] = False
        _save(data)
        return entry["id"]


def remove(key, entry):
    """Take a line out of the log: a job ticked by mistake is due again."""
    with _lock:
        data = load(key)
        gone = [e for e in data["log"] if e["id"] == entry]
        if not gone:
            return False
        data["log"] = [e for e in data["log"] if e["id"] != entry]
        for e in gone:
            if e["job"] in data["jobs"]:
                data["jobs"][e["job"]]["told"] = False
        _save(data)
        return True


def set_every(key, job, plays, months, today=None, got=None):
    """How long *job* lasts; nothing in both: no reminder."""
    if job not in NAMES:
        raise ValueError("PAD doesn't know this job.")
    plays = _number(plays, MOST_PLAYS, "the plays")
    months = _number(months, MOST_MONTHS, "the months")
    with _lock:
        data = load(key)
        if got:
            _read(data, got)
        if not plays and not months:
            data["jobs"].pop(job, None)
        else:
            old = data["jobs"].get(job)
            since = old["from"] if old else {"day": (today or datetime.date.today()).isoformat(),
                                             "total": data["count"]["total"] if data["count"] else None}
            data["jobs"][job] = {"plays": plays, "months": months, "from": since, "told": False}
        _save(data)


def told(key, jobs):
    """The owner's phone was told that *jobs* are due: once is enough until they are done."""
    with _lock:
        data = load(key)
        for job in jobs:
            if job in data["jobs"]:
                data["jobs"][job]["told"] = True
        _save(data)


def rekey(old, new):
    """The machine has another key now (a found one was added, or the router moved it).  With a log under both, they
    become one: the settings made on the new key win."""
    with _lock:
        if old == new or not os.path.exists(_file(old)):
            return False
        a, b = load(old), load(new)
        if a["count"] and b["count"]:                   # the same machine, counted twice: on one scale
            by = b["count"]["total"] - a["count"]["total"]
            low = min([0] + [x["total"] + by for x in _baselines(a) if x["total"] is not None])
            for x in _baselines(a):
                if x["total"] is not None:
                    x["total"] += by - low
            for x in _baselines(b):
                if x["total"] is not None:
                    x["total"] -= low
            b["count"]["total"] -= low
        b["count"] = b["count"] or a["count"]
        b["jobs"] = {**a["jobs"], **b["jobs"]}
        b["log"] = a["log"] + b["log"]
        b["who"] = b["who"] or a["who"]
        if b["count"]:
            _counted(b, b["count"])
        _save(b)
        os.remove(_file(old))
        return True


def drop(key):
    with _lock:
        try:
            os.remove(_file(key))
        except FileNotFoundError:
            return False
        return True


def follow(rows, network):
    """Logs of machines found on the network go where the machine goes: to its row once it has one, else to its new
    address.  *rows*: ``{address: row id}``; *network*: ``{address: identity}``."""
    with _lock:
        for key in [k for k in keys() if k.startswith("net:")]:
            address = key[4:]
            if address in rows:
                rekey(key, rows[address])
                continue
            try:
                data = load(key)
            except Unreadable:
                continue
            if address in network:
                if network[address] and data["who"] != network[address]:
                    data["who"] = network[address]
                    _save(data)
            elif data["who"]:
                to = next((a for a, w in network.items() if w == data["who"]), None)
                if to:
                    rekey(key, rows.get(to) or "net:" + to)


# ------------------------------------------------------------------ what is due
def add_months(day, months):
    y, m = divmod(day.year * 12 + day.month - 1 + months, 12)
    return datetime.date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))


def _plays(n):
    return "%s play%s" % (format(n, ","), "" if n == 1 else "s")


def last(data, job):
    """The last time *job* was done, or None."""
    got = [e for e in data["log"] if e["job"] == job]
    return max(enumerate(got), key=lambda p: (p[1]["day"], p[0]))[1] if got else None


def state(data, job, today=None):
    """``{"on", "due", "plays", "months", "says"}``: *says*, a phrase each, is what is left, or why it is due."""
    today, one, was = today or datetime.date.today(), data["jobs"].get(job), last(data, job)
    if one is None:
        return {"on": False, "due": False, "plays": 0, "months": 0, "says": []}
    since = was or one["from"]
    due, left = [], []
    if one["plays"]:
        if data["count"] is None or since["total"] is None:
            left.append("Counts from the first number of plays PAD gets")
        else:
            n = data["count"]["total"] - since["total"]
            if n >= one["plays"]:
                due.append("%s since %s" % (_plays(n), since["day"]))
            else:
                left.append("%s left" % _plays(one["plays"] - n))
    if one["months"]:
        end = add_months(day_of(since["day"]), one["months"])
        if end <= today:
            due.append("Was due on %s" % end.isoformat() if end < today else "Due today")
        else:
            left.append("Due on %s" % end.isoformat())
    return {"on": True, "due": bool(due), "plays": one["plays"], "months": one["months"], "says": due or left}


def due(data, today=None):
    """The jobs that are due, in :data:`JOBS`' order."""
    return [j for j in NAMES if state(data, j, today)["due"]]


def chip(jobs):
    """The words on the machine's row, "" when nothing is due."""
    if len(jobs) > 1:
        return "%d jobs due" % len(jobs)
    return next((j[2] for j in JOBS if j[0] in jobs), "")


def page(data, today=None):
    """What the window shows: ``(jobs, log)``, the log's newest line first."""
    jobs = []
    for job, name, _due, plays, months in JOBS:
        was = last(data, job)
        jobs.append({**state(data, job, today), "key": job, "name": name, "usual": [plays, months],
                     "last": was["day"] if was else ""})
    rows = sorted(enumerate(data["log"]), key=lambda p: (p[1]["day"], p[0]), reverse=True)
    return jobs, [{"id": e["id"], "job": e["job"], "name": DONE[e["job"]], "day": e["day"], "note": e["note"],
                   "plays": "" if e["total"] is None else _plays(e["total"])} for _i, e in rows]
