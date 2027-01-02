"""The Players list (PAD-2655): the people who play here, each with a handicap that goes to the machine with their name.

Kept in ``players.json`` beside the app's settings, one entry a name (upper and lower case are the same name)::

    {"id": "p1a2b3c4", "name": "Ann", "level": 2, "since": 1798500000, "aka": ["Annie"]}

- ``level``: -3 (hardest) to +3 (easiest), 0 = no handicap. core/player_names.py puts it in the answer to a machine that
  takes levels.
- ``since``: when the level was set. A suggestion only looks at games after it: the ones played with that level.
- ``aka``: the names they had before. Their photos and their games in Play statistics are still found by them.

No web server and no window here; webui/phone_host.py keeps the store. Any thread may call it."""
import json
import math
import os
import secrets
import threading
import time

from . import player_names
from .atomic_file import write_text_atomic

MOST = 200
MOST_LEVEL = 3
#: a suggestion needs this many games of a player on a title, and one other player with as many there
LEAST_GAMES = 5
#: one level for each such step (a natural logarithm) between a player and the others: about a third longer or higher
STEP = 0.3

TAKEN = "There is already a player with that name."
NO_NAME = "Type a name first."
FULL = "The list is full. Remove a player first."


def offered(mfr):
    """Whether a machine of *mfr* gives a player the handicap that comes with their name: every maker whose mode runtime
    asks this app for the names (PAD-2655 Stern, PAD-2690 the others, PAD-2736 Spike 1 and Pedretti). Dutch Pinball's
    Alice in Wonderland takes the names for its scores only, its handicap is picked on its own start page, and no name
    reaches Spooky's pinHeck games."""
    key = getattr(mfr, "key", "")
    # parity: SAM's serial plug is wired to send only, and Whitestar's scores leave by one pin: no name reaches those
    from . import ssh_card                                  # the card tools: PAD in the tray does without (PAD-2776)
    return key in ssh_card.MAKERS or key == "pedretti" or key == "stern" and mfr.current_era in ("spike1", "spike2", "spike3")


def level_of(value):
    return max(-MOST_LEVEL, min(MOST_LEVEL, value)) if type(value) is int else 0


def _entry(e):
    if not isinstance(e, dict):
        return None
    name, one = player_names.clean_name(e.get("name")), e.get("id")
    if not name or not isinstance(one, str) or not one:
        return None
    aka = e.get("aka") if isinstance(e.get("aka"), list) else []
    since = e.get("since")
    return {"id": one[:32], "name": name, "level": level_of(e.get("level")),
            "since": int(since) if type(since) in (int, float) and math.isfinite(since) and since > 0 else 0,
            "aka": [n for n in map(player_names.clean_name, aka) if n][-8:]}


class Players:
    def __init__(self, path, first=(), now=time.time):
        """The list in *path*. When there is no such file yet it starts with the names *first*."""
        self._path, self._now, self._lock = path, now, threading.Lock()
        self._list, self.rev = [], 1
        try:
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
        except FileNotFoundError:
            self.keep(first)
            return
        except (OSError, ValueError):
            got = None
        ids, names = set(), set()
        got = got.get("players") if isinstance(got, dict) else None
        for e in map(_entry, got if isinstance(got, list) else ()):
            if e and e["id"] not in ids and e["name"].casefold() not in names and len(self._list) < MOST:
                ids.add(e["id"])
                names.add(e["name"].casefold())
                self._list.append(e)

    def _save(self):
        self.rev += 1
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            write_text_atomic(self._path, json.dumps({"players": self._list}, indent=1, ensure_ascii=False))
        except OSError:
            pass                                            # it still holds until the app closes

    def _named(self, name):
        key = player_names.clean_name(name).casefold()
        return next((e for e in self._list if key and e["name"].casefold() == key), None)

    def _one(self, one):
        return next((e for e in self._list if e["id"] == one), None)

    def all(self):
        """Copies of every entry, by name."""
        with self._lock:
            return sorted((dict(e, aka=list(e["aka"])) for e in self._list), key=lambda e: e["name"].casefold())

    def level(self, name):
        """The handicap *name* has here, 0 for a name that is not in the list. A player's name from before a rename counts:
        League night may still have it."""
        with self._lock:
            e = self._named(name) or self._one(known_as(self._list).get(player_names.clean_name(name).casefold()))
            return e["level"] if e else 0

    def levels(self, names):
        return [self.level(n) for n in names]

    def keep(self, names):
        """Add the ones of *names* that are not in the list yet, with no handicap. The new entries' ids."""
        out = []
        with self._lock:
            for name in map(player_names.clean_name, names):
                if name and not self._named(name) and len(self._list) < MOST:
                    out.append("p" + secrets.token_hex(4))
                    self._list.append({"id": out[-1], "name": name, "level": 0, "since": 0, "aka": []})
            if out:
                self._save()
        return out

    def add(self, name):
        """``''`` when *name* is in the list now, else why not."""
        name = player_names.clean_name(name)
        if not name:
            return NO_NAME
        with self._lock:
            if self._named(name):
                return TAKEN
            if len(self._list) >= MOST:
                return FULL
        self.keep([name])
        return ""

    def set_level(self, one, level):
        with self._lock:
            e = self._one(one)
            if e is None or type(level) is not int:
                return False
            level = level_of(level)
            if e["level"] != level:
                e.update(level=level, since=int(self._now()))
                self._save()
            return True

    def rename(self, one, name):
        """``(the name before, why not)``: the first is '' when it stays."""
        name = player_names.clean_name(name)
        if not name:
            return "", NO_NAME
        with self._lock:
            e, other = self._one(one), self._named(name)
            if e is None:
                return "", ""
            if other not in (None, e):
                return "", TAKEN
            was = e["name"]
            if was == name:
                return "", ""
            if was.casefold() != name.casefold():
                e["aka"] = ([n for n in e["aka"] if n.casefold() not in (was.casefold(), name.casefold())] + [was])[-8:]
            e["name"] = name
            self._save()
            return was, ""

    def remove(self, one):
        with self._lock:
            e = self._one(one)
            if e is None:
                return False
            self._list.remove(e)
            self._save()
            return True


def known_as(players):
    """``{a name, casefolded: the player's id}``: each one's name, then the names they had before that are nobody's now."""
    out = {e["name"].casefold(): e["id"] for e in players}
    for e in players:
        for n in reversed(e["aka"]):
            out.setdefault(n.casefold(), e["id"])
    return out


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def suggest(players, games):
    """``{id: level}`` for the players whose games say another level than theirs would be fairer.

    *games*: ``[(title, start, [(who, score or None, [a ball's ms, ...]), ...])]`` (core/play_stats.py `played`). On each
    title a player is held against the average of the others there, by average score and by average ball time; the titles
    count by the games played on them. Only games since a player's level was set count, for them and as the others, so a
    level that evens things out is left as it is."""
    ids, by = known_as(players), {e["id"]: e for e in players}
    seen = {}                                               # title -> who -> [scores, ball times, games]
    for title, start, seats in games:
        for who, score, balls in seats:
            one = ids.get(who.casefold())
            if not who or one and start < by[one]["since"]:
                continue
            r = seen.setdefault(title, {}).setdefault(one or "who:" + who.casefold(), [[], [], 0])
            r[2] += 1
            if score:
                r[0].append(score)
            r[1] += [ms for ms in balls if ms > 0]
    apart = {}                                              # id -> [(how far from the others, games)]
    for people in seen.values():
        rows = {who: (_mean(s), _mean(b), n) for who, (s, b, n) in people.items() if n >= LEAST_GAMES}
        rows = {who: r for who, r in rows.items() if r[0] and r[1]}
        for who, (score, ball, n) in rows.items():
            others = [r for w, r in rows.items() if w != who]
            if who in by and others:
                far = (math.log(score / _mean([r[0] for r in others])) + math.log(ball / _mean([r[1] for r in others]))) / 2
                apart.setdefault(who, []).append((far, n))
    out = {}
    for one, got in apart.items():
        far = sum(f * n for f, n in got) / sum(n for _f, n in got)
        level = level_of(by[one]["level"] + int(round(-far / STEP)))
        if level != by[one]["level"]:
            out[one] = level
    return out
