"""The score feed on a Spooky game (PAD-2101): each game's final scores, and with "Also during the game" each thing
that happens while it is played, posted to the owner's own server.

sandro (Pinside): "Will the Score Feed features be coming to other platforms? There seems to be some GitHub code for
Spooky games ..."  As on a Jersey Jack game (:mod:`..jjp.score_feed`) it is kept in the title's mode folder
(:func:`.custom_modes.title_dir`) and goes to the machine with the modes: ``mkspkmodes.pad_files`` puts
``scorefeed.cfg`` in the update's ``pad/modes/``, and the title's mode runtime posts (Unity ``PadModes.cs``, Godot
``pad_modes.gd``, P-ROC ``padmodes_proc.py``; :data:`..mode_feed.CFG_NAME` says what the file holds).

The pinHeck titles (Jetsons, Domino's, Rob Zombie) are refused: their game runs on the board's own processor, which
has no network connection."""
from .. import mode_feed as _MF
from ..stern import score_feed as _SF

CFG_NAME = _MF.CFG_NAME
#: the engines whose mode runtime posts the feed (mkspkmodes.engine)
ENGINES = ("unity", "godot", "proc")
NO_TITLE = "Pick a Spooky game's update first: the feed goes on the machine with that game's modes."
NO_PORT = "The score feed does not work on %s: the app has no mode runtime for it."
NO_NET = "The score feed does not work on %s: its game runs on a board with no network connection."
NO_RULES = "The score feed does not work on %s: its custom modes only add points, lights and sounds to the game."

TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). It is one JSON message a game, posted to "
       "the address you give. The game's own scoring is not touched.")
LIVE_TIP = ("While a game is played, the machine also posts each thing that happens to the same address: the game's "
            "start, each ball's start and end, a change of player, the scores (once a second while they change) and "
            "the game's end. Each carries the scores, who is up and their ball, so a stream overlay or a second "
            "screen shows the game live. The machine never waits for your server: what it does not take straight "
            "away is dropped. Off by default.")
LIVE_EVENTS = ("game_start", "ball_start", "player_change", "score", "ball_end", "game_end")


def _mk():
    from . import custom_modes as CM
    return CM


def _version(label, port):
    return port.get("version") or label.rpartition("-")[2]


_F = _MF.ModeFolderFeed(_mk, _version)
cfg_path, _read, load, live_on, wanted = _F.cfg_path, _F.read, _F.load, _F.live_on, _F.wanted
cfg_text, _write, save, save_live = _F.cfg_text, _F.write, _F.save, _F.save_live
online_load, online_save, online_wanted, online_counts = (_F.online_load, _F.online_save, _F.online_wanted,
                                                          _F.online_counts)   # PAD-2137


def title_refusal(label):
    """Why the feed cannot go on *label*'s machine, or ``""``: a Unity, Godot or P-ROC title the app has a port
    report for."""
    if not label:
        return NO_TITLE
    CM = _mk()
    port = CM.load_port(label)
    eng = ((port or {}).get("engine") or "unity") if port else ""
    if eng == "pinheck":
        return NO_NET % CM.display_name(label, port)
    if eng == "padrules":       # Alice's Adventures in Wonderland (PAD-2516)
        # parity: the rules engine only adds points, lamps and sounds, it sends nothing over the network
        return NO_RULES % CM.display_name(label, port)
    if eng not in ENGINES:
        return NO_PORT % CM.display_name(label, port)
    return ""


# ---- what the Network tab shows for a Spooky game -------------------------------------------------------------------
NOTE = ("After each game the machine posts the final scores here. It goes on the machine with this game's modes, in "
        "the next update you build for it.")
LIVE_NOTE = _SF.LIVE_NOTE
LIVE_LABEL = _SF.LIVE_LABEL
PLACEHOLDER = _SF.PLACEHOLDER
OVERLAY_TIP = ("Saves a small server and an overlay page for OBS (a Browser source) or any browser on a second "
               "screen. Run the server on the computer at your server's address: the page shows the live scores, the "
               "player up and the ball. README.md in the folder says how.")
url_problem = _SF.url_problem
save_overlay = _SF.save_overlay

#: the runtimes' report fields, in their order (Stern's, less what a Spooky game does not have)
FIELDS = (
    ("source", "string", 'always "PAD score feed"'),
    ("game", "string", "the game and its version, as the app names it"),
    ("port", "string", "the game's short name and version"),
    ("game_number", "integer", "games sent since the machine was switched on: 1, 2, 3..."),
    ("game_type", "string",
     '"challenge" when holding Start began one of your modes as a game of its own (Ultraman, Halloween), else '
     '"standard"'),
    ("challenge", "string or null", "that game's mode name; null for a standard game"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many played, 1 to 4"),
    ("scores", "array of integers", "each player's final score, player 1 first (one per player)"),
    ("insider", "null", "always null: a Spooky game has no player logins (the field is there so one server reads "
     "every maker's games alike)"),
    ("names", "array of strings", "only when names were typed on the phone page: each player's, player 1 first "
     "(\"\" for one without a name)"),
)
SAMPLE = {"source": "PAD score feed", "game": "Beetlejuice 2026.09.15.11", "port": "beetlejuice 2026.09.15.11",
          "game_number": 3, "game_type": "standard", "challenge": None, "time": 1794510083, "players": 2,
          "scores": [12345670, 9876540], "insider": None,
          "names": ["Ann", "Bob"]}
ANSWER = _SF.ANSWER
LIVE_EVENTS_TEXT = tuple((n, w) for n, w in _SF.LIVE_EVENTS if n in LIVE_EVENTS)
LIVE_FIELDS = tuple(f for f in _SF.LIVE_FIELDS if f[0] not in ("mode", "kind"))
LIVE_FIELDS = tuple((n, t, "what happened: " + ", ".join(LIVE_EVENTS) if n == "event" else w)
                    for n, t, w in LIVE_FIELDS)
LIVE_SAMPLE = {"source": "PAD score feed", "event": "ball_start", "seq": 42, "game": "Beetlejuice 2026.09.15.11",
               "game_number": 3, "ms": 812345, "time": 1794510083, "players": 2, "player": 2, "ball": 1,
               "scores": [1234560, 221050], "names": ["Ann", "Bob"]}
LIVE_ANSWER = ("Live events are posted one at a time, the same way, and never tried again: answer with a 2xx status "
               "within 1.5 s. One not taken is dropped and the next ones wait 5 s, so a slow or absent server never "
               "holds the game; seq shows the gap. A post without \"event\" is the game's report.")


def contract(url=""):
    """The Network tab's API contract for a Spooky game's feed (Stern's shape)."""
    return _MF.contract(url, SAMPLE, FIELDS, LIVE_SAMPLE, LIVE_FIELDS, LIVE_EVENTS_TEXT, LIVE_ANSWER)
