"""The sound chips of Data East, Sega and Stern Whitestar games: what is in
them and how it plays (PAD-2712).

Two sound boards share one sound program design, so one reader covers both:

* **6809 + BSMT2000** (Batman 1991 to Terminator 3 2003): U7 is program and
  tables, U17 / U21 / U36 / U37 hold the recordings.
* **ARM** (Lord of the Rings 2003 to NASCAR 2005): the same tables in U7, which
  is data only, with other recording formats.

*Commands.*  The game asks for sounds by number.  A table in U7 has six bytes a
number: type (1 song, 2 effect or callout, 0x0B more tracks), a flag, a mask
with one bit per voice and the address of a list of tracks, one per bit.

*Tracks* are lists of steps: pick a recording (05), set the volume (09, where 0
is loudest), play a note for so long (01), wait (0D), jump (02), end (0F) ...
A callout is one recording played once.  **A song is a score**: a dozen tracks
playing short instrument recordings, so it has no recording of its own.

*Recordings* are named by records in U7 (:class:`Rec`).

Speeds were measured in PinMAME: note 0x30 plays 24000 samples a second, twelve
notes are an octave, and a track counts 489 * tempo / 256 ticks a second.

Capcom's board is another one altogether: :mod:`.capcom_sound`.
"""

import collections
import re
import zipfile

import numpy as np

from ...core.longpath import ext as _lp

DATA_CHIPS = (17, 21, 36, 37)
#: how a recording is stored: signed bytes, 16-bit big-endian, the 6809
#: board's own ADPCM and the ARM board's (standard IMA, high half first)
PCM8, PCM16, ADPCM, IMA = "pcm8", "pcm16", "adpcm", "ima"

MIX_RATE = 24000
ADPCM_RATE = 8000
TICKS = 489 / 256.0             # a second, times the tempo
#: the ARM board counts a little faster: measured against its own samples,
#: over 3 s recordings chained end to end
ARM_TICKS = TICKS * 1.0056
DEFAULT_TEMPO = 0x64
SONG, EFFECT, MORE = 1, 2, 0x0B
FULL_RATE_NOTE = 0x30

_WINDOW = 0x100000              # each chip's share of the address space
_BANK = 0x10000

#: bytes of each step, itself included
_LEN = {0: 2, 1: 3, 2: 3, 3: 2, 4: 1, 5: 3, 6: 2, 7: 3, 8: 1, 9: 2, 0xA: 3,
        0xB: 3, 0xC: 4, 0xD: 3, 0xE: 2, 0xF: 1, 0x17: 3, 0x18: 2, 0x19: 2,
        0x1A: 4, 0x1B: 3, 0x1C: 2, 0x1D: 3, 0x1E: 2, 0x1F: 11, 0x20: 2,
        0x21: 2, 0x22: 2, 0x2A: 3, 0x2B: 3, 0x2C: 3, 0x2D: 3}

_CHIP_NAME = re.compile(r"u(7|17|21|36|37)(?!\d)", re.I)


class SoundChipError(Exception):
    """The zip has no sound chips this can read, or a change does not fit."""


#: One record of U7: a recording as a track names it.  *start* and *size* are
#: bytes on the chip, *loop* the sample it goes back to at the end or None.
Rec = collections.namedtuple("Rec", "addr fmt chip start size loop")


class Recording:
    """A stretch of a chip that records name, and the entries that play it."""

    def __init__(self, fmt, chip, start, end):
        self.fmt, self.chip, self.start, self.end = fmt, chip, start, end
        self.recs, self.entries = set(), set()
        self.notes = collections.Counter()

    @property
    def key(self):
        return self.chip, self.start

    @property
    def stem(self):
        return "u%d_%06x" % self.key

    @property
    def size(self):
        return self.end - self.start

    @property
    def samples(self):
        return samples_in(self.fmt, self.size)

    @property
    def rate(self):
        """Samples a second at the note it is played at most."""
        if self.fmt == ADPCM:
            return ADPCM_RATE
        if not self.notes:
            return note_rate(FULL_RATE_NOTE)
        best = max(self.notes.items(), key=lambda kv: (kv[1], kv[0]))[0]
        return max(1000, min(96000, note_rate(best)))

    @property
    def seconds(self):
        return self.samples / self.rate


class Entry:
    """A list of tracks: a song, a callout or an effect.  *commands* are the
    numbers that play it, as ``(table, number)``."""

    def __init__(self, ptr, mask):
        self.ptr, self.mask = ptr, mask
        self.commands, self.types = [], set()
        self.voices = []            # (voice, track address)
        self.recs, self.spans = set(), []
        self.clean = True           # every step of its tracks was known

    @property
    def is_song(self):
        return SONG in self.types

    @property
    def number(self):
        table, n = self.commands[0]
        return table << 8 | n

    @property
    def stem(self):
        return "song_%03x" % self.number


def command_name(table, number):
    return "%x%02x" % (table, number) if table else "%02x" % number


def note_rate(note):
    """Samples a second at *note* (may be a fraction)."""
    return MIX_RATE * 2.0 ** ((note - FULL_RATE_NOTE) / 12.0)


def samples_in(fmt, size):
    return {PCM8: size, PCM16: size // 2}.get(fmt, 2 * size)


# -- the chips --------------------------------------------------------------

Chip = collections.namedtuple("Chip", "name data")


def read_chips(source):
    """``{7: Chip, 17: ...}`` of the zip *source*, or of ``[(name, bytes)]``.
    A chip may sit in a folder of the zip."""
    if isinstance(source, str):
        try:
            with zipfile.ZipFile(_lp(source)) as z:
                files = [(i.filename, z.read(i)) for i in z.infolist()
                         if not i.is_dir()
                         and _CHIP_NAME.search(_base(i.filename))]
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as e:
            raise SoundChipError("The zip can't be read: %s" % e)
    else:
        files = list(source)
    chips = {}
    for name, data in files:
        found = _CHIP_NAME.findall(_base(name))
        # the game chips are U-something too, but none of them is one of these
        if found and data and int(found[-1]) not in chips:
            chips[int(found[-1])] = Chip(name, bytes(data))
    return chips


def _base(name):
    return name.replace("\\", "/").rsplit("/", 1)[-1]


OLD_BOARD = ("This game has an older sound board, which makes its music on a "
             "synthesizer chip. Its sounds cannot be replaced yet.")


def read_board(source):
    """The :class:`Board` of a zip, or :class:`SoundChipError`."""
    chips = read_chips(source)
    if 7 not in chips or not any(u in chips for u in DATA_CHIPS):
        if isinstance(source, str) and _older(source):
            raise SoundChipError(OLD_BOARD)
        raise SoundChipError("The zip has no sound chips (U7, U17, U21, U36, "
                             "U37) in it.")
    return board_of(chips)


def _older(path):
    try:
        with zipfile.ZipFile(_lp(path)) as z:
            names = [_base(n).lower() for n in z.namelist()]
    except (OSError, zipfile.BadZipFile):
        return False
    return any(re.search(r"f[4-7]\.rom$", n) for n in names)


def board_of(chips):
    u7 = chips[7].data
    try:
        if u7[:2] == b"\x00\x0d":
            return ArmBoard(chips)
        if len(u7) in (0x8000, 0x10000):
            return BsmtBoard(chips)
    except (IndexError, ValueError):
        pass
    raise SoundChipError("The sound program in %s is not one PAD knows."
                         % _base(chips[7].name))


# -- the reader -------------------------------------------------------------

class Board:
    """What the chips hold.  Subclasses know the records and where the
    tables are."""

    kind = ""
    max_bank = _BANK            # the longest one record can be, in bytes
    song_fmts = (PCM8,)
    rec_size = 8

    #: how many ticks a second, times the tempo
    ticks = TICKS

    def __init__(self, chips):
        self.chips = chips
        self.u7 = chips[7].data
        self.base = 0
        self.wide = {}
        self.unknown = collections.Counter()
        self.entries = {}
        self.recordings = {}
        self._rec_of = {}
        self.volumes = _volume_table(self.u7)
        self._find_tables()
        self._walk()

    # bytes and words of U7, by address
    def b(self, a):
        if a < self.base:
            raise IndexError(a)
        return self.u7[a - self.base]

    def w(self, a):
        return self.b(a) << 8 | self.b(a + 1)

    def _find_tables(self):
        raise NotImplementedError

    def _record(self, addr, voice):
        raise NotImplementedError

    def make_record(self, fmt, chip, start, samples, loop=None):
        raise NotImplementedError

    @property
    def clean(self):
        """Did every track read through?  Only then is a recording no track
        names known to be unused."""
        return not self.unknown

    def step_len(self, o, at):
        n = _LEN[o]
        if self.wide.get(o) and not (o == 1 and self.b(at + 1) & 0x80):
            n += 1
        return n

    # -- walking the tracks

    def _walk(self):
        for ti, table in enumerate(self.tables):
            for i in range(256):
                a = table + 6 * i
                if a + 6 > self.base + len(self.u7):
                    break
                kind = self.b(a)
                if kind > 0x0D:
                    self.unknown["command type"] += 1
                    break
                if kind not in (SONG, EFFECT, MORE):
                    continue
                mask, ptr = self.w(a + 2) & 0xFFF, self.w(a + 4)
                entry = self.entries.get((ptr, mask))
                if entry is None:
                    entry = self.entries[ptr, mask] = Entry(ptr, mask)
                    self._entry(entry)
                entry.commands.append((ti, i))
                entry.types.add(kind)
        self._group()

    def _entry(self, entry):
        p = entry.ptr
        used, before = set(), sum(self.unknown.values())
        for v in range(12):
            if not entry.mask >> v & 1:
                continue
            try:
                track = self.w(p)
                used.update((p, p + 1))
                entry.voices.append((v, track))
                self._track(track, v, entry, used)
            except IndexError:
                self.unknown["address"] += 1
            p += 2
        entry.spans = _spans(used)
        entry.clean = sum(self.unknown.values()) == before

    def _track(self, p, voice, entry, used):
        seen, todo = set(), [(p, None)]
        while todo:
            p, rec = todo.pop()
            shift = 0
            while p not in seen:
                seen.add(p)
                o = self.b(p)
                if o not in _LEN:
                    self.unknown["step %02x" % o] += 1
                    break
                n = self.step_len(o, p)
                self.b(p + n - 1)
                used.update(range(p, p + n))
                if o == 5:
                    rec = self._rec(self.w(p + 1), voice)
                    entry.recs.add(rec)
                elif o == 1 and rec:
                    self._notes[rec][(self.b(p + 1) & 0x7F) + shift] += 1
                elif o == 0xA:
                    shift += _signed(self.w(p + 1)) / 256.0
                elif o == 0xB:
                    shift = _signed(self.w(p + 1)) / 256.0
                if o in (0xF, 8):
                    break
                if o == 2:
                    p = self.w(p + 1)
                    continue
                if o == 7:
                    todo.append((p + 3, rec))
                    p = self.w(p + 1)
                    continue
                p += n

    _notes = None

    def _rec(self, addr, voice):
        if self._notes is None:
            self._notes = collections.defaultdict(collections.Counter)
        rec = self._record(addr, voice)
        self.b(addr + self.rec_size - 1)
        return rec

    def _group(self):
        """Records to recordings: those that share bytes are one."""
        by_chip = collections.defaultdict(list)
        users = collections.defaultdict(set)
        for e in self.entries.values():
            for r in e.recs:
                users[r].add(e)
        for r in users:
            size = len(self.chips[r.chip].data) if r.chip in self.chips else 0
            if r.size <= 0 or r.start + r.size > size:
                self.unknown["record"] += 1
                continue
            by_chip[r.chip].append(r)
        for chip, recs in by_chip.items():
            recs.sort(key=lambda r: (r.start, -r.size))
            now = None
            for r in recs:
                end = r.start + r.size
                if now is None or r.start >= now.end:
                    now = Recording(r.fmt, chip, r.start, end)
                    self.recordings[now.key] = now
                elif r.fmt != now.fmt:
                    self.unknown["overlap"] += 1
                now.end = max(now.end, end)
                now.recs.add(r)
                now.entries |= users[r]
                now.notes += self._notes[r]
                self._rec_of[r] = now

    # -- what there is

    def command_at(self, table, number):
        """Where in U7 the six bytes of a command are, as an address."""
        return self.tables[table] + 6 * number

    @property
    def table_spans(self):
        return [(t, t + 6 * 256) for t in self.tables]

    def recording_of(self, rec):
        return self._rec_of.get(rec)

    def songs(self):
        return sorted((e for e in self.entries.values()
                       if e.is_song and e.recs),
                      key=lambda e: e.number)

    def sounds(self):
        return [self.recordings[k] for k in sorted(self.recordings)]

    def raw(self, recording):
        return self.chips[recording.chip].data[recording.start:recording.end]

    def voice_use(self):
        """How many effects play on each voice."""
        use = collections.Counter()
        for e in self.entries.values():
            if e.types - {SONG}:
                use.update(v for v, _t in e.voices)
        return use

    def song_voices(self):
        """The voices a recording can be played on at any speed."""
        return range(12)


def _signed(w):
    return w - 0x10000 if w & 0x8000 else w


def _spans(addresses):
    """``[(start, end)]`` of a set of numbers."""
    out = []
    for a in sorted(addresses):
        if out and out[-1][1] == a:
            out[-1][1] = a + 1
        else:
            out.append([a, a + 1])
    return [tuple(s) for s in out]


def _volume_table(u7):
    """The 128 loudness steps of the sound program, 0 the loudest, as gains;
    a curve like it when the program has none this can find."""
    d = np.frombuffer(u7, np.uint8).astype(np.int32)
    words = d[:-1] << 8 | d[1:]
    starts = np.flatnonzero((words[:-254] >= 0x4000) & (words[254:] < 8)
                            & (words[252:-2] < 8))
    for s in starts:
        t = words[s:s + 256:2]
        if len(t) == 128 and (np.diff(t) <= 0).all() and t[0] > t[1] \
                and t[64] > 200:
            return t / 32768.0
    return 1.25 * ((128 - np.arange(128)) / 128.0) ** 2


def bank_number(b):
    """The 64 KB bank a record's bank byte names."""
    return (b & 7) | (b & 0x18) << 1 | (b & 0x20) >> 2


_BANK_BYTE = {bank_number(b): b for b in range(0x3F, -1, -1)}


class BsmtBoard(Board):
    """6809 + BSMT2000."""

    kind = "bsmt"

    def _find_tables(self):
        d = self.u7
        self.base = 0x10000 - len(d)

        def word(at):
            return d[at] << 8 | d[at + 1]
        tables = [m.start() for m in re.finditer(
            rb"\x86\x02\x3d\x8e..\x30\x8b\xec\x84\x34\x06", d, re.S)]
        if len(tables) < 2:
            raise ValueError("no step table")
        ops = word(tables[1] + 4)
        self.tables = [word(m.end()) for m in
                       re.finditer(rb"\x86\x06\x3d\xc3", d)]
        if not self.tables:
            raise ValueError("no command table")
        for o in (0, 1):
            h = self.w(ops + 2 * o) - self.base
            self.wide[o] = b"\x10\x83\xff\xf3" in d[h:h + 150]
        # step 05 calls a routine per voice: the ones that are the ADPCM
        # voice's own come after the PCM ones
        h = self.w(ops + 10) - self.base
        at = word(d.index(b"\x86\x02\x3d\x8e", h) + 4)
        calls = []
        while len(calls) < 13:
            v = self.w(at + 2 * len(calls))
            if not self.base <= v < 0xFFFF:
                break
            calls.append(v)
        common = collections.Counter(calls[:9]).most_common(1)[0][0]
        self.pcm_voices = 0
        while self.pcm_voices < len(calls) \
                and calls[self.pcm_voices] == common:
            self.pcm_voices += 1

    def _record(self, addr, voice):
        start, end = self.w(addr), self.w(addr + 2)
        if voice >= self.pcm_voices:
            fmt, loop, bank = ADPCM, None, bank_number(self.b(addr + 4))
        else:
            fmt, loop, bank = PCM8, self.w(addr + 4), \
                bank_number(self.b(addr + 7))
            loop = loop - start if start <= loop < end - 1 else None
        chip, at = DATA_CHIPS[bank >> 4], (bank & 15) << 16 | start
        size = len(self.chips[chip].data) if chip in self.chips else 0
        if size:
            at %= size          # a smaller chip repeats
        return Rec(addr, fmt, chip, at, end - start, loop)

    def song_voices(self):
        return range(min(self.pcm_voices, 12))

    def make_record(self, fmt, chip, start, samples, loop=None):
        """The bytes of a record that plays *samples* from *start* once."""
        low, bank = start & 0xFFFF, DATA_CHIPS.index(chip) << 4 | start >> 16
        end = low + samples
        if end > 0xFFFF:
            raise SoundChipError("A piece runs over the end of its bank.")
        words = (low, end, end - 1 if loop is None else low + loop)
        return b"".join(w.to_bytes(2, "big") for w in words) \
            + bytes((0x3C, _BANK_BYTE[bank]))


#: the ARM board's address lines: A0 and A21 pick the chip
_ARM_CHIP = {0: 37, 1: 21, 0x200000: 36, 0x200001: 17}
_ARM_BASE = {u: 0x20400000 if u in (37, 21) else 0x20600000
             for u in DATA_CHIPS}


class ArmBoard(Board):
    """The ARM board.  LOTR and Ripley's have 8-byte records like the older
    board's, the later games 18-byte ones."""

    kind = "arm"
    song_fmts = (IMA, PCM8)
    ticks = ARM_TICKS

    def _find_tables(self):
        self.new = b"NEWPATCH" in self.u7[:64]
        self.rec_size = 18 if self.new else 8
        first = 0x34 if self.new else 0x2C
        self.tables = [first, first + 0x600]
        self.max_bank = _WINDOW if self.new else _BANK
        self.pcm_voices = 12

    def _long(self, a):
        return self.w(a) << 16 | self.w(a + 2)

    def _record(self, addr, voice):
        if not self.new:
            start, end, loop = (self.w(addr + 2 * i) for i in range(3))
            b = self.b(addr + 7)
            chip = DATA_CHIPS[b >> 3 & 3]
            at = (b & 7 | (b & 0x20) >> 2) << 16 | start
            fmt = IMA if b & 0x80 else PCM8
            loop = loop - start if fmt == PCM8 and start <= loop < end - 1 \
                else None
            return Rec(addr, fmt, chip, self._at(chip, at), end - start, loop)
        start, end, loop, base = (self._long(addr + 4 * i) for i in range(4))
        code = self.b(addr + 17)
        chip = _ARM_CHIP[base & 0x200001]
        first = (base & 0x1FFFFF) >> 1
        length = end - start
        if code & 0x80:
            return Rec(addr, IMA, chip, self._at(chip, first + start // 2),
                       (length + 1) // 2, None)
        unit, fmt = (2, PCM16) if code == 0x10 else (1, PCM8)
        loop = loop - start if start <= loop < end - 1 else None
        return Rec(addr, fmt, chip, self._at(chip, first + unit * start),
                   unit * length, loop)

    def _at(self, chip, at):
        size = len(self.chips[chip].data) if chip in self.chips else 0
        return at % size if size else at

    def make_record(self, fmt, chip, start, samples, loop=None):
        if not self.new:
            low, bank = start & 0xFFFF, start >> 16
            size = samples if fmt == PCM8 else (samples + 1) // 2
            end = low + size
            if end > 0xFFFF:
                raise SoundChipError("A piece runs over the end of its bank.")
            code = bank & 7 | (bank & 8) << 2 | DATA_CHIPS.index(chip) << 3
            if fmt == IMA:
                code |= 0x80
            back = end - 1 if loop is None else low + loop
            return b"".join(w.to_bytes(2, "big") for w in (low, end, back)) \
                + bytes((0x3C, code))
        first = start * 2 if fmt == IMA else start
        end = first + samples
        back = end - 1 if loop is None else first + loop
        base = _ARM_BASE[chip] | (1 if chip in (21, 17) else 0)
        return b"".join(w.to_bytes(4, "big")
                        for w in (first, end, back, base)) \
            + bytes((0x3C, 0x80 if fmt == IMA else 8))


# -- sample formats ---------------------------------------------------------

_BSMT_STEP = (154, 154, 128, 102, 77, 58, 58, 58, 58, 58, 58, 58, 77, 102,
              128, 154)
_IMA_INDEX = (-1, -1, -1, -1, 2, 4, 6, 8)
_IMA_STEP = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41,
    45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190,
    209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
    876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499,
    2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845,
    8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385,
    24623, 27086, 29794, 32767)


def _bsmt_step(half, value, delta):
    v = half - 16 if half & 8 else half
    value += delta * v
    if v > 0:
        value += delta >> 1
    elif v < 0:
        value -= (delta + 1) >> 1
    value = -32768 if value < -32768 else 32767 if value > 32767 else value
    delta = delta * _BSMT_STEP[v + 8] >> 6
    return value, 1 if delta < 1 else 2000 if delta > 2000 else delta


def _ima_step(half, value, index):
    step = _IMA_STEP[index]
    d = step >> 3
    if half & 4:
        d += step
    if half & 2:
        d += step >> 1
    if half & 1:
        d += step >> 2
    value = max(-32768, value - d) if half & 8 else min(32767, value + d)
    index += _IMA_INDEX[half & 7]
    return value, 0 if index < 0 else 88 if index > 88 else index


def _halves(data, step, state):
    value, out = 0, np.empty(2 * len(data), np.int16)
    k = 0
    for byte in data:
        value, state = step(byte >> 4, value, state)
        out[k] = value
        value, state = step(byte & 15, value, state)
        out[k + 1] = value
        k += 2
    return out


def decode(fmt, data):
    """The bytes of a recording as 16-bit samples."""
    if fmt == PCM8:
        return np.frombuffer(data, np.int8).astype(np.int16) << 8
    if fmt == PCM16:
        return np.frombuffer(data[:len(data) & ~1], ">i2").astype(np.int16)
    if fmt == ADPCM:
        return _halves(data, _bsmt_step, 10)
    return _halves(data, _ima_step, 0)


def encode(fmt, pcm):
    """16-bit samples (any numbers) as the bytes of a recording."""
    pcm = np.clip(np.round(np.asarray(pcm, np.float64)), -32768, 32767)
    if fmt == PCM8:
        return np.clip(np.round(pcm / 256), -128, 127).astype(
            np.int8).tobytes()
    if fmt == PCM16:
        return pcm.astype(">i2").tobytes()
    wanted = pcm.astype(int).tolist()
    if len(wanted) & 1:
        wanted.append(0)
    halves, value = [], 0
    if fmt == ADPCM:
        delta = 10
        for s in wanted:
            v = round((s - value) / delta)
            tries = [_bsmt_step(q & 15, value, delta) + (q & 15,)
                     for q in {max(-8, min(7, v + k)) for k in (-1, 0, 1)}]
            value, delta, half = min(
                tries, key=lambda t: (abs(t[0] - s), t[2]))
            halves.append(half)
    else:
        index = 0
        for s in wanted:
            step, d = _IMA_STEP[index], s - value
            half, d = (8, -d) if d < 0 else (0, d)
            if d >= step:
                half, d = half | 4, d - step
            if d >= step >> 1:
                half, d = half | 2, d - (step >> 1)
            if d >= step >> 2:
                half |= 1
            value, index = _ima_step(half, value, index)
            halves.append(half)
    return bytes(a << 4 | b for a, b in zip(halves[::2], halves[1::2]))


# -- playing a song ---------------------------------------------------------

_LONGEST = 180.0


class _Voice:
    """One track, step by step, as the sound program runs it."""

    def __init__(self, board, voice, track, variables):
        self.board, self.voice, self.p = board, voice, track
        self.vars = variables
        self.t = 0
        self.loops, self.calls = [], []
        self.shift, self.level = 0, 0
        self.slide = None
        self.events, self.tempos = [], []
        self.seen, self.loop_end = {}, None
        self.ended = False

    def _wait(self, n):
        if n >= 0xFFF3:
            n = self.vars.get(n - 0xFFF3, 1)
        self.t += n

    def _dur(self, o, at):
        """A wait of step *o* at *at*: a word on the later games."""
        return self.board.w(at) if self.board.wide.get(o) else \
            self.board.b(at)

    def run(self, most):
        steps = 0
        while self.t < most and steps < 200000 and self.loop_end is None:
            steps += 1
            try:
                if not self._step():
                    break
            except IndexError:
                break
        return self

    def _step(self):
        bd, p = self.board, self.p
        o = bd.b(p)
        if o not in _LEN or o == 0x0F:
            self.events.append((self.t, "end", 0))
            self.ended = True
            return False
        if not self.calls:
            self.seen.setdefault(p, self.t)
        self.p = p + bd.step_len(o, p)
        add = self.events.append
        if o == 0:
            add((self.t, "off", 0))
            self._wait(self._dur(0, p + 1))
        elif o in (1, 0x0C):
            note = bd.b(p + 1)
            add((self.t, "on", ((note & 0x7F if o == 1 else note) << 8)
                 + self.shift))
            if o == 0x0C:
                self._wait(bd.w(p + 2))
            elif note & 0x80:
                self._wait(bd.b(p + 2))
            else:
                self._wait(self._dur(1, p + 2))
        elif o == 2:
            target = bd.w(p + 1)
            if not self.calls:
                before = self.seen.get(target)
                if before is not None and self.t > before:
                    self.loop_end = self.t
            self.p = target
        elif o == 3:
            self.loops.append([bd.b(p + 1), self.p])
        elif o == 4:
            if self.loops:
                self.loops[-1][0] = self.loops[-1][0] - 1 & 0xFF
                if self.loops[-1][0]:
                    self.p = self.loops[-1][1]
                else:
                    self.loops.pop()
        elif o == 5:
            self.level = 0
            add((self.t, "rec", bd._rec(bd.w(p + 1), self.voice)))
        elif o == 7:
            self.calls.append(self.p)
            self.p = bd.w(p + 1)
        elif o == 8:
            if not self.calls:
                return False
            self.p = self.calls.pop()
        elif o == 9:
            self.level = self.level + bd.b(p + 1) & 0xFF
            add((self.t, "level", self.level))
        elif o == 0x0A:
            self.shift += _signed(bd.w(p + 1))
        elif o == 0x0B:
            self.shift = _signed(bd.w(p + 1))
        elif o == 0x0D:
            self._wait(bd.w(p + 1))
        elif o in (0x0E, 0x20):
            self.tempos.append((self.t, bd.b(p + 1), o == 0x20))
        elif o == 0x1A:
            self.vars[bd.b(p + 1)] = bd.w(p + 2)
        elif o == 0x1B:
            v = bd.b(p + 1)
            self.vars[v] = self.vars.get(v, 0) + bd.b(p + 2)
        elif o == 0x1F:
            pitch = bd.w(p + 1)
            for _ in range(bd.w(p + 3)):
                pitch = pitch + bd.w(p + 5) & 0xFFFF
                add((self.t, "pitch", pitch + self.shift))
                self.t += 4
            pitch = pitch + bd.w(p + 9) & 0xFFFF
            add((self.t, "pitch", pitch + self.shift))
            self._wait(bd.w(p + 7))
        return True


def _clock(tempos, rate):
    """Ticks to seconds, for the tempo changes ``[(tick, value, add)]``."""
    marks, tempo = [], DEFAULT_TEMPO
    at, seconds = 0, 0.0
    tempos = sorted(tempos, key=lambda t: t[0])
    if tempos and not tempos[0][2]:
        tempo = tempos[0][1] or DEFAULT_TEMPO
    marks.append((0, 0.0, tempo))
    for tick, value, add in tempos:
        seconds += (tick - at) / (rate * tempo)
        at = tick
        tempo = (tempo + value & 0xFF if add else value) or 1
        marks.append((at, seconds, tempo))
    ticks = np.array([m[0] for m in marks])

    def when(tick):
        at, seconds, tempo = marks[
            int(np.searchsorted(ticks, tick, "right")) - 1]
        return seconds + (tick - at) / (rate * tempo)
    return when


def _score(board, entry, longest):
    """``(voices, when, end tick, seconds, loops, variables)`` of a song."""
    most = longest * board.ticks * 160        # ticks at the fastest tempo in use
    variables = {}
    voices = [_Voice(board, v, t, variables).run(most)
              for v, t in entry.voices]
    when = _clock([t for v in voices for t in v.tempos], board.ticks)
    loops = any(v.loop_end is not None or v.t >= most for v in voices)
    end = max([v.t if v.loop_end is None else v.loop_end for v in voices]
              or [0])
    seconds = min(longest, when(end)) if end else 0.0
    return voices, when, end, seconds, loops, variables


def length(board, entry, longest=_LONGEST):
    """``(seconds, loops)`` of the song *entry* once through."""
    return _score(board, entry, longest)[3:5]


def play(board, entry, longest=_LONGEST):
    """``(samples, loops)``: the song *entry* once through, 1.0 = one voice at
    full scale, at :data:`MIX_RATE`.  *loops*: does it start over at the end?"""
    voices, when, end, seconds, loops, variables = _score(board, entry,
                                                          longest)
    out = np.zeros(int(seconds * MIX_RATE) + 1, np.float32)
    decoded = {}
    for v in voices:
        if v.loop_end is not None and v.loop_end < end:
            # a shorter part goes round again until the longest is through
            again = _Voice(board, v.voice, v.p, variables)
            again.t, again.shift, again.level = v.t, v.shift, v.level
            while again.t < end:
                before = again.t
                again.loop_end, again.seen = None, {}
                again.run(end)
                if again.t == before:
                    break
            v.events += again.events
        _mix(board, v.events, when, out, decoded)
    return out, loops


def _mix(board, events, when, out, decoded):
    data = rec = None
    pos, pitch, gain, on = 0.0, 0, 0.0, False
    times = [min(len(out), int(when(e[0]) * MIX_RATE)) for e in events]
    times.append(len(out))
    for n, (_tick, kind, value) in enumerate(events):
        if kind == "rec":
            rec, on = value, False
            data = decoded.get(rec)
            if data is None:
                chip = board.chips.get(rec.chip)
                raw = chip.data[rec.start:rec.start + rec.size] \
                    if chip and rec.size > 0 else b""
                data = decoded[rec] = decode(rec.fmt, raw).astype(
                    np.float32) / 32768.0
        elif kind == "level":
            gain = float(board.volumes[min(value, 127)])
        elif kind == "on":
            pos, pitch, on = 0.0, value, True
        elif kind == "pitch":
            pitch = value
        else:
            on = False
        count = times[n + 1] - times[n]
        if not on or count <= 0 or data is None or not len(data):
            continue
        step = (ADPCM_RATE if rec.fmt == ADPCM
                else note_rate(pitch / 256.0)) / MIX_RATE
        at = pos + step * np.arange(count)
        pos += step * count
        if rec.loop is not None:
            back = float(rec.loop)
            at = np.where(at < len(data), at,
                          back + (at - back) % (len(data) - back))
        else:
            at = at[:int(np.searchsorted(at, len(data) - 1))]
            if not len(at):
                on = False
                continue
        i = at.astype(np.int64)
        j = np.minimum(i + 1, len(data) - 1)
        part = at - i
        out[times[n]:times[n] + len(at)] += gain * (
            data[i] * (1 - part) + data[j] * part)
