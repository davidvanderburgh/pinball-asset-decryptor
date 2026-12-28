"""Overnight updates (PAD-2553): which machine's new game code is built tonight, and what came of it.

Rules and the record only, for every maker; the run itself is :mod:`pinball_decryptor.overnight`.  With the option on
(off by default) and the app left open, PAD downloads a machine's newer game code at night, moves its project's changes
onto it and builds it.  Nothing is sent to a machine: the build waits on My machines (``machines.set_ready``).

The record, ``overnight.json`` beside the settings::

    {"tried": {machine id: {"version", "words", "name", "state", "tries", "night", "when", "note",
                            "made": [new projects this run made], "partial": [files to clear if it never ended]}},
     "stopped": the night the user pressed Cancel in,
     "notice": {"lines", "ok", "due", "told": the desktop notice was sent} or None}
"""

import json
import logging
import os
import time

from .atomic_file import write_json_atomic
from .pad_temp import pid_alive

log = logging.getLogger(__name__)

FILE_NAME = "overnight.json"
KEY, FROM_KEY, TO_KEY = "overnight_updates", "overnight_from", "overnight_to"
FROM, TO = 1, 6                 # o'clock
MORNING = 8                     # o'clock: the notice about the night
IDLE_S = 30 * 60                # the app unused for this long
MOST_TRIES = 3                  # nights, for what may go better the next one

#: a try that is running; one that may go better tomorrow; one that won't for this version; one the maker has no file
#: for yet; one the user stopped
RUNNING, FAILED, REFUSED, WAITING, CANCELED = "running", "failed", "refused", "waiting", "canceled"

CLOSED = "PAD was closed before it was done."


def offered(mfr):
    """Whether *mfr*'s machines are updated overnight, in the era it is on: PAD can download the maker's new code
    (PAD-2446: Pedretti puts no file on a page) and move a project onto it."""
    from . import maker_downloads
    if not maker_downloads.offered(mfr.key):
        return False
    # parity: Stern's older games are ROM sets, and no new code comes out for them
    return mfr.key != "stern" or getattr(mfr, "current_era", "") in ("spike1", "spike2", "spike3")


def row_offered(row):
    """The same for one machine of My machines."""
    from . import maker_downloads
    return maker_downloads.offered(row.get("mfr") or "")


# ---- the option ---------------------------------------------------------------------------------------------
def on(settings):
    return bool((settings or {}).get(KEY, False))


def set_on(settings, value):
    settings[KEY] = bool(value)


def hours(settings):
    """(from, to), o'clock.  Out-of-range values in the file are the defaults."""
    out = []
    for key, default in ((FROM_KEY, FROM), (TO_KEY, TO)):
        v = (settings or {}).get(key, default)
        out.append(v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 23 else default)
    return tuple(out) if out[0] != out[1] else (FROM, TO)


# ---- the clock ----------------------------------------------------------------------------------------------
def in_window(now, settings=None):
    start, end = hours(settings)
    hour = time.localtime(now).tm_hour
    return start <= hour < end if start < end else hour >= start or hour < end


def night_of(now, settings=None):
    """The night *now* is in, or the one that comes next: the date it starts on."""
    start, end = hours(settings)
    t = time.localtime(now)
    day = 0
    if start < end:
        day = 1 if t.tm_hour >= end else 0
    elif t.tm_hour < end:
        day = -1
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday + day, 12, 0, 0, 0, 0, -1))
    return time.strftime("%Y-%m-%d", time.localtime(at))


def morning_after(now):
    """The next eight o'clock."""
    t = time.localtime(now)
    day = t.tm_mday + (1 if t.tm_hour >= MORNING else 0)
    return time.mktime((t.tm_year, t.tm_mon, day, MORNING, 0, 0, 0, 0, -1))


def idle(now, last_used):
    # a clock set back is no reason to start under someone's hands
    return now - (last_used or 0) >= IDLE_S


# ---- which machine ------------------------------------------------------------------------------------------
def fits(row):
    """Whether *row* of My machines has newer code that PAD can download and build by itself."""
    if not row_offered(row) or not row.get("newer") or not row.get("can_get") or not row.get("transfer"):
        return False
    if row.get("card_missing") or row.get("update_why"):
        return False
    # Pinball Brothers' updates hold only what changed: a multi-boot takes one as it is, a project can't move onto one
    if row.get("patches") and not row.get("multi"):
        return False
    return bool(row.get("multi")) or bool(row.get("project") and not row.get("project_missing"))


def pick(rows, state, night, likely=False):
    """The machines to build on *night*, in the page's order.  *likely*: only those worth keeping the computer awake
    for, so not one whose maker has no file up yet."""
    if state.get("stopped") == night:
        return []
    out = []
    for r in rows:
        if not fits(r) or (r.get("ready") or {}).get("words") == r["newer"]:
            continue
        t = tried(state, r)
        if t is not None:
            if t.get("night") == night or t.get("state") == REFUSED:
                continue
            if t.get("state") == FAILED and t.get("tries", 0) >= MOST_TRIES:
                continue
            if likely and t.get("state") == WAITING:
                continue
        out.append(r)
    return out


def tried(state, row):
    """What came of building *row*'s newer code, or None.  An earlier version's record doesn't count."""
    t = state["tried"].get(row.get("id"))
    return t if t and t.get("words") == row.get("newer") else None


# ---- the record ---------------------------------------------------------------------------------------------
def blank():
    return {"tried": {}, "stopped": "", "notice": None}


def load(path):
    """The record in *path*.  A try that was still running when the app went away is one that failed; what it left
    half made is in its ``partial``, and ``closed`` is set until someone has seen to that."""
    state = blank()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return state
    if not isinstance(data, dict):
        return state
    for mid, t in (data.get("tried") if isinstance(data.get("tried"), dict) else {}).items():
        if not isinstance(t, dict) or not t.get("words"):
            continue
        t = dict(t, tries=t["tries"] if isinstance(t.get("tries"), int) else 1,
                 **{k: [p for p in t.get(k) or [] if isinstance(p, str)] for k in ("made", "partial")})
        if t.get("state") == RUNNING and not (t.get("pid") != os.getpid() and pid_alive(t.get("pid"))):
            t.update(state=FAILED, note=CLOSED, closed=True)
        state["tried"][mid] = t
    state["stopped"] = str(data.get("stopped") or "")
    n = data.get("notice")
    if isinstance(n, dict) and isinstance(n.get("lines"), list) and n["lines"]:
        state["notice"] = {"lines": [str(s) for s in n["lines"]], "ok": bool(n.get("ok")),
                           "due": n["due"] if isinstance(n.get("due"), (int, float)) else 0, "told": bool(n.get("told"))}
    return state


def save(path, state):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_json_atomic(path, state)
    except OSError:
        log.warning("the overnight record could not be saved", exc_info=True)


def begin(state, row, night, now):
    """A try at *row*'s newer code starts."""
    old = tried(state, row) or {}
    t = {"words": row["newer"], "name": row.get("name") or row.get("title") or "The machine", "state": RUNNING,
         "tries": old.get("tries", 0) + 1, "night": night, "when": now, "note": "", "was": old.get("state") or "",
         "made": list(old.get("made") or []), "partial": [], "pid": os.getpid()}
    state["tried"][row["id"]] = t
    return t


def put_off(state, mid):
    """The try didn't get to happen (the user is back): it doesn't count."""
    t = state["tried"].get(mid)
    if t is None:
        return
    if t["tries"] <= 1 and not t.get("was"):
        state["tried"].pop(mid)
        return
    t.update(state=t.get("was") or FAILED, tries=t["tries"] - 1, night="", partial=[])


def end(state, mid, outcome, note="", now=0):
    """How the try at machine *mid* ended (not built).  -> whether the user is told in the morning."""
    t = state["tried"][mid]
    t.update(state=outcome, note=note, when=now, partial=[])
    if outcome == CANCELED:
        state["stopped"] = t["night"]
        t["tries"] -= 1
        return False
    if outcome == WAITING:
        t["tries"] -= 1
        return t.get("was") != WAITING
    return True


def built(state, mid):
    state["tried"].pop(mid, None)


def dismiss(state, mid, words, name=""):
    """The user doesn't want the build of *words*: it isn't made again."""
    state["tried"][mid] = {"words": words, "name": name, "state": REFUSED, "tries": 0, "night": "", "when": 0,
                           "note": "", "made": [], "partial": []}


# ---- the words ----------------------------------------------------------------------------------------------
def ready_line(name, words):
    return "%s %s is built and ready." % (name, words)


def failed_line(t):
    """One line about a try that built nothing."""
    note = (t.get("note") or "").strip().rstrip(".")
    line = "%s %s could not be built%s" % (t.get("name") or "The machine", t["words"], ": %s." % note if note else ".")
    if t.get("state") == WAITING or t.get("state") == FAILED and t.get("tries", 0) < MOST_TRIES:
        line += " PAD tries again tonight."
    return line


def add_notice(state, line, ok, now):
    """Keep *line* for the morning."""
    n = state.get("notice")
    if not n or n.get("told"):
        n = state["notice"] = {"lines": [], "ok": True, "due": morning_after(now), "told": False}
    n["lines"].append(line)
    n["ok"] = n["ok"] and ok


def notice_text(notice):
    lines = list(notice["lines"])
    if any(line.endswith("built and ready.") for line in lines):
        lines.append("Nothing has been sent to the machine.")
    return " ".join(lines)


def note(rows, state):
    """The line on My machines about the nights that built nothing, "" when there is none."""
    out = []
    for r in rows:
        t = tried(state, r)
        if t and fits(r) and t.get("state") in (FAILED, REFUSED, WAITING) and t.get("note") \
                and (r.get("ready") or {}).get("words") != t["words"]:
            out.append(failed_line(dict(t, name=r.get("name") or t.get("name"))))
    return " ".join(out)
