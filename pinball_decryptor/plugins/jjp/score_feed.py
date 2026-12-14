"""The score feed on a Jersey Jack game (PAD-2101): each game's final scores, and with "Also during the game" each
thing that happens while it is played, posted to the owner's own server.

sandro (Pinside): "Will the Score Feed features be coming to other platforms? ... I'm most interested in JJP
machines!"  Stern's (:mod:`..stern.score_feed`, PAD-1204 / PAD-1575) is kept in the project; a JJP title's custom
modes live in its mode folder (:func:`.custom_modes.title_dir`), and so does this: ``scorefeed.cfg`` there goes to
the machine with them (``mkjjpmodes.folder_files``) on an install ISO or a modes stick, and the mode runtime
(``tools/jjp_emu/jjp_feed.c``) reads it beside the modes.  A folder with only this in it still gets the runtime.

The machine sends what Stern's does, field for field, so the same server, the Network tab's API contract and the
sample overlay work for both; ``insider`` is always null (JJP has no player logins)."""
import os
import re

from ..stern import score_feed as _SF

CFG_NAME = "scorefeed.cfg"
#: the game's hook lists the runtime sees a game start and each ball by (a port report's ``hooks``)
HOOKS = ("HookGameStart_", "HookBallStart_")
NO_TITLE = "Pick a Jersey Jack game's card first: the feed goes on the machine with that game's modes."
NO_PORT = "The score feed does not work on %s: the app cannot see when its games end."

#: the tab's text for a JJP game (Stern's names the Insider Connected logins, which JJP does not have)
TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). It is one JSON message a game, posted to "
       "the address you give. The game's own scoring is not touched.")
LIVE_TIP = ("While a game is played, the machine also posts each thing that happens to the same address: the game's "
            "start, each ball's start and end, a change of player, the scores (once a second while they change) and "
            "the game's end. Each carries every score, who is up and their ball, so a stream overlay or a second "
            "screen shows the game live. The machine never waits for your server: what it does not take straight "
            "away is dropped. Off by default.")
#: the live events a JJP game sends (jjp_feed.c), in Stern's names
LIVE_EVENTS = ("game_start", "ball_start", "player_change", "score", "ball_end", "game_end")


def _mk():
    from . import custom_modes as CM
    return CM


def cfg_path(label):
    """Where *label*'s ``scorefeed.cfg`` is kept (its mode folder; not made by asking)."""
    return os.path.join(_mk().modes_root(), label, CFG_NAME)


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


def _read(label):
    """``{"on", "url", "live"}`` from the file; off with no address when there is none."""
    out = {"on": False, "url": "", "live": False}
    try:
        with open(cfg_path(label), encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f]
    except OSError:
        return out
    out["on"] = "off" not in lines
    for ln in lines:
        if ln.startswith("feed "):
            out["url"] = ln[5:].strip()
        elif ln == "live":
            out["live"] = True
    return out


def load(label):
    """``(on, url)`` of *label*'s feed."""
    if not label:
        return False, ""
    r = _read(label)
    return r["on"], r["url"]


def live_on(label):
    """The "Also during the game" tick (kept while the feed itself is off)."""
    return bool(label) and _read(label)["live"]


def wanted(label):
    """The address when the feed is on and the machine can post to it, else ``""``."""
    on, url = load(label)
    return url if on and not _SF.url_problem(url) else ""


def cfg_text(label, on, url, live):
    """``scorefeed.cfg``: the address, the game's name and port for the reports, ``live``, ``off`` when unticked."""
    CM = _mk()
    port = CM.load_port(label) or {}
    title = " ".join(CM.display_name(label, port).split())[:63]
    game, ver = port.get("game") or label, CM.version_of(label)
    return ("# PAD-2101: each game's final scores, posted to the owner's own server (the Network tab's Score feed)\n"
            + ("feed %s\n" % url if url else "") + "title %s\n" % title
            + "port %s\n" % (" ".join((game, ver)).strip())[:63]
            + ("live\n" if live else "") + ("" if on else "off\n"))


def _write(label, on, url, live):
    path = cfg_path(label)
    if not on and not url and not live:
        if os.path.isfile(path):
            os.remove(path)
        return
    _mk().title_dir(label)                         # the folder, seeded as the Modes tab seeds it
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(cfg_text(label, on, url, live))


def save(label, on, url=None):
    """Tick (or untick) it; *url* None keeps the address there was. Returns ``(on, url)`` as it was. The address and
    the live tick are kept when it goes off, so ticking it again needs no retyping."""
    r = _read(label)
    new_url = r["url"] if url is None else (url or "").strip()
    _write(label, bool(on), new_url, r["live"])
    return r["on"], r["url"]


def save_live(label, on):
    """Tick (or untick) "Also during the game"; returns how it was."""
    r = _read(label)
    _write(label, r["on"], r["url"], bool(on))
    return r["live"]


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
)
SAMPLE = {"source": "PAD score feed", "game": "The Godfather 02.03", "port": "Godfather 02.03", "game_number": 3,
          "game_type": "standard", "challenge": None, "time": 1794510083, "players": 2,
          "scores": [123456780, 98765430], "insider": None}
ANSWER = _SF.ANSWER
LIVE_EVENTS_TEXT = tuple((n, w) for n, w in _SF.LIVE_EVENTS if n in LIVE_EVENTS)
LIVE_FIELDS = tuple(f for f in _SF.LIVE_FIELDS if f[0] not in ("mode", "kind"))
LIVE_FIELDS = tuple((n, t, "what happened: " + ", ".join(LIVE_EVENTS) if n == "event" else w)
                    for n, t, w in LIVE_FIELDS)
LIVE_SAMPLE = {"source": "PAD score feed", "event": "ball_start", "seq": 42, "game": "The Godfather 02.03",
               "game_number": 3, "ms": 812345, "time": 1794510083, "players": 2, "player": 2, "ball": 1,
               "scores": [12345670, 2210500]}
LIVE_ANSWER = ("Live events are posted one at a time, the same way, and never tried again: answer with a 2xx status "
               "within 1.5 s. One not taken is dropped and the next ones wait 5 s, so a slow or absent server never "
               "holds the game; seq shows the gap. A post without \"event\" is the game's report.")


def contract(url=""):
    """The Network tab's API contract for a JJP game's feed (Stern's shape, :func:`..stern.score_feed.contract`)."""
    import json
    good = url and not url_problem(url)
    req = _SF.sample_request(url.strip() if good else PLACEHOLDER)
    head, _sep, _body = req.partition("\n\n")
    body = json.dumps(SAMPLE, separators=(",", ":"))
    head = re.sub(r"Content-Length: \d+", "Content-Length: %d" % len(body), head)
    return {"request": head + "\n\n" + body, "body": json.dumps(SAMPLE, indent=2),
            "fields": [{"name": n, "type": t, "what": w} for n, t, w in FIELDS], "answer": ANSWER,
            "live": {"body": json.dumps(LIVE_SAMPLE, indent=2),
                     "fields": [{"name": n, "type": t, "what": w} for n, t, w in LIVE_FIELDS],
                     "events": [{"name": n, "what": w} for n, w in LIVE_EVENTS_TEXT], "answer": LIVE_ANSWER}}
