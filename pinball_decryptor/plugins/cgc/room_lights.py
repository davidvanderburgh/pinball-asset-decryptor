"""Room lights (PAD-2529) on a Chicago Gaming game: the settings are the project's, as the score feed's are, and go on
the machine with the Write in the feed's file (:func:`.score_feed.cfg_text`); ``tools/cgc_emu/cgc_feed.c`` reads both."""
from ...core import room_lights as RL
from ..stern.room_lights import how, load, save, wanted     # noqa: F401 - kept in the project, as Stern's
from . import score_feed as _FEED
from .games import GAME_DB

BY_TITLE = False
#: the moments the library reads from each game's own counts, hooking nothing: Monster Bash keeps no count of its
#: jackpots
_COUNTS = ("playing", "multiball", "jackpot", "tilt")
MOMENTS = {"mm_remake": _COUNTS, "afm_remake": _COUNTS, "cactus_canyon": _COUNTS,
           "mb_remake": ("playing", "multiball", "tilt"), "pulp_fiction": _COUNTS}


def game(project):
    return _FEED.project_title(project)


def name(key):
    return GAME_DB[key]["display"] if key else ""


def refusal(key):
    return _FEED.title_refusal(key).replace("the feed goes", "the lights go")


def moments(key):
    return MOMENTS.get(key) or tuple(m[0] for m in RL.MOMENTS)


def goes(_key):
    return "These settings go on the machine with the next Write."
