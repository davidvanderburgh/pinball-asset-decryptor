"""VIDEO MODES: the operator's say over the card's video modes (PAD-1668).

A video mode (:mod:`.video_mode_build`: ``modes/<slug>/video_mode.json``, run on the machine as a code mode of its
own) is a screen game the player plays inside the pinball game. An operator wants a say over it as over the game's
own features: off on a location where it holds the game up, or shorter or longer than its maker made it. So a card
that carries at least one video mode gets VIDEO MODES in the game's own service menu (menu_settings.VIDEO_MODES, on
Attract Mode beside CO-OP PLAY and HANDICAP): 0 Off, 1 Short, 2 Normal, 3 Long - Normal to start with.

The Write puts ``videomodes.cfg`` beside the runtime with the row's value (an address, or the runtime's word on the
shared MORE SETTINGS rows), and a mode reads it with ``pm_video_modes()`` (``pad_mode.h``; pad_mode_runtime.c
"VIDEO MODES"), which answers 2 (Normal) on a card without the row. A card with no video mode carries neither."""
from __future__ import annotations

#: beside the runtime on the card
CFG_NAME = "videomodes.cfg"
#: the service menu row's values, stored from 0: 0 Off, 1 Short, 2 Normal, 3 Long
MENU_NAMES = ("Off", "Short", "Normal", "Long")
MENU_VALUES = len(MENU_NAMES)
#: the value a fresh store starts at (stored), and the same counted from 1 as menu_settings.plan takes it
NORMAL = 2
MENU_DEFAULT = NORMAL + 1
#: its help line, as the menu shows it
MENU_HELP = "Video modes: 0 = Off, 1 = Short, 2 = Normal, 3 = Long"
#: the build log's line
HOW = "the service menu's VIDEO MODES (0 Off, 1 Short, 2 Normal, 3 Long) reaches the video modes (pm_video_modes)"


def uses(project, slug):
    """Whether mode *slug* of *project* is a video mode (``modes/<slug>/video_mode.json``)."""
    from . import video_mode_build as VMB
    try:
        return bool(VMB.is_video(project, slug))
    except Exception:                                   # noqa: BLE001 - a broken one is the build's to say
        return False


def wanted(project, modes):
    """The names of *modes* (``[(slug, spec)]``: the build's mode list and code mode list, a video mode being a code
    mode) that are video modes, in order."""
    return [getattr(spec, "name", slug) for slug, spec in modes or () if uses(project, slug)]


def project_wants(project):
    """Whether *project* has a video mode (the Service menu tab's VIDEO MODES row)."""
    from . import video_mode_build as VMB
    try:
        return bool(VMB.video_slugs(project))
    except Exception:                                   # noqa: BLE001
        return False


def cfg_text(setting):
    """``videomodes.cfg``: the VIDEO MODES row's value *setting* (an address, or MSET_BASE + 4k on the shared rows)."""
    return ("# PAD-1668: the service menu's VIDEO MODES (pad_mode_runtime.c \"VIDEO MODES\")\n"
            "setting 0x%x\n" % int(setting))
