"""What a Spooky Pinball machine has counted: its audits, as its service menu shows them (PAD-2628).

Every generation keeps them its own way, and the settings backup holds them all (:data:`_READERS`):

* Halloween and Ultraman: ``game/_game_audits.json``, four counts.
* Evil Dead and Texas Chainsaw Massacre: ``game/audits/_game_audits.json`` (the copy in ``game/game_settings`` is an old one).
* Beetlejuice: ``beetlejuice_audits.json``, the menu's names with a count as text.
* Scooby-Doo: its ``settings.json``, among the settings.  Its counts of each switch have no names there.
* Rick and Morty and Alice Cooper (P-ROC, SkeletonGame): blocks of ``game_user_data.yaml``.
* Looney Tunes: Godot's ``user_audits.cfg``, read as Barrels of Fun's is (:mod:`...core.audit_files`).

A figure the game never writes (Beetlejuice's and Scooby-Doo's ball times) is left out rather than shown as 0, and an
average is worked out from the totals behind it.
"""
import json
import re

from ...core import audit_files as A
from ...core.machine_audits import derived
from .games import GAME_DB

#: parity: Total Nuclear Annihilation's audits file is not known (its package is locked with a key PAD doesn't have), and the
#: pinHeck titles keep theirs in a chip on the board, so there is no backup of them to read
NOT = ("total_nuclear", "americas_most_haunted", "rob_zombie", "dominos", "jetsons")

HEADLINE = [
    ("GAMES PLAYED", "Games played"), ("TOTAL GAMES PLAYED", "Games played"), ("Games Played", "Games played"),
    ("TOTAL GAMES FINISHED", "Games finished"),
    ("COINS INSERTED", "Coins"), ("TOTAL COINS INSERTED", "Coins"), ("TOTAL COIN COUNT", "Coins"),
    ("Total Coin Count", "Coins"), ("EARNINGS", "Earnings"),
    ("AVERAGE BALL TIME", "Average ball time"), ("AVG BALL TIME", "Average ball time"),
    ("Avg Ball Time", "Average ball time"),
    ("AVERAGE GAME TIME", "Average game time"), ("AVERAGE GAME LENGTH", "Average game time"),
    ("AVG GAME TIME", "Average game time"), ("Avg Game Time", "Average game time"),
    ("TOTAL ON TIME", "Time switched on")]
#: the games played, by each title's own key
_PLAYS = ("games_played", "TOTAL GAMES PLAYED", "Games Played", "games_started")


def _json(data):
    got = json.loads(data.decode("utf-8-sig", "replace"))
    if not isinstance(got, dict):
        raise ValueError("not a list of audits")
    return got


# ---- Halloween, Ultraman, Evil Dead, Texas Chainsaw Massacre
def _entries(data):
    """``[(key, name, count)]`` of a ``_game_audits.json``, in its (the menu's) order."""
    out = []
    for k, e in _json(data).items():
        if not isinstance(e, dict) or k.startswith("topper_"):      # a motor's own running notes
            continue
        n = A.number(e.get("value"))
        n = A.number(e.get("which")) if n is None else n
        out.append((k, str(e.get("display_string") or e.get("name") or k.replace("_", " ")).upper(), n or 0))
    if not any(k == "games_played" for k, _n, _v in out):
        raise ValueError("not a list of audits")
    return out


def _is_average(k):
    return k.startswith("average_") or k.lower().endswith("average")


def _behind(k, keys):
    """The count the average *k* a game is made from (``average_modes_started``: ``total_modes_started``), or None."""
    if k == "average_game_length":
        return "total_seconds_played"
    if k.startswith("average_"):
        name = k[len("average_"):]
        tries = ("total_" + name, name)
    else:
        name = re.sub(r"_?average$", "", k, flags=re.I)
        tries = (name, name + "_started", name + "Total")
    return next((t for t in tries if t in keys), None)


def _json_figures(data):
    out = {k: n for k, _name, n in _entries(data) if not _is_average(k)}
    if "left_coins_inserted" in out:
        out["coins"] = out["left_coins_inserted"] + out.get("right_coins_inserted", 0)
    return out


def _json_table(data, title):
    got = _entries(data)
    keys, rows = {k for k, _n, _v in got}, []
    for k, name, _n in got:
        if _is_average(k):
            of = _behind(k, keys)
            if of:
                rows.append(["%s" % of, name, A.CLOCK if of == "total_seconds_played" else A.RATE, "games_played"])
        else:
            rows.append([k, name, A.LAST if k.endswith("_streak") else A.HOURS if k == "total_seconds_played" else A.COUNT])
        if k == "right_coins_inserted" and title != "ultraman":     # an Ultraman never counts its coins
            rows.append(["coins", "TOTAL COINS INSERTED", A.COUNT])
    return A.unique([("", r) for r in rows])


# ---- Beetlejuice
#: the version, and what the game never writes
_BJ_NOT = ("BEETLEJUICE SOFTWARE VERSION", "TOTAL BALL TIME", "AVERAGE BALL TIME", "AVERAGE PLAYER SCORE")
_BJ_KIND = {"TOTAL ON TIME": A.HOURS, "EARNINGS": A.CENTS, "INFERNO ROOM ROULETTE PROGRESSIVE JACKPOT": A.LAST}


def _bj_figures(data):
    out = {}
    for k, v in _json(data).items():
        if k not in _BJ_NOT and re.fullmatch(r"\d{1,18}", str(v)):
            out[k] = int(v) * (60 if k == "TOTAL ON TIME" else 1)       # minutes, kept as seconds
    if "TOTAL GAMES PLAYED" not in out:
        raise ValueError("not a list of audits")
    return out


def _bj_table(data, _title):
    return [[k, k, _BJ_KIND.get(k, A.COUNT)] for k in _bj_figures(data)]


# ---- Scooby-Doo
def _scooby_figures(data):
    got = _json(data)
    games = got.get("games_played")
    if not isinstance(games, list) or len(games) != 5:
        raise ValueError("not Scooby-Doo's settings")
    games = [A.number(n) or 0 for n in games]
    out = {"games_played": sum(games), "co-op": A.number(got.get("cooperative_games_played")) or 0,
           "on": (A.number(got.get("total_on_time_minutes")) or 0) * 60}
    # a player who joins moves the game on to the next count
    out.update({derived("%d players" % (i + 1), "games_played"): n for i, n in enumerate(games)})
    return out


def _scooby_table(_data, _title):
    return ([["games_played", "TOTAL GAMES PLAYED", A.COUNT]]
            + [[derived("%d players" % n, "games_played"), "%d PLAYER GAMES PLAYED" % n, A.COUNT] for n in range(1, 6)]
            + [["co-op", "CO-OP GAMES PLAYED", A.COUNT], ["on", "TOTAL ON TIME", A.HOURS]])


# ---- Rick and Morty, Alice Cooper
_BLOCKS = ("Audits", "Coin Op Audits", "Adventure Audits")
#: never written by the game, not a count, or money and credits in the machine now
_YAML_NOT = {
    "rick_and_morty": ("Extra Ball Percent", "Rounds Started", "Balls Escaped", "Total Game Time", "Total Game Score"),
    "alice_cooper": ("Jackpot Total", "Game Updated", "Current Credits", "Current Coins", "Total Game Score", "Avg Score",
                     "Crypt Ball Lock Miss Percent")}


def _yaml(data):
    from ..ap.settings import _scalar, parse_user
    out = [(g, k, str(_scalar(raw)).strip()) for (g, k), (_a, _b, raw)
           in parse_user(data.decode("utf-8", "replace")).items() if g in _BLOCKS]
    if not any(k == "Games Played" for _g, k, _v in out):
        raise ValueError("not a list of audits")
    return sorted(out, key=lambda e: (_BLOCKS.index(e[0]), e[1]))       # the menu's order


def _yaml_figures(data):
    now = {k: v for _g, k, v in _yaml(data)}
    out = {}
    for k, v in now.items():
        clock = re.fullmatch(r"(\d{1,6}):(\d\d)", v)
        try:
            out[k] = int(clock.group(1)) * 60 + int(clock.group(2)) if clock else A.number(float(v)) or 0
        except ValueError:
            continue
    for k, over in (("Avg Ball Time", "Balls Played"), ("Avg Game Time", "Games Played")):
        if k in out:
            out[derived(k, over)] = out.pop(k) * out.get(over, 0)
    return out


def _yaml_table(data, title):
    keys, rows = {k for _g, k, _v in _yaml(data)}, []
    for _block, k, _v in _yaml(data):
        # parity: the two games' menus: Alice Cooper's prints its names in capitals
        name = k.upper() if title == "alice_cooper" else k
        if k in _YAML_NOT[title]:
            continue
        if k == "Avg Ball Time":
            rows.append([derived(k, "Balls Played"), name, A.CLOCK, "Balls Played"])
        elif k == "Avg Game Time":
            total = "Total Game Time" if title == "alice_cooper" else derived(k, "Games Played")
            rows.append([total, name, A.CLOCK, "Games Played"])
        elif k == "Extra Ball Percent":
            rows.append(["Extra Balls", name, A.PERCENT, "Games Played"])
        elif k == "Free Game Percent" and "Free Game Credits" in keys:
            rows.append(["Free Game Credits", name, A.PERCENT, "Games Played"])
        elif k == "Total Game Time":
            rows.append([k, name, A.HOURS])
        else:
            rows.append([k, name, A.LAST if k.endswith(("Average Score", "Avg Score", "Streak")) else A.COUNT])
    return A.unique([("", r) for r in rows])


# ---- all of them
def _unity(game, data):
    keys = {k for k, _n, _v in _entries(data)}
    if "left_coins_inserted" in keys:
        return game if game in ("halloween_78", "ultraman") else "halloween_78"
    return "texas_chainsaw" if "total_hook_multiballs_started" in keys else "evil_dead"


#: ``(file, title or how to tell it, figures, names)``
_READERS = [
    (r"game/(?:audits/)?_game_audits\.json", _unity, _json_figures, _json_table),
    (r"game/code/config/beetlejuice_audits\.json", "beetlejuice", _bj_figures, _bj_table),
    (r"game/code/config/settings\.json", "scooby_doo", _scooby_figures, _scooby_table),
    (r"game/RickAndMorty/config/game_user_data\.yaml", "rick_and_morty", _yaml_figures, _yaml_table),
    (r"game/code/config/game_user_data\.yaml", "alice_cooper", _yaml_figures, _yaml_table),
]
_GODOT = r"(?:home/[^/]+|root)/\.local/share/godot/app_userdata/(GDToons)"


def _each(raw, game):
    """``(title, figures, names)`` of every file of counts in a backup; one that doesn't read hides no other."""
    found = A.files(raw, re.compile("|".join(r[0] for r in _READERS)))
    for pattern, title, figures, names in _READERS:
        for path, data in found.items():
            if not re.fullmatch(pattern, path):
                continue
            try:
                it = title if isinstance(title, str) else title(game, data)
                yield it, figures(data), names(data, it)
            except (ValueError, RecursionError):
                continue
    for got in A.godot_saves(raw, _GODOT).values():
        yield "legends_of_tera", A.godot_figures(got), A.godot_table(got)


def read_tar(raw, game=""):
    return {title: figures for title, figures, _names in _each(raw, game)}


def tar_tables(raw, game=""):
    return {title: names for title, _figures, names in _each(raw, game)}


def label(title):
    return GAME_DB.get(title, {}).get("display", "")


def report(figures, table=None):
    has = {r[0] for r in table or ()} | set(figures)           # the title's own list: a count of 0 is not in *figures*
    return A.report(figures, table or [], next((k for k in _PLAYS if k in has), _PLAYS[0]))
