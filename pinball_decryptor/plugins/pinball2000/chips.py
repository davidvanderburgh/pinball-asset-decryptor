"""The sound chips of the two Pinball 2000 games, and the sounds in them.

The sound board has three: the 1 MB flash a game update rewrites (28F800, U100)
and two 4 MB mask ROMs, U109 and U110.  The game sees them as one space::

    0x000000  flash: the sound program, the index of every sound, a few sounds
    0x400000  U109: sounds
    0x800000  U110: sounds

A chip dump holds 16-bit words, normally low byte first; everything here works
on the high-byte-first copy (:attr:`Chip.data`) and writes the chip's own order
back.

The index (0x10040 in the flash) lists *tracks*, small programs of timed steps;
the ones that play a sound carry its address.  The board checks each chip at
power-up against two sums kept in the flash, one of the even bytes and one of
the odd: :func:`replace` leaves both as they were.
"""

import os
import re
import zipfile
import zlib

from . import dcs_stream, sound_lists

FLASH, U109, U110 = "flash", "u109", "u110"
BASES = {FLASH: 0, U109: 0x400000, U110: 0x800000}
SIZES = {FLASH: 0x100000, U109: 0x400000, U110: 0x400000}

GAMES = {"rfm": "Revenge From Mars", "swe1": "Star Wars Episode I"}

_INDEX = 0x10040
_NO_TRACK = 0xffffff
#: Bytes that follow each step code of a track, 0x00 to 0x14.
_STEP_BYTES = (0, 5, 1, None, 1, 1, 1, 2, 2, 2, 4, 4, 4, 0, 1, 0, 3, 3, 3, 1, 3)
_MOST_STEPS = 20000

#: A damaged pair of Revenge From Mars dumps that is passed around.
_BAD = {0xa20b2abb: U109, 0x095abec9: U110}


class ChipError(Exception):
    pass


def _list_of(text):
    out = {}
    for word in text.split():
        at, frames = word.split(":")
        out[int(at, 16)] = int(frames, 16)
    return out


#: ``{(game, chip): {offset in the chip: frames}}``
KNOWN = {
    ("rfm", U109): _list_of(sound_lists.RFM_U109),
    ("rfm", U110): _list_of(sound_lists.RFM_U110),
    ("swe1", U109): _list_of(sound_lists.SWE1_U109),
    ("swe1", U110): _list_of(sound_lists.SWE1_U110),
}


def swapped(data):
    """*data* with the two bytes of every word the other way round."""
    out = bytearray(len(data))
    out[0::2], out[1::2] = data[1::2], data[0::2]
    return bytes(out)


class Chip:
    """One chip dump: *name* is its file's name, *data* its bytes with the
    high byte of each word first, *low_first* whether the file has them the
    other way round."""

    def __init__(self, kind, name, data, low_first, game):
        self.kind, self.name, self.data = kind, name, data
        self.low_first, self.game = low_first, game

    def file_bytes(self, data=None):
        data = self.data if data is None else bytes(data)
        return swapped(data) if self.low_first else data


class Sound:
    """A sound: the chip it is in, where, and how many frames it lasts."""

    __slots__ = ("kind", "offset", "frames")

    def __init__(self, kind, offset, frames):
        self.kind, self.offset, self.frames = kind, offset, frames

    @property
    def seconds(self):
        return self.frames * dcs_stream.FRAME / dcs_stream.RATE

    @property
    def stem(self):
        return "%s_%06x" % (self.kind, self.offset)


def _u24(data, at):
    return int.from_bytes(data[at:at + 3], "big")


def _is_flash(data):
    count = int.from_bytes(data[_INDEX + 6:_INDEX + 8], "big")
    return (_u24(data, _INDEX) == _INDEX + 8 and 0 < count < 20000
            and _INDEX + 8 + 3 * count < len(data))


def track_addresses(flash):
    """The address of every sound a track of *flash* plays, sorted."""
    table = _u24(flash, _INDEX)
    count = int.from_bytes(flash[_INDEX + 6:_INDEX + 8], "big")
    out = set()
    for i in range(count):
        at = _u24(flash, table + 3 * i)
        if at == _NO_TRACK or at + 2 >= len(flash) or flash[at] != 1:
            continue                    # unused, or a link to another track
        at += 2
        for _ in range(_MOST_STEPS):
            if at + 3 > len(flash):
                break
            step = flash[at + 2]
            at += 3
            if step == 0 or step >= len(_STEP_BYTES) \
                    or _STEP_BYTES[step] is None:
                break
            if step == 1:
                out.add(_u24(flash, at + 1))
            at += _STEP_BYTES[step]
    return sorted(out)


def _looks_like_sound(data, at):
    return (at + dcs_stream.HEADER < len(data) and dcs_stream.frames_of(data, at) > 0
            and data[at + 2] & 0x80)


def _matches(data, known):
    """Whether nearly every sound of *known* starts in *data* as listed.  A
    replaced sound keeps its length, so an edited chip matches too."""
    hits = sum(dcs_stream.frames_of(data, at) == frames
               for at, frames in known.items())
    return hits >= 0.95 * len(known)


def identify(name, raw):
    """The :class:`Chip` that *raw* is, or None."""
    if len(raw) == SIZES[FLASH]:
        for low_first in (True, False):
            data = swapped(raw) if low_first else bytes(raw)
            if _is_flash(data):
                return Chip(FLASH, name, data, low_first, _game_of(data))
        return None
    if len(raw) != SIZES[U109]:
        return None
    for low_first in (True, False):
        data = swapped(raw) if low_first else bytes(raw)
        for (game, kind), known in KNOWN.items():
            if _matches(data, known):
                return Chip(kind, name, data, low_first, game)
    if zlib.crc32(raw) in _BAD:
        raise ChipError(
            "%s is a known bad copy of the Revenge From Mars %s chip. Its "
            "sounds are damaged, so it can't be used. Read the chip again, or "
            "find a good copy." % (name, _BAD[zlib.crc32(raw)].upper()))
    return None


def _game_of(flash):
    """Which game *flash* belongs to: the one whose chips hold its sounds."""
    addresses, best = set(track_addresses(flash)), (0, None)
    for game in GAMES:
        hits = sum(BASES[kind] + at in addresses
                   for kind in (U109, U110) for at in KNOWN[game, kind])
        best = max(best, (hits, game), key=lambda b: b[0])
    return best[1]


def _files(path):
    """``(name, size, reader)`` of each file that could be a chip."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if not info.is_dir():
                    yield info.filename, info.file_size, \
                        lambda info=info: _member(z, path, info)
        return
    folder = path if os.path.isdir(path) else os.path.dirname(path) or "."
    names = sorted(os.listdir(folder))
    if not os.path.isdir(path):         # the picked file first
        own = os.path.basename(path)
        names = [own] + [n for n in names if n != own]
    for name in names:
        full = os.path.join(folder, name)
        if os.path.isfile(full):
            yield name, os.path.getsize(full), lambda f=full: _read(f)


def _member(z, path, info):
    """A file of the zip *z*, which may be closed again by now."""
    if z.fp is not None:
        return z.read(info)
    with zipfile.ZipFile(path) as again:
        return again.read(info.filename)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


#: The number the maker's update files have in their names.
UPDATE_NUMBERS = {"rfm": "50070", "swe1": "50069"}
#: What an update needs to run: its four parts, by the end of their names.
UPDATE_PARTS = ("bootdata", "im_flsh0", "game", "symbols")
_UPDATE = re.compile(r"(50069|50070)_(\d{4})_([a-z0-9_]+)\.rom$", re.I)


def game_update(path, game):
    """``(version, {part: (file name, reader)})`` of the newest whole game
    update for *game* in *path*, or None.  The version is as in the names
    ("0210"); part ``sf`` is the sound flash that goes with it, if it is there.
    """
    found = {}
    for name, _size, load in _files(path):
        m = _UPDATE.search(os.path.basename(name))
        if m and m.group(1) == UPDATE_NUMBERS[game]:
            found.setdefault(m.group(2), {}).setdefault(
                m.group(3).lower(), (name, load))
    whole = [v for v, parts in found.items()
             if all(p in parts for p in UPDATE_PARTS)]
    return (max(whole), found[max(whole)]) if whole else None


class ChipSet:
    """The chips of one game: ``chips`` is ``{kind: Chip}``."""

    def __init__(self, game, chips):
        self.game, self.chips = game, chips

    @property
    def display(self):
        return GAMES[self.game]

    def sounds(self):
        """Every :class:`Sound`, in chip order."""
        found = {}
        for (game, kind), known in KNOWN.items():
            if game == self.game and kind in self.chips:
                for at in known:
                    found[kind, at] = None
        if FLASH in self.chips:
            for address in track_addresses(self.chips[FLASH].data):
                kind = (U110 if address >= BASES[U110] else
                        U109 if address >= BASES[U109] else FLASH)
                if kind in self.chips:
                    found[kind, address - BASES[kind]] = None
        out = []
        for kind, at in sorted(found, key=lambda k: BASES[k[0]] + k[1]):
            data = self.chips[kind].data
            if _looks_like_sound(data, at):
                out.append(Sound(kind, at, dcs_stream.frames_of(data, at)))
        return out


def read(path):
    """The :class:`ChipSet` in *path*: a zip or folder holding the chip dumps,
    or one of the dumps, whose neighbours are read with it."""
    chips, picked = {}, None
    loose = not zipfile.is_zipfile(path) and not os.path.isdir(path)
    try:
        for name, size, load in _files(path):
            if size not in SIZES.values():
                if loose and picked is None:
                    break               # the picked file is no chip
                continue
            chip = identify(name, load())
            if chip is None or chip.game is None:
                if loose and picked is None:
                    break
                continue
            picked = picked or chip.game
            chips.setdefault(chip.game, {}).setdefault(chip.kind, chip)
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError) as e:
        raise ChipError("This file can't be read (%s)." % e)
    if loose and picked:
        chips = {picked: chips[picked]}
    if not chips:
        raise ChipError(
            "No Pinball 2000 sound chip was found in here. PAD needs the "
            "dumps of the sound board's chips: U109 and U110 (4 MB each), "
            "and the 1 MB flash if you have it.")
    if len(chips) > 1:
        raise ChipError("This holds the chips of both games. Put each game's "
                        "chips in a zip of their own.")
    game, mine = next(iter(chips.items()))
    if not (loose and mine.get(FLASH) and mine[FLASH].name
            == os.path.basename(path)):
        _flash_of_the_update(path, game, mine)
    return ChipSet(game, mine)


def _flash_of_the_update(path, game, mine):
    """A game update brings its own sound flash: that one is played, not an
    older one beside it."""
    try:
        update = game_update(path, game)
        if update and "sf" in update[1] and FLASH in mine:
            name, load = update[1]["sf"]
            chip = identify(name, load())
            if chip and chip.kind == FLASH and chip.game == game:
                mine[FLASH] = chip
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError) as e:
        raise ChipError("This file can't be read (%s)." % e)


def replace(data, sound, pcm):
    """Put *pcm* (samples at :data:`dcs95.RATE`) in the place of *sound* in
    *data*, a bytearray of its chip.  The chip's two sums stay the same."""
    from . import dcs95             # numpy, which the emulator's rig is without
    at, room = sound.offset, dcs95.size_of(data, sound.offset)
    old = bytes(data[at:at + room])
    # two bytes past the sound's end, one on each half of the chip, take up
    # what the new sound changes in the sums
    new = bytearray(dcs95.encode(pcm, sound.frames, room - 2))
    new += bytes(room - len(new))
    for i in (room - 2, room - 1):
        same = slice(i % 2, None, 2)
        new[i] = (sum(old[same]) - sum(new[same])) & 0xff
    data[at:at + room] = new


def sums(data):
    """The two sums the board checks a chip by: even bytes, odd bytes."""
    return sum(data[0::2]) & 0xff, sum(data[1::2]) & 0xff
