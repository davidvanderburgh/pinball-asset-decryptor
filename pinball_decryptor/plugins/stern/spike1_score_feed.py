"""The score feed on Stern Spike 1 (PAD-2575): each game's final scores sent to the owner's own server.

A Spike 1 machine cannot reach a server: Stern built its kernel without networking, so no network adapter works in it.
Its kernel does know the FT232R USB serial adapter. The game program PAD writes (tools/padvm/s1/s1_scorefeed.h) sends
one line of JSON down it after each game, the same JSON a Spike 2 machine posts, and a relay beside the machine
(resources/score_relay, an ESP32, a Raspberry Pi or a PC) posts it. With one more wire the relay sends the server's
answer back during a game: the players' names and their handicaps (PAD-2736, s1_names.h).

The setting is kept in the project where Spike 2's is (:mod:`.score_feed`). The tick alone puts the feed on the card;
the address goes into the relay program, never on the card."""
import os
import re

from . import score_feed as _SF

own, save, live_on, save_live = _SF.own, _SF.save, _SF.live_on, _SF.save_live
url_problem = _SF.url_problem
LIVE_LABEL, OVERLAY_TIP = _SF.LIVE_LABEL, _SF.OVERLAY_TIP
#: PAD-2669. Off by default: the port is then in use all through a game, not only after it
LIVE_TIP = ("Also sends a game's start and end, your own modes' start and end, and the scores every 2 seconds as they change. "
            "The TV page and the topper screen then follow the game live. The players' names and handicaps need it too, and one "
            "more wire from the relay to the machine. Save the relay program again and put it on your "
            "board or computer. Off by default.")
LIVE_NOTE = "Write puts it on the card. Untick it if the machine ever stops during a game."
PLACEHOLDER = _SF.PLACEHOLDER


def initials_on(project):
    """PAD-2645: the "Ask players for their initials" tick."""
    return _SF._tick(project, "initials")


def save_initials(project, on):
    """PAD-2645: tick (or untick) it; returns how it was."""
    return _SF._save_tick(project, "initials", on)


INITIALS_LABEL = "Ask players for their initials"
INITIALS_TIP = ("After each game the display asks \"Send scores?\". On Yes, each player types three initials with the "
                "flipper buttons and Start, and they are sent with their score. On No, nothing is sent. The "
                "game's own high score music plays meanwhile, and a voice says \"Enter your initials\". The operator "
                "menu's feature adjustments get a Yes / No row for it, SCORE FEED INITIALS (Yes by default). No: every "
                "game's scores are sent without asking.")

#: the Network tab shows the relay's button and no "Also during the game" tick
SERIAL = True
#: PAD-2756: its Send scores? and initials pages have sounds and lights of the owner's choosing; SAM's are the game's own
PAGES = True

TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). This machine has no networking, so the "
       "scores leave by a USB serial adapter with an FT232R chip. A small board like an ESP32, or a computer, sits "
       "beside the machine and posts them to your server. The game's own scoring is not touched.")
NOTE = "Write puts the score feed on the card. The relay program posts the scores to this address."
URL_TIP = ("Where the relay posts each game's scores: http://, your server's IP address on your network, its port and "
           "path, like http://192.168.1.50:8080/scores. After a change, save the relay program again and put it on "
           "your board or computer.")
RELAY_TIP = ("Saves the program for the board or computer beside the machine, with your server's address in it. "
             "README.md in the folder has the parts, the wiring and the steps.")
NO_TITLE = "Extract a Spike 1 card first: the feed goes on that game's card."
NO_KISS = "KISS uses the USB serial port for its topper, so the score feed cannot go on it."
NO_EARLY = "The score feed does not work on Transformers The Pin: its game program does not say when a game ends."

RELAY_FILES = ("score_relay.py", "README.md")


def project_title(project):
    """The lower-case name of the card ``project`` was made from (``ghostbusters_le``), or ``""``."""
    if not project:
        return ""
    from ...core import extract_source
    from . import machine_info as MI
    rec = extract_source.read_extract_source(project) or {}
    stock = rec.get("stock")
    sidx = stock.get("sidx") if isinstance(stock, dict) else ""
    got = MI.parse_sidx(sidx) if isinstance(sidx, str) and sidx else None
    if got:
        return got[0]
    name = os.path.basename(str(rec.get("input_name") or rec.get("input_path") or "").replace("\\", "/"))
    stem = os.path.splitext(name)[0].lower()
    return stem.rsplit("-", 1)[0]


def title_refusal(title):
    """Why the feed cannot go on this game, or ``""``. A game the name does not tell is checked by the Write, from
    its program (:func:`.spike1_video_modes.variant`)."""
    if not title:
        return NO_TITLE
    if title.startswith("kiss"):
        return NO_KISS
    if title.startswith("transformers"):
        return NO_EARLY
    return ""


def wanted(project):
    """True when the project's card gets the feed: the tick alone, since the address is the relay's."""
    return own(project)[0]


# ---- what the Network tab shows ---------------------------------------------------------------------------------------
SAMPLE = {"source": "PAD score feed", "game": "Ghostbusters LE/Premium 1.17", "port": "ghostbusters_le 1.17",
          "game_number": 3, "game_type": None, "challenge": None, "time": 1794510083, "players": 2,
          "scores": [123456780, 98765430], "insider": [None, None]}
FIELDS = (
    ("source", "string", 'always "PAD score feed"'),
    ("game", "string", "the game and its code version"),
    ("port", "string", "the card's own short name and version"),
    ("game_number", "integer", "games finished since the machine was switched on: 1, 2, 3..."),
    ("game_type", "null", "always null on Spike 1"),
    ("challenge", "null", "always null on Spike 1"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many played, 1 to 4"),
    ("scores", "array of integers", "each player's final score, player 1 first (one per player)"),
    ("insider", "array of nulls", "one null per player: Spike 1 has no player logins"),
)
ANSWER = ("Answer with any 2xx status (200 or 204). The body of this post is not read. The relay keeps the last 20 reports and "
          "tries every 10 s until your server takes them. The game never waits for the relay or your server.")


#: PAD-2645, with the players asked: the game's own report has their initials, and one report a player goes before it
NAMES = ["JIM", "BEA"]
NAMES_FIELD = ("names", "array of strings", "each player's initials, player 1 first, \"\" for a player who typed none. "
               "Left out when nobody typed any")
PLAYER_SAMPLE = dict(SAMPLE, event="player_score", player=1, score=SAMPLE["scores"][0], initials=NAMES[0])
PLAYER_FIELDS = (
    ("event", "string", 'always "player_score": the game\'s own report has no event'),
    ("player", "integer", "which player, 1 to 4"),
    ("score", "integer", "that player's final score"),
    ("initials", "string", 'up to three letters, digits or spaces, "" when they typed none'),
    ("(the rest)", "", "the same as in the game's own report"),
)
PLAYER_EVENTS = (("player_score", "Each player finished their initials, player 1 first. The game's own report follows the "
                                  "last one."),)


def contract(url="", initials=False, sample=SAMPLE, fields=FIELDS, names_field=NAMES_FIELD,
             player_fields=PLAYER_FIELDS):
    """The Network tab's API contract, in Spike 2's shape (:func:`.score_feed.contract`), with *initials* the
    report of each player beside it (the rest: SAM's own, PAD-2756). The live events are in the tick's own tooltip."""
    import json
    from .. import mode_feed
    game = dict(sample, names=NAMES) if initials else sample
    fields = fields + (names_field,) if initials else fields
    player = dict(PLAYER_SAMPLE, **sample)
    out = mode_feed.contract(url, game, fields, player, player_fields, PLAYER_EVENTS, ANSWER)
    live = dict(out["live"], title="Before it: one post per player") if initials else None
    return dict(out, body=json.dumps(game, indent=2), answer=ANSWER, live=live)


# ---- the relay program ------------------------------------------------------------------------------------------------
def relay_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "resources", "score_relay")


def save_relay(dest, url="", baud=None):
    """Write the relay program into the folder *dest* (made when missing) with *url* as its server; the paths
    written. An address the relay cannot use leaves the example in. *baud*: the machine's serial speed, when it is
    not Spike 1's (SAM, PAD-2756)."""
    import json
    os.makedirs(dest, exist_ok=True)
    out = []
    for name in RELAY_FILES:
        with open(os.path.join(relay_dir(), name), encoding="utf-8", newline="") as f:
            text = f.read()
        if name.endswith(".py") and url and not url_problem(url):
            line = 'URL = "%s"' % PLACEHOLDER
            if text.count(line) != 1:
                raise ValueError("the relay program has no address line")
            text = text.replace(line, "URL = %s" % json.dumps(url.strip()))
        if name.endswith(".py") and baud:
            text, n = re.subn(r"(?m)^BAUD = \d+", "BAUD = %d" % baud, text)
            if n != 1:
                raise ValueError("the relay program has no speed line")
        path = os.path.join(dest, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        out.append(path)
    return out
