"""What the phone page, the TV pages, the alerts and the rest hold in memory, as JSON and back (PAD-2776).

Everything the owner set or earned is in files. This is the rest: the game being played, who is up, an alert that waits
for its game to end, the photos on offer. It goes along when PAD's window and PAD in the tray hand the pages to each
other, so a game in progress goes on as if nothing happened.

Times are ``time.monotonic()``, which on Windows, macOS and Linux is one clock for every program since the computer
started: they go along as they are. A snapshot that says otherwise is dropped."""

import base64
import collections
import logging
import queue
import time

log = logging.getLogger(__name__)

#: raised when a kept value changes its meaning: a snapshot of another format is not read
FORMAT = 1
#: two programs' clocks may differ by this much (the time the snapshot is on its way counts too)
CLOCKS = 10.0

#: (where it is from the PhoneHost on, its lock, what it holds). A part that is not there, or doesn't fit, starts empty.
PARTS = (
    ("server.board", "_lock", ("_games",)),
    ("server.board._races", "", ("_races",)),
    ("server", "_phones_lock", ("_phones", "_screens")),
    ("server.news", "", ("_rev",)),
    ("", "", ("_over",)),
    ("offers", "_lock", ("_waiting", "_seen", "_ask")),
    ("book", "_lock", ("_sets", "_voices")),
    ("alerts", "", ("_looks", "_sent", "_kind")),
    ("alerts.watcher", "_lock", ("_going",)),
    ("alerts.sender", "_lock", ("_sent",)),
    ("trophies.store", "_lock", ("_ends", "_nameless", "_played")),
    ("live", "", ("_modes",)),
    ("live.records", "_lock", ("_ended", "_crowned")),
    ("live.topper.moments", "_lock", ("_run", "_n", "_list", "_games", "_tells")),
    ("league.night", "", ("heard", "_alive", "_live", "_over")),
    ("twitch.rounds", "lock", ("next_id", "source", "heard", "can", "can_from", "game", "last_key", "results", "state",
                               "ballot", "id", "until", "win", "win_do", "done", "opens", "asked", "seconds", "tied")),
)


# ------------------------------------------------------------------------------------------------ values
def pack(value):
    """*value* as JSON that :func:`unpack` turns back into the same thing. TypeError for what is neither."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [pack(v) for v in value]
    if isinstance(value, collections.OrderedDict):
        return {"$": "ordered", "v": [[pack(k), pack(v)] for k, v in value.items()]}
    if isinstance(value, dict):
        if all(isinstance(k, str) and k != "$" for k in value):
            return {k: pack(v) for k, v in value.items()}
        return {"$": "dict", "v": [[pack(k), pack(v)] for k, v in value.items()]}
    if isinstance(value, tuple):
        return {"$": "tuple", "v": [pack(v) for v in value]}
    if isinstance(value, frozenset):
        return {"$": "frozenset", "v": [pack(v) for v in value]}
    if isinstance(value, set):
        return {"$": "set", "v": [pack(v) for v in value]}
    if isinstance(value, (bytes, bytearray)):
        return {"$": "bytes", "v": base64.b64encode(value).decode("ascii")}
    from .twitch_votes import Ballot
    if isinstance(value, Ballot):
        return {"$": "ballot", "v": [pack(value.options), pack(value.votes)]}
    raise TypeError("%s can't go along" % type(value).__name__)


def unpack(value):
    if isinstance(value, list):
        return [unpack(v) for v in value]
    if not isinstance(value, dict):
        return value
    kind = value.get("$")
    if kind is None:
        return {k: unpack(v) for k, v in value.items()}
    got = value["v"]
    if kind in ("dict", "ordered"):
        make = dict if kind == "dict" else collections.OrderedDict
        return make((unpack(k), unpack(v)) for k, v in got)
    if kind == "bytes":
        return base64.b64decode(got)
    if kind == "ballot":
        from .twitch_votes import Ballot
        ballot = Ballot(unpack(got[0]))
        ballot.votes = unpack(got[1])
        return ballot
    return {"tuple": tuple, "set": set, "frozenset": frozenset}[kind](unpack(v) for v in got)


# ------------------------------------------------------------------------------------------------ the host
def _at(host, path):
    for name in path.split(".") if path else ():
        host = getattr(host, name, None)
        if host is None:
            return None
    return host


class _Open:
    """For an object without a lock of its own."""
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def dump(host, clock=time.monotonic):
    """Everything *host* (webui/phone_host.py) holds that no file has."""
    parts = {}
    for path, lock, names in PARTS:
        at = _at(host, path)
        if at is None:
            continue
        try:
            with getattr(at, lock) if lock else _Open():
                parts[path] = {name: pack(getattr(at, name)) for name in names}
        except Exception:                                   # noqa: BLE001 - this part starts empty on the other side
            log.exception("the pages' %s could not go along", path or "names")
    sender = host.alerts.sender
    return {"format": FORMAT, "now": clock(), "parts": parts, "snap": pack(host.snapshot()),
            "alerts": pack([list(one) for one in sender.left()])}


def restore(host, state, clock=time.monotonic):
    """Put :func:`dump`'s *state* into *host*, whose server is made and not started. False when it can't be read."""
    if not isinstance(state, dict) or state.get("format") != FORMAT:
        return False
    now = state.get("now")
    if not isinstance(now, (int, float)) or abs(clock() - now) > CLOCKS:
        log.warning("the pages' state is from another clock: left out")
        return False
    parts = state.get("parts") or {}
    for path, lock, names in PARTS:
        at, given = _at(host, path), parts.get(path)
        if at is None or not isinstance(given, dict):
            continue
        try:
            got = {name: unpack(given[name]) for name in names if name in given}
        except Exception:                                   # noqa: BLE001 - this part starts empty
            log.exception("the pages' %s could not be read", path or "names")
            continue
        with getattr(at, lock) if lock else _Open():
            for name, value in got.items():
                setattr(at, name, value)
    for one in unpack(state.get("alerts") or []):
        host.alerts.sender.put(*one)
    return True


def drain(waiting):
    """Everything in the queue *waiting*, oldest first."""
    out = []
    try:
        while True:
            out.append(waiting.get_nowait())
    except queue.Empty:
        return out
