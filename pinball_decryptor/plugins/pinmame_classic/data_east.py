"""Data East and Sega ROM zips from before Whitestar (1991-1995), for the emulator (PAD-2812).

The board runs every game with a dot matrix display from Checkpoint to Batman Forever.  A
zip is known by its chips, as on Whitestar (:mod:`.whitestar`).
"""

from . import whitestar
from .de_games import ROMS, ROMSETS


def _own(romset):
    files, display = ROMSETS[romset][3], ROMSETS[romset][5]
    return files[:files.index(display[-1]) + 1]         # one or two program chips, then the display's


TABLE = whitestar.Table(ROMS, ROMSETS, _own)


def identify(path):
    """The :class:`.whitestar.RomMatch` of the game in the zip *path*, or None."""
    return whitestar.identify(path, TABLE)


def display(path, match):
    """``(rows of dots, the display program as its CPU sees it)`` of the game.  A zip with
    two chips side by side has them on one 16-bit bus, or one after the other."""
    _title, _year, _parent, files, rows, own = ROMSETS[match.romset]
    chips = [whitestar.chip(path, match, files.index(i), TABLE) for i in own]
    if rows == 64 and len(chips) == 2:
        data = bytearray(2 * max(map(len, chips)))
        data[1:2 * len(chips[0]):2], data[0:2 * len(chips[1]):2] = chips
        return rows, bytes(data)
    return rows, b"".join(chips)
