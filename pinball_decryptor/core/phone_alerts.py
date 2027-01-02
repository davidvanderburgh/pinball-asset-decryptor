"""Phone alerts (PAD-2552): a notice on a phone whose page is closed, when a score of yours is beaten, a game ends on a
new high score, the machine check finds something, or a job of the service log is due.

The machines post their scores to core/phone_page.py's server. :class:`Watcher` reads those posts and says what is worth
a notice, :class:`Problems` does the same for the machine check, and :class:`Sender` hands a notice to ntfy (ntfy.sh), a
free service with a free app for Android and iPhone. Nothing of PAD's is hosted, and there is no account: a phone gets
what is sent to a *topic*, and the topic's name is the only secret. So it is made at random here, and is never logged.

webui/alerts_host.py keeps the settings, and owns one of each."""

import json
import os
import queue
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

from . import net
from .champion_photos import clean_initials
from .league import base_game, title_of
from .phone_page import _names, _scores, _whole, _words

SERVICE = "https://ntfy.sh/"
#: no 0/o, 1/l/i: an iPhone's owner types it in
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"
TOPIC = re.compile(r"pad(-[a-z0-9]{4}){4}")
#: ntfy's own limits are 250 notices a day and 4096 bytes in one
MOST_AN_HOUR = 30
MOST_WAITING = 20
RETRY_AFTER = (5, 15, 30)


def new_topic():
    return "-".join(["pad"] + ["".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(4)])


def topic_link(topic):
    """The address the ntfy app opens as "get what is sent to this topic"."""
    return "ntfy://%s/%s" % (SERVICE.split("/")[2], topic)


# ------------------------------------------------------------------------------------------------ to the phone
class Refused(Exception):
    """The service will not take this notice, now or later."""


class Unreachable(Exception):
    """It may take it later."""


def post(topic, notice, url=None, timeout=10):
    """One notice (``dict(title, text, tag)``) to everyone who gets *topic*."""
    body = json.dumps({"topic": topic, "title": notice["title"][:200], "message": notice["text"][:1000],
                       "tags": [notice.get("tag") or "bell"], "priority": 4}).encode("utf-8")
    req = urllib.request.Request(url or SERVICE, body, {"Content-Type": "application/json", "User-Agent": "PAD"})
    try:
        with net.urlopen(req, timeout) as answer:
            answer.read(4096)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 429 or e.code >= 500:
            raise Unreachable("ntfy.sh is busy (%d)" % e.code) from None
        raise Refused("ntfy.sh refused it (%d)" % e.code) from None
    except (OSError, ValueError) as e:                      # URLError is an OSError; its text can't hold the topic
        raise Unreachable(str(getattr(e, "reason", None) or e) or "no answer") from None


class Sender:
    """Sends notices in turn on a thread of its own, so neither the page nor a machine's post ever waits for the
    internet. *said(ok, why, notice)* is called on that thread once a notice is sent or given up."""

    def __init__(self, said=lambda ok, why, notice: None, send=None, clock=time.monotonic, retry_after=RETRY_AFTER):
        self._said, self._send, self._clock, self._retry_after = said, send, clock, retry_after
        self._waiting = queue.Queue(MOST_WAITING)
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._thread = None
        self._sent = []                                     # when the last hour's were sent
        self._now = None                                    # the one being sent, until it is sent or given up

    def put(self, topic, notice):
        """False when it is dropped: too many wait already."""
        with self._lock:
            if self._closed.is_set():
                return False
            try:
                self._waiting.put_nowait((topic, notice))
            except queue.Full:
                return False
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, daemon=True, name="pad-phone-alerts")
                self._thread.start()
        return True

    def close(self):
        self._closed.set()

    def stop(self, timeout=2.0):
        """End for good, once what is on its way is there or has failed, or *timeout* is over (PAD-2776)."""
        self.close()
        with self._lock:
            thread = self._thread
            if thread is not None and self._waiting.empty():
                self._waiting.put_nowait(None)              # wakes it
        if thread is not None:
            thread.join(timeout)

    def left(self):
        """``[(topic, notice)]``: what was not sent when this ended, for the program that goes on with it."""
        out = [self._now] if self._now is not None else []
        try:
            while True:
                one = self._waiting.get_nowait()
                out += [one] if one is not None else []
        except queue.Empty:
            return out

    def forget(self):
        """What still waits is not sent."""
        try:
            while True:
                self._waiting.get_nowait()
        except queue.Empty:
            pass

    def _work(self):
        while not self._closed.is_set():
            try:
                self._now = self._waiting.get(timeout=60)
            except queue.Empty:
                with self._lock:
                    if self._waiting.empty():
                        self._thread = None
                        return
                continue
            if self._now is None:                           # woken to end
                continue
            topic, notice = self._now
            why = self._one(topic, notice)
            if why is None:                                 # ended between two tries: it is still to be sent
                return
            self._now = None
            if self._closed.is_set():
                return
            try:
                self._said(not why, why, notice)
            except Exception:                               # noqa: BLE001 - the next notice still goes out
                pass

    def _one(self, topic, notice):
        """'' when *notice* was sent, else why not; None when this ended before it was known."""
        now = self._clock()
        self._sent = [t for t in self._sent if now - t < 3600]
        if len(self._sent) >= MOST_AN_HOUR:
            return "%d alerts went out in the last hour, so this one was left out" % len(self._sent)
        if self._send is None and os.environ.get("PAD_NO_NOTICES"):
            return ""                                       # tests and capture runs never reach the service
        why = ""
        for wait in (0,) + tuple(self._retry_after):
            if wait and self._closed.wait(wait) or self._closed.is_set():
                return None
            try:
                (self._send or post)(topic, notice)
            except Refused as e:
                return str(e)
            except Exception as e:                          # noqa: BLE001 - said to the owner, never raised
                why = str(e) or type(e).__name__
            else:
                self._sent.append(self._clock())
                return ""
        return why


# ------------------------------------------------------------------------------------------------ the scores
SETTLE = 4                                                  # one game's posts come within a second or two of each other
#: a notice is on the phone within a minute, so slower initials are not waited for. A machine sends none for a score equal
#: to one already on its list (seen on Godzilla LE 1.17)
MOST_WAIT = 50
REPEATS = 600                                               # a machine that got no answer posts the same game again
COUNTED = (None, "", "standard", "competition", "tournament", "head_to_head")
NOBODY = "A player with no name"


def _key(game):
    """One name for a game, however the scores or the recorded games spell its model."""
    words = re.split(r"[\W_]+", base_game(game).casefold())
    return "".join(w for w in words if w not in ("premium", "pro", "le", "limited", "edition")) or title_of(game)


def names_in(text):
    """The names and initials the owner typed, ``DAV, David``."""
    out = []
    for name in re.split(r"[,;\n]", text if isinstance(text, str) else ""):
        name = _words(name, 24)
        if name and name.casefold() not in [n.casefold() for n in out]:
            out.append(name)
    return out[:12]


class Watcher:
    """Reads what the machines post, and calls *tell(notice)* for a game worth one: one notice a game.

    A game's end comes as up to nine posts: its report, and one ``high_score`` a player whose initials went on the
    machine's own list. Which comes first differs by maker. A player nobody named may be the owner, still entering their
    initials, so a score above the owner's best waits for the machine to be done with them. It is done when it next asks
    which photos to show, which it does only between games.

    *known* is what :meth:`keep` gave: by game, the owner's best, whether that was beaten since, the best score seen,
    and whether the machine reads its own list (one that can't never posts a high_score)."""

    MOST_GAMES = 200

    def __init__(self, tell, known=None, clock=time.monotonic):
        self._tell, self._clock, self._lock = tell, clock, threading.Lock()
        self._mine, self.beaten, self.high = frozenset(), True, True
        self._going = {}                                    # (address, game number) -> the game that just ended
        self._bests = {}
        for key, b in (known.items() if isinstance(known, dict) else ()):
            if isinstance(key, str) and isinstance(b, dict):
                self._bests[key] = {"best": _whole(b.get("best"), 2 ** 64) or 0, "top": _whole(b.get("top"), 2 ** 64) or 0,
                                    "beaten": b.get("beaten") is True, "tells": b.get("tells") is True}

    def keep(self):
        with self._lock:
            return {key: dict(b) for key, b in self._bests.items()}

    def set_names(self, names):
        """Whose scores are the owner's. Bests learned under other names are forgotten."""
        mine = frozenset(n.casefold() for n in names)
        with self._lock:
            if mine != self._mine and self._mine:
                for b in self._bests.values():
                    b["best"], b["beaten"] = 0, False
            self._mine = mine

    def start_names(self, names):
        """The same names as when *known* was kept."""
        with self._lock:
            self._mine = frozenset(n.casefold() for n in names)

    def learn(self, bests):
        """*bests* ``{game: score}`` of the owner's, from the games recorded on this computer."""
        with self._lock:
            for game, score in bests.items():
                b = self._of(game)
                if score > b["best"]:
                    b["best"], b["beaten"] = score, False

    def _of(self, game):
        key = _key(game)
        b = self._bests.pop(key, None) or {"best": 0, "top": 0, "beaten": False, "tells": False}
        self._bests[key] = b                                # the latest last
        while len(self._bests) > self.MOST_GAMES:
            del self._bests[next(iter(self._bests))]
        return b

    # ---- on the server's threads
    def heard(self, address, doc, names=()):
        """A machine posted *doc* (core/phone_page.py checked its shape); *names* were typed for the game it played."""
        if not isinstance(doc, dict) or doc.get("source") != "PAD score feed":
            return
        game, number, event = _words(doc.get("game")), _whole(doc.get("game_number"), 2 ** 63), doc.get("event")
        if not game:
            return
        with self._lock:
            now = self._clock()
            if event == "high_score":
                player, score = _whole(doc.get("player"), 8), _whole(doc.get("score"), 2 ** 64)
                if not player or not score:
                    return
                self._of(game)["tells"] = True
                g = self._game(address, number, game, now, lambda g: not g["scores"] or player > len(
                    g["scores"]) or g["scores"][player - 1] == score)
                if player not in g["highs"]:
                    g["highs"][player] = (clean_initials(doc.get("initials")), score)
                    g["last"], g["judged"] = now, False
            elif event == "game_start":
                self._initials_done(address, now)
            elif not event:
                scores = _scores(doc.get("scores"))
                if not scores or doc.get("game_type") not in COUNTED or doc.get("challenge"):
                    return
                g = self._game(address, number, game, now, lambda g: (g["scores"] or scores) == scores)
                if g["scores"] is None:
                    g["scores"], g["last"], g["judged"] = scores, now, False
                    own = _names(doc.get("names"))
                    g["names"] = own if any(own) else [_words(n, 24) for n in names]

    def asked(self, address, game, mode):
        """The machine asked which photos to show: it is between games, and nobody is entering initials."""
        with self._lock:
            if game and mode in ("table", "ask"):
                self._of(game)["tells"] = mode == "table"
            self._initials_done(address, self._clock())

    def _initials_done(self, address, now):
        for (at, _number), g in self._going.items():
            if at == address and g["done"] is None:
                g["done"] = now

    def _game(self, address, number, game, now, same):
        key = (address, number)
        g = self._going.get(key)
        if g is not None and not same(g):                   # the machine was restarted and counts from 1 again
            self._going[address, "%s before %f" % (number, now)] = g
            g = None
        if g is None:
            g = self._going[key] = {"game": game, "scores": None, "names": [], "highs": {}, "first": now, "last": now,
                                    "done": None, "judged": False, "told": set()}
        return g

    def tick(self):
        """Once a second while the server runs."""
        notices = []
        with self._lock:
            now = self._clock()
            for key, g in list(self._going.items()):
                if not g["judged"] and now - g["last"] >= SETTLE and not self._waits(g, now):
                    g["judged"] = True
                    notice = self._judge(g)
                    if notice:
                        notices.append(notice)
                elif g["judged"] and now - g["last"] > REPEATS:
                    del self._going[key]
        for notice in notices:
            self._tell(notice)

    # ---- one finished game
    def _players(self, g):
        """``[(player, name, score, is it the owner's)]``."""
        out = {}
        for i, score in enumerate(g["scores"] or ()):
            out[i + 1] = [g["names"][i] if i < len(g["names"]) else "", "", score]
        for player, (initials, score) in g["highs"].items():
            out.setdefault(player, ["", "", score])[1] = initials
        return [(p, name or initials, score, bool({name.casefold(), initials.casefold()} & self._mine))
                for p, (name, initials, score) in sorted(out.items())]

    def _waits(self, g, now):
        b = self._of(g["game"])
        if not b["tells"] or now - g["first"] >= MOST_WAIT or g["done"] is not None and now - g["done"] >= SETTLE:
            return False
        return any(not name and score > (b["best"] or b["top"]) for _p, name, score, _own in self._players(g))

    def _judge(self, g):
        b, players, name = self._of(g["game"]), self._players(g), base_game(g["game"])
        for _p, _who, score, own in players:
            if own and score > b["best"]:
                b["best"], b["beaten"] = score, False
        over = [p for p in players if not p[3] and p[2] > b["best"] > 0]
        was, b["top"] = b["top"], max([b["top"]] + [p[2] for p in players])
        beaten = bool(over) and not b["beaten"]
        b["beaten"] = b["beaten"] or beaten
        highs = [p for p in players if p[0] in g["highs"] and (p[0], p[3]) not in g["told"]]
        g["told"].update((p[0], p[3]) for p in highs)
        if beaten and self.beaten:
            g["told"].update((p[0], False) for p in over)   # the initials may still come: news only if they are the owner's
            _p, who, score, _own = max(over, key=lambda p: p[2])
            return {"title": "Your score on %s was beaten" % name, "tag": "crossed_swords",
                    "text": "%s got %s. Your best is %s." % (who or NOBODY, format(score, ","), format(b["best"], ","))}
        if not self.high:
            return None
        if highs:
            _p, who, score, _own = max(highs, key=lambda p: p[2])
            more = "" if len(highs) < 2 else " 1 more player made the list too." if len(highs) == 2 else (
                " %d more players made the list too." % (len(highs) - 1))
            return {"title": "New high score on %s" % name, "tag": "trophy",
                    "text": "%s got %s.%s" % (who or NOBODY, format(score, ","), more)}
        if not b["tells"] and b["top"] > was > 0:
            _p, who, score, _own = max(players, key=lambda p: p[2])
            return {"title": "New best score on %s" % name, "tag": "trophy",
                    "text": "%s got %s. The best before it was %s." % (who or NOBODY, format(score, ","), format(was, ","))}
        return None


# ------------------------------------------------------------------------------------------------ the machine check
class Problems:
    """Which of a machine's findings are news. *known* is ``{machine id: {mark: level}}`` as :meth:`keep` gave it."""

    MOST_MACHINES = 64

    def __init__(self, known=None):
        self._lock = threading.Lock()
        self._known = {}
        for mid, marks in (known.items() if isinstance(known, dict) else ()):
            if isinstance(mid, str) and isinstance(marks, dict):
                self._known[mid] = {m: n for m, n in list(marks.items())[:200] if isinstance(m, str) and isinstance(n, int)}

    def keep(self):
        with self._lock:
            return {mid: dict(marks) for mid, marks in self._known.items()}

    def found(self, mid, findings):
        """The findings (core/machine_check.py ``run``) that are new since the last look, or got worse, worst first.
        One that is gone is forgotten, so it is news again when it comes back."""
        from . import machine_check                         # the card tools: PAD in the tray does without (PAD-2776)
        worth = [f for f in findings if f["level"] >= machine_check.LOOK]
        with self._lock:
            before = self._known.pop(mid, {})
            self._known[mid] = {_mark(f): f["level"] for f in worth}
            while len(self._known) > self.MOST_MACHINES:
                del self._known[next(iter(self._known))]
        return [f for f in worth if f["level"] > before.get(_mark(f), 0)]


def _mark(finding):
    return "%s: %s" % (finding["rule"], finding["title"])


def problem_notice(name, findings, say=str):
    text = say(findings[0]["title"].rstrip(".") + ".")
    if len(findings) == 2:
        text += " " + say("And 1 more problem.")
    elif len(findings) > 2:
        text += " " + say("And %d more problems." % (len(findings) - 1))
    return {"title": say("%s needs a look" % name), "tag": "wrench",
            "text": text + " " + say("Check this machine in PAD says more.")}


# ------------------------------------------------------------------------------------------------ the service log
def service_notice(name, jobs, say=str):
    """*jobs*, in words ("Clean the playfield"), just became due on the machine *name* (PAD-2716)."""
    return {"title": say("%s is due for service" % name), "tag": "broom", "text": " ".join(say(j + ".") for j in jobs)}
