"""The phone page (PAD-2292): the machine's scores, screen and coin-door buttons on a phone, on the home network.

A small web server of its own, never the app's: the app's own serves every file and action the app has, to this
computer only. This one answers other devices, so it has these routes and nothing else:

    GET  /p, /p/phone.js, /p/phone.css     the page (static/phone); holds nothing about the machine
    GET  /p/state                          scores and what the page can show          (key)
    POST /p/press                          one coin-door button                      (key)
    POST /p/screen/open, /p/screen/close   a phone starts or stops watching          (key)
    GET  /p/screen?view=..&after=N         the next picture of the screen            (key)
    POST /p/power                          a machine's smart plug on or off           (key)
    POST /p/rules                          a set of house rules onto a machine        (key)
    POST /p/names                          who plays: up to four names                (key)
    GET  /p/players                        the Players list, read when /p/state's number for it changes (key)
    GET  /p/trophies                       who earned which trophy, read when /p/state's number for it changes (key)
    POST /p/player                         {id, level | name | remove}: change one    (key)
    POST /p/photo                          a player's photo for a high score         (key)
    POST /p/photo/skip                     no photo for that one                     (key)
    POST /scores                           where a machine's score feed posts        (no key: it can't send one)
    GET  /names?game=<title>               who plays next, for a machine between games      (no key: the same)
    GET  /names/voice/<rev>/<player>       a player's spoken name, for the machine    (no key: the same)
    GET  /champions?game=..&scores=..      the photos a machine shows in attract     (no key: the same)
    GET  /champions/<id>/<W>x<H>.<kind>    one of them, drawn for its screen         (no key: the same)
    GET  /night, /night/night.js, /night/night.css, /night/<shared file>, /night/state
                                           League night's standings (static/night)   (no key: typed in on a TV)
    GET  /tv, /overlay, /live/<file>       the scoreboard for a TV and the one for a stream (static/live)   (no key: the same)
    GET  /live/state?after=N               what those two show, at once when it is not state N any more
    GET  /live/trophy/<id>.png             the picture of a trophy that was earned
    GET  /live/photo/<id>.jpg              the face of a champion who is on the TV page now
    GET  /topper                           a screen on top of the machine: the user's clips (core/topper.py)     (no key: the same)
    GET  /live/topper?after=N&machine=..   what it plays now, as /live/state
    GET  /live/clip/<id>                   one clip, whole or a part of it

Each page answers only while it is turned on in the app: with the phone page off, no key opens anything under /p. The
league page and the live pages show names, scores, machines and the topper's clips, and have no way to change or press
anything. With phone alerts (core/phone_alerts.py) or the live pages on and the phone page off, /champions answers with an
empty list: a machine tells its high scores only to an app that answers there.

Who gets an answer: devices on a network this computer is on itself, asking by its address (a page elsewhere that
points a name at this computer is refused). A machine that asks for them (core/player_names.py) gets the players'
names in the answer to its post. The key is in the link's ``#`` part, which a browser never sends, and
comes back in a header, so it is in no address, log or history of a router.

What it shows comes from a *hub* (webui/phone_host.py): ``key()``, ``state()``, ``press(name)``, ``power(id, on, sure)``, ``rules(id, set, sure, pin)``, ``watch()``,
``unwatch()``, ``frame(after, timeout)``, ``page_text()``, ``ticked()``, ``phone_on()``, ``alerts_on()``, ``league_on()``,
``league_state()``, ``league_text()``, ``live_on()``, ``live_state(machines)``, ``live_text()``,
``topper_state(machine)``, ``topper_clip(id)``, ``score_posted(address, doc)``, ``type_names(names)``,
``names_for(address, game, plain, levels)``, ``players_list()``, ``trophies_list()``, ``trophy_picture(id)``, ``change_player(id, what, value)``, ``voice(rev, player)``, ``champions(address, game, mode)``,
``champion_picture(id, w, h, kind)``, ``photo_taken(offer, jpeg, initials)``, ``photo_skipped(offer)``."""

import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

# remote_buttons, machine_screen and ssh_card bring the card tools: PAD in the tray serves the pages without (PAD-2776)
from . import champion_photos, duel_race, machine_scan, player_names

PORT = 8765
#: every button a phone can ask for: remote_buttons.ALL_NAMES
BUTTONS = frozenset(("back", "enter", "left", "minus", "plus", "right", "start"))
#: PAD-2555: a machine that can show a chat vote says so with each score, and asks /chat once it is told one is on
CHAT_HEADER = "X-PAD-Chat"
KEY_HEADER = "X-PAD-Key"
#: with a photo: which high score it is for, and the initials typed on the phone (percent-encoded)
OFFER_HEADER, INITIALS_HEADER = "X-PAD-Offer", "X-PAD-Initials"
#: a machine's report is under 1 KB
MOST_BODY = 16 * 1024
MOST_CONNECTIONS = 64
#: phones watching the screen at once, and how long one may be silent before it is taken as gone
MOST_VIEWERS = 4
VIEWER_LEASE = 10.0
#: a phone that asked within this is counted as having the page open (it asks once a second)
PHONE_SEEN = 10.0
#: how long a request for the next picture waits for one
FRAME_WAIT = 4.0
#: a game not heard from for this long is not shown as being played any more (the machine was switched off)
GAME_SILENT = 20 * 60.0
#: how long a live page's request waits for a post, and how many wait at once: the rest of MOST_CONNECTIONS stays free
#: for the machines. One more is answered at once, and asks again in a second
LIVE_WAIT, MOST_WAITING = 4.0, 24
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "webui", "static", "phone")
NIGHT = os.path.join(os.path.dirname(STATIC), "night")
LIVE = os.path.join(os.path.dirname(STATIC), "live")

#: what static/js/core/moment.js says, on both pages
MOMENT_TEXT = ("Round {} winner", "Round {} winners", "Winner of the night", "Winners of the night")
#: what static/js/core/duelrace.js says, on the TV page and in the app
RACE_TEXT = ("Duel", "Machine {}", "{} leads", "Scores level", "{} wins", "A tie", "{} left", "Winner", "Done", "Ball {}")
#: the app's own files that a page loads too, and the kind of each
_JS = "text/javascript; charset=utf-8"
_CSS = "text/css; charset=utf-8"
SHARED = {"listmove.js": _JS, "bracketmove.js": _JS, "countup.js": _JS, "dots.js": _JS, "moment.js": _JS, "moment.css": _CSS,
          "moments.js": _JS, "moments.css": _CSS, "gamemoments.js": _JS, "trophymoment.js": _JS,
          "attractshow.js": _JS, "attractshow.css": _CSS, "duelrace.js": _JS, "duelrace.css": _CSS}
#: everything static/phone/phone.js says, translated here into the app's language and sent along with the page
PAGE_TEXT = (
    "Scores", "Player {}", "Ball {}", "Up now", "Last game", "Last heard from the machine {} min ago",
    "No scores yet. They show here once the machine sends its first game.",
    "Machine screen", "Show the screen", "Hide the screen", "Connecting to the machine…",
    "The screen takes much of the machine's Wi-Fi, so hide it during a game that matters.",
    "This link has been replaced. Scan the code on the app's Phone page again.",
    "Can't reach the app. The page comes back when the app is open and this phone is on the same network.",
    "Open this page by scanning the code on the app's Phone page.",
    "The button could not be pressed.", "The screen could not be shown.", "Pressed.",
    "Power", "On", "Off", "Plug not answering", "Switching on…", "Switching off…", "Goes on {}", "Goes off {}",
    "Goes off when the game is over", "It could not be switched.",
    "House rules", "Switching… The machine's game starts again, which takes about a minute.", "None of these", "On now: {}",
    "PIN", "Type the Play times PIN.", "Switch to {}", "Cancel",
    "Player names", "Save the names", "Clear", "Saved.", "The names could not be saved.",
    "The machine shows and says each name when that player's turn starts.", "Tap a saved name to add it.",
    "Players", "Each player's handicap goes to the machine with their name. + makes it easier, - makes it harder.",
    "New names are kept here.", "No handicap", "{} easier", "{} harder", "Easier", "Harder", "Rename", "Remove", "New name",
    "Remove {} from the list?", "The player could not be changed.",
    "New high score", "Take a photo", "Take another", "Use this photo", "No photo", "Your initials", "Sending the photo…",
    "Sent. The machine shows it between games.", "The photo could not be sent.", "That photo could not be opened.",
    "The machine shows your photo beside your score between games. It stays on your home network.",
    "Today's best", "Champion", "Game over", "Trophies", "New trophy",
) + MOMENT_TEXT
#: everything static/night/night.js says
NIGHT_TEXT = (
    "Round {} of {}", "Standings", "Player", "Points", "Wins", "Games", "This round", "Last round", "Playing now", "Up now",
    "Waiting for players", "Done", "Ball {}", "Sitting out: {}", "Winner: {}", "Winners: {}", "Final standings",
    "The night has not started yet.", "Bracket", "Matches", "Round {}", "Quarter-finals", "Semi-finals", "Final", "Bye",
    "Balls", "Targets", "Machines", "Target {}", "1 ball", "{} balls", "Missed",
    "Can't reach the app. The page comes back when the app is open and this screen is on the same network.",
) + MOMENT_TEXT
#: everything static/live says
LIVE_TEXT = (
    "Live scores", "Playing now", "Last game", "Today's best", "Champions", "Player {}", "Ball {}", "Final scores", "New champion", "Latest trophies", "New trophy",
    "Press Start", "Grand champion",
    "No scores yet. They show here once a machine sends its first game to this computer.",
    "Can't reach the app. The page comes back when the app is open and this screen is on the same network.",
    "Nothing to play yet. Pick a clip for the topper screen in the app.",
) + RACE_TEXT
LIVE_PAGES = {"/tv": "tv.html", "/overlay": "overlay.html", "/topper": "topper.html"}
LIVE_FILES = {"live.js": _JS, "tv.js": _JS, "tv.css": _CSS, "overlay.js": _JS, "overlay.css": _CSS,
              "topper.js": _JS, "topper.css": _CSS}
TOO_MANY = "%d phones are watching the screen already. Hide it on one of them first." % MOST_VIEWERS

_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob: data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
#: the topper plays clips: from here, or fetched ahead
_CSP_CLIPS = _CSP + "; media-src 'self' blob:"


def offered(mfr):
    """Whether *mfr* has the page: every maker with remote access, and the two whose games hear this app's answer to
    their scores without it (PAD-2736): Spike 1 through its relay, Pedretti over the machine's own network."""
    caps = getattr(mfr, "capabilities", None)
    # parity: SAM is left out, its serial plug is wired to send only, so no name could reach the game (PAD-2756)
    from . import ssh_card
    return ssh_card.offered(mfr) or bool(getattr(caps, "spike1_modes", False) or getattr(caps, "ped_feed", False))


def parts(mfr):
    """What the page has for *mfr*: ``dict(scores, screen, buttons, photos)``."""
    from . import machine_screen, remote_buttons
    on = offered(mfr)
    return {"scores": on, "screen": machine_screen.offered(mfr), "buttons": on and remote_buttons.offered(mfr),
            "photos": champion_photos.offered(mfr)}


#: what the page has before any maker is picked, for the tray (PAD-2776): :func:`parts` and :func:`buttons_words` of no
#: maker, without the modules they ask. tests/test_pad2776_pages_tray.py keeps the two the same.
NO_MAKER = {"parts": {"scores": False, "screen": False, "buttons": False, "photos": False}, "labels": (),
            "words": ("Coin-door buttons", "Open the coin door first. The buttons work only while it is open."),
            "maker": False, "machine": "", "levels": False, "no_handicap": "",
            "no_buttons": "Remote buttons are not on this machine's card yet."}


def buttons_words(mfr, machine=""):
    """``(title, help, machine)`` over the page's buttons. The page asks its own question again when they change."""
    from . import remote_buttons
    maker = getattr(mfr, "key", "")
    known = remote_buttons.DOOR_WORDS.get(maker, remote_buttons.DOOR_KNOWN) == remote_buttons.DOOR_KNOWN
    return ("Machine buttons" if maker in remote_buttons.MAKERS else "Coin-door buttons",
            "Open the coin door first. The buttons work only while it is open." if known
            else remote_buttons.DOOR_WORDS[maker], machine)


def new_key():
    return secrets.token_urlsafe(16)


# ------------------------------------------------------------------------------------------------ the home network
def home_networks(sizes=None, addresses=None):
    """``{address: network}`` for each private address of this computer; no network is taken as wider than a /16."""
    sizes = machine_scan.prefixes() if sizes is None else sizes
    addresses = machine_scan.local_addresses() if addresses is None else addresses
    out = {}
    for ip in addresses:
        out[str(ip)] = ipaddress.IPv4Network("%s/%d" % (ip, max(16, int(sizes.get(str(ip), 24)))), strict=False)
    for a, size in sizes.items():
        ip = ipaddress.IPv4Address(a)
        if a not in out and ip.is_private and not ip.is_loopback and not ip.is_link_local and 0 < size <= 32:
            out[a] = ipaddress.IPv4Network("%s/%d" % (a, max(16, size)), strict=False)
    return out


class _Home:
    """:func:`home_networks`, read again every half minute (the PC joins another network)."""

    def __init__(self, read=home_networks, every=30.0):
        self._read, self._every = read, every
        self._lock = threading.Lock()
        self._at, self._nets = None, {}

    def networks(self):
        with self._lock:
            now = time.monotonic()
            if self._at is None or now - self._at > self._every:
                self._nets, self._at = self._read(), now
            return self._nets

    def client_ok(self, address):
        try:
            ip = ipaddress.IPv4Address(address)
        except ValueError:
            return False
        return ip.is_loopback or any(ip in net for net in self.networks().values())

    def host_ok(self, header):
        """The ``Host`` a browser asked for is one of this computer's addresses, not a name."""
        host = (header or "").rsplit(":", 1)[0]
        return host == "127.0.0.1" or host in self.networks()


# ------------------------------------------------------------------------------------------------ the scores
def _whole(value, most):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most else None


def _words(value, most=60):
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())[:most]


def _scores(value):
    """A list of 1 to 8 scores, or None."""
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        return None
    out = [_whole(v, 2 ** 64) for v in value]
    return None if None in out else out


def _names(value):
    return player_names.clean(value) if isinstance(value, list) else []


def typed_first(doc, typed):
    """PAD-2827: a report's names with the *typed* ones in front. A Stern machine that only sends each game's report
    isn't told what was typed here, and names a logged-in player by their Insider initials. Its live feed, and every
    other machine, sorts that out itself."""
    insider = doc.get("insider") if isinstance(doc, dict) else None
    if not isinstance(insider, list) or not any(insider) or not any(typed):
        return doc
    own = _names(doc.get("names"))
    n = min(max(len(own), len(typed)), len(insider))
    own, typed = (list(x[:n]) + [""] * (n - len(x)) for x in (own, typed))
    return dict(doc, names=[t or o for t, o in zip(typed, own)])


class ScoreBoard:
    """The games as the machines' score feeds tell them: a post without ``event`` is a finished game's report, one
    with it is something that just happened (docs: the SDK's score feed). A post is checked field by field; what
    does not fit is left out."""

    MOST_MACHINES = 8

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._games = {}                                    # the machine's address -> its game
        self._races = duel_race.Races(clock)                # PAD-2725

    def take(self, source, doc, names=(), asked=False, levels=False):
        """One post from the machine at *source*. False when it is not a score feed's. *names*: who plays there now, for
        a machine that does not send them itself; *asked*: it takes names, and with *levels* the handicaps that come with them."""
        if not isinstance(doc, dict) or doc.get("source") != "PAD score feed":
            return False
        scores, event = _scores(doc.get("scores")), doc.get("event")
        if event in ("high_score", "player_score"):         # initials put in after the game: nobody plays
            return True
        if event is None and scores is None:
            return False
        with self._lock:
            if source not in self._games:
                while len(self._games) >= self.MOST_MACHINES:
                    del self._games[min(self._games, key=lambda a: self._games[a]["at"])]
                self._games[source] = dict(game="", number=None, playing=False, players=0, player=0, ball=0,
                                           scores=[], modes=[], last=[], at=0.0, names=[], last_names=[], takes=False, levels=False,
                                           ended=None, live=False)
            g = self._games[source]
            g["takes"] = g["takes"] or asked
            if asked:
                g["levels"] = levels
            who = _names(doc.get("names")) or list(names)
            g["at"] = self._clock()
            g["game"] = _words(doc.get("game")) or g["game"]
            self._races.take(source, event, g["game"], doc.get("game_number"), doc.get("duel"))
            if event == "duel":                             # also comes after the game: nothing here starts or ends one
                return True
            if event is None:
                # a machine turned on again counts its games from 1: the same number with other scores is another game
                if g["playing"] or g["ended"] is None or doc.get("game_number") != g["ended"][0] or scores != g["last"]:
                    g["ended"] = doc.get("game_number"), g["at"]
                g.update(last=scores, last_names=who)
                # the report follows the game's end; without the events it is all there is
                if g["number"] is None or doc.get("game_number") == g["number"]:
                    g.update(playing=False, modes=[], player=0, ball=0)
                return True
            g["live"] = True
            number = _whole(doc.get("game_number"), 2 ** 32)
            if event == "game_start" or number != g["number"]:
                g.update(number=number, modes=[], scores=[])
            if scores is not None:
                g["scores"] = scores
            for key, most in (("players", 8), ("player", 8), ("ball", 99)):
                value = _whole(doc.get(key), most)
                if value is not None:
                    g[key] = value
            g["playing"], g["names"] = event != "game_end", who
            mode = _words(doc.get("mode"))
            if event == "mode_start" and mode and mode not in g["modes"]:
                g["modes"] = (g["modes"] + [mode])[-6:]
            elif event == "mode_end" and mode in g["modes"]:
                g["modes"].remove(mode)
            elif event == "game_end":
                g.update(last=g["scores"], last_names=who, modes=[], player=0, ball=0, ended=(number, g["at"]))
        return True

    def playing(self, source):
        """Whether a game is being played on the machine at *source* (PAD-2601): True, False, or None when its posts
        can't tell. One that only sends each game's report says nothing as the next one starts."""
        with self._lock:
            g = self._games.get(source)
            if g is None or not g["live"]:
                return None
            if not g["playing"]:
                return False
            return True if self._clock() - g["at"] < GAME_SILENT else None

    def players(self, source):
        """The names in the game the machine at *source* plays or played last."""
        with self._lock:
            g = self._games.get(source)
            return list(g["names"] if g["playing"] else g["last_names"]) if g else []

    def view(self, prefer=""):
        """What the page draws, or None before the first post: the game of the machine at *prefer* when it has
        posted, else of the one heard last. Scores are text: a phone's numbers lose the last digits of big ones. *id* is the
        machine and the number of the game the scores are of, as in live_pages.Records."""
        with self._lock:
            if not self._games:
                return None
            return self._shown(prefer if prefer in self._games else max(self._games, key=lambda a: self._games[a]["at"]))

    def all(self):
        """Every machine that posted, as :meth:`view` has one, in the order they were first heard. *ended* is how many
        seconds ago its last game was over, None before that."""
        with self._lock:
            now = self._clock()
            return [dict(self._shown(source), ended=int(now - g["ended"][1]) if g["ended"] else None)
                    for source, g in self._games.items()]

    def duels(self):
        """The duels to draw as a race (:mod:`.duel_race`)."""
        with self._lock:
            return self._races.view()

    def _shown(self, source):
        g = self._games[source]
        silent = self._clock() - g["at"]
        playing = g["playing"] and silent < GAME_SILENT
        number = g["ended"][0] if g["ended"] and not playing else g["number"]
        return {"id": "%s/%s" % (source, number), "game": g["game"], "playing": playing, "player": g["player"] if playing else 0,
                "ball": g["ball"] if playing else 0,
                "scores": [str(v) for v in (g["scores"][:g["players"] or 8] if playing else [])],
                "modes": list(g["modes"]) if playing else [], "last": [str(v) for v in g["last"]],
                "names": list(g["names"] if playing else g["last_names"]), "source": source, "takes": g["takes"], "levels": g["levels"],
                "silent": int(silent)}


class News:
    """Wakes the requests that wait for a machine's next post."""

    def __init__(self):
        self._cond, self._rev, self._waiting, self._over = threading.Condition(), 1, 0, False

    def tell(self):
        with self._cond:
            self._rev += 1
            self._cond.notify_all()

    def wait(self, after, timeout):
        """The number of the last post, as soon as it is not *after* or when *timeout* is over."""
        with self._cond:
            if self._rev == after and not self._over and self._waiting < MOST_WAITING:
                self._waiting += 1
                try:
                    self._cond.wait(timeout)
                finally:
                    self._waiting -= 1
            return self._rev

    def close(self):
        with self._cond:
            self._over = True
            self._cond.notify_all()


# ------------------------------------------------------------------------------------------------ who is watching
class Viewers:
    """The phones showing the machine's screen. Each asks for the next picture all the time; one that stops asking
    (closed, locked, out of the house) is dropped after :data:`VIEWER_LEASE`, and with the last one the live view
    ends. *start()* answers '' or why not and may take a few seconds; *stop()* must return at once."""

    def __init__(self, start, stop, clock=time.monotonic):
        self._start, self._stop, self._clock = start, stop, clock
        self._lock = threading.Lock()
        self._seen = {}

    def open(self):
        """``(view, reason)``: one of them empty."""
        self.sweep()
        with self._lock:
            if len(self._seen) >= MOST_VIEWERS:
                return "", TOO_MANY
            view = secrets.token_hex(8)
            self._seen[view] = self._clock()
        reason = self._start()
        if reason:
            self.close(view)
            return "", reason
        self.touch(view)
        return view, ""

    def touch(self, view):
        with self._lock:
            if view not in self._seen:
                return False
            self._seen[view] = self._clock()
            return True

    def close(self, view):
        with self._lock:
            if self._seen.pop(view, None) is not None and not self._seen:
                self._stop()

    def sweep(self):
        with self._lock:
            now = self._clock()
            gone = [v for v, at in self._seen.items() if now - at > VIEWER_LEASE]
            for v in gone:
                del self._seen[v]
            if gone and not self._seen:
                self._stop()

    def clear(self):
        with self._lock:
            if self._seen:
                self._seen.clear()
                self._stop()

    def count(self):
        with self._lock:
            return len(self._seen)


# ------------------------------------------------------------------------------------------------ the server
class PortTaken(OSError):
    pass


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows lets a second program share a port with SO_REUSEADDR on; elsewhere it only skips the wait after a close
    allow_reuse_address = sys.platform != "win32"
    request_queue_size = 32
    poll = 0.5                                              # seconds: how soon a stop is noticed

    def __init__(self, hub, port=PORT, bind="0.0.0.0", home=None, listener=None):
        """*listener*: a socket that listens already, from the program that served the pages until now (PAD-2776)."""
        self.hub = hub
        self.home = home or _Home()
        self.board = ScoreBoard()
        self.news = News()
        self.viewers = Viewers(hub.watch, hub.unwatch)
        self._room = threading.BoundedSemaphore(MOST_CONNECTIONS)
        self._phones, self._phones_lock = {}, threading.Lock()
        self._screens = {}                                  # (page, address) -> when it asked last
        self._ticked = 0.0
        self._thread = None
        self._left = False                                  # detached: no request is begun any more
        self._open, self._open_cond = {}, threading.Condition()     # the connections -> whether a request is on its way
        self.leaving = False
        if listener is not None:
            super().__init__((bind, port), _Handler, bind_and_activate=False)
            self.socket.close()
            self.socket = listener
            self.server_address = listener.getsockname()
            self.server_name, self.server_port = self.server_address[:2]
            return
        try:
            super().__init__((bind, port), _Handler)
        except OSError as e:
            raise PortTaken(str(e)) from e

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # not HTTPServer's own: it looks this computer's name up, which can take seconds
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    @property
    def port(self):
        return self.server_address[1]

    def start(self):
        self._thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": self.poll}, daemon=True,
                                        name="pad-phone-page")
        self._thread.start()
        return self

    def close(self):
        self.viewers.clear()
        self.news.close()
        if self._thread is not None:
            self.shutdown()
            self._thread = None
        self.server_close()

    def detach(self, wait=2.0):
        """Stop answering and give back the listening socket, still listening (PAD-2776): a phone or a machine that
        connects from now on waits for the program that gets it. What is being answered is answered first, for *wait*
        seconds at most."""
        if self._thread is not None:
            self.shutdown()
            self._thread = None
        self.leaving = True
        self.viewers.clear()
        self.news.close()
        end = time.monotonic() + wait
        with self._open_cond:
            self._cut([s for s, busy in self._open.items() if not busy], socket.SHUT_RD)
            self._open_cond.wait_for(lambda: not any(self._open.values()), max(0.0, end - time.monotonic()))
            self._left = True                               # one that comes now gets no answer here, so it isn't taken
            self._cut(list(self._open), socket.SHUT_RDWR)   # from here on this side would answer with what was
        return self.socket

    @staticmethod
    def _cut(connections, how):
        for s in connections:
            try:
                s.shutdown(how)
            except OSError:
                pass

    def note(self, connection, busy):
        """A request came in on *connection*, or was answered. A new connection counts as one: its request is on the way.
        False: it came too late, the program that has the pages now gets it when it is sent again."""
        with self._open_cond:
            if busy and self._left:
                return False
            if connection in self._open:
                self._open[connection] = busy
                self._open_cond.notify_all()
        return True

    def phone_seen(self, address):
        with self._phones_lock:
            self._phones[address] = time.monotonic()

    def phones(self):
        """How many phones have the page open now."""
        with self._phones_lock:
            now = time.monotonic()
            self._phones = {a: at for a, at in self._phones.items() if now - at <= PHONE_SEEN}
            return len(self._phones)

    def screen_seen(self, address, page="league"):
        # this computer looking at its own page says nothing about who gets in from outside
        if not ipaddress.IPv4Address(address).is_loopback and address not in self.home.networks():
            with self._phones_lock:
                self._screens[page, address] = time.monotonic()

    def screens(self, page="league"):
        """How many other screens have the *page* ("league" or "live") open now."""
        with self._phones_lock:
            now = time.monotonic()
            self._screens = {a: at for a, at in self._screens.items() if now - at <= PHONE_SEEN}
            return sum(1 for shown, _address in self._screens if shown == page)

    def forget_phones(self):
        """The key changed: nobody who had the old one counts, or goes on watching."""
        self.viewers.clear()
        with self._phones_lock:
            self._phones = {}

    # ---- socketserver's hooks
    def service_actions(self):                              # between requests, twice a second
        now = time.monotonic()
        if now - self._ticked >= 1.0:
            self._ticked = now
            self.viewers.sweep()
            self.hub.ticked()

    def process_request(self, request, client_address):
        if not self._room.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self._open_cond:
            self._open[request] = True
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._gone(request)
            self._room.release()
            raise

    def _gone(self, request):
        with self._open_cond:
            self._open.pop(request, None)
            self._open_cond.notify_all()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._gone(request)
            self._room.release()

    def handle_error(self, request, client_address):        # a phone that went away mid-answer is not news
        pass


def _file(name, folder=STATIC):
    with open(os.path.join(folder, name), "rb") as f:
        return f.read()


def part_of(header, size):
    """``(first, last, whether a part was asked for)`` of a file of *size* bytes, by a ``Range`` header: all of it when there
    is none, or one that is not understood; None when it asks for what is not there."""
    got = re.fullmatch(r"\s*bytes=([0-9]{0,18})-([0-9]{0,18})\s*", header or "")
    if not got or got.groups() == ("", ""):
        return 0, size - 1, False
    first, last = got.groups()
    if not first:
        first, last = max(0, size - int(last)), size - 1
    else:
        first, last = int(first), min(int(last), size - 1) if last else size - 1
    return (first, last, True) if first <= last else None


def page(text, name="phone.html", folder=STATIC):
    """*name* with *text* (``dict(lang, words)``) in it, as data the page's script reads."""
    words = json.dumps(text["words"], ensure_ascii=False).replace("<", "\\u003c")
    return (_file(name, folder).decode("utf-8").replace("%LANG%", html.escape(text["lang"], quote=True))
            .replace("%WORDS%", words).encode("utf-8"))


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PAD"
    sys_version = ""
    timeout = 10

    def log_message(self, *args):
        pass

    def parse_request(self):
        if not self.server.note(self.connection, True):
            self.close_connection = True
            return False
        return super().parse_request()

    def handle_one_request(self):
        super().handle_one_request()
        if self.server.leaving:
            self.close_connection = True
        self.server.note(self.connection, False)
        if self.server.leaving:                             # it began to leave in between, and may have missed this one
            self.close_connection = True

    # ---- answers
    def _answer(self, code, body=b"", kind="application/json", extra=(), csp=_CSP):
        self.send_response(code)
        if code != 204:
            self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        for name, value in extra:
            self.send_header(name, value)
        if code >= 400:
            # what the request still carries was not read
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, value, code=200):
        self._answer(code, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def send_error(self, code, message=None, explain=None):  # http.server's own page names the software
        self._answer(code)

    # ---- who may ask
    def _allowed(self):
        home = self.server.home
        if not home.client_ok(self.client_address[0]) or not home.host_ok(self.headers.get("Host")):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin == "http://" + self.headers.get("Host", "")

    def _keyed(self):
        given = (self.headers.get(KEY_HEADER) or "").encode("utf-8", "replace")
        return hmac.compare_digest(given, self.server.hub.key().encode("utf-8"))

    def _body(self):
        """The posted JSON, or None after answering why not."""
        length = self.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,9}", length) or self.headers.get("Transfer-Encoding"):
            self._answer(400)
            return None
        if int(length) > MOST_BODY:
            self._answer(413)
            return None
        raw = self.rfile.read(int(length))
        try:
            doc = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, RecursionError):
            doc = None
        if not isinstance(doc, dict):
            self._answer(400)
            return None
        return doc

    def _photo(self):
        """The posted JPEG, or None after answering why not."""
        length = self.headers.get("Content-Length") or "0"
        if not re.fullmatch(r"[0-9]{1,9}", length) or self.headers.get("Transfer-Encoding"):
            self._answer(400)
        elif self.headers.get("Content-Type") != "image/jpeg":
            self._answer(415)
        elif int(length) > champion_photos.MOST_BYTES:
            self._answer(413)
        else:
            data = self.rfile.read(int(length))
            if len(data) == int(length):
                return data
            self._answer(400)
        return None

    def _refuse(self, code):
        """Turn a post away. Its body is read first: closing with it unread resets the connection, and the sender may
        never see the answer."""
        length = self.headers.get("Content-Length") or "0"
        if re.fullmatch(r"[0-9]{1,9}", length) and int(length) <= MOST_BODY:
            self.rfile.read(int(length))
        return self._answer(code)

    # ---- the routes
    def do_GET(self):                                       # noqa: N802 - http.server's name
        if not self._allowed():
            return self._answer(403)
        url = urlsplit(self.path)
        hub = self.server.hub
        phone, league, live = hub.phone_on(), hub.league_on(), hub.live_on()
        if url.path.startswith(player_names.VOICE_PATH):
            return self._voice(url.path)
        if url.path == player_names.PATH:
            return self._names(url)
        if url.path.startswith(champion_photos.PATH):
            return self._champions(url) if phone or url.path == champion_photos.PATH and (hub.alerts_on() or live) else self._answer(404)
        if url.path == "/" and (phone or league or live):
            return self._answer(302, extra=[("Location", "/p" if phone else "/night" if league else "/tv")])
        if url.path in LIVE_PAGES or url.path.startswith("/live/"):
            return self._live(url) if live else self._answer(404)
        if url.path.startswith("/night"):
            return self._night(url.path) if league else self._answer(404)
        if not phone:
            return self._answer(404)
        if url.path == "/p":
            return self._answer(200, page(hub.page_text()), "text/html; charset=utf-8")
        if url.path == "/p/phone.js":
            return self._answer(200, _file("phone.js"), "text/javascript; charset=utf-8")
        if url.path == "/p/phone.css":
            return self._answer(200, _file("phone.css"), "text/css; charset=utf-8")
        if url.path.startswith("/p/") and url.path[len("/p/"):] in SHARED:
            return self._shared(url.path[len("/p/"):])
        if url.path not in ("/p/state", "/p/players", "/p/trophies", "/p/screen"):
            return self._answer(404)
        if not self._keyed():
            return self._answer(403)
        self.server.phone_seen(self.client_address[0])
        if url.path == "/p/state":
            return self._json(hub.state())
        if url.path == "/p/players":
            return self._json(hub.players_list())
        if url.path == "/p/trophies":
            return self._json(hub.trophies_list())
        return self._frame(parse_qs(url.query))

    do_HEAD = do_GET

    def _shared(self, name):
        return self._answer(200, _file(name, os.path.join(STATIC, "..", "js", "core")), SHARED[name])

    def _night(self, path):
        hub = self.server.hub
        if path == "/night":
            return self._answer(200, page(hub.league_text(), "night.html", NIGHT), "text/html; charset=utf-8")
        if path == "/night/night.js":
            return self._answer(200, _file("night.js", NIGHT), "text/javascript; charset=utf-8")
        if path[len("/night/"):] in SHARED:
            return self._shared(path[len("/night/"):])
        if path == "/night/night.css":
            return self._answer(200, _file("night.css", NIGHT), "text/css; charset=utf-8")
        if path == "/night/state":
            self.server.screen_seen(self.client_address[0])
            return self._json(hub.league_state())
        return self._answer(404)

    def _live(self, url):
        hub, name = self.server.hub, url.path[len("/live/"):]
        if url.path in LIVE_PAGES:
            return self._answer(200, page(hub.live_text(), LIVE_PAGES[url.path], LIVE), "text/html; charset=utf-8",
                                csp=_CSP_CLIPS if url.path == "/topper" else _CSP)
        if name in LIVE_FILES:
            return self._answer(200, _file(name, LIVE), LIVE_FILES[name])
        if name in SHARED:
            return self._shared(name)
        if name.startswith("clip/"):
            return self._clip(name[len("clip/"):])
        trophy = re.fullmatch(r"trophy/([0-9a-f]{12})\.png", name)
        if trophy:
            png = hub.trophy_picture(trophy[1])
            return self._answer(200, png, "image/png") if png else self._answer(404)
        photo = re.fullmatch(r"photo/([0-9a-f]{12})\.jpg", name)
        if photo:
            jpeg = hub.live_photo(photo[1])
            return self._answer(200, jpeg, "image/jpeg") if jpeg else self._answer(404)
        if name not in ("state", "topper"):
            return self._answer(404)
        self.server.screen_seen(self.client_address[0], "live")
        query = parse_qs(url.query)
        after = (query.get("after") or ["0"])[0]
        rev = self.server.news.wait(int(after) if re.fullmatch(r"[0-9]{1,15}", after) else 0, LIVE_WAIT)
        if not hub.live_on():                               # turned off while this one waited
            return self._answer(404)
        self.server.screen_seen(self.client_address[0], "live")
        shown = (hub.live_state(self.server.board.all()) if name == "state"
                 else hub.topper_state((query.get("machine") or [""])[0]))
        return self._json(dict(shown, rev=rev))

    def _clip(self, one):
        """One of the topper's clips. A clip never changes under its id, so a screen keeps what it has."""
        got = self.server.hub.topper_clip(one)
        try:
            f = open(got[0], "rb") if got else None
        except OSError:
            f = None
        if f is None:
            return self._answer(404)
        with f:
            size, tag = os.fstat(f.fileno()).st_size, '"%s"' % one
            asked = self.headers.get("Range") if self.headers.get("If-Range", tag) == tag else None
            part = part_of(asked, size)
            if part is None:
                return self._answer(416, extra=[("Content-Range", "bytes */%d" % size)])
            first, last, some = part
            self.send_response(206 if some else 200)        # 206 for all of it too, when it was asked for as a part: Safari
            for header in (("Content-Type", got[1]), ("Content-Length", str(last - first + 1)), ("Accept-Ranges", "bytes"),
                           ("ETag", tag), ("Cache-Control", "private, max-age=31536000, immutable"),
                           ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer")):
                self.send_header(*header)
            if some:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (first, last, size))
            self.end_headers()
            if self.command == "HEAD":
                return None
            f.seek(first)
            left = last - first + 1
            while left > 0:
                data = f.read(min(65536, left))
                if not data:                                # cut short: the length that was promised can't be kept
                    self.close_connection = True
                    break
                self.wfile.write(data)
                left -= len(data)
        return None

    def _voice(self, path):
        got = re.fullmatch(r"([0-9]{1,10})/([1-4])", path[len(player_names.VOICE_PATH):])
        wav = self.server.hub.voice(int(got.group(1)), int(got.group(2))) if got else b""
        return self._answer(200, wav, "audio/wav") if wav else self._answer(404)

    def _champions(self, url):
        hub = self.server.hub
        if url.path == champion_photos.PATH:
            query = parse_qs(url.query)
            game = _words((query.get("game") or [""])[0])
            if not game:
                return self._answer(400)
            told = hub.champions(self.client_address[0], game, (query.get("scores") or [""])[0])
            return self._answer(200, told, "text/plain; charset=us-ascii")
        got = re.fullmatch(r"/([0-9a-f]{12})/([0-9]{1,4})x([0-9]{1,4})\.([a-z]{3,6})", url.path[len(champion_photos.PATH):])
        one = hub.champion_picture(got.group(1), int(got.group(2)), int(got.group(3)), got.group(4)) if got else b""
        return self._answer(200, one, champion_photos.KINDS[got.group(4)]) if one else self._answer(404)

    def _frame(self, query):
        viewers, view = self.server.viewers, (query.get("view") or [""])[0]
        after = (query.get("after") or ["0"])[0]
        after = int(after) if re.fullmatch(r"[0-9]{1,9}", after) else 0
        if not viewers.touch(view):
            return self._json({"reason": ""}, 410)
        seq, jpeg, reason = self.server.hub.frame(after, FRAME_WAIT)
        if reason is not None:
            viewers.close(view)
            return self._json({"reason": reason}, 410)
        viewers.touch(view)
        if jpeg is None:
            return self._answer(204)
        return self._answer(200, jpeg, "image/jpeg", [("X-Frame", str(seq))])

    def _names(self, url):
        """Who plays next, for a machine between games (PAD-2655): the names and handicaps its game start would be told."""
        game = _words((parse_qs(url.query).get("game") or [""])[0])
        told = self.server.hub.names_for(self.client_address[0], game, self.headers.get(player_names.HEADER) == player_names.PLAIN,
                                         self.headers.get(player_names.LEVELS_HEADER) is not None)
        return self._json(told) if told else self._answer(204)

    def do_POST(self):                                      # noqa: N802
        if not self._allowed():
            return self._answer(403)
        path = urlsplit(self.path).path
        if path == "/scores":
            doc = self._body()
            if doc is None:
                return None
            source, wants = self.client_address[0], self.headers.get(player_names.HEADER)
            levels = self.headers.get(player_names.LEVELS_HEADER) is not None
            told = self.server.hub.names_for(source, _words(doc.get("game")), wants == player_names.PLAIN, levels)
            typed = (told or {}).get("names") or ()
            if wants is None:
                doc = typed_first(doc, typed)
            if not self.server.board.take(source, doc, typed, wants is not None, levels):
                return self._answer(400)
            self.server.hub.score_posted(source, doc)
            self.server.news.tell()
            told = told if wants is not None else None
            if self.headers.get(CHAT_HEADER) and self.server.hub.chat_on():
                told = dict(told or {}, chat=1)             # PAD-2555: this machine may ask /chat for the vote
            return self._json(told) if told else self._answer(204)
        if path == "/chat":
            doc = self._body()
            if doc is None:
                return None
            told = self.server.hub.chat_asked(self.client_address[0], doc) if self.server.hub.chat_on() else {"id": 0, "state": "off"}
            return self._json(told) if told is not None else self._answer(400)
        if path not in ("/p/names", "/p/player", "/p/power", "/p/rules", "/p/press", "/p/photo", "/p/photo/skip", "/p/screen/open", "/p/screen/close") or not self.server.hub.phone_on():
            return self._refuse(404)
        if not self._keyed():
            return self._refuse(403)
        if path == "/p/photo":
            data = self._photo()
            if data is None:
                return None
            self.server.phone_seen(self.client_address[0])
            reason = self.server.hub.photo_taken(self.headers.get(OFFER_HEADER) or "", data,
                                                 unquote(self.headers.get(INITIALS_HEADER) or ""))
            return self._json({"ok": not reason, "reason": reason})
        doc = self._body()
        if doc is None:
            return None
        self.server.phone_seen(self.client_address[0])
        if path == "/p/power":
            one, on = doc.get("id"), doc.get("on")
            if not isinstance(one, str) or not isinstance(on, bool):
                return self._answer(400)
            reason, ask = self.server.hub.power(one, on, doc.get("sure") is True)
            return self._json({"ok": not reason, "reason": reason, "ask": ask})
        if path == "/p/rules":
            one, ident, pin = doc.get("id"), doc.get("set"), doc.get("pin")
            if not isinstance(one, str) or not isinstance(ident, str) or not (pin is None or isinstance(pin, str)):
                return self._answer(400)
            reason, ask, said = self.server.hub.rules(one, ident, doc.get("sure") is True, (pin or "")[:8])
            return self._json({"ok": not reason, "reason": reason, "ask": ask, "said": said})
        if path == "/p/names":
            names = doc.get("names")
            if not isinstance(names, list) or len(names) > player_names.MOST_PLAYERS or not all(
                    isinstance(n, str) for n in names):
                return self._answer(400)
            return self._json({"ok": True, "names": self.server.hub.type_names(names)})
        if path == "/p/player":
            what = [k for k in ("level", "name", "remove") if k in doc]
            if not isinstance(doc.get("id"), str) or len(what) != 1 or type(doc[what[0]]) is not {
                    "level": int, "name": str, "remove": bool}[what[0]] or doc[what[0]] is False:
                return self._answer(400)
            reason = self.server.hub.change_player(doc["id"], what[0], doc[what[0]])
            return self._json({"ok": not reason, "reason": reason})
        if path == "/p/photo/skip":
            self.server.hub.photo_skipped(str(doc.get("offer") or ""))
            return self._json({"ok": True})
        if path == "/p/press":
            name = doc.get("name")
            if not isinstance(name, str) or name not in BUTTONS:
                return self._answer(400)
            reason, asks = self.server.hub.press(name, sure=doc.get("sure") is True)
            return self._json({"ok": not reason, "reason": reason, "ask": asks})
        if path == "/p/screen/open":
            view, reason = self.server.viewers.open()
            return self._json({"ok": bool(view), "view": view, "reason": reason})
        self.server.viewers.close(str(doc.get("view") or ""))
        return self._json({"ok": True})
