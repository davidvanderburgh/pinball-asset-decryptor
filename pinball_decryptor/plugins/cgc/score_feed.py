"""The score feed on a Chicago Gaming game (PAD-2383): each game's final scores, and with "Also during the game" each
thing that happens while it is played, posted to the owner's own server.

The setting is the project's, kept where Stern's is (:mod:`..stern.score_feed`, the staged sidecar), because it goes
on the machine with the Write.  There :mod:`.remote_access` puts a small library beside the game
(``tools/cgc_emu/cgc_feed.so``) with ``scorefeed.cfg``, has the game's start script load it, and brings the machine's
network up.  The library only looks at the running game's memory: it changes nothing of the game.

The machine sends what Stern's does, field for field, so the same server, the Network tab's API contract and the
sample overlay work for every maker; ``insider`` is always null (a Chicago Gaming game has no player logins)."""
import os

from .. import mode_feed as _MF
from ..stern import score_feed as _SF
from ...core import room_lights as RL
from .games import GAME_DB

LIB = "cgc_feed.so"
#: the port report's short name for each game
SHORT = {"mm_remake": "mm", "afm_remake": "afm", "mb_remake": "mb", "cactus_canyon": "cc", "pulp_fiction": "pf"}
NO_TITLE = "Extract a Chicago Gaming card first: the feed goes on the machine with that game's Write."

TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). It is one JSON message a game, posted to "
       "the address you give. The game's own scoring is not touched. The machine needs a network cable.")
LIVE_TIP = ("While a game is played, the machine also posts each thing that happens to the same address: the game's "
            "start, each ball's start and end, a change of player, the scores (once a second while they change) and "
            "the game's end. Each carries the scores, who is up and their ball, so a stream overlay or a second "
            "screen shows the game live. The machine never waits for your server: what it does not take straight "
            "away is dropped. Off by default.")
NOTE = "After each game the machine posts the final scores here. It goes on the machine with the next Write."
#: the live events a CGC game sends (cgc_feed.c), in Stern's names
LIVE_EVENTS = ("game_start", "ball_start", "player_change", "score", "ball_end", "game_end")

own, save, live_on, save_live = _SF.own, _SF.save, _SF.live_on, _SF.save_live
url_problem, save_overlay = _SF.url_problem, _SF.save_overlay
LIVE_NOTE, LIVE_LABEL, PLACEHOLDER = _SF.LIVE_NOTE, _SF.LIVE_LABEL, _SF.PLACEHOLDER
ANSWER, OVERLAY_TIP = _SF.ANSWER, _SF.OVERLAY_TIP


def project_title(project):
    """The GAME_DB key of the game this extract is, by its data folder, or ``""``."""
    if not project:
        return ""
    return next((key for key, info in GAME_DB.items()
                 if key in SHORT and os.path.isdir(os.path.join(project, info["data_dir"]))), "")


def title_refusal(key):
    """Why the feed can't go on this game, or ``""``."""
    return "" if key in SHORT else NO_TITLE


def is_set(project):
    """True once the project's feed or its room lights were ever touched: only then does a Write look after them."""
    from ...core import staged_changes
    try:
        data = staged_changes.load(project)
        return any(isinstance(data.get(k), dict) for k in (_SF.STAGED_KEY, RL.STAGED_KEY))
    except Exception:                                       # noqa: BLE001 - an unreadable sidecar: never set
        return False


def wanted(project):
    """The address to post to when the feed is on and the address is one a machine can post to, else ``""``."""
    on, url = own(project)
    return url.strip() if on and not url_problem(url) else ""


def cfg_text(project, key):
    """``scorefeed.cfg`` for the machine."""
    from . import room_lights as RLA
    url, lights = wanted(project), RLA.wanted(project)
    lines = (["feed %s" % url] if url else []) + ["title %s" % GAME_DB[key]["display"], "port %s" % SHORT[key]]
    if url and live_on(project):
        lines.append("live")
    if lights:                                          # PAD-2529: with a feed or without one
        lines += RL.cfg_lines(lights, RLA.moments(key))
    return "\n".join(lines) + "\n"


def tools_dir():
    """tools/cgc_emu, from this file (a checkout or the installed app alike)."""
    up = os.path.dirname
    return os.path.join(up(up(up(up(os.path.abspath(__file__))))), "tools", "cgc_emu")


def library():
    """The bytes of the prebuilt library."""
    with open(os.path.join(tools_dir(), LIB), "rb") as f:
        return f.read()



# ---- what the Network tab shows for a CGC game ----------------------------------------------------------------------
#: jjp_feed.c feed_report_json: Stern's fields, less what a CGC game does not have
FIELDS = (
    ("source", "string", 'always "PAD score feed"'),
    ("game", "string", "the game, as the app names it"),
    ("port", "string", "the game's short name: " + ", ".join(SHORT.values())),
    ("game_number", "integer", "games sent since the machine was switched on: 1, 2, 3..."),
    ("game_type", "string", 'always "standard"'),
    ("challenge", "null", "always null: a Chicago Gaming game has no challenge games"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many played, 1 to 4"),
    ("scores", "array of integers", "each player's final score, player 1 first (one per player)"),
    ("insider", "null", "always null: a Chicago Gaming game has no player logins (the field is there so one "
     "server reads every maker's games alike)"),
    ("names", "array of strings", "only when names were typed on the phone page: each player's, player 1 first "
     "(\"\" for one without a name)"),
)
SAMPLE = {"source": "PAD score feed", "game": "Medieval Madness Remake", "port": "mm", "game_number": 3,
          "game_type": "standard", "challenge": None, "time": 1794510083, "players": 2,
          "scores": [12345670, 9876540], "insider": None,
          "names": ["Ann", "Bob"]}
LIVE_EVENTS_TEXT = tuple((n, w) for n, w in _SF.LIVE_EVENTS if n in LIVE_EVENTS)
LIVE_FIELDS = tuple((n, t, "what happened: " + ", ".join(LIVE_EVENTS) if n == "event" else w)
                    for n, t, w in _SF.LIVE_FIELDS if n not in ("mode", "kind"))
LIVE_SAMPLE = {"source": "PAD score feed", "event": "ball_start", "seq": 42, "game": "Medieval Madness Remake",
               "game_number": 3, "ms": 812345, "time": 1794510083, "players": 2, "player": 2, "ball": 1,
               "scores": [1234560, 221050], "names": ["Ann", "Bob"]}
LIVE_ANSWER = ("Live events are posted one at a time, the same way, and never tried again: answer with a 2xx status "
               "within 1.5 s. One not taken is dropped and the next ones wait 5 s, so a slow or absent server never "
               "holds the game; seq shows the gap. A post without \"event\" is the game's report.")


def contract(url=""):
    """The Network tab's API contract for a CGC game's feed (Stern's shape, :func:`..stern.score_feed.contract`)."""
    return _MF.contract(url, SAMPLE, FIELDS, LIVE_SAMPLE, LIVE_FIELDS, LIVE_EVENTS_TEXT, LIVE_ANSWER)
