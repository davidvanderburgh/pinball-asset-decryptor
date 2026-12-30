"""The sound format of the Pinball 2000 sound board: DCS, the 1994+ frames.

One sound is ``u16 frames``, a 16-byte header and a bitstream.  A frame is 240
samples at 31250 Hz: up to 16 bands of frequency values, each band packed with
one of six codebooks (or plain integers) and one step size.  :func:`decode`
turns a sound into PCM and :func:`encode` packs PCM into a given number of
bytes, so a replacement always fits the place of the sound it replaces.

The format, its codebooks and its tables were worked out by Michael J Roberts
in DCSExplorer (https://github.com/mjrgh/DCSExplorer) and are used under its
licence:

    Copyright 2023 Michael J Roberts.  Redistribution and use in source and
    binary forms, with or without modification, are permitted provided that
    the following conditions are met: 1. Redistributions of source code must
    retain the above copyright notice, this list of conditions and the
    following disclaimer.  2. Redistributions in binary form must reproduce
    the above copyright notice, this list of conditions and the following
    disclaimer in the documentation and/or other materials provided with the
    distribution.  3. Neither the name of the copyright holder nor the names
    of its contributors may be used to endorse or promote products derived
    from this software without specific prior written permission.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS
    IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO,
    THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
    PURPOSE ARE DISCLAIMED.  IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
    CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
    EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
    PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
    PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
    LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
    NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
    SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""

from array import array

import numpy as np

from .dcs_stream import FRAME, HEADER, RATE, frames_of  # noqa: F401

_WINDOW = 256           # samples a frame covers: 16 of them shared with the next
_LAP = _WINDOW - FRAME


class DcsError(Exception):
    pass


class _Damaged(Exception):
    """A frame that can't be: the data ended before it."""


# -- tables -----------------------------------------------------------------

#: How many values each band holds (the first value of a frame, always zero,
#: is not stored).
BANDS = (7, 8, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 32)
_STARTS = tuple(1 + sum(BANDS[:i]) for i in range(16))

#: Codes of the band-type changes: a walk of this list, +1 on a 0 bit and
#: +value on a 1 bit, to an entry over 0x8000 (the change, plus 0x2e).
_TREE = [int(x, 16) for x in (
    "003c 0002 802d 0038 0002 8030 0034 0032 0030 002e 002c 0002 802a 0028 "
    "0026 0024 0022 0020 001e 001a 0012 0008 0006 0004 0002 8038 8023 8025 "
    "803a 0008 0006 0004 0002 8024 8020 8022 8026 801f 0006 0002 801e 0002 "
    "803c 8021 8027 0002 803b 8039 8028 8037 8029 8036 8035 8034 8033 8032 "
    "802b 8031 802c 802f 802e").split()]

#: The codebooks of 1- to 6-bit values, in code order: bits used, then the
#: value plus half the range.  0x80 stands for two zeroes.
_BOOKS = (
    "201 200 180",
    "201 300 302 203 280",
    "205 203 407 500 501 306 304 402 480",
    "30a 306 308 40c 503 50d 40b 405 60f 602 580 60e 700 701 504 309 307",
    "311 30f 40c 518 71d 800 801 606 516 61a 680 413 40d 50a 704 71c "
    "608 515 607 619 410 412 40e 50b 81f 802 705 71b 81e 803 617 609 514",
    "41d 83a 900 901 70c 614 519 527 734 807 839 62b 420 422 41e 615 "
    "70d 733 526 51a 93f 93e 808 710 838 902 903 70e 421 41f 62a 616 "
    "809 837 72f 732 711 51b 525 93d 904 80a 70f 617 629 72e 731 524 "
    "51c 712 836 93c 93b 72d 80b 905 906 628 713 730 618 835 880 72c 523",
)
_LONGEST = (0, 2, 3, 5, 7, 8, 9)
_PAIR = 99              # a "value" no 6-bit code has: two zeroes

#: Band type -> (bits of a value, step code to add), by band.
_XLAT = (
    ((0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (4, 2), (4, 5), (5, 5),
     (5, 9), (5, 13), (6, 13), (6, 17), (6, 21), (7, 25), (7, 29), (8, 29)),
    ((0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (4, 2), (4, 7), (4, 11),
     (5, 11), (5, 15), (5, 19), (5, 23), (6, 23), (6, 27), (6, 31), (7, 31)),
    ((0, 0), (1, 0), (2, 0), (3, 0), (3, 2), (4, 2), (4, 7), (4, 11),
     (5, 11), (5, 15), (5, 19), (5, 23), (6, 23), (6, 27), (6, 31), (7, 35)),
)
#: What the first three bands add to the step code for their own type in the
#: frame before, by the sound's subtype.
_CARRY = ((0,) * 4 + (1,) * 12,
          (0, 0, 0, 0, 1, 2, 3) + (4,) * 9)

#: What each half of a lap is multiplied by when two frames are joined.
_JOIN = np.array([
    0x013c, 0x0734, 0x1090, 0x1cec, 0x2bf6, 0x3d07, 0x4ef6, 0x6029,
    0x6eec, 0x79fa, 0x80df, 0x8405, 0x8463, 0x8326, 0x816e, 0x8030,
], dtype=np.float64) / 32768.0


def _xlat(band):
    return _XLAT[0 if band < 3 else 1 if band < 6 else 2]


def _step(code):
    """The step size of a step code: four to a doubling."""
    return (0x8000, 0x9838, 0xb505, 0xd745)[code & 3] >> (15 - (code >> 2 & 15))


def _expand(book, longest):
    values, bits = [], []
    half = 1 << (longest_index(longest) - 1)
    for word in book.split():
        e = int(word, 16)
        n = 1 << (longest - (e >> 8))
        values += [_PAIR if e & 0x80 else (e & 0xff) - half] * n
        bits += [e >> 8] * n
    return values, bits


def longest_index(longest):
    return _LONGEST.index(longest)


_VALUES, _BITS = [None], [None]
for _w, _book in enumerate(_BOOKS, 1):
    _v, _b = _expand(_book, _LONGEST[_w])
    _VALUES.append(_v)
    _BITS.append(_b)


def _tree_codes():
    """``{change: (code, bits)}`` of :data:`_TREE`."""
    out, todo = {}, [(0, 0, 0)]
    while todo:
        at, code, n = todo.pop()
        if _TREE[at] & 0x8000:
            out[(_TREE[at] & 0xff) - 0x2e] = (code, n)
        else:
            todo += [(at + 1, code << 1, n + 1),
                     (at + _TREE[at], code << 1 | 1, n + 1)]
    return out


_CHANGES = _tree_codes()


# -- reading ----------------------------------------------------------------

def _unpack(data, at):
    """``(frequency values [frames, 256], bytes used, good frames)`` of the
    sound at *at*.  Some sounds name more frames than they have data for: what
    is behind the last good frame stays silent, and *bytes used* ends with it.
    """
    frames = frames_of(data, at)
    header = data[at + 2:at + HEADER]
    if not frames or len(header) < 16:
        raise DcsError("no sound at %#x" % at)
    if not header[0] & 0x80:
        raise DcsError("the sound at %#x is of a kind this can't read" % at)
    carry = _CARRY[1 if (header[1] | header[2]) & 0x80 else 0]
    #: band: (band, first value, values, spacing, [(bits, step)] by type)
    bands, first = [], 1
    for b, h in enumerate(header):
        h &= 0x7f
        if h == 0x7f:
            break
        half = h >> 6 & 1
        n = BANDS[b] >> half
        kinds = [[(bits, float(_step(h + extra + add) if bits else 0))
                  for bits, add in _xlat(b)]
                 for extra in (range(5) if b < 3 else (0,))]
        bands.append((b, first, n, 1 + half, kinds))
        first += n << half
    raw = np.frombuffer(bytes(data[at + HEADER:at + HEADER + frames * 300])
                        + b"\0" * 8, dtype=np.uint8).astype(np.int64)
    # the 32 bits from every byte on
    peek = (raw[:-3] << 24 | raw[1:-2] << 16 | raw[2:-1] << 8
            | raw[3:]).tolist()
    end = (len(peek) - 5) * 8
    out = array("f", bytes(4 * _WINDOW * frames))
    types, tree, pos, base = [0] * 16, _TREE, 0, 0
    frames_read = frames
    values, bitses, longest = _VALUES, _BITS, _LONGEST
    for f in range(frames):
        start = pos
        try:
            extras = (carry[types[0]], carry[types[1]], carry[types[2]])
            for b in range(len(bands)):
                node = 0
                while tree[node] < 0x8000:
                    if peek[pos >> 3] >> (31 - (pos & 7)) & 1:
                        node += tree[node]
                    else:
                        node += 1
                    pos += 1
                t = types[b] + (tree[node] & 0xff) - 0x2e
                if not 0 <= t < 16:
                    raise _Damaged
                types[b] = t
            for b, i, n, gap, kinds in bands:
                t = types[b]
                if not t:
                    continue
                width, step = kinds[extras[b] if b < 3 else 0][t]
                i += base
                stop = i + n * gap
                if width <= 6:
                    val, bits, look = values[width], bitses[width], longest[width]
                    shift, mask = 32 - look, (1 << look) - 1
                    while i < stop:
                        k = peek[pos >> 3] >> (shift - (pos & 7)) & mask
                        pos += bits[k]
                        v = val[k]
                        if v == _PAIR:
                            i += 2 * gap
                        else:
                            if v:
                                out[i] = v * step
                            i += gap
                    if i > stop:
                        raise _Damaged
                else:
                    shift, half = 32 - width, 1 << (width - 1)
                    while i < stop:
                        v = peek[pos >> 3] >> (shift - (pos & 7)) & (2 * half - 1)
                        out[i] = (v - 2 * half if v & half else v) * step
                        pos += width
                        i += gap
                if pos > end:
                    raise _Damaged
        except (_Damaged, IndexError):
            if not f:
                raise DcsError("the sound at %#x is damaged" % at) from None
            out[base:base + _WINDOW] = array("f", bytes(4 * _WINDOW))
            pos, frames_read = start, f
            break
        base += _WINDOW
    return (np.frombuffer(out, dtype=np.float32).reshape(frames, _WINDOW),
            HEADER + (pos + 7 >> 3), frames_read)


def size_of(data, at=0):
    """The bytes the sound at *at* takes."""
    return _unpack(data, at)[1]


def extent(data, at=0):
    """``(bytes, good frames)`` of the sound at *at*."""
    return _unpack(data, at)[1:]


#: What full scale is worth: one unit of a frequency value in PCM.
_GAIN = 1.0


def _to_time(freq):
    """The 256 samples each frame of frequency values is worth."""
    spec = np.zeros((len(freq), _WINDOW // 2 + 1), dtype=np.complex128)
    spec[:, 1:-1] = -(freq[:, 2::2] + 1j * freq[:, 3::2]) / 2
    spec[:, 0] = -freq[:, 1] / 2
    return np.fft.irfft(spec, _WINDOW, axis=1) * _WINDOW


def _to_freq(blocks):
    spec = np.fft.rfft(blocks, axis=1) / _WINDOW
    out = np.zeros((len(blocks), _WINDOW), dtype=np.float64)
    out[:, 2::2] = -2 * spec[:, 1:-1].real
    out[:, 3::2] = -2 * spec[:, 1:-1].imag
    out[:, 1] = -2 * spec[:, 0].real
    return out


def _samples(freq):
    """The sound the frames of frequency values join up to."""
    time = _to_time(freq) * _GAIN
    out = time[:, :FRAME].copy()
    out[:, :_LAP] *= _JOIN
    out[1:, :_LAP] += time[:-1, FRAME:] * _JOIN[::-1]
    return out.reshape(-1)


def decode_part(data, at=0):
    """``(int16 PCM, good frames)`` of the sound at *at*.  The PCM always has
    the length the sound says; behind the good frames it is silence."""
    freq, _used, good = _unpack(data, at)
    return (np.clip(np.rint(_samples(freq)), -32768, 32767).astype(np.int16),
            good)


def decode(data, at=0):
    """The sound at *at* as int16 PCM."""
    return decode_part(data, at)[0]


# -- writing ----------------------------------------------------------------

def _write_tables():
    """Per width: the codes and their lengths by value plus half the range
    (values of 7 bits and more are plain integers), and of two zeroes."""
    codes, lengths, pairs = [None], [None], [None]
    for width in range(1, 9):
        n = 1 << width
        if width > 6:
            codes.append([(v - n // 2) & (n - 1) for v in range(n)])
            lengths.append(np.full(n, width))
            pairs.append(None)
            continue
        longest, code, size = _LONGEST[width], [0] * n, np.zeros(n, int)
        for k, (v, bits) in enumerate(zip(_VALUES[width], _BITS[width])):
            if v == _PAIR:
                pairs[width:] = [(k >> (longest - bits), bits)]
            else:
                code[v + n // 2] = k >> (longest - bits)
                size[v + n // 2] = bits
        codes.append(code)
        lengths.append(size)
        if len(pairs) <= width:
            pairs.append(None)
    return codes, lengths, pairs


_CODE, _LENGTH, _TWO = _write_tables()
_CHANGE_BITS = np.array([_CHANGES.get(d, (0, 10 ** 6))[1]
                         for d in range(-16, 17)])
_STEPS = np.array([_step(c) for c in range(64)], dtype=np.float64)


def _pick_types(high, low, band, base):
    """The smallest band type that holds each frame's values, *high* and *low*
    being each frame's largest and smallest.  None: a frame fits none."""
    table = _xlat(band)
    picks = []
    for extra in ((0, 1) if band < 3 else (0,)):
        pick = np.full(len(high), -1)
        for t in range(15, 0, -1):
            code = base + extra + table[t][1]
            if code > 63:
                continue
            step, half = _STEPS[code], 1 << (table[t][0] - 1)
            top = min(half - 1, 32767 // step)
            bottom = min(half, 32767 // step)
            fits = (np.rint(high / step) <= top) & (np.rint(low / step)
                                                    >= -bottom)
            pick[fits] = t
        still = (np.rint(high / _STEPS[min(base + extra, 63)]) == 0) & (
            np.rint(low / _STEPS[min(base + extra, 63)]) == 0)
        pick[still] = 0
        picks.append(pick)
    if band >= 3:
        types = picks[0]
    else:
        # the step also follows the type of the frame before
        types, last = [], 0
        for pair in zip(picks[0].tolist(), picks[1].tolist()):
            last = pair[1 if last >= 4 else 0]
            if last < 0:
                return None
            types.append(last)
        types = np.array(types)
    if types.min() < 0:
        return None
    # no code says "up by 15"
    jump = np.nonzero((types[1:] == 15) & (types[:-1] == 0))[0]
    types[jump] = 1
    if types[0] == 15:
        return None
    return types


def _quantise(values, types, band, base):
    """``(whole numbers, step per frame, bits per frame's value)``."""
    table = _xlat(band)
    code = base + np.array([a for _w, a in table])[types]
    if band < 3:
        before = np.concatenate([[0], types[:-1]])
        code = code + (before >= 4)
    step = _STEPS[np.minimum(code, 63)]
    whole = np.rint(values / step[:, None]).astype(np.int64)
    whole[types == 0] = 0
    return whole, step, np.array([w for w, _a in table])[types]


def _bits_of(whole, types, widths):
    """The bits a band takes over the whole sound."""
    total = int(_CHANGE_BITS[np.diff(types, prepend=0) + 16].sum())
    for width in np.unique(widths):
        if not width:
            continue
        rows = whole[widths == width]
        half = 1 << (int(width) - 1)
        if width > 6:
            total += rows.size * int(width)
            continue
        lengths = _LENGTH[width]
        total += int(lengths[rows + half].sum())
        # two zeroes in a row have a code of their own
        gain = 2 * int(lengths[half]) - _TWO[width][1]
        if gain > 0:
            held, pairs = np.zeros(len(rows), bool), 0
            for col in (rows == 0).T:
                both = held & col
                pairs += int(both.sum())
                held = col & ~both
            total -= gain * pairs
    return total


def _audible(freq):
    """How much an error counts in each band of each frame: the louder the
    sound is there, the more of it goes unheard."""
    power = np.stack([(freq[:, s:s + n] ** 2).mean(axis=1)
                      for s, n in zip(_STARTS, BANDS)], axis=1)
    spread = power.copy()
    spread[1:] = np.maximum(spread[1:], 0.25 * power[:-1])
    spread[:, 1:] = np.maximum(spread[:, 1:], 0.05 * power[:, :-1])
    spread[:, :-1] = np.maximum(spread[:, :-1], 0.01 * power[:, 1:])
    return (spread + 4.0) ** -0.6


class _Choice:
    __slots__ = ("bits", "error", "base", "types", "whole", "widths")

    def __init__(self, bits, error, base=0, types=None, whole=None,
                 widths=None):
        self.bits, self.error, self.base = bits, error, base
        self.types, self.whole, self.widths = types, whole, widths


def _choices(freq):
    """What each band can be stored as, dearest last: ``[[_Choice]]``."""
    weight, out, frames = _audible(freq), [], len(freq)
    still = np.zeros(frames, dtype=np.int64)
    for band, (s, n) in enumerate(zip(_STARTS, BANDS)):
        values, w = freq[:, s:s + n], weight[:, band, None]
        silent = float((values ** 2 * w).sum())
        found = [_Choice(frames * _CHANGES[0][1], silent, 0, still,
                         np.zeros((frames, n), np.int16), still)]
        high, low = values.max(axis=1), values.min(axis=1)
        for base in range(63, -1, -1):
            types = _pick_types(high, low, band, base)
            if types is None or not types.any():
                continue
            whole, step, widths = _quantise(values, types, band, base)
            error = float(((values - whole * step[:, None]) ** 2 * w).sum())
            # a few stray values out of a band chirp: leave it out instead
            if error > 0.6 * silent:
                continue
            bits = _bits_of(whole, types, widths)
            while len(found) > 1 and bits <= found[-1].bits \
                    and error <= found[-1].error:
                found.pop()
            if error < found[-1].error:
                found.append(_Choice(bits, error, base, types,
                                     whole.astype(np.int16), widths))
        out.append(found)
    return out


def _allot(choices, room):
    """The choice per band with the least error in *room* bits, or None."""
    def at(price):
        return [min(c, key=lambda x: x.error + price * x.bits)
                for c in choices]

    def bits(pick):
        return sum(c.bits for c in pick)
    if sum(min(x.bits for x in c) for c in choices) > room:
        return None
    low, high = 1e-12, 1e12
    best = [min(c, key=lambda x: x.bits) for c in choices]
    for _ in range(60):
        mid = (low * high) ** 0.5
        pick = at(mid)
        if bits(pick) <= room:
            best, high = pick, mid
        else:
            low = mid
    # spend what is left
    while True:
        left, up = room - bits(best), None
        for i, c in enumerate(choices):
            for x in c:
                more = x.bits - best[i].bits
                gain = best[i].error - x.error
                if gain > 0 and more <= left:
                    worth = gain / max(more, 1)
                    if up is None or worth > up[0]:
                        up = (worth, i, x)
        if up is None:
            return best
        best[up[1]] = up[2]


def _pack(pick, frames):
    """The bytes of a sound whose bands are stored as *pick*."""
    header = bytearray([0x7f] * 16)
    for b, c in enumerate(pick):
        header[b] = c.base
    header[0] |= 0x80
    bits, sizes = [], []        # codes, and how long each is
    lanes = []
    for c in pick:
        lanes.append((np.diff(c.types, prepend=0).tolist(),
                      c.widths.tolist(), c.whole.tolist()))
    for f in range(frames):
        for change, _w, _v in lanes:
            code, n = _CHANGES[change[f]]
            bits.append(code)
            sizes.append(n)
        for _change, widths, wholes in lanes:
            width = widths[f]
            if not width:
                continue
            code, length = _CODE[width], _LENGTH[width]
            two, half, row, i = _TWO[width], 1 << (width - 1), wholes[f], 0
            while i < len(row):
                v = row[i]
                if not v and two and i + 1 < len(row) and not row[i + 1]:
                    bits.append(two[0])
                    sizes.append(two[1])
                    i += 2
                    continue
                bits.append(code[v + half])
                sizes.append(int(length[v + half]))
                i += 1
    text = "".join([format(c, "0%db" % n) for c, n in zip(bits, sizes)])
    text += "0" * (-len(text) % 8)
    body = int(text, 2).to_bytes(len(text) // 8, "big") if text else b""
    return frames.to_bytes(2, "big") + bytes(header) + body


def prepare(pcm, frames):
    """What each band of *pcm* (samples at :data:`RATE`) can be stored as in a
    sound of *frames* frames.  Shorter PCM ends in silence, longer is cut."""
    need = frames * FRAME + _LAP
    pcm = np.asarray(pcm, dtype=np.float64).reshape(-1)[:need]
    pcm = np.concatenate([pcm, np.zeros(need - len(pcm))])
    blocks = np.lib.stride_tricks.sliding_window_view(
        pcm, _WINDOW)[::FRAME].copy() / _GAIN
    # what the join multiplies, undone, so two halves add up to the sound
    both = _JOIN ** 2 + _JOIN[::-1] ** 2
    blocks[:, :_LAP] *= _JOIN / both
    blocks[:, FRAME:] *= (_JOIN / both)[::-1]
    return _choices(np.clip(_to_freq(blocks), -32767, 32767))


def _at_price(choices, price):
    pick = [min(c, key=lambda x: x.error + price * x.bits) for c in choices]
    while pick and pick[-1] is choices[len(pick) - 1][0]:
        pick.pop()                      # a silent top band needs no codes
    return pick


def _bytes_of(pick):
    return HEADER + (sum(c.bits for c in pick) + 7 >> 3)


def sizes(choices, prices):
    """The bytes the sound takes when a bit has to be worth each of *prices*:
    the same price for two sounds is the same quality."""
    return [_bytes_of(_at_price(choices, p)) for p in prices]


def pack_at(choices, frames, price):
    """The sound stored at *price* (:func:`sizes`)."""
    return _pack(_at_price(choices, price), frames)


def pack(choices, frames, room):
    """The best a sound can sound in at most *room* bytes."""
    best, limit = None, (room - HEADER) * 8
    for bands in range(16, 0, -1):
        pick = _allot(choices[:bands], limit)
        if pick is None:
            continue
        error = sum(c.error for c in pick) + sum(c[0].error
                                                 for c in choices[bands:])
        if best is None or error < best[0]:
            best = (error, pick)
    out = _pack(best[1] if best else [], frames)
    if len(out) > room:
        raise DcsError("the sound came out %d bytes, %d fit"
                       % (len(out), room))
    return out


def encode(pcm, frames, room):
    """*pcm* (samples at :data:`RATE`) as a sound of *frames* frames in at
    most *room* bytes.  Shorter PCM ends in silence, longer is cut."""
    if room < HEADER or not 0 < frames < 65536:
        raise DcsError("no room for a sound here")
    return pack(prepare(pcm, frames), frames, room)
