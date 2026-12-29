"""What a Dutch Pinball machine (The Big Lebowski) has counted: its audits, as its service menu shows them (PAD-2628).

They are in the game's SQLite file, ``database/database.db``: counters in the table ``audit``, and a row per player and
game in ``game_player``, which the menu's Main Audits add up.  The queries are the menu's own.  Its "2 Player Games" are
the games with at least two players.  The machine has no reset but Factory Reset, which starts a new file.
"""
import os
import re
import sqlite3
import tempfile

from ...core import audit_files as A
from ...core.machine_audits import derived
from .games import GAME_DB

#: parity: Alice's Adventures in Wonderland has no game update, so PAD has no remote access to it and no backup of it
NOT = ("aaiw",)
_FILE = re.compile(r"database/database\.db(?:-journal|-wal)?")
_GAMES, _BALLS, _TIME = "Total Games", "Total Balls Played", "Total Game Time"
#: the menu's score groups, in thousands
_SCORES = [0, 2000, 4000, 6000, 8000, 10000, 12500, 15000, 17500, 20000, 25000, 30000, 40000, 50000, 75000, 100000, 150000,
           200000]

_MAIN = {
    _GAMES: "SELECT COUNT(id) FROM game_player",
    _BALLS: "SELECT TOTAL(balls) + TOTAL(extraballs) FROM game_player",
    "Total Extra Balls": "SELECT TOTAL(extraballs) FROM game_player",
    "Finished Games": "SELECT COUNT(id) FROM game_player WHERE finished",
    "Unfinished Games": "SELECT COUNT(id) FROM game_player WHERE NOT finished",
    **{"%d Player Games" % n: "SELECT COUNT(id) FROM game_player WHERE player_nr = %d" % n for n in (1, 2, 3, 4)},
    _TIME: "SELECT TOTAL(game_time) FROM game_player",
    "Average Score": "SELECT ROUND(AVG(score)) FROM game_player WHERE finished",
    "Active Operation Days": "SELECT COUNT(DISTINCT DATE(created)) FROM game",
}


def _scores():
    out = {}
    for lo, hi in zip(_SCORES, _SCORES[1:] + [None]):
        name = "%gM - %gM Scores" % (lo / 1000, hi / 1000) if hi else "%gM+ Scores" % (lo / 1000)
        out[name] = "SELECT COUNT(id) FROM game_player WHERE score >= %d%s" % (
            lo * 1000, " AND score < %d" % (hi * 1000) if hi else "")
    return out


#: counts that go down in play: a game that ends is no longer unfinished, a score moves on to the next group
_MOVING = {"Unfinished Games", *_scores()}


def _key(name):
    return derived(name, _GAMES) if name in _MOVING else name


#: the counters by the menu's pages, by their id in the table (their titles are the file's)
_COUNTERS = [21, 19, 20, 15, 16, 17, 18, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 1, 2]
_NAMES = {21: "Total Paid Credits", 19: "Total Coins", 20: "Total Coin Units",
          15: "Coin Slot 1 coins", 16: "Coin Slot 2 coins", 17: "Coin Slot 3 coins", 18: "Coin Slot 4 coins",
          3: "Left Flipper", 4: "Right Flipper", 5: "Upper Flipper", 6: "VUK", 7: "Scoop", 8: "Bowling Return",
          9: "Bowling Release", 10: "Left Ramp Diverter", 11: "Shooter Lane Diverter", 12: "Left Drain",
          13: "Right Drain", 14: "Center Drain", 1: "Rug hits", 2: "Car Hit"}
_TABLE = [
    [_GAMES, _GAMES, A.COUNT], [_BALLS, _BALLS, A.COUNT], ["Total Extra Balls", "Total Extra Balls", A.COUNT],
    ["Finished Games", "Finished Games", A.COUNT], [_key("Unfinished Games"), "Unfinished Games", A.COUNT],
    *[["%d Player Games" % n, "%d Player Games" % n, A.COUNT] for n in (1, 2, 3, 4)],
    [_TIME, _TIME, A.HOURS], [_TIME, "Average Game Time", A.CLOCK, _GAMES],
    [_TIME, "Average Ball Time", A.CLOCK, _BALLS],
    ["Average Score", "Average Score", A.LAST],
    *[[_key(n), n, A.COUNT] for n in _scores()],
    ["Active Operation Days", "Active Operation Days", A.COUNT],
    *[["audit %d" % i, _NAMES[i], A.COUNT] for i in _COUNTERS]]

HEADLINE = [(_GAMES, "Games played"), ("Total Coins", "Coins"), ("Average Ball Time", "Average ball time"),
            ("Average Game Time", "Average game time")]


def _query(folder):
    db = sqlite3.connect(os.path.join(folder, "database.db"))
    try:
        out = {}
        for name, sql in {**_MAIN, **_scores()}.items():
            out[_key(name)] = A.number(db.execute(sql).fetchone()[0]) or 0
        for i, value in db.execute("SELECT id, value FROM audit"):
            if i in _NAMES:
                out["audit %d" % i] = A.number(value) or 0
        return out
    finally:
        db.close()


def read_tar(raw, game=""):
    """The database is opened in a folder of its own: a journal beside it (the machine was writing) is played back."""
    got = A.files(raw, _FILE)
    if "database/database.db" not in got:
        return {}
    with tempfile.TemporaryDirectory(prefix="pad-audits-") as d:
        for name, data in got.items():
            with open(os.path.join(d, os.path.basename(name)), "wb") as f:
                f.write(data)
        return {game or "tbl": _query(d)}


def label(title):
    return GAME_DB.get(title, {}).get("display", "")


def report(figures, table=None):
    return A.report(figures, table or _TABLE, _GAMES)
