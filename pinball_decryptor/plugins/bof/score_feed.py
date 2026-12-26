"""The score feed on a Barrels of Fun game (PAD-2156): each game's final scores, and with "Also during the game" each
thing that happens while it is played, posted to the owner's own server.

As on a Spooky game (:mod:`..spooky.score_feed`) it is kept in the title's mode folder (:func:`.custom_modes.title_dir`)
and goes with the modes: the pad folder carries ``scorefeed.cfg`` in its ``modes/``, and Spooky's Godot runtime
(``pad_modes.gd``), which BoF's games load, posts it.  It reaches a machine the way the modes do
(:func:`.custom_modes.route`): in the update Write builds on Dune and Winchester (PAD-2498), through the multi-boot
update's Custom modes row on Labyrinth."""
from .. import mode_feed as _MF
from ..spooky import score_feed as _KF
from ..stern import score_feed as _SF

CFG_NAME = _MF.CFG_NAME
NO_TITLE = "Pick a Barrels of Fun game's update first: the feed goes on the machine with that game's modes."
NO_PORT = "The score feed does not work on %s: the app has no mode runtime for it."
NO_MACHINE = "%s's machine can't take PAD's files yet, so it can't send a score feed."

TIP = _KF.TIP
LIVE_TIP = _KF.LIVE_TIP
LIVE_EVENTS = _KF.LIVE_EVENTS


def _mk():
    from . import custom_modes as CM
    return CM


def _version(label, port):
    return port.get("version") or label.rpartition("-")[2]


_F = _MF.ModeFolderFeed(_mk, _version)
cfg_path, _read, load, live_on, wanted = _F.cfg_path, _F.read, _F.load, _F.live_on, _F.wanted
cfg_text, _write, save, save_live = _F.cfg_text, _F.write, _F.save, _F.save_live


def title_refusal(label):
    """Why the feed cannot go on *label*'s machine, or ``""``: a title with a port whose machine takes PAD's modes."""
    if not label:
        return NO_TITLE
    CM = _mk()
    port = CM.load_port(label)
    if not port:
        return NO_PORT % CM.display_name(label, port)
    if not CM.on_machine(label):
        return NO_MACHINE % (port.get("title") or CM.display_name(label, port))
    return ""


# ---- what the Network tab shows for a BoF game -----------------------------------------------------------------------
NOTE = ("After each game the machine posts the final scores here. It goes on the machine with this game's modes, in "
        "the next multi-boot update you build with them.")
WRITE_NOTE = "After each game the machine posts the final scores here. It goes on the machine with the next Write."


def note(label):
    """What the Network tab says under a feed that is on: how it gets onto *label*'s machine."""
    return WRITE_NOTE if _mk().route(label) == "update" else NOTE


LIVE_NOTE = _SF.LIVE_NOTE
LIVE_LABEL = _SF.LIVE_LABEL
PLACEHOLDER = _SF.PLACEHOLDER
OVERLAY_TIP = _KF.OVERLAY_TIP
url_problem = _SF.url_problem
save_overlay = _SF.save_overlay

FIELDS = tuple(
    (n, t, '"standard": a Barrels of Fun game has no game of a mode of its own' if n == "game_type"
     else "always null for a game of the game's own" if n == "challenge"
     else "always null: a Barrels of Fun game has no player logins the feed can read (the field is there so one "
          "server reads every maker's games alike)" if n == "insider"
     else w)
    for n, t, w in _KF.FIELDS)
SAMPLE = {"source": "PAD score feed", "game": "Labyrinth 2026.01.30", "port": "labyrinth 2026.01.30",
          "game_number": 3, "game_type": "standard", "challenge": None, "time": 1794510083, "players": 2,
          "scores": [12345670, 9876540], "insider": None,
          "names": ["Ann", "Bob"]}
LIVE_EVENTS_TEXT = _KF.LIVE_EVENTS_TEXT
LIVE_FIELDS = _KF.LIVE_FIELDS
LIVE_SAMPLE = dict(_KF.LIVE_SAMPLE, game="Labyrinth 2026.01.30")
LIVE_ANSWER = _KF.LIVE_ANSWER


def contract(url=""):
    """The Network tab's API contract for a BoF game's feed (Stern's shape)."""
    return _MF.contract(url, SAMPLE, FIELDS, LIVE_SAMPLE, LIVE_FIELDS, LIVE_EVENTS_TEXT, LIVE_ANSWER)
