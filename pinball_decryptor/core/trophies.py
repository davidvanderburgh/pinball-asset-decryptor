"""Trophies (PAD-2718): goals the owner makes, given by this app to the player who reaches them on a machine.

A trophy is a rule, a name and a picture. What was played comes in two ways, and either is enough:

- the score feed's posts (:meth:`Trophies.heard`): each game's report, and the ends of the modes added with the app;
- the games the machine recorded by itself (:meth:`Trophies.recorded`), read when the app next reaches the machine.

Both are kept as a list of games and one of mode runs, and every rule is judged over those lists, oldest first
(:meth:`Trophies._judge`). So the order they come in does not matter, and a game that comes twice (posted again, or posted
and recorded) is one game. A player gets each trophy once: the award itself is what says so, so nothing read again, and
no restart, gives it a second time.

A trophy is somebody's, so a player nobody named gets none. Nothing here draws, and any thread may call it."""

import datetime
import io
import json
import os
import re
import secrets
import threading
import time

from . import live_pages, player_names
from .atomic_file import write_json_atomic
from .league import base_game
from .phone_alerts import COUNTED
from .phone_page import _names, _scores, _whole, _words
from .players import known_as

KINDS = ("score", "mode", "board", "streak")
STREAKS = ("wins", "score", "days")
MOST = 100
MOST_AWARDS = 4000
MOST_GAMES, MOST_RUNS = 600, 1500
#: runs of one game kept until its report says who played it
MOST_NAMELESS = 60
MOST_POINTS = 10 ** 15
#: a game posted and recorded has the same scores in both, and the machine's clock may be some hours out
SAME_GAME = 24 * 3600
#: a mode's end posted as a result, and then as the plain end every maker's feed sends
SAME_END = 5
#: a run posted twice, as a machine does when the first post got no answer
SAME_POST = 30
NAME_MOST, MODE_MOST = 40, 80
PICTURE_SIDE, THUMB_SIDE = 512, 96
MOST_BYTES, MOST_PIXELS = 40 * 1024 * 1024, 60_000_000

NO_NAME = "Give the trophy a name first."
NO_POINTS = "Type how many points it takes."
NO_MODE = "Pick or type the mode it is for."
NO_COUNT = "Type how many in a row it takes, 2 or more."
FULL = "The list is full. Remove a trophy first."
NOT_A_PICTURE = "That is not a picture the app can read."
NOT_SAVED = "The trophies could not be saved."

_MODELS = {"pro", "premium", "prem", "le", "ce", "se"}


def offered(mfr):
    """Every maker whose games post a report (core/live_pages.py)."""
    return live_pages.offered(mfr)


def game_key(game):
    """A game without its version and model, as the feed (``Godzilla Premium/LE 1.16``) and the recordings (``Godzilla LE``)
    both name it: ``godzilla``."""
    words = re.findall(r"[^\W_]+", base_game(_words(game)).casefold())
    while len(words) > 1 and words[-1] in _MODELS:
        words.pop()
    return "".join(words[1:] if len(words) > 1 and words[0] == "the" else words)


def game_name(game):
    """...and as people read it: ``Godzilla``."""
    name = base_game(_words(game))
    while True:
        cut = re.sub(r"[\s/]+(?:%s)$" % "|".join(_MODELS), "", name, flags=re.I)
        if cut == name or not cut:
            return name
        name = cut


def mode_key(mode):
    return " ".join(str(mode or "").split()).casefold()


def _same_mode(want, mode):
    """The feed cuts a long name short."""
    a, b = mode_key(want), mode_key(mode)
    return a == b or min(len(a), len(b)) >= 36 and (a.startswith(b) or b.startswith(a))


def clean_rule(rule):
    """``(rule, why not)`` of what the page sent, or a file has."""
    rule = rule if isinstance(rule, dict) else {}
    kind, points, count = rule.get("kind"), rule.get("points"), rule.get("count")
    points = points if type(points) is int and 0 < points <= MOST_POINTS else 0
    count = count if type(count) is int and 2 <= count <= 365 else 0
    mode = " ".join(str(rule.get("mode") or "").split())[:MODE_MOST]
    if kind == "score":
        return ({"kind": kind, "points": points}, "") if points else (None, NO_POINTS)
    if kind == "mode":
        return ({"kind": kind, "mode": mode, "won": rule.get("won") is not False}, "") if mode else (None, NO_MODE)
    if kind == "board":
        return ({"kind": kind, "mode": mode, "points": points}, "") if mode else (None, NO_MODE)
    if kind == "streak" and rule.get("of") in STREAKS:
        if not count:
            return None, NO_COUNT
        if rule["of"] == "score" and not points:
            return None, NO_POINTS
        return {"kind": kind, "of": rule["of"], "count": count, **({"points": points} if rule["of"] == "score" else {})}, ""
    return None, NO_POINTS


def words_of(trophy):
    """What earns it, as ``(a sentence to translate, its values)``."""
    r, n = trophy["rule"], lambda v: "{:,}".format(v)
    if r["kind"] == "score":
        return "Score {points} or more in one game.", {"points": n(r["points"])}
    if r["kind"] == "mode":
        return ("Win the mode {mode}." if r["won"] else "Play the mode {mode} to its end."), {"mode": r["mode"]}
    if r["kind"] == "board":
        if r["points"]:
            return "Score {points} or more in one run of {mode}.", {"points": n(r["points"]), "mode": r["mode"]}
        return "Beat the best run of {mode}.", {"mode": r["mode"]}
    if r["of"] == "wins":
        return "Win {count} games in a row against other players.", {"count": str(r["count"])}
    if r["of"] == "days":
        return "Play on {count} days in a row.", {"count": str(r["count"])}
    return "Score {points} or more in {count} games in a row.", {"points": n(r["points"]), "count": str(r["count"])}


#: every sentence of :func:`words_of`, and the two that follow one, for the translations and the pages
RULE_TEXT = (
    "Score {points} or more in one game.", "Win the mode {mode}.", "Play the mode {mode} to its end.",
    "Score {points} or more in one run of {mode}.", "Beat the best run of {mode}.",
    "Win {count} games in a row against other players.", "Play on {count} days in a row.",
    "Score {points} or more in {count} games in a row.",
    "Only on {game}.", "Only the first player to do it gets it.",
)


def said(trophy, say=str):
    """What earns it, in a sentence. *say* translates."""
    text, values = words_of(trophy)
    out = [say(text).format(**values)]
    if trophy["game"]:
        out.append(say(RULE_TEXT[-2]).format(game=trophy["game"]))
    if trophy["first"]:
        out.append(say(RULE_TEXT[-1]))
    return " ".join(out)


def read_picture(path):
    """The file at *path* as a square picture, what the trophy keeps."""
    from PIL import Image, ImageOps
    try:
        if os.path.getsize(path) > MOST_BYTES:
            raise ValueError(NOT_A_PICTURE)
        with Image.open(path) as im:
            if im.width * im.height > MOST_PIXELS or min(im.size) < 8:
                raise ValueError(NOT_A_PICTURE)
            up = ImageOps.exif_transpose(im).convert("RGBA")
    except Exception as e:                                  # noqa: BLE001 - whatever a broken file does to the decoder
        raise ValueError(NOT_A_PICTURE) from e
    up.thumbnail((PICTURE_SIDE, PICTURE_SIDE), Image.LANCZOS)
    square = Image.new("RGBA", (max(up.size), max(up.size)), (0, 0, 0, 0))
    square.paste(up, ((square.width - up.width) // 2, (square.height - up.height) // 2))
    return square


def _png(im):
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def _time(value):
    return float(value) if isinstance(value, (int, float)) and 0 < value < 10 ** 11 else 0.0


def _trophy(e):
    rule, _why = clean_rule(e.get("rule")) if isinstance(e, dict) else (None, "")
    if not rule or not re.fullmatch(r"[0-9a-f]{12}", str(e.get("id"))) or not _words(e.get("name"), NAME_MOST):
        return None
    taken = e.get("taken") if isinstance(e.get("taken"), dict) else {}
    return {"id": e["id"], "name": _words(e["name"], NAME_MOST), "rule": rule, "first": e.get("first") is True,
            "game": _words(e.get("game")), "since": _time(e.get("since")),
            "picture": e["picture"] if re.fullmatch(r"[0-9a-f]{12}", str(e.get("picture"))) else "",
            "taken": {str(k): _time(v) for k, v in taken.items()}}


def _award(e, trophies):
    if not isinstance(e, dict) or e.get("trophy") not in trophies or not _words(e.get("name"), 24) or not isinstance(e.get("who"), str):
        return None
    if not re.fullmatch(r"[0-9a-f]{12}", str(e.get("id"))):
        return None
    return {"id": e["id"], "trophy": e["trophy"], "who": e["who"], "name": _words(e["name"], 24),
            "now": _words(e.get("now"), 24) or _words(e["name"], 24), "at": _time(e.get("at")),
            "game": _words(e.get("game")), "score": str(e.get("score") or "")[:20]}


def _game(e):
    if not isinstance(e, dict) or not _scores(e.get("scores")):
        return None
    return {"game": _words(e.get("game")), "at": _time(e.get("at")), "scores": _scores(e["scores"]), "names": _names(e.get("names")),
            "type": _words(e.get("type"))}


def _run(e):
    if not isinstance(e, dict) or not _words(e.get("mode"), MODE_MOST) or not _words(e.get("name"), 24):
        return None
    won, points = e.get("won"), _whole(e.get("points"), 2 ** 64)
    return {"game": _words(e.get("game")), "at": _time(e.get("at")), "mode": _words(e["mode"], MODE_MOST),
            "name": _words(e["name"], 24), "won": won if isinstance(won, bool) else None, "points": points or 0,
            "rec": _time(e.get("rec"))}


def _list(got, key, read, most):
    rows = got.get(key)
    return [e for e in map(read, rows if isinstance(rows, list) else ()) if e][-most:]


class Trophies:
    """The trophies in *path* with their pictures in *folder*. *people()* is the Players list (core/players.py ``all``)."""

    gone = False                                            # another program goes on with the file (PAD-2776)

    def __init__(self, path, folder, people=list, now=time.time):
        self.path, self.folder, self._people, self._now = path, folder, people, now
        self._lock = threading.RLock()
        self._ends = {}                                     # address -> {mode it posted a result of: when}
        self._nameless = {}                                 # address -> the runs of its game whose players have no name yet
        self._played = {}                                   # address -> the game it reported last, and who played it
        self._thumbs = {}
        self.rev = 1
        self._trophies, self._awards, self._games, self._runs, self._bests = [], [], [], [], {}
        self._load()

    # ------------------------------------------------------------------------------------------------ the file
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                got = json.load(f)
            if not isinstance(got, dict) or not isinstance(got["trophies"], list):
                raise ValueError("not a list of trophies")
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, RecursionError):
            try:
                os.replace(self.path, self.path + ".bad")   # kept beside the new one
            except OSError:
                pass
            return
        self._trophies = _list(got, "trophies", _trophy, MOST)
        ids = {t["id"] for t in self._trophies}
        self._awards = _list(got, "awards", lambda e: _award(e, ids), MOST_AWARDS)
        self._games, self._runs = _list(got, "games", _game, MOST_GAMES), _list(got, "runs", _run, MOST_RUNS)
        bests = got.get("bests")
        self._bests = {k: v for k, v in (bests.items() if isinstance(bests, dict) else ()) if _whole(v, 2 ** 64)}

    def _save(self):
        """False when it could not be written."""
        self.rev += 1
        if self.gone:
            return False
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            write_json_atomic(self.path, {"trophies": self._trophies, "awards": self._awards, "games": self._games,
                                          "runs": self._runs, "bests": self._bests})
            return True
        except OSError:
            return False

    # ------------------------------------------------------------------------------------------------ the trophies
    def any(self):
        with self._lock:
            return bool(self._trophies)

    def _one(self, one):
        return next((t for t in self._trophies if t["id"] == one), None)

    def put(self, one, name, rule, game="", first=False):
        """Make a trophy (*one* ''), or change one: ``(its id, '')`` or ``('', why not)``. A changed one keeps its awards."""
        name = _words(" ".join(str(name or "").split()), NAME_MOST)
        rule, why = clean_rule(rule)
        if not name or not rule:
            return "", why if name else NO_NAME
        with self._lock:
            t = self._one(one)
            if t is None:
                if one:
                    return "", ""
                if len(self._trophies) >= MOST:
                    return "", FULL
                t = {"id": secrets.token_hex(6), "since": self._now(), "picture": "", "taken": {}}
                self._trophies.append(t)
            t.update(name=name, rule=rule, game=game_name(game), first=first is True)
            self._judge()
            return (t["id"], "") if self._save() else (t["id"], NOT_SAVED)

    def remove(self, one):
        """Take a trophy away for good, from everyone who has it too."""
        with self._lock:
            t = self._one(one)
            if t is None:
                return False
            self._trophies.remove(t)
            self._awards = [a for a in self._awards if a["trophy"] != one]
            self._drop_picture(t["picture"])
            if not self._trophies:
                self._games, self._runs, self._bests = [], [], {}
            self._save()
            return True

    def take_back(self, award):
        """Take one award away: what that player did until now does not earn it again."""
        with self._lock:
            a = next((a for a in self._awards if a["id"] == award), None)
            if a is None:
                return False
            known = known_as(self._people())
            self._awards.remove(a)
            for who in {self._who(a, known), "name:" + a["name"].casefold()}:       # in the Players list or not
                self._one(a["trophy"])["taken"][who] = self._now()
            self._save()
            return True

    # ------------------------------------------------------------------------------------------------ the pictures
    def _file(self, picture):
        return os.path.join(self.folder, picture + ".png")

    def _drop_picture(self, picture):
        self._thumbs.pop(picture, None)
        if picture:
            try:
                os.unlink(self._file(picture))
            except OSError:
                pass

    def set_picture(self, one, im):
        """Give a trophy the picture *im* (:func:`read_picture`), None for the app's own cup. ``''``, or why not."""
        with self._lock:
            t = self._one(one)
            if t is None:
                return ""
            new = ""
            if im is not None:
                new = secrets.token_hex(6)                  # a new name each time: no page keeps showing the old one
                try:
                    os.makedirs(self.folder, exist_ok=True)
                    with open(self._file(new), "wb") as f:
                        f.write(_png(im))
                except OSError:
                    return NOT_SAVED
            old, t["picture"] = t["picture"], new
            saved = self._save()
            self._drop_picture(old)
            return "" if saved else NOT_SAVED

    def picture(self, picture):
        """A picture's PNG for a page, b'' when no trophy has it."""
        with self._lock:
            if not picture or picture not in [t["picture"] for t in self._trophies]:
                return b""
        try:
            with open(self._file(picture), "rb") as f:
                return f.read()
        except OSError:
            return b""

    def thumb(self, picture):
        """A small PNG of it."""
        if not picture:
            return b""
        with self._lock:
            got = self._thumbs.get(picture)
        if got is None:
            data = self.picture(picture)
            if not data:
                return b""
            from PIL import Image
            try:
                with Image.open(io.BytesIO(data)) as im:
                    got = _png(im.convert("RGBA").resize((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS))
            except (OSError, ValueError):
                got = b""
            with self._lock:
                self._thumbs[picture] = got
        return got

    # ------------------------------------------------------------------------------------------------ what was played
    def heard(self, address, doc, names=()):
        """A machine posted *doc* (the server checked it is a score feed's); *names* were typed for its game. The new awards."""
        event, game = doc.get("event"), _words(doc.get("game"))
        if not game or not self.any():
            return []
        own = _names(doc.get("names"))
        names = own if any(own) else [_words(n, 24) for n in names]
        now = self._now()
        if not event:
            entry = {"game": game, "at": now, "scores": _scores(doc.get("scores")), "names": names,
                     "type": "challenge" if doc.get("challenge") else _words(doc.get("game_type"))}
            return self._add([entry], self._named(address, doc, entry))
        if event == "game_start":                           # the game before had no report
            self._nameless.pop(address, None)
            self._played.pop(address, None)
        if event not in ("mode_result", "mode_end"):
            return []
        mode, player = _words(doc.get("mode"), MODE_MOST), _whole(doc.get("player"), 8)
        with self._lock:
            ends = self._ends[address] = {m: at for m, at in self._ends.get(address, {}).items() if now - at < SAME_END}
            if event == "mode_result":                      # two modes can end together: their results, then their ends
                ends[mode] = now
            else:                                           # the plain end after a result says nothing new, and maybe the next player
                told = next((m for m in ends if _same_mode(m, mode)), None)
                if told is not None:
                    del ends[told]
                    return []
        if not mode or not player:
            return []
        won = doc.get("won")
        run = {"game": game, "at": now, "mode": mode, "name": names[player - 1] if player <= len(names) else "",
               "won": won if isinstance(won, bool) else None, "points": _whole(doc.get("points"), 2 ** 64) or 0}
        if not run["name"]:
            this = game_key(game), doc.get("game_number")
            with self._lock:
                of, known = self._played.get(address, (None, ()))
                if of == this and player <= len(known) and known[player - 1]:
                    run["name"] = known[player - 1]
                else:
                    rows = self._nameless.setdefault(address, [])
                    rows.append((this, player, run))
                    del rows[:-MOST_NAMELESS]
                    return []
        return self._add([], [run])

    def _named(self, address, doc, game):
        """The runs of *game* that waited for its report: a machine that asks for initials (every Spike 1) has the names only then."""
        this = game_key(game["game"]), doc.get("game_number")
        with self._lock:
            rows = self._nameless.pop(address, [])
            self._played[address] = this, game["names"]     # a run told late: a report may overtake the live events
        return [dict(run, name=game["names"][player - 1]) for of, player, run in rows
                if of == this and player <= len(game["names"]) and game["names"][player - 1]]

    def recorded(self, games):
        """Games a machine recorded by itself (core/play_stats.py ``finished``). The new awards."""
        if not self.any():
            return []
        now, played, runs = self._now(), [], []
        for g in games:
            at = min(_time(g["end"]), now) or now           # a machine whose clock runs ahead
            game = {"game": g["title"], "at": at, "scores": list(g["scores"]), "names": list(g["names"]), "type": g["type"]}
            with self._lock:                                # the names typed for it when it was posted, not the initials
                was = self._same_game(game)
                typed = list(was["names"]) if was else []
            played.append(game)
            for i, (player, won, points, mode) in enumerate(g["modes"]):
                name = next((n[player - 1] for n in (typed, g["names"]) if 1 <= player <= len(n) and n[player - 1]), "")
                if name:
                    runs.append({"game": g["title"], "at": at + i / 1000, "mode": _words(mode, MODE_MOST), "name": name,
                                 "won": bool(won), "points": points, "rec": g["end"] + i / 1000})
        return self._add(played, runs)

    def since(self):
        """The unix time the oldest trophy was made, 0 with none: earlier games earn nothing."""
        with self._lock:
            return min((t["since"] for t in self._trophies), default=0)

    def _add(self, games, runs):
        with self._lock:
            news = [self._add_game(g) for g in games] + [self._add_run(r) for r in runs]
            if not any(news):
                return []
            given = self._judge()
            self._save()
            return given

    def _same_game(self, g):
        """The game *g* is, when it was heard of before."""
        return next((was for was in self._games if was["scores"] == g["scores"] and abs(was["at"] - g["at"]) < SAME_GAME
                     and game_key(was["game"]) == game_key(g["game"])), None)

    def _add_game(self, g):
        if not g["scores"] or not any(g["scores"]):
            return False
        g["names"] = [player_names.clean_name(n) for n in g["names"]][:len(g["scores"])]
        was = self._same_game(g)
        if was:
            before = list(was["names"]), was["type"]        # the same game again: only what was not known yet
            n = max(len(was["names"]), len(g["names"]))
            a, b = (w["names"] + [""] * (n - len(w["names"])) for w in (was, g))
            was["names"] = [x or y for x, y in zip(a, b)]
            was["type"] = was["type"] or g["type"]
            return before != (was["names"], was["type"])
        self._games.append(g)
        self._games.sort(key=lambda e: e["at"])
        del self._games[:-MOST_GAMES]
        return True

    def _add_run(self, r):
        r["name"] = player_names.clean_name(r["name"])
        if not r["name"]:
            return False
        rec = r.setdefault("rec", 0.0)                      # the recording's own time of it: 0 for a run that was posted
        same = [was for was in self._runs if (was["points"], was["won"], was["name"]) == (r["points"], r["won"], r["name"])
                and _same_mode(was["mode"], r["mode"]) and game_key(was["game"]) == game_key(r["game"])]
        if rec:
            if any(was["rec"] == rec for was in same):
                return False                                # this recording was read before
            for was in same:                                # posted while it was played: each posted run is one recorded one
                if not was["rec"] and abs(was["at"] - r["at"]) < SAME_GAME:
                    was["rec"] = rec
                    return True
        elif any(not was["rec"] and abs(was["at"] - r["at"]) < SAME_POST for was in same):
            return False
        self._runs.append(r)
        self._runs.sort(key=lambda e: e["at"])
        for old in self._runs[:-MOST_RUNS]:
            key = "%s/%s" % (game_key(old["game"]), mode_key(old["mode"]))
            self._bests[key] = max(self._bests.get(key, 0), old["points"])
        del self._runs[:-MOST_RUNS]
        return True

    # ------------------------------------------------------------------------------------------------ who earned what
    @staticmethod
    def _who(award, known):
        """Whose an award is: the player's id in the Players list, whatever they were called then."""
        return award["who"] if not award["who"].startswith("name:") else known.get(award["name"].casefold(), award["who"])

    def _judge(self):
        """Give every trophy to whoever earned it and does not have it yet. The new awards, oldest first."""
        people = self._people()
        known, names = known_as(people), {e["id"]: e["name"] for e in people}
        for a in self._awards:                              # today's name stays with it should the player leave the list
            a["now"] = names.get(a["who"], a["now"])
        given = []
        for t in self._trophies:
            has = [a for a in self._awards if a["trophy"] == t["id"]]
            owners = {self._who(a, known) for a in has}
            # an award of a player who was taken off the list is still that name's
            called = {a[k].casefold() for k in ("name", "now") for a in has
                      if a["who"] not in names and not a["who"].startswith("name:")}

            def who(name, at):
                """The player called *name*, None when what they did at *at* earns them nothing."""
                me = known.get(name.casefold(), "name:" + name.casefold()) if name else None
                if me is None or me in owners or name.casefold() in called or at < max(
                        t["since"], t["taken"].get(me, 0), t["taken"].get("name:" + name.casefold(), 0)):
                    return None
                return me
            for at, me, name, game, score in getattr(self, "_earn_" + t["rule"]["kind"])(t, who):
                if me in owners or t["first"] and owners:
                    continue
                owners.add(me)
                a = {"id": secrets.token_hex(6), "trophy": t["id"], "who": me, "name": name, "now": name, "at": at,
                     "game": game_name(game),
                     "score": str(score) if score else ""}
                given.append(a)
        given.sort(key=lambda a: a["at"])
        self._awards = (self._awards + given)[-MOST_AWARDS:]
        return [dict(a) for a in given]

    def _on(self, t, rows):
        key = game_key(t["game"])
        return [r for r in rows if not key or game_key(r["game"]) == key]

    def _counted(self, t):
        """The games whose scores compare: not a challenge, nor one played as a team."""
        return [g for g in self._on(t, self._games) if g["type"] in COUNTED]

    @staticmethod
    def _seats(g):
        """``(name, score)`` of a game's named players, the best first."""
        return sorted(((n, s) for n, s in zip(g["names"], g["scores"]) if n), key=lambda x: -x[1])

    def _earn_score(self, t, who):
        for g in self._counted(t):
            for name, score in self._seats(g):
                me = who(name, g["at"])
                if me and score >= t["rule"]["points"]:
                    yield g["at"], me, name, g["game"], score

    def _earn_mode(self, t, who):
        for r in self._on(t, self._runs):
            if _same_mode(t["rule"]["mode"], r["mode"]) and (r["won"] or not t["rule"]["won"]):
                me = who(r["name"], r["at"])
                if me:
                    yield r["at"], me, r["name"], r["game"], r["points"]

    def _earn_board(self, t, who):
        want, best = t["rule"]["points"], {}
        for key, points in self._bests.items():
            game, _, mode = key.partition("/")
            if _same_mode(t["rule"]["mode"], mode):
                best[game] = max(best.get(game, 0), points)
        for r in self._on(t, self._runs):
            if not _same_mode(t["rule"]["mode"], r["mode"]):
                continue
            game = game_key(r["game"])
            before = best.get(game, 0)
            best[game] = max(before, r["points"])
            if r["points"] >= want if want else r["points"] > before > 0:
                me = who(r["name"], r["at"])
                if me:
                    yield r["at"], me, r["name"], r["game"], r["points"]

    def _earn_streak(self, t, who):
        rule, runs = t["rule"], {}                          # player -> how many in a row; for days, the last day too
        for g in self._on(t, self._games) if rule["of"] == "days" else self._counted(t):
            if rule["of"] == "wins" and len(g["scores"]) < 2:
                continue
            top = max(g["scores"])
            for name, score in self._seats(g):
                me = who(name, g["at"])
                if not me:
                    continue
                n, last = runs.get(me, (0, None))
                day = datetime.date.fromtimestamp(g["at"])
                if rule["of"] == "days":
                    n = n if day == last else n + 1 if last and (day - last).days == 1 else 1
                elif rule["of"] == "wins":
                    n = n + 1 if score == top and g["scores"].count(top) == 1 else 0
                else:
                    n = n + 1 if score >= rule["points"] else 0
                runs[me] = n, day
                if n >= rule["count"]:
                    yield g["at"], me, name, g["game"], score

    # ------------------------------------------------------------------------------------------------ what the pages show
    def view(self):
        """``[{**trophy, 'has': [{'id', 'name', 'at', 'game', 'score'}]}]`` in the order they were made; the names are
        today's."""
        with self._lock:
            people = self._people()
            names, known = {e["id"]: e["name"] for e in people}, known_as(people)
            has = {}
            for a in self._awards:
                has.setdefault(a["trophy"], []).append(dict(a, name=names.get(self._who(a, known), a["now"])))
            return [dict(t, has=sorted(has.get(t["id"], []), key=lambda a: a["at"])) for t in self._trophies]

    def latest(self, most=6):
        """The awards given last, newest first, each with its trophy's name and picture."""
        rows = [dict(a, title=t["name"], picture=t["picture"]) for t in self.view() for a in t["has"]]
        return sorted(rows, key=lambda a: -a["at"])[:most]

    def modes(self):
        """The names of the modes that were heard, for the page's list."""
        with self._lock:
            return list(dict.fromkeys(r["mode"] for r in reversed(self._runs)))
