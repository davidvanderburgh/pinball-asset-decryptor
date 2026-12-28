"""A long sound's blocks decoded side by side, thousands at once (PAD-2598).

The codec decodes a sound in blocks of 200 samples, and no block needs another's
result.  Every block runs the same instructions on other numbers.  :class:`Lanes`
is a small ARM interpreter that makes use of it: it runs the firmware's own codec
function once, with a register being a numpy array of one value a block (a *lane*
each).  An instruction costs Python the same for one block or for 8192, so a long
song decodes several times faster than block by block in Unicorn.  A value that is
the same in every lane stays a Python int; one that is not known (a register the
caller never set) is None, and an instruction that computes with it fails.

It is only ever a faster way to the same answer.  It knows the instructions the
codecs use and refuses the rest, a branch the lanes disagree on, and any memory it
was not given: all of it is :class:`LanesError`.  :func:`decode_blocks` compares
blocks of every run with the emulator's, and its caller decodes the sound in the
emulator when anything at all is wrong.
"""

import numpy as np

#: blocks to one run.  512 gain nothing over the emulator, 2048 three times,
#: 8192 six (measured on six titles).
LANES = 8192
#: fewer blocks than this stay in the emulator
LANES_MIN = 800
#: blocks of a run that are compared with the emulator's: its first, its last,
#: and as many between
CHECKED = 6

_M = 0xffffffff
_LIMIT = 200_000                    # instructions to a block; a codec's take 21,000
_BELOW = 0x80                       # body bytes before a block it may read
_AFTER = 0x1000                     # and past its end
_ACC_SIZE = 0x8000

#: The first words of libgcc's ``__aeabi_uidiv``.  Its branches go by the size of
#: the number, so the lanes part in it; a call to it is answered as a division.
_UIDIV = bytes.fromhex("012051e21eff2f012300003a010050e1"
                       "1a00009a020011e11b00000a")


class LanesError(Exception):
    """The blocks cannot be run side by side; nothing of the run may be used."""


# ---- arithmetic on lane values: a uint32 array, or an int for all lanes ----

def _isv(x):
    return type(x) is np.ndarray


def _u(x):
    """*x* as a numpy operand of 32 bits."""
    return x if type(x) is np.ndarray else np.uint32(x)


def _lsl(v, n):
    if n > 31:
        return v & 0
    if n == 0:
        return v
    return v << np.uint32(n) if _isv(v) else (v << n) & _M


def _lsr(v, n):
    if n > 31:
        return v & 0
    if n == 0:
        return v
    return v >> np.uint32(n) if _isv(v) else v >> n


def _asr(v, n):
    n = min(n, 31)
    if _isv(v):
        return (v.view(np.int32) >> np.int32(n)).view(np.uint32)
    return ((v - (1 << 32) if v >> 31 else v) >> n) & _M


def _ror(v, n):
    n &= 31
    return v if n == 0 else _or(_lsr(v, n), _lsl(v, 32 - n))


_SHIFTS = (_lsl, _lsr, _asr, _ror)


def _shift_by(v, kind, s):
    """*v* shifted by a register: the low byte of *s* counts."""
    s = _and(s, 255)
    if not _isv(s):
        return _SHIFTS[kind](v, s)
    if not _isv(v):
        v = np.full(len(s), v, np.uint32)
    if kind == 2:
        return (v.view(np.int32) >> np.minimum(s, 31).view(np.int32)).view(np.uint32)
    low = s & np.uint32(31)
    if kind == 3:
        return (v >> low) | (v << ((np.uint32(32) - low) & np.uint32(31)))
    r = v << low if kind == 0 else v >> low
    return np.where(s > 31, np.uint32(0), r) if s.max() > 31 else r


def _add(a, b):
    if _isv(a) or _isv(b):
        return _u(a) + _u(b)
    return (a + b) & _M


def _sub(a, b):
    if _isv(a) or _isv(b):
        return _u(a) - _u(b)
    return (a - b) & _M


def _mul(a, b):
    if _isv(a) or _isv(b):
        return _u(a) * _u(b)
    return (a * b) & _M


def _and(a, b):
    return _u(a) & _u(b) if _isv(a) or _isv(b) else a & b


def _or(a, b):
    return _u(a) | _u(b) if _isv(a) or _isv(b) else a | b


def _xor(a, b):
    return _u(a) ^ _u(b) if _isv(a) or _isv(b) else a ^ b


def _not(a):
    return ~a if _isv(a) else a ^ _M


def _signed(v, bits):
    """The low *bits* of *v*, sign extended."""
    return _asr(_lsl(v, 32 - bits), 32 - bits)


def _flag(v):
    return v.astype(np.uint32) if _isv(v) else int(v)


class Lanes:
    """The codec *entry* of the sound *p* on *emu* (booted, ready to decode and
    holding the sound's body), to run over many blocks at once."""

    def __init__(self, emu, p, entry):
        from .emulator import VOL
        self.emu = emu
        self.entry = entry
        chan = p["chan"]
        band = int(p.get("band", 0))
        #: body bytes from one block to the next
        self.step = 400 * (int(p["stride"]) if band else 2 if chan == 2 else 1)
        self.vol = VOL[chan]
        self.obj = bytes(emu._build_obj(p))
        self.voice = bytes(emu._voice(chan, band))
        if len(self.obj) != 0x80 or len(self.voice) != 0x40 or entry & 3:
            raise LanesError("not a codec the lanes know")
        self.body_off = p["body_off"]
        self.R = [None] * 16
        self.flags = [None] * 4         # N, Z, C, V
        self.mem = {}                   # the run's own memory, a value a word
        self._code = {}
        self._static = {}               # {start: bytes} of the memory around loads
        self._units = {}
        self._body = None
        self._body_at = 0

    # ---- memory -----------------------------------------------------------

    def _private(self, ad):
        """What the codec writes: its stack, the accumulator, voice and object."""
        e = self.emu
        return (e.STK <= ad < e.STK + e.STKSZ or e.ACC <= ad < e.ACC + _ACC_SIZE
                or e.OBJ_VA <= ad < e.OBJ_VA + 0x80
                or e.VOICE_VA <= ad < e.VOICE_VA + 0x40)

    def _region(self, ad):
        """``(start, bytes)`` of the emulator's memory around *ad*, which no codec
        writes: the program and its tables."""
        for lo, arr in self._static.items():
            if lo <= ad < lo + len(arr):
                return lo, arr
        e = self.emu
        if e.BB - _BELOW <= ad < e.BB + e.BBSZ:
            raise LanesError("a read of the body outside its blocks")
        for lo, hi, _perm in e.mu.mem_regions():
            if lo <= ad <= hi:
                break
        else:
            raise LanesError("a read of unmapped memory at %#x" % ad)
        start = max(lo, (ad & ~0xffff) - 0x10000)
        end = min(hi + 1, (ad & ~0xffff) + 0x30000)
        # never across what the codec writes: that is in self.mem alone
        for a, b in ((e.STK, e.STK + e.STKSZ), (e.ACC, e.ACC + _ACC_SIZE),
                     (e.OBJ_VA, e.OBJ_VA + 0x80), (e.VOICE_VA, e.VOICE_VA + 0x40),
                     (e.BB - _BELOW, e.BB + e.BBSZ)):
            if b <= ad:
                start = max(start, b)
            elif a > ad:
                end = min(end, a)
        arr = np.frombuffer(bytes(e.mu.mem_read(start, end - start)), np.uint8)
        self._static[start] = arr
        return start, arr

    def _load(self, ad, size, signed=False):
        if _isv(ad):
            v = self._gather(ad, size)
            return _signed(v, size * 8) if signed else v
        if ad & (size - 1):
            raise LanesError("an unaligned read")
        word = ad & ~3
        if word in self.mem:
            v = self.mem[word]
        elif self._private(word):
            # the accumulator starts cleared; anything else was never written
            acc = self.emu.ACC
            v = 0 if acc <= word < acc + _ACC_SIZE else None
        else:
            lo, arr = self._region(word)
            raw = arr[word - lo:word - lo + 4].tobytes()
            if len(raw) != 4:
                raise LanesError("a read off the end of its memory")
            v = self.mem[word] = int.from_bytes(raw, "little")
        if size == 4:
            return v
        v = _and(_lsr(v, 8 * (ad & 3)), (1 << 8 * size) - 1)
        return _signed(v, size * 8) if signed else v

    def _gather(self, ad, size):
        """A read at another address in every lane, all in one table or the body."""
        first = int(ad[0])
        if self._body_at <= first < self._body_at + len(self._body):
            lo, arr = self._body_at, self._body
        elif self._private(first):
            raise LanesError("the lanes read different words of their own memory")
        else:
            lo, arr = self._region(first)
        i = ad - np.uint32(lo)
        if size > 1:
            if (i & np.uint32(size - 1)).any():
                raise LanesError("an unaligned read")
            i >>= np.uint32(size >> 1)
        units = self._units.get((lo, size))
        if units is None:
            units = self._units[lo, size] = \
                arr[:len(arr) // size * size].view("<u%d" % size)
        try:
            return units.take(i).astype(np.uint32)
        except IndexError:
            raise LanesError("a read off the end of its table") from None

    def _store(self, ad, size, v):
        if _isv(ad):
            raise LanesError("the lanes write to different places")
        if not self._private(ad):
            raise LanesError("a write to %#x" % ad)
        if ad & (size - 1):
            raise LanesError("an unaligned write")
        word = ad & ~3
        if size < 4:
            at = 8 * (ad & 3)
            mask = (1 << 8 * size) - 1
            v = _or(_and(self._load(word, 4), ~(mask << at) & _M),
                    _lsl(_and(v, mask), at))
        self.mem[word] = v

    # ---- a run ------------------------------------------------------------

    def run(self, first, n):
        """Decode blocks *first* to *first* + *n*: ``int32[n, 200, 2]``."""
        try:
            return self._run(first, n)
        except LanesError:
            raise
        except (TypeError, ValueError, IndexError, AttributeError) as e:
            # an instruction that computed with a value nobody set
            raise LanesError("the codec did not run: %s" % e) from e

    def _run(self, first, n):
        e, R, mem = self.emu, self.R, self.mem
        start = first * self.step
        lo = max(self.body_off + start - _BELOW, 0)
        hi = self.body_off + (first + n) * self.step + _AFTER
        self._body = np.frombuffer(bytes(e.mm[lo:hi]), np.uint8)
        self._body_at = e.BB + lo - self.body_off
        for key in [k for k in self._units if k[0] not in self._static]:
            del self._units[key]
        mem.clear()
        for at, raw in ((e.OBJ_VA, self.obj), (e.VOICE_VA, self.voice)):
            for i in range(0, len(raw), 4):
                mem[at + i] = int.from_bytes(raw[i:i + 4], "little")
        block = np.arange(first, first + n, dtype=np.uint32)
        mem[e.VOICE_VA + 0xc] = block * np.uint32(200) + np.uint32(200)
        k = block * np.uint32(self.step)
        acc = e.ACC + 0x80
        R[:] = [None] * 16
        self.flags[:] = [None] * 4
        R[0], R[1], R[2] = e.VOICE_VA, acc, self.vol
        R[13], R[14] = e.STK + e.STKSZ - 0x80000, e.LAND
        code = self._code
        pc, steps = self.entry, 0
        while pc != e.LAND:
            if pc == e.PROV:            # Spike2Emu._at_prov, for all lanes
                self._store(R[0], 4, R[2])
                self._store(R[0] + 4, 4, k + np.uint32(e.BB))
                self._store(R[0] + 8, 4, k)
                pc = R[14]
                continue
            step = code.get(pc)
            if step is None:
                step = code[pc] = self._decode(pc)
            to = step()
            pc = pc + 4 if to is None else to
            steps += 1
            if steps > _LIMIT:
                raise LanesError("the codec did not come back")
        out = np.empty((n, 200, 2), np.int32)
        at = acc                        # the frames the ordinary drive keeps
        flat = out.view(np.uint32).reshape(n, 400)
        for i in range(400):
            v = mem.get(at + 4 * i, 0)
            if v is None:
                raise LanesError("an output nobody computed")
            flat[:, i] = v
        return out

    # ---- the instructions -------------------------------------------------

    def _holds(self, cond):
        N, Z, C, V = self.flags
        kind = cond >> 1
        if kind == 0:
            v = Z
        elif kind == 1:
            v = C
        elif kind == 2:
            v = N
        elif kind == 3:
            v = V
        elif kind == 4:
            v = _and(C, _xor(Z, 1))
        else:
            v = _xor(_xor(N, V), 1)
            if kind == 6:
                v = _and(v, _xor(Z, 1))
        if v is None:
            raise LanesError("a condition on a flag nobody set")
        if _isv(v):
            one = v[0]
            if not (v == one).all():
                raise LanesError("the lanes part at a condition")
            v = int(one)
        return bool(v) != bool(cond & 1)

    def _decode(self, pc):
        """The instruction at *pc* as a function that does it and returns where
        to go, None for the next one."""
        raw = bytes(self.emu.mu.mem_read(pc, 28))
        w = int.from_bytes(raw[:4], "little")
        cond = w >> 28
        if cond == 15:
            raise self._unknown(pc, w)
        do = self._plain(pc, w)
        if raw == _UIDIV:
            do = self._division(do)
        if cond == 14:
            return do
        holds = self._holds
        return lambda: do() if holds(cond) else None

    @staticmethod
    def _unknown(pc, w):
        return LanesError("instruction %08x at %#x is not one the lanes know"
                          % (w, pc))

    def _division(self, plain):
        R = self.R

        def do():
            if not _isv(R[0]) and not _isv(R[1]):
                return plain()          # one division for all: run its code
            if _isv(R[1]) or not R[1]:
                raise LanesError("a division by another number in every lane")
            R[0] = R[0] // np.uint32(R[1])
            R[1] = R[2] = R[3] = R[12] = None
            self.flags[:] = [None] * 4
            return R[14]
        return do

    def _plain(self, pc, w):
        R = self.R
        kind = w >> 25 & 7
        rd, rn, rm = w >> 12 & 15, w >> 16 & 15, w & 15

        def get(r):
            return pc + 8 if r == 15 else R[r]

        if kind == 5:                                           # b, bl
            off = (w & 0xffffff) << 2
            to = (pc + 8 + off - ((1 << 26) if off >> 25 else 0)) & _M
            if not w >> 24 & 1:
                return lambda: to

            def do():
                R[14] = pc + 4
                return to
            return do
        if w & 0x0fffffd0 == 0x012fff10:                        # bx, blx
            def do():
                to = get(rm)
                if w & 0x20:
                    R[14] = pc + 4
                return self._target(to)
            return do
        if w & 0x0fff0ff0 == 0x016f0f10 and 15 not in (rd, rm):  # clz
            def do():
                v = R[rm]
                R[rd] = ((32 - np.frexp(v.astype(np.float64))[1]).astype(np.uint32)
                         if _isv(v) else 32 - v.bit_length())
            return do
        if kind == 4:
            return self._multiple(pc, w, get)
        if kind == 2 or kind == 3 and not w & 0x10:             # ldr, str (b)
            if not w >> 24 & 1 and w >> 21 & 1:
                raise self._unknown(pc, w)
            imm = w & 0xfff
            operand = (lambda: imm) if kind == 2 else self._shifted(pc, w, get)
            return self._single(w, get, operand, 1 if w >> 22 & 1 else 4, False)
        if kind == 0 and w & 0x90 == 0x90:
            if w & 0x60:                                        # ldrh, strh, ldrs*
                what = w >> 5 & 3
                if (not w >> 20 & 1 and what != 1
                        or not w >> 24 & 1 and w >> 21 & 1):
                    raise self._unknown(pc, w)
                if w >> 22 & 1:
                    imm = w >> 4 & 0xf0 | w & 15
                    operand = lambda: imm                       # noqa: E731
                else:
                    operand = lambda: get(rm)                   # noqa: E731
                return self._single(w, get, operand, 1 if what == 2 else 2, what > 1)
            if w & 0x0fd00000:                                  # not mul, mla
                raise self._unknown(pc, w)
            rs = w >> 8 & 15
            if w >> 21 & 1:
                def do():
                    R[rn] = _add(_mul(R[rm], R[rs]), R[rd])
            else:
                def do():
                    R[rn] = _mul(R[rm], R[rs])
            return do
        if w & 0x0f900090 == 0x01000080:                        # smla, smul (xy)
            what = w >> 21 & 3
            if what in (1, 2):
                raise self._unknown(pc, w)
            rs, x, y = w >> 8 & 15, 16 * (w >> 5 & 1), 16 * (w >> 6 & 1)

            def do():
                v = _mul(_signed(_lsr(R[rm], x), 16), _signed(_lsr(R[rs], y), 16))
                R[rn] = _add(v, R[rd]) if what == 0 else v
            return do
        if kind == 3:
            return self._media(pc, w)
        if kind > 3:
            raise self._unknown(pc, w)
        return self._data(pc, w, get)

    def _target(self, to):
        if to is None or _isv(to) or to & 3:
            raise LanesError("a jump the lanes cannot follow")
        return to

    def _multiple(self, pc, w, get):
        R = self.R
        regs = [i for i in range(16) if w >> i & 1]
        up, pre, back, load = (w >> 23 & 1, w >> 24 & 1, w >> 21 & 1, w >> 20 & 1)
        rn = w >> 16 & 15
        if w >> 22 & 1 or rn == 15 or not regs or back and rn in regs:
            raise self._unknown(pc, w)
        size = 4 * len(regs)

        def do():
            base = R[rn]
            at = base if up else base - size
            if pre == up:
                at += 4
            if load:
                got = [self._load(at + 4 * i, 4) for i in range(len(regs))]
            else:
                for i, r in enumerate(regs):
                    self._store(at + 4 * i, 4, get(r))
            if back:
                R[rn] = base + size if up else base - size
            if load:
                for r, v in zip(regs, got):
                    R[r] = v
                if regs[-1] == 15:
                    return self._target(got[-1])
        return do

    def _single(self, w, get, operand, size, signed):
        R = self.R
        rd, rn = w >> 12 & 15, w >> 16 & 15
        step = _add if w >> 23 & 1 else _sub
        pre, back, load = w >> 24 & 1, w >> 21 & 1, w >> 20 & 1
        back = back or not pre

        def do():
            base = get(rn)
            moved = step(base, operand())
            at = moved if pre else base
            if load:
                v = self._load(at, size, signed)
            else:
                self._store(at, size, get(rd))
            if back:
                R[rn] = moved
            if load:
                R[rd] = v
                if rd == 15:
                    return self._target(v)
        return do

    def _media(self, pc, w):
        R = self.R
        rd, rn, rm = w >> 12 & 15, w >> 16 & 15, w & 15
        what = w & 0x0ff003f0
        if what in (0x06a00070, 0x06b00070, 0x06e00070, 0x06f00070) or \
                w & 0x0ff000f0 in (0x06a00070, 0x06b00070, 0x06e00070, 0x06f00070) \
                and not w & 0x300:                              # sxt, uxt (a) b/h
            bits, turn = 16 if w >> 20 & 1 else 8, (w >> 10 & 3) * 8

            def do():
                v = _ror(R[rm], turn)
                v = _and(v, (1 << bits) - 1) if w >> 22 & 1 else _signed(v, bits)
                R[rd] = v if rn == 15 else _add(R[rn], v)
            return do
        if w & 0x0fa00070 == 0x07a00050:                        # sbfx, ubfx
            low, bits = w >> 7 & 31, (w >> 16 & 31) + 1
            if low + bits > 32:
                raise self._unknown(pc, w)

            def do():
                v = _lsr(R[rm], low)
                R[rd] = _and(v, (1 << bits) - 1) if w >> 22 & 1 else _signed(v, bits)
            return do
        raise self._unknown(pc, w)

    def _shifted(self, pc, w, get):
        """The shifted register of *w* as a function."""
        rm, kind, n = w & 15, w >> 5 & 3, w >> 7 & 31
        if w >> 25 & 7 == 0 and w & 0x10:
            rs = w >> 8 & 15
            return lambda: _shift_by(get(rm), kind, get(rs))
        if n == 0:
            if kind == 0:
                return lambda: get(rm)
            if kind == 3:                                       # rrx
                raise self._unknown(pc, w)
            n = 32
        shift = _SHIFTS[kind]
        return lambda: shift(get(rm), n)

    def _data(self, pc, w, get):
        R, flags = self.R, self.flags
        rd, rn = w >> 12 & 15, w >> 16 & 15
        op, sets = w >> 21 & 15, w >> 20 & 1
        test = 8 <= op <= 11
        if w >> 25 & 1:
            if not sets and op in (8, 10):                      # movw, movt
                imm = w >> 4 & 0xf000 | w & 0xfff

                def do():
                    R[rd] = imm if op == 8 else _or(_and(R[rd], 0xffff), imm << 16)
                return do
            imm = _ror(w & 255, w >> 7 & 30)
            operand = lambda: imm                               # noqa: E731
        else:
            operand = self._shifted(pc, w, get)
        if op in (5, 6, 7) or test and not sets or sets and rd == 15 and not test:
            raise self._unknown(pc, w)                          # adc, sbc, rsc, msr

        def do():
            b = operand()
            C = None
            V = flags[3]
            if op in (2, 3, 4, 10, 11):
                a = get(rn)
                if op == 3:                                     # rsb
                    a, b = b, a
                if op in (4, 11):                               # add, cmn
                    r = _add(a, b)
                    if sets:
                        C = _flag(r < b if _isv(r) else a + b > _M)
                        V = _lsr(_and(_xor(a, r), _xor(b, r)), 31)
                else:                                           # sub, cmp
                    r = _sub(a, b)
                    if sets:
                        C = _flag(_u(a) >= _u(b) if _isv(r) else a >= b)
                        V = _lsr(_and(_xor(a, b), _xor(a, r)), 31)
            elif op in (0, 8):
                r = _and(get(rn), b)
            elif op in (1, 9):
                r = _xor(get(rn), b)
            elif op == 12:
                r = _or(get(rn), b)
            elif op == 13:
                r = b
            elif op == 14:
                r = _and(get(rn), _not(b))
            else:
                r = _not(b)
            if sets:
                # the shifter's carry is not worked out: C is unknown after a
                # logical instruction, and a condition on it fails
                flags[:] = _lsr(r, 31), _flag(r == 0), C, V
            if not test:
                R[rd] = r
                if rd == 15:
                    return self._target(r)
        return do


def decode_blocks(emu, p, entry, total, first, cancel=None, progress=None):
    """All *total* blocks of the sound *p* as ``int32[total * 200, 2]``, or None
    when *cancel* says so.  *first* is block 0 from the ordinary drive.  Raises
    :class:`LanesError` when anything is not as the emulator has it."""
    from unicorn import UcError

    from .batch import BatchError, BlockBatch
    # the last block is cut short by the sound's end and goes another way
    # through the codec: the emulator decodes that one
    whole = total - 1
    runs = -(-whole // LANES)
    out = np.empty((total, 200, 2), np.int32)
    try:
        lanes = Lanes(emu, p, entry)
        with BlockBatch(emu, p, entry) as batch:
            for i in range(runs):
                if cancel is not None and cancel():
                    return None
                a, b = whole * i // runs, whole * (i + 1) // runs
                out[a:b] = lanes.run(a, b - a)
                if i == 0 and not np.array_equal(out[0], first):
                    raise LanesError("block 0 decodes differently")
                for j in range(CHECKED):
                    at = a + (b - a - 1) * j // (CHECKED - 1)
                    if not np.array_equal(out[at], batch.decode(at, 1)[0]):
                        raise LanesError("block %d decodes differently" % at)
                if progress is not None:
                    progress(200 * (b + 1), p["length"])
            out[whole:] = batch.decode(whole, 1)
    except (BatchError, UcError) as e:
        raise LanesError("no blocks to compare with: %s" % e) from e
    return out.reshape(-1, 2)
