"""The score feed on Stern Whitestar (PAD-2756): each game's final scores sent to the owner's own server.

A Whitestar machine has neither networking nor a serial port. Its driver board has a connector for optional boards, J3, and
most games leave pin 11 of it alone. The program Write puts into the CPU chip (tools/whitestar_feed, placed by
:mod:`.whitestar_feed_patch`) makes that pin a serial output at 57600 baud and sends the JSON a SAM machine sends; the same
relay beside the machine (resources/score_relay) posts it. The pin is 5 V, not RS-232.

The setting is kept in the project where Spike 2's is (:mod:`.score_feed`). The address goes into the relay program, never
into the chip."""
import os
import re
import zipfile

from . import score_feed as _SF
from . import spike1_score_feed as _S1

own, save, live_on, save_live = _SF.own, _SF.save, _SF.live_on, _SF.save_live
initials_on, save_initials = _S1.initials_on, _S1.save_initials
url_problem, wanted = _S1.url_problem, _S1.wanted
LIVE_LABEL, OVERLAY_TIP, PLACEHOLDER = _S1.LIVE_LABEL, _S1.OVERLAY_TIP, _S1.PLACEHOLDER
INITIALS_LABEL, URL_TIP, RELAY_TIP = _S1.INITIALS_LABEL, _S1.URL_TIP, _S1.RELAY_TIP

#: the Network tab shows the relay's button
SERIAL = True
BAUD = 57600

LIVE_TIP = ("Also sends a game's start and end, and the scores every 2 seconds as they change. The TV page and the "
            "topper screen then follow the game live. Off by default.")
LIVE_NOTE = "Write puts it in the CPU chip's file."
INITIALS_TIP = ("After each game the display asks \"Send scores?\" and the high score page's music plays. The flipper buttons "
                "pick No or Yes, and Start confirms. On Yes, every player enters their initials on the game's own high score "
                "page, and they are sent with the scores. A player who just entered them for a high score is not asked "
                "again. On No, or after 20 seconds without a press, no final scores are sent.")
TIP = ("After every game the machine sends the players' final scores to a server of your own on your network (a "
       "high-score board on a TV, a spreadsheet, a home automation hub...). This machine has no networking, so the "
       "scores leave by an unused pin of its driver board, J3 pin 11. A small board like an ESP32, or a computer, sits "
       "beside the machine and posts them to your server. The game's own scoring is not touched.")
NOTE = ("Write puts the score feed in the file of the CPU chip, U210, which you burn and fit. The relay program posts the "
        "scores to this address.")
NO_TITLE = "Extract a Whitestar game's ROM zip first: the feed goes into that game's CPU chip."
INSTALL_HELP = ("Writes a zip of the game's ROMs with your changes in it. The log names the chips that changed. "
                "Burn those and swap them, each in the socket it came from.")
NO_ROOM = "The score feed does not fit in this version of the game: its CPU chip has no free space left for it."
PIN_USED = "The score feed cannot go in this game: it uses the pin the scores would leave by, J3 pin 11, for itself."
NO_INITIALS = ("The score feed fits in this version of the game, but asking for initials does not. Untick \"" + INITIALS_LABEL +
               "\" on the Network tab and write again.")
NOT_KNOWN = "The score feed does not know this version of the game, so it cannot be put in."


def _chip(path):
    """``(name in the zip, bytes)`` of the CPU chip, or None."""
    from . import whitestar_feed_patch as P
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if i.file_size == P.SIZE and "bios" not in i.filename.lower():
                d = z.read(i)
                if P.checksum_ok(d) and re.search(rb"\x86\x05\x3d\xc3", d):
                    return i.filename, d
    return None


def names(name, chip, data):
    """``(game, port)`` as the reports give them: ``("Lord of the Rings 10.00", "lotrcpua.a00")``. The version is the
    chip's file ending (.a00: 10.00), when the program has that number in it too."""
    port = os.path.basename(chip.replace("\\", "/")).lower()
    end = re.search(r"\.([0-9a-f])(\d\d)[a-z]?$", port)
    version = "%d.%s" % (int(end.group(1), 16), end.group(2)) if end else ""
    if version and not re.search(rb"(?<!\d)" + re.escape(version.encode()), data):
        version = ""
    return " ".join((name[:40 - len(version)], version)).strip(), port[:16]


def feed_chip(path, name, live, initials=False):
    """``(the CPU chip's name in the zip, its new bytes)`` for the ROM zip *path* of the game *name*; ValueError with the
    sentence for the user when it cannot be done."""
    from . import whitestar_feed_patch as P
    got = _chip(path)
    if got is None:
        raise ValueError(NOT_KNOWN)
    called = names(name, *got)
    try:
        return got[0], P.put_in(got[1], *called, live=live, initials=initials)[0]
    except (P.NoInitials, P.NoRoom):
        if initials:
            try:
                P.put_in(got[1], *called, live=live)
            except P.NotFound:
                pass
            else:
                raise ValueError(NO_INITIALS) from None
        raise ValueError(NO_ROOM) from None
    except P.PinUsed:
        raise ValueError(PIN_USED) from None
    except P.NotFound:
        raise ValueError(NOT_KNOWN) from None


_found = {}                                 # {(path, size, time): (port, why not)}: a zip is read once
_why = {}                                   # {port: why not}


def project_title(project):
    """The CPU chip's name in the ROM zip ``project`` was made from (``lotrcpua.a00``), or ``""``."""
    if not project:
        return ""
    from ...core import extract_source
    from .manufacturer import _whitestar_name
    rec = extract_source.read_extract_source(project) or {}
    path = str(rec.get("input_path") or "")
    try:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        if key not in _found:
            got = _chip(path)
            port, why = os.path.basename(got[0]).lower() if got else "", "" if got else NOT_KNOWN
            try:
                feed_chip(path, _whitestar_name(path) or "", False)
            except ValueError as e:
                why = str(e)
            port = port or os.path.basename(path)
            _found[key] = port
            _why[port] = why
        return _found[key]
    except (OSError, zipfile.BadZipFile, RuntimeError):
        # the zip has moved: Write looks at the one it is given
        return os.path.basename(str(rec.get("input_name") or path).replace("\\", "/"))


def title_refusal(title):
    """Why the feed cannot go into this game, or ``""``."""
    return _why.get(title, "") if title else NO_TITLE


def for_write(project):
    """What Write gives the sound pipeline: ``(zip, game) -> (chip, bytes)``, or None with the feed off."""
    if not project or not wanted(project):
        return None
    return lambda path, name: feed_chip(path, name, live_on(project), initials_on(project))


# ---- what the Network tab shows ---------------------------------------------------------------------------------------
SAMPLE = dict(_S1.SAMPLE, game="Lord of the Rings 10.00", port="lotrcpua.a00", time=None)
_SAID = {"port": ("string", "the CPU chip's file name"),
         "game_type": ("null", "always null on Whitestar"),
         "challenge": ("null", "always null on Whitestar"),
         "time": ("null", "always null on Whitestar: use the time your server gets the report"),
         "insider": ("array of nulls", "one null per player: Whitestar has no player logins")}
FIELDS = tuple((name,) + _SAID.get(name, (kind, says)) for name, kind, says in _S1.FIELDS)


_LETTERS = "A player who typed nothing has the letter the page opens on, like \"A\""
NAMES_FIELD = ("names", "array of strings", "each player's initials, player 1 first. " + _LETTERS)
PLAYER_FIELDS = tuple(("initials", "string", "the letters the player entered. " + _LETTERS) if f[0] == "initials" else f
                      for f in _S1.PLAYER_FIELDS)


def contract(url="", initials=False):
    """The Network tab's API contract (:func:`.spike1_score_feed.contract`)."""
    return _S1.contract(url, initials, SAMPLE, FIELDS, NAMES_FIELD, PLAYER_FIELDS)


def save_relay(dest, url=""):
    """:func:`.spike1_score_feed.save_relay`, at the feed's speed."""
    return _S1.save_relay(dest, url, BAUD)
