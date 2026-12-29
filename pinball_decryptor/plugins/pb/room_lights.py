"""Room lights (PAD-2529) on a Pinball Brothers game: :mod:`..mode_lights`."""
from ..mode_lights import FolderLights


def _feed():
    from . import score_feed
    return score_feed


_L = FolderLights(_feed)
BY_TITLE = _L.BY_TITLE
load, save, wanted, refusal = _L.load, _L.save, _L.wanted, _L.refusal
moments, name, goes, room_into = _L.moments, _L.name, _L.goes, _L.room_into
