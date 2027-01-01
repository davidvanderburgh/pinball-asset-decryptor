"""New sounds and songs on the chips of a Data East, Sega or Whitestar game
(PAD-2712).  :mod:`.sound_chips` reads the chips, this writes them.

* A **sound** goes into its own place on the chip: same length, same speed.
* A **song** is a score of a dozen tracks, so there is no recording to swap.
  Its command is given one short track instead that plays the user's recording
  from the chips, cut into pieces that follow each other without a gap and,
  when the song did, start over at the end.

The pieces go where nothing else needs the chips: the instruments only the
replaced songs play, empty stretches and recordings no command plays.  All
songs are stored at one speed, the highest that fits.
"""

import collections

import numpy as np

from . import sound_chips as chips
from .sound_chips import SoundChipError

#: the speeds a song may be stored at, best first, as notes:
#: 24, 19, 16, 12, 9.5, 8 and 6 kHz
NOTES = (0x30, 0x2C, 0x29, 0x24, 0x20, 0x1D, 0x18)
TEMPO = 0x64
#: sound that goes on behind each cut, so a piece never ends before the next
GUARD = 0.006
#: how long the pieces are, in seconds, at best.  Short ones come back sooner
#: when an effect took the voice; long ones need less room in U7.
PIECES = (3.0, 6.0, 1000.0)
_SHORTEST = 0.25                # of a piece, unless the song ends in it
_ROM = 0x4000                   # the 6809 sees U7 from here on
_LEAST_BLANK = 24

_MOST_TICKS = 0xFFF0
NO_ROOM = 0.5                   # seconds: less is as good as nothing


def _tick(board):
    """Seconds a tick takes at the tempo songs are written with."""
    return 1 / (board.ticks * TEMPO)


#: One piece of a song: *data[at:at + size]* bytes of the chip, *first* the
#: tick of the song it starts at and *ticks* how many it plays.
Piece = collections.namedtuple("Piece", "chip start first ticks samples")


class TooLong(SoundChipError):
    """The songs do not fit.  *need* and *free* are seconds."""

    def __init__(self, count, need, free, opener=None):
        """*opener*: ``(number of a song, seconds)``, the song that makes
        that much room when it is replaced too."""
        self.count, self.need, self.free = count, need, free
        self.opener = opener
        if free < NO_ROOM and opener:
            super().__init__(
                "This song alone does not free any room. Replace song "
                "%d too, and there is room for %s of music in all." % (
                    opener[0], seconds(opener[1])))
            return
        if free < NO_ROOM:
            super().__init__(
                "There is no free room on the sound chips for %s. Replace "
                "more songs to make room, or change callouts and effects "
                "instead: those always fit." % (
                    "this song" if count == 1 else "these %d songs" % count))
            return
        super().__init__(
            "%s %s of room. %s is free. Shorten %s, or replace more songs "
            "with shorter ones." % (
                "This song needs" if count == 1
                else "These %d songs need" % count,
                seconds(need, up=True), seconds(free),
                "it" if count == 1 else "them"))


def seconds(s, up=False):
    """*s* for the user: never less than needed, never more than free."""
    if s < 10:
        s = np.ceil(s * 10) / 10 if up else np.floor(s * 10) / 10
        return "%.1f s" % s
    return "%d s" % (np.ceil(s) if up else s)


# -- what is free -----------------------------------------------------------

def _minus(spans, taken):
    """The stretches of *spans* that *taken* leaves."""
    out, taken = [], sorted(taken)
    for a, z in _joined(spans):
        for s, e in taken:
            if e <= a:
                continue
            if s >= z:
                break
            if s > a:
                out.append((a, s))
            a = max(a, e)
        if a < z:
            out.append((a, z))
    return out


def _joined(spans):
    out = []
    for a, z in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], z)
        else:
            out.append([a, z])
    return [tuple(s) for s in out]


def _blank(data, least, values=b"\xff"):
    """The stretches of at least *least* equal bytes, one of *values*."""
    d = np.frombuffer(data, np.uint8)
    if not len(d):
        return []
    edges = np.flatnonzero(np.diff(d)) + 1
    starts = np.concatenate(([0], edges))
    ends = np.concatenate((edges, [len(d)]))
    keep = (ends - starts >= least) & np.isin(d[starts], list(values))
    return list(zip(starts[keep].tolist(), ends[keep].tolist()))


def _program_use(board, entry):
    """The bytes of U7 the tracks of *entry* and its records take."""
    return entry.spans + [(r.addr, r.addr + board.rec_size)
                          for r in entry.recs]


def free_program(board, songs):
    """The bytes of U7 that are free once the entries *songs* are replaced."""
    songs = set(songs)
    mine, others = [], list(board.table_spans)
    for e in board.entries.values():
        if e in songs and e.clean:
            mine += _program_use(board, e)
        else:
            others += _program_use(board, e)
    for a, z in _blank(board.u7, _LEAST_BLANK):
        a, z = a + board.base, z + board.base
        if board.base:
            a = max(a, _ROM)
        # the first and last bytes may be the value of something beside them
        if z - a > 16:
            mine.append((a + 8, z - 8))
    if board.base:
        others.append((0xFFE0, 0x10000))            # the 6809's vectors
    return _minus(mine, others)


def free_samples(board, songs, kept=()):
    """``{chip: [(start, end)]}`` that is free once *songs* are replaced.
    *kept*: keys of the recordings that must stay all the same."""
    songs, kept = {e for e in songs if e.clean}, set(kept)
    out = {}
    for n, chip in board.chips.items():
        if n not in chips.DATA_CHIPS:
            continue
        used = [(r.start, r.end) for r in board.recordings.values()
                if r.chip == n and (r.key in kept or r.entries - songs)]
        if board.clean:
            room = [(0, len(chip.data))]
        else:                   # something may name what no known track names
            room = [(r.start, r.end) for r in board.recordings.values()
                    if r.chip == n] + _blank(chip.data, 1024, b"\x00\xff\x80")
        # a recording holds its last sample for a moment: leave it that
        out[n] = [(a, z) for a, z in _minus(room, used) if z - a > 64]
    return out


def _windows(spans, size):
    """*spans* cut where a record cannot reach across."""
    out = []
    for chip, stretches in spans.items():
        for a, z in stretches:
            while a < z:
                end = min(z, (a // size + 1) * size)
                # the last byte of a bank cannot be the end of a record
                out.append((chip, a, min(end, (a // size + 1) * size - 1)))
                a = end
    return sorted(out, key=lambda s: (s[1] - s[2], s))


# -- the plan ---------------------------------------------------------------

class Plan:
    """Where the pieces of the songs go.  *pieces* is ``{entry: [Piece]}``."""

    def __init__(self, note, fmt, pieces, left):
        self.note, self.fmt, self.pieces = note, fmt, pieces
        self.left = left            # seconds of song that would still fit

    @property
    def rate(self):
        return chips.note_rate(self.note)


def _track_bytes(board):
    """Bytes of U7 a piece takes in its track, and of its record."""
    return 5 + (4 if board.wide.get(1) else 6), board.rec_size


#: tempo, the way back to the start, the address of the track
_SONG_BYTES = 2 + 3 + 2


def _place(board, note, target, lengths, spans, program):
    """``[[Piece], ...]`` for songs of *lengths* ticks (None: as long as there
    is room), or None when they do not fit."""
    rate, fmt = chips.note_rate(note), board.song_fmts[0]
    per = 2 if fmt == chips.IMA else 1          # samples a byte
    k, guard = rate * _tick(board), int(rate * GUARD) + 2
    least = max(1, int(_SHORTEST / _tick(board)))
    most = max(least, min(_MOST_TICKS, int(target / _tick(board))))
    room, out = list(spans), []
    tracks = program - _SONG_BYTES * len(lengths)
    cost = sum(_track_bytes(board))
    for length in lengths:
        pieces, at = [], 0
        while length is None or at < length:
            if not room or tracks < cost:
                if length is None:
                    break
                return None
            chip, a, z = room[0]
            fits = int(((z - a) * per - guard - 1) / k)
            left = most if length is None else length - at
            ticks = min(most, left, fits)
            if ticks < 1 or ticks < min(left, least):
                room.pop(0)
                continue
            samples = int(np.ceil(ticks * k)) + guard
            samples += samples % per
            pieces.append(Piece(chip, a, at, ticks, samples))
            room[0] = (chip, a + samples // per, z)
            tracks -= cost
            at += ticks
        out.append(pieces)
    return out


def _ticks(board, length):
    return max(1, int(np.ceil(length / _tick(board))))


def _program_room(board, spans):
    """Bytes of *spans* a track and its records can really use: each stretch
    loses up to a step and the jump to the next one."""
    return sum(max(0, z - a - 3 - board.rec_size) for a, z in spans)


def _most(board, note, spans, program):
    """The seconds of song there is room for at the speed *note*."""
    return max((sum(p.ticks for p in _place(
        board, note, t, [None], spans, program)[0]) for t in PIECES),
        default=0) * _tick(board)


def _opener(board, entry, kept):
    """``(number, seconds)`` of the song that makes the most room for *entry*
    when it is replaced as well, or None."""
    best = None
    for other in board.songs():
        if other is entry or not other.clean:
            continue
        both = [entry, other]
        room = _most(
            board, NOTES[-1],
            _windows(free_samples(board, both, kept), board.max_bank),
            _program_room(board, free_program(board, both))
            - _SONG_BYTES)                      # two songs, not one
        if room >= 2 and (best is None or room > best[1] + 0.05):
            best = other.number, room
    return best


def plan(board, songs, kept=()):
    """The :class:`Plan` for *songs*, ``{entry: seconds}``, or
    :class:`TooLong`."""
    entries = sorted(songs, key=lambda e: e.number)
    lengths = [_ticks(board, songs[e]) for e in entries]
    spans = _windows(free_samples(board, entries, kept), board.max_bank)
    program = _program_room(board, free_program(board, entries))

    def most(note):
        return _most(board, note, spans, program)
    for note in NOTES:
        for target in PIECES:
            placed = _place(board, note, target, lengths, spans, program)
            if placed is not None:
                left = max(0.0, most(note) - sum(lengths) * _tick(board))
                return Plan(note, board.song_fmts[0],
                            dict(zip(entries, placed)), left)
    free = most(NOTES[-1])
    raise TooLong(len(entries), sum(songs.values()), free,
                  _opener(board, entries[0], kept)
                  if len(entries) == 1 and free < NO_ROOM else None)


# -- the bytes --------------------------------------------------------------

def _song_level(board, peak):
    """The volume step for a song whose loudest sample is *peak* (1.0 = one
    voice at full scale), and its gain."""
    table = np.asarray(board.volumes)
    n = int(np.searchsorted(-table, -peak, "right")) - 1
    n = max(0, min(n, 127))
    return n, float(table[n])


def _piece_bytes(board, plan_, piece, pcm, total, loops):
    """The samples of *piece* of the song *pcm* (at the plan's speed)."""
    k = plan_.rate * _tick(board)
    at = int(round(piece.first * k)) + np.arange(piece.samples)
    if loops:
        out = pcm[at % len(pcm)]
    else:
        out = np.where(at < len(pcm), pcm[np.minimum(at, len(pcm) - 1)], 0.0)
    return chips.encode(plan_.fmt, out)


def song_samples(board, plan_, entry):
    """How many samples at the plan's speed the song *entry* is, its last tick
    filled up."""
    last = plan_.pieces[entry][-1]
    return int(round((last.first + last.ticks) * plan_.rate * _tick(board)))


class _Program:
    """U7 while it is being changed: hands out free bytes."""

    def __init__(self, board, songs):
        self.base, self.data = board.base, bytearray(board.u7)
        self.free = free_program(board, songs)

    def put(self, at, data):
        self.data[at - self.base:at - self.base + len(data)] = data

    def take(self, size, keep=0):
        """*size* bytes in one stretch, from the smallest that has them."""
        found = [s for s in self.free if s[1] - s[0] >= size + keep]
        if not found:
            raise SoundChipError(
                "The sound program chip (U7) has no room for this many songs. "
                "Put one of the original songs back.")
        a, z = min(found, key=lambda s: s[1] - s[0])
        self.free.remove((a, z))
        if a + size < z:
            self.free.append((a + size, z))
        return a

    def track(self, steps, back):
        """Write *steps* (byte strings), over several stretches when one is
        too small, then a jump to step number *back*, or an end.  The address
        of the first."""
        where, i = [], 0
        jump = None
        while i < len(steps):
            if not self.free:
                self.take(4)            # raises
            a, z = max(self.free, key=lambda s: s[1] - s[0])
            if z - a < len(steps[i]) + 3:
                self.take(z - a + 1)    # raises
            self.free.remove((a, z))
            if jump is not None:
                self.put(jump, _word(a))
            while i < len(steps) and z - a >= len(steps[i]) + 3:
                self.put(a, steps[i])
                where.append(a)
                a += len(steps[i])
                i += 1
            self.put(a, b"\x02\x00\x00")
            jump = a + 1
            if a + 3 < z:
                self.free.append((a + 3, z))
        if back is None:
            self.put(jump - 1, b"\x0f")
        else:
            self.put(jump, _word(where[back]))
        return where[0]


def _word(v):
    return bytes((v >> 8, v & 0xFF))


def _voice(board):
    use, voices = board.voice_use(), list(board.song_voices())
    return min(voices, key=lambda v: (use[v], v))


def build(board, sounds, plan_=None, songs=None):
    """``{chip: new bytes}`` of the chips that change.

    *sounds*: ``{recording key: its new bytes}``.  *songs*: ``{entry: (samples
    at the plan's speed, 1.0 = one voice at full scale; loops)}``."""
    data = {n: bytearray(c.data) for n, c in board.chips.items()}
    for key, new in sounds.items():
        rec = board.recordings[key]
        if len(new) != rec.size:
            raise SoundChipError("%s has the wrong length." % rec.stem)
        data[rec.chip][rec.start:rec.end] = new
    if songs:
        program, voice = _Program(board, songs), _voice(board)
        for entry in sorted(songs, key=lambda e: e.number):
            pcm, loops = songs[entry]
            peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
            step, gain = _song_level(board, peak)
            pcm = np.asarray(pcm, np.float64) * (32640.0 / max(gain, 1e-6))
            pieces = plan_.pieces[entry]
            list_at = program.take(2)
            total = sum(p.ticks for p in pieces)
            steps = [bytes((0x0E, TEMPO))]
            for p in pieces:
                new = _piece_bytes(board, plan_, p, pcm, total, loops)
                data[p.chip][p.start:p.start + len(new)] = new
                at = program.take(board.rec_size)
                program.put(at, board.make_record(
                    plan_.fmt, p.chip, p.start, p.samples))
                steps += [b"\x05" + _word(at), bytes((0x09, step))]
                if board.wide.get(1):
                    steps.append(bytes((1, plan_.note)) + _word(p.ticks))
                else:
                    steps.append(bytes((1, plan_.note, 1)))
                    if p.ticks > 1:
                        steps.append(b"\x0d" + _word(p.ticks - 1))
            program.put(list_at, _word(program.track(
                steps, 1 if loops else None)))
            for command in entry.commands:
                program.put(board.command_at(*command) + 2,
                            _word(1 << voice) + _word(list_at))
        data[7] = program.data
    return {n: bytes(d) for n, d in data.items() if d != board.chips[n].data}


def check(board, changed, sounds, songs=()):
    """Read the new chips as the game does: every sound and song that was not
    replaced must be what it was, or :class:`SoundChipError`."""
    again = chips.board_of({n: c._replace(data=changed.get(n, c.data))
                            for n, c in board.chips.items()})
    now = {c: e for e in again.entries.values() for c in e.commands}
    songs = set(songs)

    def program(b, e):
        return [b.u7[a - b.base:z - b.base] for a, z in e.spans]
    for e in board.entries.values():
        for command in e.commands:
            new = now.get(command)
            if e in songs:
                ok = new is not None and len(new.voices) == 1 and new.recs \
                    and new.clean
            else:
                ok = new is not None and new.recs == e.recs \
                    and new.voices == e.voices and new.spans == e.spans \
                    and program(again, new) == program(board, e)
            if not ok:
                raise SoundChipError(
                    "Sound command %s did not read back right from the new "
                    "chips." % chips.command_name(*command))
    for key, r in board.recordings.items():
        if not r.entries - songs and key not in sounds:
            continue
        want = sounds.get(key) or board.raw(r)
        if again.raw(r) != want:
            raise SoundChipError("A sound (%s) did not read back right from "
                                 "the new chips." % r.stem)
    return again
