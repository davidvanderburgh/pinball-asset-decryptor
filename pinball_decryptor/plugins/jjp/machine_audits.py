"""What a Jersey Jack machine has counted: its audits, as its service menu shows them (PAD-2628).

Each is a file of its own in ``perm/vf/aud``: three 64-bit numbers, the count since the audits were last cleared (the menu's
"Recent", the one read here), the count of the machine's life and when it was written.
Their names and order are the machine's own ``perm/vf/info/aud_info.json``, by file name.  Times are kept as totals the
menu prints as averages (:data:`_OVER`), minutes are kept here as seconds, and money is in cents.
"""
import json
import re
import struct

from ...core import audit_files as A
from .games import GAME_DB

_AUDIT = re.compile(r"perm/vf/aud/\w{1,80}")
_INFO = "perm/vf/info/aud_info.json"
_GAME = "perm/vf/info/game_info.json"

#: a total in seconds the menu prints as an average, and what it is an average over
_OVER = {"gametime": "gamesplayed", "gametime1bsave": "gamesplayed", "gametimembsave": "gamesplayed",
         "gametimemb": "gamesplayed", "balltime": "ballsplayed", "songtime": "ballsplayed"}
_MINUTES = ("minuteson", "burninmins", "weartestmins")
_MONEY = ("earnings", "eatenmoney")
#: the pages of its Audits menu; the list has two more, "redemption" and "hidden", which are not on it
_LISTS = (("standard", "Game summary"), ("earnings", "Earnings"), ("game", "Game"))

HEADLINE = [("Games Played", "Games played"), ("Earnings", "Earnings"), ("Average Ball Time", "Average ball time"),
            ("Average Game Time", "Average game time")]


def _row(key, name):
    if key in _OVER:
        return [key, name, A.CLOCK, _OVER[key]]
    return [key, name, A.HOURS if key in _MINUTES else A.CENTS if key in _MONEY else A.COUNT]


#: for a machine whose own list doesn't read
STANDARD = [_row(k, n) for k, n in (
    ("gamestarts", "Games Started"), ("gamesplayed", "Games Played"), ("ballsplayed", "Balls Played"),
    ("gametime", "Average Game Time"), ("balltime", "Average Ball Time"), ("oneplyr", "1 Player Games"),
    ("twoplyr", "2 Player Games"), ("threeplyr", "3 Player Games"), ("fourplyr", "4 Player Games"),
    ("minuteson", "Powered On Time"), ("earnings", "Earnings"), ("paidcred", "Paid Credits"),
    ("servicecred", "Service Credits"), ("coinslot1", "Coin Slot 1"), ("coinslot2", "Coin Slot 2"),
    ("coinslot3", "Coin Slot 3"), ("coinslot4", "Coin Slot 4"), ("coinslot5", "Coin Slot 5"))]


def _title(raw, game):
    """The machine's own word for its game (``GunsNRoses``).  Its file holds a serial number too: only the name is read."""
    for data in A.files(raw, re.compile(re.escape(_GAME))).values():
        try:
            name = json.loads(data.decode("utf-8", "replace")).get("game_name")
        except (ValueError, AttributeError):
            continue
        if isinstance(name, str) and re.fullmatch(r"[\w '.-]{1,60}", name):
            return name
    return game or "jersey_jack"


def read_tar(raw, game=""):
    out = {}
    for name, data in A.files(raw, _AUDIT).items():
        n = struct.unpack_from("<q", data)[0] if len(data) == 24 else -1
        key = name.rsplit("/", 1)[1]
        if n >= 0:
            out[key] = n * 60 if key in _MINUTES else n
    return {_title(raw, game): out} if "gamesplayed" in out else {}


def tar_tables(raw, game=""):
    rows = []
    for data in A.files(raw, re.compile(re.escape(_INFO))).values():
        try:
            info = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            return {}
        for part, section in _LISTS if isinstance(info, dict) else ():
            for e in info.get(part) or []:
                key, name = (e.get("filename"), e.get("name")) if isinstance(e, dict) else (None, None)
                if isinstance(key, str) and isinstance(name, str) and key and name:
                    rows.append((section, _row(key, name)))
    return {_title(raw, game): A.unique(rows)} if rows else {}


def label(title):
    plain = re.sub(r"[^a-z0-9]", "", title.lower())
    return next((g["display"] for g in GAME_DB.values() if any(p in plain for p in g["filename_prefixes"])), "")


def report(figures, table=None):
    return A.report(figures, table or STANDARD, "gamesplayed")
