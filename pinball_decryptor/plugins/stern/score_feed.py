"""The score feed: each game's final scores posted to the owner's own server (PAD-1204; sdk/MODE_SDK.md "The score
feed", pad_mode_runtime.c "the score feed").

C0untDeM0net (Pinside): "a high score display external from the games running on a TV ... capture the end game scores
and user info if logged in, then push them to an external server separate from IC". The mode runtime does it on the
machine: at the end of each game it posts one JSON object, the players' final scores and the Insider Connected login
of each player who was logged in, to the address the owner gives (plain HTTP to an IPv4 address on their network).

The Play options tab's Score feed (the project sidecar's ``score_feed: {"on": true, "url": "http://..."}``) puts
``scorefeed.cfg`` beside the runtime, so a card with no modes of its own carries it too. It changes no score: a card
with nothing else on it stays on Insider Connected."""
import os
import re

#: the project sidecar's key: ``{"on": true, "url": "http://192.168.1.50:8080/scores"}``
STAGED_KEY = "score_feed"
#: the runtime's file beside it on the card
CFG_NAME = "scorefeed.cfg"
#: what the runtime needs of the port (pad_mode_runtime.c feed_arm)
PORT_SITES = ("tick", "hook_dispatch")
PORT_EVENTS = ("game_start", "ball_start")
#: the runtime's limits (FEED_HOST_MAX, FEED_PATH_MAX less their NUL)
HOST_MAX, PATH_MAX = 95, 159

LABEL = "Score feed"
NO_TITLE = "The app cannot tell which game this project is for."
NO_PORT = "The app does not know %s well enough to see when its games end."
#: what the card does, for the tab and the log (%s: the address)
HOW = ("at the end of each game the players' final scores, and the Insider Connected login of each player who was "
       "logged in, are posted to %s")
#: the Modes tab's line under the tick
NOTE = "After each game the machine posts the final scores here."
#: the box's hint
PLACEHOLDER = "http://192.168.1.50:8080/scores"

_IPV4 = re.compile(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")


class ScoreFeedError(ValueError):
    """An address the machine cannot post to."""


def url_problem(url):
    """Why the machine cannot post to *url*, or ``""``: an ``http://`` address with an IPv4 host (the machine looks
    no names up: that would hold the game up), an optional port and path."""
    url = (url or "").strip()
    if not url:
        return "Type the address of your server, like %s." % PLACEHOLDER
    low = url.lower()
    if low.startswith("https://"):
        return ("The machine posts plain http://, not https://: give your server's http:// address on your own "
                "network.")
    if not low.startswith("http://"):
        return "The address starts with http://, like %s." % PLACEHOLDER
    rest = url[7:]
    m = re.match(r"^([^/:?]*)(?::([^/?]*))?([/?].*)?$", rest)
    if not m or not m.group(1):
        return "The address has no server in it, like %s." % PLACEHOLDER
    host, port, path = m.group(1), m.group(2), m.group(3) or "/"
    ip = _IPV4.match(host)
    if not ip or any(int(x) > 255 for x in ip.groups()):
        return ("Give the server as its IP address (like 192.168.1.50), not a name: the machine does not look names "
                "up.")
    if host in ("0.0.0.0", "255.255.255.255"):
        return "%s is not a server's address." % host
    if host.startswith("127."):
        return ("%s is the machine itself: give the IP address of the computer that runs your server." % host)
    if port is not None and (not port.isdigit() or not 0 < int(port) < 65536):
        return "The port after the colon is a number from 1 to 65535."
    if len(host) > HOST_MAX or len(path) > PATH_MAX:
        return "The address is too long for the machine (up to %d characters after the server)." % PATH_MAX
    if any(c.isspace() for c in path) or any(ord(c) < 0x20 or ord(c) > 0x7e for c in path):
        return "The address has a space or a character the machine cannot send in it."
    return ""


def load(project):
    """``(on, url)`` from the project's sidecar. PAD-1479: with online co-op on (:mod:`.online_coop`) the feed is on
    and posts to the campaign's server."""
    if not project:
        return False, ""
    from . import online_coop as OC
    oc = OC.load(project)
    if oc["on"] and oc["url"].strip():
        return True, oc["url"].strip()
    return own(project)


def own(project):
    """``(on, url)`` of the project's own score feed (the Network tab's Score feed), online co-op left out."""
    if not project:
        return False, ""
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: off
        return False, ""
    if not isinstance(raw, dict):
        return False, ""
    url = raw.get("url") if isinstance(raw.get("url"), str) else ""
    return bool(raw.get("on")), url


def save(project, on, url=None):
    """Ask (or stop asking) for it; *url* None keeps the address there was. Returns ``(on, url)`` as it was. The
    address is kept when the tick goes off, so ticking it again needs no retyping."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    was = (bool(raw.get("on")), raw.get("url") if isinstance(raw.get("url"), str) else "")
    new_url = was[1] if url is None else (url or "").strip()
    if on or new_url or raw.get("sounds") or raw.get("lights"):     # PAD-2695, PAD-2700: the initials page's picks stay too
        data[STAGED_KEY] = dict(raw, on=bool(on), url=new_url)     # PAD-1575: keeps the live tick
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)
    return was


def live_on(project):
    """PAD-1575: the "Also during the game" tick of the project's own score feed."""
    return _tick(project, "live")


def save_live(project, on):
    """PAD-1575: tick (or untick) "Also during the game"; returns how it was. Kept beside the address, so it stays
    ticked while the feed itself is off."""
    return _save_tick(project, "live", on)


def _tick(project, key):
    if not project:
        return False
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: off
        return False
    return isinstance(raw, dict) and bool(raw.get(key))


def _save_tick(project, key, on):
    from ...core import staged_changes
    data = staged_changes.load(project)
    raw = data.get(STAGED_KEY) if isinstance(data.get(STAGED_KEY), dict) else {}
    was = bool(raw.get(key))
    raw = dict(raw, **{key: bool(on)})
    raw.setdefault("on", False)
    raw.setdefault("url", "")
    data[STAGED_KEY] = raw
    staged_changes.save(project, data)
    return was


def live_wanted(project):
    """PAD-1575: True when the card posts the live events too: the project's own feed is on and is what the card
    posts to, with "Also during the game" ticked (online co-op's campaign server gets the reports alone)."""
    on, url = own(project)
    return bool(on and live_on(project) and url.strip() and wanted(project) == url.strip())


def wanted(project):
    """The address when the project asks for the feed and it is one the machine can post to, else ``""``."""
    on, url = load(project)
    return url.strip() if on and not url_problem(url) else ""


def port_ok(port):
    """1 when a parsed port names what the runtime watches a game's end by."""
    if not port:
        return False
    events = {e[0] for e in port.get("event", ()) if len(e) > 1 and e[1] == "bus"}
    return all(s in port.get("site", {}) for s in PORT_SITES) and all(e in events for e in PORT_EVENTS) \
        and ("scores" in port.get("data", {}) or "scores32" in port.get("data", {}))


def title_refusal(prof):
    """Why ``prof``'s game cannot carry the feed, or ``""``."""
    if prof is None:
        return NO_TITLE
    from . import mode_project as MP
    try:
        port = MP.read_port(MP.port_path(prof))
    except (OSError, MP.ModeProjectError):
        return NO_PORT % prof.label
    return "" if port_ok(port) else NO_PORT % prof.label


def project_title(project, probe=False):
    """The profile of the card ``project`` was made from, or None."""
    from .clip_variants import project_title as _pt
    return _pt(project, probe=probe)


def derive_title(project, say=None):
    """PAD-2185: the profile of the build ``project``'s card is, with a port worked out for it now when the app has
    none (:func:`.port_derive.ensure_port`, as the Modes tab's read of the card does: a build new from Stern, like
    Godzilla 1.17 before it shipped one). ``say(label)`` is called before the work starts. None when the card names
    no build, is not on this computer, or no port could be worked out. Minutes the first time: never on the UI loop."""
    from . import mode_project as MP
    try:
        card = MP.project_card(project)
    except (OSError, ValueError):
        return None
    if card is None or not card.game_dir or not card.image or not os.path.isfile(card.image):
        return None
    if say is not None:
        say(MP.title_label(card.game_dir, card.version))
    from . import port_derive, title_reader
    try:
        game, version, elf = title_reader.game_program(card.image)
        pr = port_derive.ensure_port(elf, game, version)
        return MP.remember_profile(MP.profile_from_port(pr.path)) if pr.path else None
    except Exception:                                   # noqa: BLE001 - "no port": the feed is left out, as before
        return None


def users_line(game_elf):
    """``users <manager> <A> <B>``: where the game keeps its players' Insider logins (coop_play.insider_users), or
    ``""`` when the finder does not see them in this program (the reports then name no logins)."""
    from . import coop_play as CP
    try:
        u = CP.insider_users(game_elf) if game_elf else None
    except Exception:                                   # noqa: BLE001 - a build the finder cannot read
        u = None
    return "users 0x%08x 0x%x 0x%x" % u if u else ""


def initials_line(game_elf):
    """PAD-2827: ``initials <offset>``: where a logged-in player's record holds their Insider initials
    (coop_play.insider_initials), or ``""`` (the reports then carry their account id alone)."""
    from . import coop_play as CP
    try:
        off = CP.insider_initials(game_elf) if game_elf else None
    except Exception:                                   # noqa: BLE001 - a build the finder cannot read
        off = None
    return "initials 0x%x" % off if off else ""


#: PAD-1344: the start menu's game types (CHOOSE YOUR MODE OF PLAY), each the game flag its entry sets, the strongest
#: first: a game with two set is reported as the first (the runtime's game_type). Every Spike 2 build names its own
#: subset (Jaws LE 1.02: TOURNAMENT 16, COMPETITION 17, CHALLENGE 18, COOP 19, TEAM_2P 22, TEAM_3P 23).
GAME_TYPES = (
    ("challenge", ("FG_PLAYER_CHALLENGE_MODE_ACTIVE",)),
    ("competition", ("FG_PLAYER_COMPETITION_MODE_ACTIVE",)),
    ("tournament", ("FG_PLAYER_TOURNAMENT_MODE_ON_START_ACTIVE", "FG_PLAYER_TOURNAMENT_MODE_ACTIVE")),
    ("head_to_head", ("FG_PLAYER_HEAD_TO_HEAD_ACTIVE",)),
    ("team", ("FG_PLAYER_TEAM_2P_ACTIVE", "FG_PLAYER_TEAM_3P_ACTIVE", "FG_PLAYER_TEAM_MODE_ACTIVE")),
    ("cooperation", ("FG_PLAYER_COOP_MODE_ACTIVE",)),
)
#: the runtime's FEED_TYPES: the most type lines it reads
MAX_TYPES = 8


def _wide(game_elf):
    """Whether *game_elf* is a 64-bit (Spike 3) program."""
    return bytes(game_elf[:5]) == b"\x7fELF\x02" if game_elf else False


def _flag_names(game_elf):
    """The FG_ name table of a game program, 32-bit or (PAD-2531) 64-bit."""
    if _wide(game_elf):
        from . import stock_scan64, stock_scan_c
        prog = stock_scan64.Program64(bytes(game_elf))
        prog._ensure()
        return list(stock_scan_c.name_array(prog, b"FG_") or [])
    from . import portchallenge as PC
    return list(PC.flag_names(PC.Elf(game_elf)))


def type_lines(game_elf):
    """PAD-1344: ``type <flag> <name>`` lines, one per game-type flag the card's game program names (the FG_ name
    table's index), the strongest first; ``[]`` when it names none or cannot be read (the reports' game_type then
    rests on the port's challenge flag alone, or is null)."""
    try:
        names = _flag_names(game_elf) if game_elf else []
    except Exception:                                   # noqa: BLE001 - a build the reader cannot read
        names = []
    out = []
    for kind, flags in GAME_TYPES:
        out += ["type %d %s" % (names.index(f), kind) for f in flags if f in names and names.index(f) > 0]
    return out[:MAX_TYPES]


def cfg_text(url, title, game_elf, only, live=False, player=0):
    """``scorefeed.cfg``: the address, the game's name for the reports, the logins' tables when *game_elf* shows them;
    *only* when the card carries no modes (the runtime then arms this and nothing else); *live* (PAD-1575) when the
    events while a game is played are posted too (*player*: :func:`port_player`'s, for a Spike 3 program). No *url*: the game's lines alone, for a card whose modes post to
    their boards and nothing else (PAD-2293)."""
    why = url_problem(url) if url else ""
    if why:
        raise ScoreFeedError(why)
    title = " ".join((title or "").split())[:63]
    users, types = users_line(game_elf), type_lines(game_elf)
    if users:
        users = "\n".join(filter(None, (users, initials_line(game_elf))))      # PAD-2827
    players = players_line(game_elf, player) if live else ""                 # PAD-1575
    return ("# PAD-1204: each game's final scores, posted to the owner's own server\n"
            + ("feed %s\n" % url.strip() if url else "") + ("title %s\n" % title if title else "") + (users + "\n" if users else "")
            + "".join(t + "\n" for t in types) + ("live\n" if live else "") + (players + "\n" if players else "")
            + ("only\n" if only else ""))


#: PAD-1204 (David: "I'd like to see the sample API contract for the scores API"): what the machine sends and what it
#: expects back, as the Play options tab shows it. The fields are pad_mode_runtime.c feed_json's, in its order.
TIMED_TYPE = ', or "timed" for a Timed game'
FIELDS = (
    ("source", "string", 'always "PAD score feed"'),
    ("game", "string", "the game and its version, as the app names the card"),
    ("port", "string", "the same in the app's short form (game key and version)"),
    ("game_number", "integer", "games sent since the machine was switched on: 1, 2, 3..."),
    ("game_type", "string or null",
     'what the start menu (CHOOSE YOUR MODE OF PLAY) made the game: "standard", "challenge", "competition", '
     '"tournament", "head_to_head", "team" or "cooperation" (each game offers its own few)' + TIMED_TYPE + "; null when the machine cannot tell"),
    ("minutes", "integer", "only for a Timed game: the minutes of play each player had"),
    ("challenge", "string or null",
     'the challenge played, as the game names it (e.g. "The Shark Is Broken"); null when it is not a challenge game '
     "or its name is not known"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many played, 1 to 4"),
    ("scores", "array of integers", "each player's final score, player 1 first (one per player)"),
    ("insider", "array of strings or null",
     "each player's Insider Connected account id (8-4-4-4-12 hex, the same every game); null for a player who was "
     "not logged in"),
    ("names", "array of strings", "each player's name, player 1 first: the one typed on the phone page, else a "
     "logged-in player's Insider Connected initials (\"\" for one with neither). Left out when nobody has one"),
    # PAD-1479: online co-op - only when the card plays in a campaign (the Network tab's Online co-op)
    ("campaign", "string", "online co-op only: the campaign the machine plays in"),
    ("team", "string", "online co-op only: the machine's team in it (\"\" when the campaign has none)"),
    ("machine", "string", "online co-op only: the machine's own name, as its owner gave it"),
    ("key", "string", "online co-op only: the campaign's join key, as its owner gave it (\"\" when none)"),
    ("counts", "object",
     "online co-op (or a mode that counts): the game's online counts, each a name your modes add to and its "
     "number, e.g. {\"pokemon_rescued\": 3}; {} when none"),
)
#: a game's report as the machine sends it (two players, player 1 logged in)
SAMPLE = {"source": "PAD score feed", "game": "Godzilla Premium/LE 1.16", "port": "godzilla_le 1.16",
          "game_number": 3, "game_type": "timed", "minutes": 5, "challenge": None, "time": 1794510083, "players": 2, "scores": [123456780, 98765430],
          "insider": ["3f2a9c1e-5b7d-4e20-8a61-0c9d2b4f7e13", None],
          "names": ["DAV", "Bob"],
          "campaign": "Kaiju War", "team": "Team Godzilla", "machine": "Dave's basement", "key": "monster-island",
          "counts": {"cities_saved": 2}}
#: what the server answers, and what the machine does when it does not
ANSWER = ("Answer with any 2xx status (200 or 204); the body is not read. Anything else, no answer within 5 s, or a "
          "refused connection counts as not taken: the machine tries again 10 s later, 3 tries in all, then lets that "
          "game go. The game never waits for your server.")


def sample_request(url=PLACEHOLDER, sample=None):
    """The request the machine sends to *url* for :data:`SAMPLE`, as text (HTTP/1.0, one line of JSON)."""
    import json
    m = re.match(r"^http://([^/:?]+)(?::(\d+))?([/?].*)?$", (url or "").strip()) or \
        re.match(r"^http://([^/:?]+)(?::(\d+))?([/?].*)?$", PLACEHOLDER)
    host, port, path = m.group(1), m.group(2), m.group(3) or "/"
    if not path.startswith("/"):
        path = "/" + path
    body = json.dumps(sample or SAMPLE, separators=(",", ":"))
    return ("POST %s HTTP/1.0\nHost: %s\nUser-Agent: PAD-score-feed\nContent-Type: application/json\n"
            "Content-Length: %d\nConnection: close\n\n%s"
            % (path, host + (":" + port if port and port != "80" else ""), len(body), body))


#: :func:`contract` takes the manufacturer, as not every Stern platform sends every field (PAD-2806)
BY_PLATFORM = True


def never_sent(mfr):
    """The fields and live events that a machine of *mfr*'s current platform never sends, as the feature they tell about
    is not on it (PAD-2806). None for *mfr*: the whole contract, so nothing is left out."""
    from . import duel, timed_game
    out = set()
    if mfr is not None and not duel.offered(mfr):
        out.add("duel")
    if mfr is not None and not timed_game.offered(mfr):
        out.update(("minutes", "game_type timed"))
    return out


def _rows(fields, gone, live=False):
    """*fields* as the contract shows them, without what is in *gone*."""
    out = []
    for n, t, w in fields:
        if "game_type timed" in gone and n == "game_type":
            if live:                                        # a live event has it in a Timed game only
                continue
            w = w.replace(TIMED_TYPE, "")
        if live and n == "event":
            w = "what happened: " + ", ".join(e for e, _ in LIVE_EVENTS if e not in gone)
        if n not in gone:
            out.append({"name": n, "type": t, "what": w})
    return out


def contract(url="", mfr=None):
    """The Play options tab's API contract for the score feed, for *url* (or the example address), with what *mfr*'s
    current platform sends (None: everything a Stern machine can send)."""
    import json
    good = url and not url_problem(url)
    gone = never_sent(mfr)
    sample = dict(SAMPLE)
    if "game_type timed" in gone:
        sample.pop("minutes")
        sample["game_type"] = "standard"
    request = sample_request(url.strip() if good else PLACEHOLDER, sample)
    return {"request": request, "body": json.dumps(sample, indent=2),
            "fields": _rows(FIELDS, gone),
            "answer": ANSWER, "live": live_contract(mfr)}


# ---- PAD-1575: the score feed DURING a game ----------------------------------------------------------------------
#: the tick beside the Score feed's own, and what it does (the Network tab)
LIVE_LABEL = "Also during the game"
LIVE_TIP = ("While a game is played, the machine also posts each thing that happens to the same address: the game's "
            "start, each ball's start and end, a change of player, the scores (within a second as they change), the "
            "start and end of multiballs, bonus and modes, a tilt and the game's end. Each carries every score, who is "
            "up and their ball, so a stream overlay or a second screen shows the game live. The machine never waits "
            "for your server: what it does not take straight away is dropped. Off to start with.")
LIVE_NOTE = "While a game is played the machine also posts each of its events here, live."
#: the runtime's event names (pad_mode_runtime.c live_tick / live_game_end), in the order a game sends them
LIVE_EVENTS = (
    ("game_start", "a game started (players is 1; it grows as players are added)"),
    ("ball_start", "a ball started for the player up (ball counts that player's balls this game)"),
    ("player_change", "the next player is up"),
    ("score", "a score changed, or a player joined: sent at most twice a second while scores change"),
    ("mode_start", "a mode, multiball or bonus began: mode is its name, kind what it is"),
    ("mode_result", "how a run of a mode you added went, just before its mode_end: won and points say it"),
    ("mode_end", "it ended"),
    ("tilt", "the game was tilted"),
    ("jackpot", "a jackpot was scored (not every game tells)"),
    ("duel", "a duel with another machine began, one of the two games in it ended, or its result is known; also the "
     "rival's new score, at most once a second. duel says it all"),
    ("ball_end", "the ball drained (or the game ended it)"),
    ("game_end", "the game is over: the final scores, sent just before the game's report"),
)
#: the fields of every live event, in pad_mode_runtime.c live_json's order
LIVE_FIELDS = (
    ("source", "string", 'always "PAD score feed"'),
    ("event", "string", "what happened: " + ", ".join(n for n, _ in LIVE_EVENTS)),
    ("seq", "integer", "counts the events since the machine was switched on: a gap means some were dropped"),
    ("game", "string", "the game and its version, as the app names the card"),
    ("game_number", "integer", "the game_number this game's report will carry"),
    ("ms", "integer", "the machine's own clock in milliseconds, to order events and time them"),
    ("time", "integer or null", "the machine's clock in Unix seconds; null when the clock was never set"),
    ("players", "integer", "how many are playing so far, 1 to 4"),
    ("player", "integer", "the player up, 1 to 4 (0 between games)"),
    ("ball", "integer", "that player's ball: 1, 2, 3... (an extra ball counts on)"),
    ("scores", "array of integers", "every player's score now, player 1 first"),
    ("names", "array of strings", "each player's name, player 1 first: the one typed on the phone page, else a "
     "logged-in player's Insider Connected initials (\"\" for one with neither). Left out when nobody has one"),
    ("duel", "object", "every event of a game that is in a duel: id, game, name, score, ball and over are this "
     "machine's, rival has the same six for the other one. state is on, over (this game is done, the rival still "
     "plays), won, lost, tied, left (the rival went) or quit (this machine did)"),
    ("game_type", "string", 'only in a Timed game: always "timed"'),
    ("minutes", "integer", "only in a Timed game: the minutes of play each player has"),
    ("mode", "string", 'mode_start, mode_result and mode_end only: the mode\'s name ("Multiball" and "Bonus" for those)'),
    ("kind", "string", 'mode_start, mode_result and mode_end only: "card" (a mode of your card), "game" (one of the game\'s own '
     'modes, on a card with modes), "multiball" or "bonus"'),
    ("won", "true or false", "mode_result only: whether the mode was won. A mode with nothing to win counts as won when "
     "its time ran out"),
    ("points", "integer", "mode_result only: the points that run scored. player is whose run it was"),
)
LIVE_SAMPLE = {"source": "PAD score feed", "event": "mode_start", "seq": 42, "game": "Godzilla Premium/LE 1.16",
               "game_number": 3, "ms": 812345, "time": 1794510083, "players": 2, "player": 2, "ball": 1,
               "scores": [12345670, 2210500], "names": ["DAV", "Bob"], "mode": "Multiball", "kind": "multiball"}
LIVE_ANSWER = ("Live events are posted one at a time, the same way, and never tried again: answer with a 2xx status "
               "within 1.5 s. One not taken is dropped and the next ones wait 5 s, so a slow or absent server never "
               "holds the game; seq shows the gap. A post without \"event\" is the game's report, as above. The body is only "
               "read for the players' names, which PAD's own phone page sends; answer 204 when you have none.")
#: the sample overlay the tab saves (tools/spike2_emu/modes/sdk/examples/score_feed_overlay)
OVERLAY_FILES = ("overlay_server.py", "overlay.html", "README.md")
OVERLAY_TIP = ("Saves a small server and an overlay page to start your own from. README.md in the folder says how to run "
               "them. The TV and topper page on the Network tab has a ready scoreboard and overlay.")


def port_player(prof):
    """The port's ``cur_player`` of the build *prof*, 0 when there is none."""
    from . import mode_project as MP
    try:
        got = MP.read_port(MP.port_path(prof)).get("data", {}).get("cur_player", 0)
    except Exception:                                   # noqa: BLE001 - no profile, or no port for it
        return 0
    return int(got[0] if isinstance(got, (tuple, list)) else got)


def players_line(game_elf, player=0):
    """PAD-1575: ``players <player> <count>``: the framework's player-up byte (the ball in play is the next) and its
    count of players' byte, read off a Spike 2 program by co-op's finder (portcoop.player_change: 53 of 53 shipped
    programs). A Spike 3 program needs *player*, its port's ``cur_player`` (PAD-2531, portcoop.lines_a64). ``""`` when it does not find them (the runtime then counts the players and balls itself)."""
    from . import portcoop as PCo
    try:
        if _wide(game_elf):
            at = dict(li.split()[1:3] for li in PCo.lines_a64(game_elf, player) if li.startswith("data ")) if player else {}
            return "players %s %s" % (at["coop_player"], at["coop_players"]) if at else ""
        pc = PCo.player_change(PCo.Elf(game_elf)) if game_elf else None
    except Exception:                                   # noqa: BLE001 - an unreadable program
        pc = None
    return "players 0x%08x 0x%08x" % (pc[1], pc[2]) if pc else ""


def live_contract(mfr=None):
    """PAD-1575: the live events' part of the API contract, as the Network tab shows it (*mfr* as for :func:`contract`)."""
    import json
    gone = never_sent(mfr)
    return {"body": json.dumps(LIVE_SAMPLE, indent=2),
            "fields": _rows(LIVE_FIELDS, gone, live=True),
            "events": [{"name": n, "what": w} for n, w in LIVE_EVENTS if n not in gone],
            "answer": LIVE_ANSWER}


def overlay_dir():
    """The sample overlay's folder in the SDK the app ships."""
    import os
    from . import mode_runtime
    return os.path.join(mode_runtime.sdk_dir(), "examples", "score_feed_overlay")


def save_overlay(dest):
    """Copy the sample overlay into the folder *dest* (made when missing); the paths written."""
    import os
    import shutil
    src = overlay_dir()
    os.makedirs(dest, exist_ok=True)
    out = []
    for name in OVERLAY_FILES:
        shutil.copyfile(os.path.join(src, name), os.path.join(dest, name))
        out.append(os.path.join(dest, name))
    return out
