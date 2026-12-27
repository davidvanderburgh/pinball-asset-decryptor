"""A whole Pinball 2000 machine's chips, laid out for an emulator (PAD-2571).

The sound board's three chips are found by what is in them (:mod:`.chips`).
The computer's own game chips, U100 to U107 (8 MB each), are found by their
number in the file name, the way every dump of them is named.  U100 and U101
start the machine; the other six hold pictures and are optional to it.
"""

import os
import re
import zipfile
import zlib

from . import chips

GAME_CHIP = 0x800000
NEEDED = ("u100", "u101")
OPTIONAL = ("u102", "u103", "u104", "u105", "u106", "u107")

_NUMBER = re.compile(r"(?<![0-9a-z])u(10[0-7])(?![0-9a-z])")

#: What the emulator calls each sound chip.
_SOUND_NAMES = {chips.FLASH: "28f800.rom", chips.U109: "u109.rom",
                chips.U110: "u110.rom"}


def _number(name):
    found = _NUMBER.search(os.path.basename(name).lower().replace("_", " "))
    return "u" + found.group(1) if found else ""


def _named_for(name):
    """The game a file's name (or its folder's) says it belongs to."""
    words = re.split(r"[^0-9a-z]+", name.lower())
    return next((game for game in chips.GAMES if game in words), "")


def game_chips(path, game):
    """``{"u100": its bytes}`` of the game chips in *path* (a zip, a
    folder, or a file whose neighbours count too).  A file named for the other
    game is left out."""
    out = {}
    for name, size, load in chips._files(path):
        number = _number(name)
        if number and size == GAME_CHIP and number not in out \
                and _named_for(name) in ("", game):
            out[number] = load()
    return out


def whole(path):
    """Do the names in *path* say it holds the chips the machine starts from?
    Quick: nothing is read but the list of files."""
    try:
        there = {_number(name) for name, size, _load in chips._files(path)
                 if size == GAME_CHIP}
    except (OSError, zipfile.BadZipFile):
        return False
    return there.issuperset(NEEDED)


def named_game(path):
    """The game the names of *path* and of the files in it say it is ("" when
    they say none, or both)."""
    own = _named_for(os.path.basename(path))
    if own:
        return own
    try:
        said = {_named_for(name) for name, size, _load in chips._files(path)
                if size == GAME_CHIP} - {""}
    except (OSError, zipfile.BadZipFile):
        return ""
    return said.pop() if len(said) == 1 else ""


def lay_out(path, dest):
    """Write the chips in *path* to ``dest/<game>/`` under the emulator's own
    names and return the game.  Raises :class:`chips.ChipError` when a chip
    the machine can't start or play without is missing."""
    sound = chips.read(path)
    missing = [kind.upper() for kind in (chips.U109, chips.U110)
               if kind not in sound.chips]
    folder = os.path.join(dest, sound.game)
    try:
        found = game_chips(path, sound.game)
        missing = [n.upper() for n in NEEDED if n not in found] + missing
        if missing:
            raise chips.ChipError(
                "The emulator needs the whole machine's chips. %s missing "
                "here: %s. Put every chip of the game in one zip." % (
                    "One is" if len(missing) == 1 else "Some are",
                    ", ".join(missing)))
        os.makedirs(folder, exist_ok=True)
        for number, data in found.items():
            _write(os.path.join(folder, number + ".rom"), data)
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError) as e:
        raise chips.ChipError("The chips can't be laid out (%s)." % e)
    for kind, chip in sound.chips.items():
        # the emulator reads low byte first, whichever way the dump is
        _write(os.path.join(folder, _SOUND_NAMES[kind]),
               chips.swapped(chip.data))
    return sound.game


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)
