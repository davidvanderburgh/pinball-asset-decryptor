"""The live pages' memory (PAD-2608): the best score each game has sent this app, and today's best three. The phone page
shows the ones of the game being played (PAD-2670).

The pages themselves are static/live, served by core/phone_page.py's server: /tv is a scoreboard for a TV in the room,
/overlay a see-through one for a stream (/topper, clips for a screen on the machine, is core/topper.py's). What is being played comes from that server's ScoreBoard. A machine's score feed
carries no high score table, so champions are the best of the games this app heard, not the machine's own list.

A game counts by its report (the post without ``event``): every maker's feed sends one for every game, and only it says
for certain what kind of game it was. A ``high_score`` post puts initials on it, whichever of the two comes first."""

import datetime
import threading

from . import phone_page
from .champion_photos import clean_initials
from .league import base_game, title_of
from .phone_alerts import COUNTED
from .phone_page import _names, _scores, _whole, _words

#: how many of today's scores a game shows
TOP = 3
#: how many games the TV page gets of each list: the ones played last
MOST_TODAY, MOST_CHAMPIONS = 6, 12


def offered(mfr):
    """Every maker with a score feed: those with the phone page, and Spike 1, SAM and Whitestar, whose relay posts
    over the network."""
    caps = getattr(mfr, "capabilities", None)
    # parity: the pages show what a Score feed posts, and Pedretti's games have none
    return phone_page.offered(mfr) or bool(getattr(caps, "spike1_modes", False) or getattr(caps, "sam_feed", False)
                                      or getattr(caps, "whitestar_feed", False))


def _today():
    return datetime.date.today().isoformat()


def _entry(value):
    """One kept score, or None when the file has something else there."""
    if not isinstance(value, dict):
        return None
    score, player = _whole(value.get("score"), 2 ** 64), _whole(value.get("player"), 8)
    if not score or not player:
        return None
    try:
        day = datetime.date.fromisoformat(value.get("day")).isoformat()
    except (TypeError, ValueError):
        return None
    return {"score": score, "who": _words(value.get("who"), 24), "day": day, "game": _words(value.get("game")), "player": player}


def _same(a, b):
    """One player's score in one game. A machine that was restarted counts its games from 1 again, with other scores."""
    return (a["game"], a["player"], a["score"]) == (b["game"], b["player"], b["score"])


def _of(entry, game, scores):
    """Whether *entry* was made in this very game. The number alone does not say: every maker's feed counts from 1 again when
    the machine is turned on, so tonight's first game has the number of last night's (PAD-2686)."""
    return entry["game"] == game and entry["player"] <= len(scores) and scores[entry["player"] - 1] == entry["score"]


def _shown(e):
    return {"who": e["who"], "score": str(e["score"]), "day": e["day"], "player": e["player"],
            "id": "%s/%d/%d" % (e["game"], e["player"], e["score"]), "from": e["game"].rpartition("/")[0]}


class Records:
    """Safe to use from any thread. *today()* is the local date as ``2026-12-28``."""

    MOST_TITLES = 60
    MOST_GAMES = 64

    def __init__(self, known=None, today=_today):
        self._today, self._lock = today, threading.Lock()
        self._ended = {}                                    # (address, game number) -> the game, for its initials
        self._titles = {}                                   # title -> its champion and today's best; the last played is last
        self._crowned = {}                                  # title -> the game that beat its champion, while it is the last one
        for key, t in (known.items() if isinstance(known, dict) else ()):
            if not isinstance(key, str) or not isinstance(t, dict) or not isinstance(t.get("today"), list):
                continue
            best, today = _entry(t.get("best")), [e for e in map(_entry, t["today"]) if e]
            if best and _words(t.get("title")):
                self._titles[key] = {"title": _words(t["title"]), "best": best, "today": today[:TOP]}

    def keep(self):
        with self._lock:
            return {key: {"title": t["title"], "best": dict(t["best"]), "today": [dict(e) for e in t["today"]]}
                    for key, t in self._titles.items()}

    def clear(self):
        with self._lock:
            self._titles, self._ended, self._crowned = {}, {}, {}

    def any(self):
        with self._lock:
            return bool(self._titles)

    def best(self, game):
        """The champion's score on *game*, as a post names it; 0 when there is none yet."""
        with self._lock:
            t = self._titles.get(title_of(_words(game)))
            return t["best"]["score"] if t else 0

    def heard(self, address, doc, names=()):
        """A machine posted *doc* (the server checked it is a score feed's); *names* were typed for the game it played.
        True when a list changed."""
        title, number, event = _words(doc.get("game")), _whole(doc.get("game_number"), 2 ** 63), doc.get("event")
        if not title or event not in (None, "", "high_score"):
            return False
        at = address, number
        with self._lock:
            g = self._ended.pop(at, None) or {"scores": None, "names": [], "initials": {}, "day": ""}
            self._ended[at] = g                             # the latest last
            while len(self._ended) > self.MOST_GAMES:
                del self._ended[next(iter(self._ended))]
            if event == "high_score":
                player, score = _whole(doc.get("player"), 8), _whole(doc.get("score"), 2 ** 64)
                initials = clean_initials(doc.get("initials"))
                if not player or not score or not initials:
                    return False
                g["initials"][player] = initials, score
                if g["scores"] is None or player > len(g["scores"]) or g["scores"][player - 1] != score:
                    return False                            # its report is still to come
            else:
                scores = _scores(doc.get("scores"))
                if not scores or doc.get("game_type") not in COUNTED or doc.get("challenge"):
                    return False
                if g["scores"] != scores:                   # not the same game sent again
                    g["day"] = self._today()
                own = _names(doc.get("names"))
                g["scores"], g["names"] = scores, own if any(own) else [_words(n, 24) for n in names]
            return self._count(title, "%s/%s" % at, g)

    def _count(self, title, game, g):
        changed = False
        for i, score in enumerate(g["scores"] or ()):
            if not score:
                continue
            initials, of = g["initials"].get(i + 1, ("", 0))
            who = initials if of == score else ""
            changed = self._put(title, {"score": score, "who": who or (g["names"][i] if i < len(g["names"]) else ""),
                                        "day": g["day"], "game": game, "player": i + 1}, g["scores"]) or changed
        return changed

    def _put(self, title, entry, scores):
        """*scores*: all of that game's."""
        key, title = title_of(title), base_game(title)
        t = self._titles.pop(key, None)
        before = t and (t["title"], t["best"], t["today"])
        t = t or {"title": title, "best": entry, "today": []}
        self._titles[key] = t
        while len(self._titles) > self.MOST_TITLES:
            gone = next(iter(self._titles))
            del self._titles[gone]
            self._crowned.pop(gone, None)
        t["title"] = title
        if _same(entry, t["best"]):
            t["best"] = dict(entry, day=t["best"]["day"])   # the machine sent it again: it keeps its date
        elif entry["score"] > t["best"]["score"]:
            if not _of(t["best"], entry["game"], scores):   # else two players of one game, each better than the last
                self._crowned[key] = entry["game"]
            t["best"] = entry
        elif not _of(t["best"], entry["game"], scores):     # a later game
            self._crowned.pop(key, None)
        day = self._today()
        here = [e for e in t["today"] if not _same(e, entry)] + [entry]
        t["today"] = sorted((e for e in here if e["day"] == day), key=lambda e: -e["score"])[:TOP]
        return before != (t["title"], t["best"], t["today"])

    def view(self):
        """What the TV page draws, the game played last first. Scores are text, as in ScoreBoard. For the pages' moments
        (static/js/core/moments.js) a score has an ``id`` that stays when it gets its initials, ``from`` is the machine's id
        and ``new`` a champion who beat another one in the title's last game."""
        with self._lock:
            day, last_first = self._today(), list(self._titles.items())[::-1]
            today = [(key, t["title"], self._top(t, day)) for key, t in last_first]
            return {"today": [{"key": key, "game": title, "top": top} for key, title, top in today if top][:MOST_TODAY],
                    "champions": [self._champion(key, t) for key, t in last_first][:MOST_CHAMPIONS]}

    def of(self, game):
        """What the phone page shows under the scores of *game*, any version of it: ``dict(key, today, champion)`` with rows
        as :meth:`view` has them, or None before its first score."""
        key = title_of(game)
        with self._lock:
            t = self._titles.get(key)
            return t and {"key": key, "today": self._top(t, self._today()), "champion": self._champion(key, t)}

    def _top(self, t, day):
        return [_shown(e) for e in t["today"] if e["day"] == day]

    def _champion(self, key, t):
        return dict(_shown(t["best"]), key=key, game=t["title"], new=self._crowned.get(key) == t["best"]["game"])
