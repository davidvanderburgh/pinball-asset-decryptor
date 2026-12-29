"""What an American Pinball machine has counted: its audits, as its service menu shows them (PAD-2628).

They are the ``Audits:`` block of ``local_config/game_user_data.yaml`` (the file holds the high scores too), a count to a
line under the name the menu gives it.  Its average times are texts made from the totals beside them, so they are
worked out here from those totals.  "Clear Audits" on the machine starts the block again.
"""
import re

from ...core import audit_files as A
from .games import GAME_DB
from .settings import _scalar, parse_user

_FILE = re.compile(r"local_config/game_user_data\.yaml")
_GAMES, _BALLS, _MINUTES, _EARNED = "Total Games Played", "Total Balls Played", "Total Minutes", "Total Earnings"

#: the rows every title has, in the menu's order; the title's own follow
_FIRST = [
    [_GAMES, _GAMES, A.COUNT], ["Games Started", "Games Started", A.COUNT],
    *[["%d Player Games" % n, "%d Player Games" % n, A.COUNT] for n in (1, 2, 3, 4)],
    [_MINUTES, "Average Game Time", A.CLOCK, _GAMES], [_BALLS, _BALLS, A.COUNT],
    [_MINUTES, "Average Ball Time", A.CLOCK, _BALLS], ["Total Extra Balls", "Total Extra Balls", A.COUNT],
    [_MINUTES, "Total Game Time", A.HOURS],
    [_EARNED, _EARNED, A.CENTS], ["Total Paid Credits", "Total Paid Credits", A.COUNT],
    *[["Coin Slot %d" % n, "Coin Slot %d" % n, A.COUNT] for n in (1, 2, 3, 4, 5, 6)], ["DBA", "Bill Acceptor", A.COUNT]]
#: no total is kept behind these: they are shown as they stand
_AS_IT_IS = ("Avg Score", "Accuracy")
_BUCKETS = ["Game Time %s" % t for t in ("0 to 1", "1 to 2", "2 to 3", "3 to 4", "4 to 5", "5 to 6", "6 to 8", "8 to 10",
                                         "10 to 15", "Over 15")]

HEADLINE = [(_GAMES, "Games played"), (_EARNED, "Earnings"), ("Average Ball Time", "Average ball time"),
            ("Average Game Time", "Average game time")]


def _figures(data):
    out = {}
    for (group, key), (_a, _b, raw) in parse_user(data.decode("utf-8", "replace")).items():
        if group != "Audits":
            continue
        text = str(_scalar(raw)).strip()
        try:
            if key == _MINUTES:                         # kept as whole seconds
                n = A.number(float(text) * 60)
            elif key == _EARNED:                        # "0.50", kept as hundredths
                n = A.number(round(float(text.replace(",", "")) * 100))
            elif key.endswith(_AS_IT_IS):               # "104", "0%"
                n = A.number(round(float(text.replace(",", "").rstrip("%"))))
            else:
                n = int(text) if re.fullmatch(r"\d{1,18}", text) and not re.match(r"(?i)avg |avg_", key) \
                    and not key.endswith((" Date", "Percentage")) else None
        except ValueError:
            n = None
        if n is not None:
            out[key] = n
    return out


def _title(game):
    return game or "american_pinball"


def _read(raw):
    return next(iter(A.files(raw, _FILE).values()), b"")


def read_tar(raw, game=""):
    got = _figures(_read(raw))
    return {_title(game): got} if _GAMES in got else {}


def tar_tables(raw, game=""):
    got = _figures(_read(raw))
    if _GAMES not in got:
        return {}
    rows = [r for r in _FIRST if r[0] in got]
    have = {r[0] for r in rows}
    rest = [k for k in _BUCKETS if k in got] + [k for k in got if k not in _BUCKETS]
    return {_title(game): rows + [
        [k, k + " (%)" if k.endswith("Accuracy") else k, A.LAST if k.endswith(_AS_IT_IS) else A.COUNT]
        for k in rest if k not in have]}


def label(title):
    return GAME_DB.get(title, {}).get("display", "")


def report(figures, table=None):
    return A.report(figures, table or _FIRST, _GAMES)
