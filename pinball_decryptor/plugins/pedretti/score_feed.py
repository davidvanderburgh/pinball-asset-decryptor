"""The score feed on Tales of the Arabian Nights (PAD-2736): each game's final scores, and with "Also during the game"
each thing that happens while it is played, posted to the owner's own server.

The remake runs Chicago Gaming's engine, so its feed is theirs (``tools/cgc_emu/cgc_feed.c``, PAD-2383), built into the
library of the custom modes (``tools/pedretti_emu/modes``): an update replaces only the game program, so nothing can
go beside it.  Write puts the settings in the program with the modes, or alone.  The same wire brings back the players'
names, their handicaps and a Twitch vote.

The machine joins the network by its own Wi-Fi menu or a cable: nothing here sets that up.  The setting is the
project's, kept where Stern's is (:mod:`..stern.score_feed`)."""
from .. import mode_feed as _MF
from ..cgc import score_feed as _CGC
from ..stern import score_feed as _SF

GAME, SHORT = "Tales of the Arabian Nights", "totan"
NO_TITLE = "Extract a Tales of the Arabian Nights update first: the score feed goes into that game's update."
# parity: Funhouse 2.0 runs on the PinSound board, whose updates hold no sign of a home network: no Wi-Fi setup, no web
# address. So there is nothing to send the scores over
NO_NETWORK = "Funhouse 2.0 can't send its scores: PAD found no way for its sound board to join a home network."

TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). The game's own scoring is not touched. "
       "The machine must be on your network: join your Wi-Fi in its own 2026 Remake menu, under Network, or plug in a cable.")
LIVE_TIP = ("Sends what happens while a game is played: its start and end, each ball, the scores as they change, and "
            "your own modes. The phone page, the TV page and Twitch votes need it, and so do the players' names and "
            "handicaps. Off by default.")
NOTE = "After each game the machine posts the final scores here. Write puts this in the update."

own, save, live_on, save_live = _SF.own, _SF.save, _SF.live_on, _SF.save_live
url_problem, save_overlay = _SF.url_problem, _SF.save_overlay
LIVE_LABEL, PLACEHOLDER = _SF.LIVE_LABEL, _SF.PLACEHOLDER
LIVE_NOTE = "Write puts it in the update."
ANSWER, OVERLAY_TIP = _SF.ANSWER, _SF.OVERLAY_TIP
LIVE_EVENTS = _MF.LIVE_EVENTS


def project_title(project):
    """The title of the game this project is, or ``""``."""
    from .. import padrules_modes as RM
    return RM.maker("pgm").label_for_extract(project) if project else ""


def title_refusal(key):
    """Why the feed can't go on this game, or ``""``."""
    from .. import padrules_modes as RM
    if not key:
        return NO_TITLE
    return "" if key == RM.maker("pgm").mk().LABEL else NO_NETWORK


def wanted(project):
    """The address to post to when the feed is on and the address is one a machine can post to, else ``""``."""
    on, url = own(project)
    return url.strip() if on and not url_problem(url) else ""


def cfg(project):
    """The settings as the library reads them, ``b""`` with the feed off."""
    url = wanted(project)
    if not url:
        return b""
    lines = ["feed %s" % url, "title %s" % GAME, "port %s" % SHORT] + (["live"] if live_on(project) else [])
    return ("\n".join(lines) + "\n").encode("utf-8")


# ---- what the Network tab shows --------------------------------------------------------------------------------------
def _here(rows):
    """Chicago Gaming's fields, said for this game."""
    swap = {"port": "the game's short name: %s" % SHORT,
            "challenge": "always null: this game has no challenge games",
            "insider": "always null: this game has no player logins"}
    return tuple((name, kind, swap.get(name, said)) for name, kind, said in rows)


FIELDS = _here(_CGC.FIELDS)
SAMPLE = dict(_CGC.SAMPLE, game=GAME, port=SHORT)
LIVE_EVENTS_TEXT, LIVE_FIELDS = _CGC.LIVE_EVENTS_TEXT, _CGC.LIVE_FIELDS
LIVE_SAMPLE = dict(_CGC.LIVE_SAMPLE, game=GAME, mode="Rush")
LIVE_ANSWER = _CGC.LIVE_ANSWER


def contract(url=""):
    """The Network tab's API contract for this game's feed (Stern's shape, :func:`..stern.score_feed.contract`)."""
    return _MF.contract(url, SAMPLE, FIELDS, LIVE_SAMPLE, LIVE_FIELDS, LIVE_EVENTS_TEXT, LIVE_ANSWER)
