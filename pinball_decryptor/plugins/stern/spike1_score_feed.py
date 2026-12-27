"""The score feed on Stern Spike 1 (PAD-2575): each game's final scores sent to the owner's own server.

A Spike 1 machine cannot reach a server: Stern built its kernel without networking, so no network adapter works in it.
Its kernel does know the FT232R USB serial adapter. The game program PAD writes (tools/padvm/s1/s1_scorefeed.h) sends
one line of JSON down it after each game, the same JSON a Spike 2 machine posts, and a relay beside the machine
(resources/score_relay, an ESP32, a Raspberry Pi or a PC) posts it.

The setting is kept in the project where Spike 2's is (:mod:`.score_feed`). The tick alone puts the feed on the card;
the address goes into the relay program, never on the card."""
import os

from . import score_feed as _SF

own, save, live_on, save_live = _SF.own, _SF.save, _SF.live_on, _SF.save_live
url_problem = _SF.url_problem
LIVE_NOTE, LIVE_LABEL, LIVE_TIP, OVERLAY_TIP = _SF.LIVE_NOTE, _SF.LIVE_LABEL, _SF.LIVE_TIP, _SF.OVERLAY_TIP
PLACEHOLDER = _SF.PLACEHOLDER

#: the Network tab shows the relay's button and no "Also during the game" tick
SERIAL = True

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
    ("game_number", "integer", "games sent since the machine was switched on: 1, 2, 3..."),
    ("game_type", "null", "always null on Spike 1"),
    ("challenge", "null", "always null on Spike 1"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many played, 1 to 4"),
    ("scores", "array of integers", "each player's final score, player 1 first (one per player)"),
    ("insider", "array of nulls", "one null per player: Spike 1 has no player logins"),
)
ANSWER = ("Answer with any 2xx status (200 or 204); the body is not read. The relay keeps the last 20 reports and "
          "tries every 10 s until your server takes them. The game never waits for the relay or your server.")


def contract(url=""):
    """The Network tab's API contract, in Spike 2's shape (:func:`.score_feed.contract`), with no live events."""
    import json
    from .. import mode_feed
    out = mode_feed.contract(url, SAMPLE, FIELDS, {}, (), (), "")
    return dict(out, body=json.dumps(SAMPLE, indent=2), answer=ANSWER, live=None)


# ---- the relay program ------------------------------------------------------------------------------------------------
def relay_dir():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "resources", "score_relay")


def save_relay(dest, url=""):
    """Write the relay program into the folder *dest* (made when missing) with *url* as its server; the paths
    written. An address the relay cannot use leaves the example in."""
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
        path = os.path.join(dest, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        out.append(path)
    return out
