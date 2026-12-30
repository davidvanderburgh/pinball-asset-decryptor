"""The sound chips of a WPC game with the DCS sound board, and the sounds in
them.

The first chip, U2, holds the sound program, a catalog of all the chips and the
index of the *tracks*: small programs of timed steps, of which the ones that
play a sound carry its address.  The sounds themselves lie on all the chips,
packed close, with a little unused space (0xff) at the end of most.

The catalog (big endian, six bytes a chip: size, place and checksum) is the
same on the first DCS board (1993-1995) and on the DCS-95 board; only where U2
keeps it differs.  The checksum is the sum of a chip's even bytes and the sum
of its odd bytes, a byte each.  U2's own entry is zero, and so is its sum: a
change to any chip is made up for inside that chip.

The layout and the steps follow Michael J Roberts' DCSExplorer
(https://github.com/mjrgh/DCSExplorer).
"""

import re
import zipfile
import zlib

from ..pinball2000 import dcs_stream

RATE, FRAME, HEADER = dcs_stream.RATE, dcs_stream.FRAME, dcs_stream.HEADER

_CATALOGS = (0x4000, 0x6000)            # the first DCS board, DCS-95
_NO_TRACK = 0xffffff
_MOST_CHIPS = 8
_MOST_STEPS = 20000
#: Bytes that follow each step code of a track, 0x00 to 0x12.
_STEP_BYTES = (0, 5, 1, 2, 1, 1, 2, 2, 2, 2, 4, 4, 4, 0, 1, 0, 2, 4, 4)
_PLAY = 1
_FOREVER = 0xffff                       # a wait that never ends
#: The start of the band-type codes of the 1994 sound format, as every sound
#: program that plays it holds them.
_PROGRAM_1994 = bytes.fromhex("003c0002800e00380002801100340032")
#: The board reads the sound chips through a window of this size, and a
#: sound's header may not lie across two (4 KB on the first board, 2 on DCS-95).
_WINDOW = 0x800
#: Less unused space than this is no space: it may be the end of a sound.
_BLANK = re.compile(rb"\xff{16,}")

STEM = re.compile(r"u(\d)_([0-9a-f]{6})(?![0-9a-f])", re.I)


class ChipError(Exception):
    """These chips can't be read, in words for the user."""


class NoDcs(ChipError):
    """No DCS sound chips here: an older sound board, or no sound chips."""


class OldProgram(ChipError):
    """DCS chips of 1993, whose sounds are in another format."""


def sums(data):
    """A chip's checksum: its even bytes, then its odd bytes."""
    return (sum(data[0::2]) & 0xff) << 8 | sum(data[1::2]) & 0xff


class Chip:
    """One chip: its *number* on the board (2 = U2), file *name*, *data* and
    the *base* the sound program sees it at."""

    def __init__(self, number, name, base, data):
        self.number, self.name, self.base, self.data = number, name, base, data

    def file_bytes(self, data=None):
        return bytes(self.data if data is None else data)


class Sound:
    """One sound: *size* bytes at *offset* of chip number *chip*, played by
    *tracks* through the addresses at *refs* in U2."""

    def __init__(self, chip, offset, frames, size, tracks, refs, whole=True):
        self.chip, self.offset, self.frames = chip, offset, frames
        self.size, self.tracks, self.refs = size, tracks, refs
        self.whole = whole              # it has data for all its frames

    @property
    def key(self):
        return self.chip, self.offset

    @property
    def seconds(self):
        return self.frames * FRAME / RATE

    @property
    def stem(self):
        return "u%d_%06x_track%04x" % (self.chip, self.offset, self.tracks[0])


def _u24(data, at):
    return data[at] << 16 | data[at + 1] << 8 | data[at + 2]


def _catalog(data):
    """``(where, [(size, base, checksum)])`` of the catalog in U2, or None."""
    for at in _CATALOGS:
        rows = []
        for i in range(_MOST_CHIPS + 1):
            row = data[at + 6 * i:at + 6 * i + 6]
            size, page, check = (int.from_bytes(row[j:j + 2], "big") << s
                                 for j, s in ((0, 12), (2, 12), (4, 0)))
            if not size:
                break
            rows.append((size, page, check))
        if (rows and len(rows) <= _MOST_CHIPS and rows[0] == (len(data), 0, 0)
                and all(r[0] in (0x40000, 0x80000, 0x100000) for r in rows)
                and all(a[1] + a[0] <= b[1] for a, b in zip(rows, rows[1:]))):
            return at, rows
    return None


class ChipSet:
    def __init__(self, catalog, chips):
        self.catalog = catalog
        self.chips = chips              # {number: Chip}
        self.unread = 0                 # sounds of a kind the codec can't read
        self._sounds = None
        self._blocked = set()           # chips with something unread on them

    def chip_at(self, address):
        for chip in self.chips.values():
            if chip.base <= address < chip.base + len(chip.data):
                return chip
        return None

    def _tracks(self):
        """``(track, where it starts)`` of every track."""
        data, head = self.chips[2].data, self.catalog + 0x40
        index, count = _u24(data, head), int.from_bytes(
            data[head + 6:head + 8], "big")
        if not count or index + 3 * count > len(data):
            raise ChipError("The track index of the U2 chip can't be read.")
        for track in range(count):
            at = _u24(data, index + 3 * track)
            if at not in (0, _NO_TRACK):
                if at >= len(data) - 4:
                    raise ChipError("Track %04x of the U2 chip can't be read."
                                    % track)
                yield track, at

    def _plays(self):
        """``{sound's address: ([tracks], [where U2 names it])}``."""
        data, out = self.chips[2].data, {}
        for track, at in self._tracks():
            if data[at] != 1:           # it only starts another track
                continue
            at += 2
            for _ in range(_MOST_STEPS):
                if at + 3 > len(data):
                    raise ChipError("Track %04x of the U2 chip has no end."
                                    % track)
                wait, step = data[at] << 8 | data[at + 1], data[at + 2]
                if wait == _FOREVER or not step:
                    break
                if step >= len(_STEP_BYTES):
                    raise ChipError("Track %04x holds a step PAD does not "
                                    "know (%02x)." % (track, step))
                if step == _PLAY:
                    tracks, refs = out.setdefault(_u24(data, at + 4), ([], []))
                    if track not in tracks:
                        tracks.append(track)
                    if at + 4 not in refs:
                        refs.append(at + 4)
                at += 3 + _STEP_BYTES[step]
            else:
                raise ChipError("Track %04x of the U2 chip has no end."
                                % track)
        return out

    def sounds(self):
        """Every sound, by chip and offset."""
        if self._sounds is not None:
            return self._sounds
        from ..pinball2000 import dcs95
        out, self.unread, self._blocked = [], 0, set()
        for address, (tracks, refs) in sorted(self._plays().items()):
            chip = self.chip_at(address)
            if chip is None:
                raise ChipError("Track %04x plays a sound that is on none of "
                                "the chips." % tracks[0])
            at = address - chip.base
            try:
                size, good = dcs95.extent(chip.data, at)
            except (dcs95.DcsError, IndexError):
                self.unread += 1
                self._blocked.add(chip.number)
                continue
            frames = dcs_stream.frames_of(chip.data, at)
            out.append(Sound(chip.number, at, frames, size, tracks, refs,
                             good == frames))
        if not out:
            raise ChipError("No sound was found on these chips.")
        for a, b in zip(out, out[1:]):
            if a.chip == b.chip and a.offset + a.size > b.offset:
                raise ChipError(
                    "Two sounds of the U%d chip lie over each other, so PAD "
                    "can't tell where they end." % a.chip)
        self._sounds = out
        return out

    def filler(self):
        """The unused space behind sounds: ``[(chip, start, end)]``, starts
        and ends even.  A chip with an unread sound on it is left out, and so
        is what lies behind a sound that has less data than its length says:
        nobody knows where those end."""
        out, sounds = [], self.sounds()
        for a, b in zip(sounds, sounds[1:] + [None]):
            if a.chip in self._blocked or not a.whole:
                continue
            data = self.chips[a.chip].data
            stop = b.offset if b and b.chip == a.chip else len(data)
            start = a.offset + a.size
            start += start & 1
            for run in _BLANK.finditer(data, start, stop):
                begin = run.start() + (run.start() & 1)
                out.append((a.chip, begin, run.end() & ~1))
        return out


def _zip_files(path):
    """``[(name, size, load)]`` of the zip *path*."""
    out = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.is_dir():
                out.append((info.filename, info.file_size,
                            z.read(info) if 0x40000 <= info.file_size
                            <= 0x100000 else b""))
    return out


def has_dcs(path):
    """Does the zip *path* hold a DCS game's sound chips?"""
    try:
        return any(data and _catalog(data) for _n, _s, data in
                   _zip_files(path))
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError,
            NotImplementedError):
        return False


def read(files):
    """The :class:`ChipSet` in *files*: a zip's path, or ``[(name, size,
    data)]``.  The chips are told by their checksums, whatever their names."""
    if isinstance(files, str):
        try:
            files = _zip_files(files)
        except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError,
                NotImplementedError) as e:
            raise ChipError("This file can't be read (%s)." % e)
    first = None
    for name, _size, data in files:
        found = _catalog(data) if data else None
        if found:
            first = name, data, found
            if not sums(data):
                break
    if first is None:
        raise NoDcs("No DCS sound chips were found in here. Sounds can be "
                    "changed in WPC games with the DCS sound board, 1993 to "
                    "1998.")
    name, data, (catalog, rows) = first
    if sums(data):
        raise ChipError("The U2 sound chip (%s) is damaged: its checksum is "
                        "wrong." % name)
    chips = {2: Chip(2, name, 0, data)}
    for number, (size, base, check) in enumerate(rows[1:], 3):
        for other, _size, held in files:
            if len(held) == size and sums(held) == check \
                    and other not in {c.name for c in chips.values()}:
                chips[number] = Chip(number, other, base, held)
                break
    missing = [n for n in range(2, 2 + len(rows)) if n not in chips]
    if missing:
        raise ChipError("The sound chip%s %s %s missing or damaged. PAD needs "
                        "the game's whole set of sound chips." % (
                            "s" * (len(missing) > 1),
                            ", ".join("U%d" % n for n in missing),
                            "are" if len(missing) > 1 else "is"))
    if _PROGRAM_1994 not in data[:catalog]:
        raise OldProgram("This game has the 1993 sound program (Indiana "
                         "Jones, Judge Dredd, Star Trek: The Next "
                         "Generation). PAD can't change its sounds.")
    return ChipSet(catalog, chips)


# -- placing changed sounds -------------------------------------------------

#: What a bit of a sound has to be worth, best quality first: the first is
#: what the games' own sounds were stored at (measured on Attack From Mars, No
#: Fear and The Flintstones), and four steps on a bit has to be worth double.
GOOD_PRICE = 2.0
PRICES = tuple(GOOD_PRICE * 2 ** (i / 4) for i in range(121))


def header_fits(at):
    """Can the board read the header of a sound at *at*?"""
    return not at & 1 and at % _WINDOW <= _WINDOW - HEADER


def _even(size):
    return size + (size & 1)


class Plan:
    """Where the changed sounds go.

    *places*: ``{sound key: (chip, offset, room)}``; *level*: which of
    :data:`PRICES` they are stored at; *spare*: ``{chip: offset}`` of the two
    bytes that put a chip's checksum right; *left*: unused bytes left over."""

    def __init__(self, places, level, spare, left):
        self.places, self.level = places, level
        self.spare, self.left = spare, left

    @property
    def moved(self):
        return [k for k, p in self.places.items() if k != p[:2]]


class _Space:
    """The space changed sounds can go in: runs of bytes on the chips."""

    def __init__(self, runs):
        self.runs = [list(r) for r in runs]

    def take(self, chip, at, size):
        """Cut *size* bytes at *at* out of the run they are in."""
        for i, (c, start, end) in enumerate(self.runs):
            if c == chip and start <= at and at + size <= end:
                self.runs[i:i + 1] = [r for r in ([c, start, at],
                                                  [c, at + size, end])
                                      if r[2] > r[1]]
                return True
        return False

    def put(self, size):
        """The place for *size* bytes that wastes the least, or None."""
        best = None
        for chip, start, end in self.runs:
            at = start
            while not header_fits(at):
                at += 2
            left = end - at - size
            if left >= 0 and (best is None or left < best[0]):
                best = left, chip, at
        if best is None:
            return None
        self.take(best[1], best[2], size)
        return best[1:]

    @property
    def total(self):
        return sum(end - start for _c, start, end in self.runs)


def _joined(runs):
    out = []
    for chip, start, end in sorted(runs):
        if out and out[-1][0] == chip and out[-1][2] >= start:
            out[-1][2] = max(end, out[-1][2])
        else:
            out.append([chip, start, end])
    return out


def _slot(sound, after):
    """The bytes a sound has now: up to the next one, or to the end of what it
    fills."""
    return sound.chip, sound.offset, min(
        after, sound.offset + _even(sound.size))


def _place(changed, sizes, runs):
    """``{key: (chip, offset)}`` for sounds of *sizes*, or None.  A sound that
    fits where it was stays there."""
    for stay in (True, False):
        space, places = _Space(runs), {}
        todo = sorted(changed, key=lambda s: -sizes[s.key])
        if stay:
            starts = sorted(s.key for s in changed)
            for s in list(todo):
                size = sizes[s.key]
                clear = all(k[0] != s.chip or k[1] <= s.offset
                            or k[1] >= s.offset + size for k in starts)
                if clear and space.take(s.chip, s.offset, size):
                    places[s.key] = s.key
                    todo.remove(s)
        for s in todo:
            at = space.put(sizes[s.key])
            if at is None:
                break
            places[s.key] = at
        else:
            return places
    return None


def plan(chip_set, curves):
    """The :class:`Plan` for the changed sounds *curves*, ``{sound key: [its
    bytes at each of PRICES]}``.

    All of them are stored at the same quality, the best at which they fit
    into their own places and the unused space of the chips."""
    sounds = chip_set.sounds()
    changed = [s for s in sounds if s.key in curves]
    filler, runs = chip_set.filler(), []
    ends = {a.key: b.offset for a, b in zip(sounds, sounds[1:])
            if a.chip == b.chip}
    for s in changed:
        runs.append(_slot(s, ends.get(s.key, len(chip_set.chips[s.chip].data))))
    runs = _joined(runs + filler)
    # two bytes a chip, one even and one odd, keep its checksum
    spare = {}
    for chip in {r[0] for r in runs}:
        run = max((r for r in runs if r[0] == chip), key=lambda r: r[2] - r[1])
        run[2] -= 2
        spare[chip] = run[2]
    may_move = 2 in spare               # a move changes an address in U2
    for level in range(len(PRICES)):
        sizes = {k: _even(c[level]) for k, c in curves.items()}
        places = _place(changed, sizes, runs)
        if places is not None and (may_move or all(
                k == p for k, p in places.items())):
            break
    else:
        raise ChipError("The changed sounds don't fit on the chips.")
    starts = sorted(places.values())
    out = {}
    for key, (chip, at) in places.items():
        end = next(r[2] for r in runs if r[0] == chip and r[1] <= at < r[2])
        end = min([end] + [a for c, a in starts if c == chip and a > at])
        out[key] = chip, at, min(end - at, _even(curves[key][0]))
    left = _Space(runs).total - sum(_even(curves[k][level]) for k in curves)
    return Plan(out, level, spare, left)


def build(chip_set, plan_, packed):
    """``{chip number: bytes}`` of the chips that change when the sounds
    *packed*, ``{sound key: bytes}``, go where *plan_* says."""
    edited = {}

    def chip(number):
        if number not in edited:
            edited[number] = bytearray(chip_set.chips[number].data)
        return edited[number]
    by_key = {s.key: s for s in chip_set.sounds()}
    for key in packed:                  # first every old one out
        s = by_key[key]
        chip(s.chip)[s.offset:s.offset + s.size] = b"\xff" * s.size
    for key, data in packed.items():
        number, at, room = plan_.places[key]
        if len(data) > room:
            raise ChipError("A sound came out larger than its place.")
        chip(number)[at:at + len(data)] = data
        if key != (number, at):
            address = (chip_set.chips[number].base + at).to_bytes(3, "big")
            for ref in by_key[key].refs:
                chip(2)[ref:ref + 3] = address
    for number, data in edited.items():
        want, at = sums(chip_set.chips[number].data), plan_.spare[number]
        data[at:at + 2] = b"\0\0"
        now = sums(data)
        data[at] = (want >> 8) - (now >> 8) & 0xff
        data[at + 1] = (want & 0xff) - (now & 0xff) & 0xff
        if sums(data) != want:
            raise ChipError("The checksum of the U%d chip came out wrong."
                            % number)
    return {n: bytes(d) for n, d in edited.items()
            if d != chip_set.chips[n].data}
