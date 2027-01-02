"""The score feed on Stern SAM (PAD-2756): each game's final scores sent to the owner's own server.

A SAM machine has no networking. Its CPU board has an RS-232 plug, J4 "SERIAL A", that the game's own printf writes to at
57600 baud. The program Write puts into the game file (tools/sam_feed, placed by :mod:`.sam_feed_patch`) sends one line of
JSON there after each game, the same JSON a Spike 1 machine sends, and the same relay beside the machine
(resources/score_relay) posts it.

The setting is kept in the project where Spike 2's is (:mod:`.score_feed`). The tick alone puts the feed in the file;
the address goes into the relay program, never into the game file."""
import os
import re

from . import score_feed as _SF
from . import spike1_score_feed as _S1

own, save, live_on, save_live = _SF.own, _SF.save, _SF.live_on, _SF.save_live
initials_on, save_initials = _S1.initials_on, _S1.save_initials
url_problem, wanted = _S1.url_problem, _S1.wanted
LIVE_LABEL, OVERLAY_TIP, PLACEHOLDER = _S1.LIVE_LABEL, _S1.OVERLAY_TIP, _S1.PLACEHOLDER
INITIALS_LABEL, URL_TIP, RELAY_TIP = _S1.INITIALS_LABEL, _S1.URL_TIP, _S1.RELAY_TIP

#: the Network tab shows the relay's button
SERIAL = True
#: the speed of the board's plug, which the game sets
BAUD = 57600

LIVE_TIP = ("Also sends a game's start and end, and the scores every 2 seconds as they change. The TV page and the "
            "topper screen then follow the game live. Off by default.")
LIVE_NOTE = "Write puts it in the game file."
INITIALS_TIP = ("After each game the display asks \"Send scores?\" while the game's own high score music plays. The flipper "
                "buttons pick No or Yes, and Start answers. On Yes, each player types three initials on the game's own "
                "high score page, and they are sent with the scores. On No, or with no answer for 20 seconds, the final "
                "scores are not sent. A player who just entered initials for a high score is not asked for them again.")
TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). This machine has no networking, so the "
       "scores leave by the serial plug on its CPU board, J4. A small board like an ESP32, or a computer, sits beside "
       "the machine and posts them to your server. The game's own scoring is not touched.")
NOTE = "Write puts the score feed in the game file. The relay program posts the scores to this address."
NO_TITLE = "Extract a SAM game file first: the feed goes into that game's file."


def names(match):
    """``(game, port)`` as the reports give them, from what :func:`sam.identify` found: ``("Metallica 1.70",
    "mtl_170")``. A file PinMAME does not know is named without a version, which would be a guess."""
    from ..pinmame_classic import sam
    info = sam.SAM_GAME_DB[match.key]
    if not match.exact:
        return info["display"], info["family"]
    game, _sep, rest = match.title.partition(" (V")
    version = re.match(r"[\d.]*", rest).group().rstrip(".")
    whole = version.split(".")[0]
    digits = re.search(r"_(\d+)", match.romset)
    if whole and digits and digits.group(1).startswith(whole) and len(digits.group(1)) > len(whole):
        version = "%s.%s" % (whole, digits.group(1)[len(whole):])        # PinMAME writes 1.70 as V1.7
    return " ".join((game[:46 - len(version)], version)).strip(), match.romset


_found = {}                                                 # {(path, size, time): the names}: a file is read once


def project_title(project):
    """The port name of the game file ``project`` was made from (``mtl_170``), or ``""``."""
    if not project:
        return ""
    from ...core import extract_source
    from ..pinmame_classic import sam
    rec = extract_source.read_extract_source(project) or {}
    path = str(rec.get("input_path") or "")
    try:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        if key not in _found:
            match = sam.identify(path)
            _found[key] = names(match)[1] if match else ""
        if _found[key]:
            return _found[key]
    except OSError:
        pass
    # the file has moved, or is not the one it was: its name tells the game
    key = sam._family_key(str(rec.get("input_name") or path).replace("\\", "/"))
    return sam.SAM_GAME_DB[key]["family"] if key else ""


def title_refusal(title):
    """Why the feed cannot go into this game, or ``""``. A version its program is not found in is refused by Write."""
    return "" if title else NO_TITLE


def put_in(image, project, match):
    """Put *project*'s feed into *image* (:func:`.sam_feed_patch.patch`), named after *match*; its changes."""
    from . import sam_feed_patch
    game, port = names(match)
    return sam_feed_patch.patch(image, game, port, initials=initials_on(project), live=live_on(project))


# ---- what the Network tab shows ---------------------------------------------------------------------------------------
SAMPLE = dict(_S1.SAMPLE, game="Metallica 1.70", port="mtl_170", time=None)
_SAID = {"port": ("string", "the game file's short name and version"),
         "game_type": ("null", "always null on SAM"),
         "challenge": ("null", "always null on SAM"),
         "time": ("null", "always null on SAM: use the time your server gets the report"),
         "insider": ("array of nulls", "one null per player: SAM has no player logins")}
FIELDS = tuple((name,) + _SAID.get(name, (kind, says)) for name, kind, says in _S1.FIELDS)
#: the page opens on a letter, so a player who does not touch it is sent as that letter
_LETTERS = "A player who typed nothing has the letter the page opens on, like \"A\""
NAMES_FIELD = ("names", "array of strings", "each player's initials, player 1 first. " + _LETTERS)
PLAYER_FIELDS = tuple(("initials", "string", "up to three characters. " + _LETTERS) if f[0] == "initials" else f
                      for f in _S1.PLAYER_FIELDS)


def contract(url="", initials=False):
    """The Network tab's API contract (:func:`.spike1_score_feed.contract`)."""
    return _S1.contract(url, initials, SAMPLE, FIELDS, NAMES_FIELD, PLAYER_FIELDS)


def save_relay(dest, url=""):
    """:func:`.spike1_score_feed.save_relay`, at SAM's speed."""
    return _S1.save_relay(dest, url, BAUD)
