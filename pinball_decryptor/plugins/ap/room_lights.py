"""Room lights (PAD-2529) on an American Pinball game: :mod:`..mode_lights`."""
from ..mode_lights import FolderLights


def _feed():
    from .. import proc_modes
    return proc_modes.score_feed("ap")


_L = FolderLights(_feed)
BY_TITLE = _L.BY_TITLE
load, save, wanted, refusal = _L.load, _L.save, _L.wanted, _L.refusal
moments, name, goes, room_into = _L.moments, _L.name, _L.goes, _L.room_into
