"""A whole Pinball 2000 machine's chips, laid out for an emulator (PAD-2571).

The sound board's three chips are found by what is in them (:mod:`.chips`).
The computer's own game chips, U100 to U107 (8 MB each), are found by their
number in the file name, the way every dump of them is named.  U100 and U101
start the machine; the other six hold pictures and are optional to it.  A game
update among the files (the maker's ``pin2000_50069_0210_game.rom`` and its
neighbours) is laid out too.
"""

import os
import re
import zipfile
import zlib

from . import chips

GAME_CHIP = 0x800000
NEEDED = ("u100", "u101")
OPTIONAL = ("u102", "u103", "u104", "u105", "u106", "u107")

# whole sentences: the page looks each up in its language
HALF = ("%s are cut in half here: 4 MB each instead of 8 MB. Read them again "
        "as 64 Mbit chips. A chip reader set to a 32 Mbit chip (27C322) stops "
        "halfway.")
HALF_ONE = ("%s is cut in half here: 4 MB instead of 8 MB. Read it again as a "
            "64 Mbit chip. A chip reader set to a 32 Mbit chip (27C322) stops "
            "halfway.")
SIZE = ("%s are the wrong size here (%s). Each of these chips holds 8 MB. Read "
        "them again as 64 Mbit chips.")
SIZE_ONE = ("%s is the wrong size here (%s). This chip holds 8 MB. Read it "
            "again as a 64 Mbit chip.")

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


def _sizes(path, game=""):
    """``{"u100": sizes}`` of the files in *path* named like a game chip and
    as big as a chip can be.  One named for another game than *game* is left
    out.  The sound board has a U100 too: its flash, which does not count."""
    out = {}
    for name, size, _load in chips._files(path):
        number = _number(name)
        if number and size >= GAME_CHIP // 16 and not size & (size - 1) \
                and size != chips.SIZES[chips.FLASH] \
                and not (game and _named_for(name) not in ("", game)):
            out.setdefault(number, set()).add(size)
    return out


def cut_text(path, game=""):
    """What to tell somebody whose dumps of the game chips in *path* have the
    wrong size, "" when none does."""
    try:
        cut = {n: max(sizes) for n, sizes in _sizes(path, game).items()
               if GAME_CHIP not in sizes}
    except (OSError, zipfile.BadZipFile):
        return ""
    if not cut:
        return ""
    names, one = _listed(sorted(cut)), len(cut) == 1
    if set(cut.values()) == {GAME_CHIP // 2}:
        return (HALF_ONE if one else HALF) % names
    return (SIZE_ONE if one else SIZE) % (names, ", ".join(
        "%s: %g MB" % (n.upper(), size * 8 / GAME_CHIP)
        for n, size in sorted(cut.items())))


def _listed(numbers):
    """["u100", "u101", "u102"] as "U100-U102", others with commas: the same in
    every language."""
    names = [n.upper() for n in numbers]
    if len(names) > 2 and \
            int(names[-1][1:]) - int(names[0][1:]) == len(names) - 1:
        return "%s-%s" % (names[0], names[-1])
    return ", ".join(names)


def whole(path):
    """Do the names in *path* say it holds the chips the machine starts from,
    none of them cut short?  Quick: nothing is read but the list of files."""
    try:
        there = _sizes(path)
    except (OSError, zipfile.BadZipFile):
        return False
    return there.keys() >= set(NEEDED) and all(
        GAME_CHIP in sizes for sizes in there.values())


def no_flash(path):
    """Is *path* a whole machine without the sound board's flash?  The sound
    program is in there: the game runs without it, silent, though the sounds
    of U109 and U110 are fine."""
    try:
        return whole(path) and not any(
            chips.identify(name, load()) for name, size, load
            in chips._files(path) if size == chips.SIZES[chips.FLASH])
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError):
        return False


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
    names and return the game.  A game update goes to ``update/<number>/`` in
    there, and its version to the file ``update.txt``.  Raises
    :class:`chips.ChipError` when a chip the machine can't start or play
    without is missing or cut short."""
    sound = chips.read(path)
    missing = [kind.upper() for kind in (chips.U109, chips.U110)
               if kind not in sound.chips]
    folder = os.path.join(dest, sound.game)
    try:
        cut = cut_text(path, sound.game)
        if cut:
            raise chips.ChipError(cut)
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
        update = chips.game_update(path, sound.game)
        if update:
            version, parts = update
            where = os.path.join(folder, "update",
                                 chips.UPDATE_NUMBERS[sound.game])
            os.makedirs(where)
            for part in chips.UPDATE_PARTS:
                name, load = parts[part]
                _write(os.path.join(where, os.path.basename(name)), load())
            _write(os.path.join(folder, "update.txt"), version.encode())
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
