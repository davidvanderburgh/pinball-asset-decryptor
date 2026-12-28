"""The score feed on a Jersey Jack game (PAD-2101): each game's final scores, and with "Also during the game" each
thing that happens while it is played, posted to the owner's own server.

sandro (Pinside): "Will the Score Feed features be coming to other platforms? ... I'm most interested in JJP
machines!"  Stern's (:mod:`..stern.score_feed`, PAD-1204 / PAD-1575) is kept in the project; a JJP title's custom
modes live in its mode folder (:func:`.custom_modes.title_dir`), and so does this: ``scorefeed.cfg`` there goes to
the machine with them (``mkjjpmodes.folder_files``) on an install ISO or a modes stick, and the mode runtime
(``tools/jjp_emu/jjp_feed.c``) reads it beside the modes.  A folder with only this in it still gets the runtime.

The machine sends what Stern's does, field for field, so the same server, the Network tab's API contract and the
sample overlay work for both; ``insider`` is always null (JJP has no player logins)."""
from .. import mode_feed as _MF
from ..stern import score_feed as _SF

CFG_NAME = _MF.CFG_NAME
#: the game's hook lists the runtime sees a game start and each ball by (a port report's ``hooks``)
HOOKS = ("HookGameStart_", "HookBallStart_")
NO_TITLE = "Pick a Jersey Jack game's card first: the feed goes on the machine with that game's modes."
NO_PORT = "The score feed does not work on %s: the app cannot see when its games end."

#: the tab's text for a JJP game (Stern's names the Insider Connected logins, which JJP does not have)
TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). It is one JSON message a game, posted to "
       "the address you give. The game's own scoring is not touched.")
LIVE_TIP = ("While a game is played, the machine also posts each thing that happens to the same address: the game's "
            "start, each ball's start and end, a change of player, the scores (within a second as they change) and "
            "the game's end. Each carries every score, who is up and their ball, so a stream overlay or a second "
            "screen shows the game live. The machine never waits for your server: what it does not take straight "
            "away is dropped. Off by default.")
INITIALS_LABEL = "Ask players for their initials"          # PAD-2645
INITIALS_TIP = ("After each game the screen asks \"Send scores?\". On Yes, each player enters a name on the game's own "
                "name page, and it is sent with their score. On No, or with no answer in 20 seconds, "
                "the game's scores are not sent. The CUSTOM CODE page of the service menu gets an Off / On row for it, "
                "Score Feed Initials (On by default). Off: every game's scores are sent without asking.")
#: the live events a JJP game sends (jjp_feed.c), in Stern's names
LIVE_EVENTS = ("game_start", "ball_start", "player_change", "score", "ball_end", "game_end")


def _mk():
    from . import custom_modes as CM
    return CM


def _version(label, port):
    return _mk().version_of(label)


_F = _MF.ModeFolderFeed(_mk, _version)
cfg_path, _read, load, live_on, wanted = _F.cfg_path, _F.read, _F.load, _F.live_on, _F.wanted
cfg_text, _write, save, save_live = _F.cfg_text, _F.write, _F.save, _F.save_live
initials_on, save_initials = _F.initials_on, _F.save_initials          # PAD-2645
online_load, online_save, online_wanted, online_counts = (_F.online_load, _F.online_save, _F.online_wanted,
                                                          _F.online_counts)   # PAD-2137


def title_refusal(label):
    """Why the feed cannot go on *label*'s machine, or ``""``: the app has its port report, and the game has the
    hook lists a game's start and its balls are seen by (every JJP title but Avatar and the newer engine's Harry
    Potter and Sonic)."""
    if not label:
        return NO_TITLE
    CM = _mk()
    port = CM.load_port(label)
    hooks = (port or {}).get("hooks") or {}
    if not port or not all(hooks.get(h) for h in HOOKS):
        return NO_PORT % CM.display_name(label, port)
    return ""


# ---- what the Network tab shows for a JJP game ----------------------------------------------------------------------
NOTE = ("After each game the machine posts the final scores here. It goes on the machine with this game's modes: "
        "the next install or modes stick you make, or Send to machine.")
LIVE_NOTE = _SF.LIVE_NOTE
LIVE_LABEL = _SF.LIVE_LABEL
PLACEHOLDER = _SF.PLACEHOLDER
OVERLAY_TIP = ("Saves a small server and an overlay page for OBS (a Browser source) or any browser on a second "
               "screen. Run the server on the computer at your server's address: the page shows the live scores, the "
               "player up and the ball. README.md in the folder says how.")
url_problem = _SF.url_problem
save_overlay = _SF.save_overlay

#: jjp_feed.c feed_report_json's fields, in its order (Stern's, less what a JJP game does not have)
FIELDS = (
    ("source", "string", 'always "PAD score feed"'),
    ("game", "string", "the game and its version, as the app names it"),
    ("port", "string", "the game's short name and version"),
    ("game_number", "integer", "games sent since the machine was switched on: 1, 2, 3..."),
    ("game_type", "string or null",
     '"challenge" when the start menu started one of your modes as a game of its own, else "standard"'),
    ("challenge", "string or null", "that game's name as your mode gives it; null for a standard game"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many played, 1 to 4"),
    ("scores", "array of integers", "each player's final score, player 1 first (one per player)"),
    ("insider", "null", "always null: a Jersey Jack game has no player logins (the field is there so one server "
     "reads Stern and Jersey Jack games alike)"),
    ("names", "array of strings", "only when names were typed on the phone page: each player's, player 1 first "
     "(\"\" for one without a name)"),
)
SAMPLE = {"source": "PAD score feed", "game": "The Godfather 02.03", "port": "Godfather 02.03", "game_number": 3,
          "game_type": "standard", "challenge": None, "time": 1794510083, "players": 2,
          "scores": [123456780, 98765430], "insider": None,
          "names": ["Ann", "Bob"]}
ANSWER = _SF.ANSWER
LIVE_EVENTS_TEXT = tuple((n, w) for n, w in _SF.LIVE_EVENTS if n in LIVE_EVENTS)
LIVE_FIELDS = tuple(f for f in _SF.LIVE_FIELDS if f[0] not in ("mode", "kind"))
LIVE_FIELDS = tuple((n, t, "what happened: " + ", ".join(LIVE_EVENTS) if n == "event" else w)
                    for n, t, w in LIVE_FIELDS)
LIVE_SAMPLE = {"source": "PAD score feed", "event": "ball_start", "seq": 42, "game": "The Godfather 02.03",
               "game_number": 3, "ms": 812345, "time": 1794510083, "players": 2, "player": 2, "ball": 1,
               "scores": [12345670, 2210500], "names": ["Ann", "Bob"]}
LIVE_ANSWER = ("Live events are posted one at a time, the same way, and never tried again: answer with a 2xx status "
               "within 1.5 s. One not taken is dropped and the next ones wait 5 s, so a slow or absent server never "
               "holds the game; seq shows the gap. A post without \"event\" is the game's report.")


#: PAD-2645, with the players asked: one report a player goes before the game's own, which has their initials
NAMES_FIELD = ("names", "array of strings", "each player's initials, player 1 first, \"\" for a player who typed none. "
               "Left out when nobody typed any")
PLAYER_SAMPLE = dict(SAMPLE, event="player_score", player=1, score=SAMPLE["scores"][0], initials="JIM")
PLAYER_SAMPLE.pop("names")
PLAYER_FIELDS = (
    ("event", "string", 'always "player_score": the game\'s own report has no event'),
    ("player", "integer", "which player, 1 to 4"),
    ("score", "integer", "that player's final score"),
    ("initials", "string", 'the name they entered on the game\'s own name page, 11 characters at most; "" when '
     "they typed none"),
    ("(the rest)", "", "the same as in the game's own report"),
)
PLAYER_EVENTS = (("player_score", "The game is over and the players said Yes: one per player, player 1 first. The game's own report follows the "
                                  "last one."),)


def contract(url="", initials=False):
    """The Network tab's API contract for a JJP game's feed (Stern's shape, :func:`..stern.score_feed.contract`); with
    *initials* the report of each player beside it (``players``)."""
    if not initials:
        return _MF.contract(url, SAMPLE, FIELDS, LIVE_SAMPLE, LIVE_FIELDS, LIVE_EVENTS_TEXT, LIVE_ANSWER)
    game = dict(SAMPLE, names=["JIM", "BEA"])
    fields = tuple(NAMES_FIELD if f[0] == "names" else f for f in FIELDS)
    each = _MF.contract(url, game, fields, PLAYER_SAMPLE, PLAYER_FIELDS, PLAYER_EVENTS, ANSWER)["live"]
    return dict(_MF.contract(url, game, fields, LIVE_SAMPLE, LIVE_FIELDS, LIVE_EVENTS_TEXT, LIVE_ANSWER),
                players=dict(each, title="Before it: one post per player"))
