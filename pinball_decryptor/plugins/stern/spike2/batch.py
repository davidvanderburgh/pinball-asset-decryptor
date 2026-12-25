"""Many codec blocks in one emulator run (PAD-2451).

The encode's keystream recovery and the full decodes drive the firmware's
codec one 200-sample block at a time.  Each block was its own ``emu_start``
with an instruction limit (which makes Unicorn count every instruction) and
came back into Python for the body pointer and, in a recovery, for every
sample.  The codec's own work is about a tenth of that time.

:class:`BlockBatch` puts a small ARM loop beside the codec that does what the
Python did: fresh voice and object, a zeroed accumulator, the cursor, the
call, and the results into a buffer.  While a batch is open, the body
provider and the companding ``mul`` sites branch to stubs that do what their
hooks did; :meth:`BlockBatch.close` puts the firmware's words back.

It is only ever a faster way to the same answer.  Its callers run the first
block of every batch the ordinary way too and compare, and :class:`BatchError`
(anything unexpected at all) sends the blocks down the ordinary path.
"""

import struct

import numpy as np
from unicorn import UcError
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                               UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
                               UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12,
                               UC_ARM_REG_SP)

from .window import StalledRun

#: blocks to one run of the loop
BATCH = 256
#: fewer blocks than this are not worth opening a batch for
BATCH_MIN = 16

_REGNO = {UC_ARM_REG_R0: 0, UC_ARM_REG_R1: 1, UC_ARM_REG_R2: 2,
          UC_ARM_REG_R3: 3, UC_ARM_REG_R4: 4, UC_ARM_REG_R5: 5,
          UC_ARM_REG_R6: 6, UC_ARM_REG_R7: 7, UC_ARM_REG_R8: 8,
          UC_ARM_REG_R9: 9, UC_ARM_REG_R10: 10, UC_ARM_REG_R11: 11,
          UC_ARM_REG_R12: 12, UC_ARM_REG_LR: 14}

_CODE_SIZE = 0x2000
# The stubs start a page into their mapping.  Two stubs in its first 0x80
# bytes ran 7 times slower on Unicorn 2.1.4, measured; anywhere past, not.
_CODE_SKIP = 0x1000
_DATA_SIZE = 0x200000
_MAX_SITES = 8
_SITE_CAP = 0x30000                 # bytes of captures a site may write
_OUT = 200 * 8                      # one block's L/R words of the accumulator
_ACC_CLEAR = 0x1000                 # cleared per block; the rest must stay zero
_ACC_SIZE = 0x8000
_LIMIT = 4_000_000                  # instructions, the ordinary drive's
_TIMEOUT_US = 60 * 1000000          # a batch takes well under a second

# the data page: the loop's variables, the site pointers, the templates
_CUR, _COUNT, _BODY, _K, _STEP, _OUTP, _LOGP = range(0, 28, 4)
_SITES, _VOICE_T, _OBJ_T = 0x40, 0x100, 0x180
_LOG = 0x1000
_BUF = 0x4000


class BatchError(Exception):
    """A batch did not go as expected; nothing it produced may be used."""


class _Asm:
    """Just enough of an ARM assembler for the stubs: words, with branches
    and literals resolved at the end."""

    def __init__(self, base):
        self.base = base
        self.words = []
        self.lits = []

    @property
    def pc(self):
        return self.base + 4 * len(self.words)

    def w(self, *words):
        self.words.extend(words)

    def ldr(self, rd, value):
        self.lits.append((len(self.words), rd, value & 0xffffffff))
        self.words.append(0)

    def b(self, to, cond=0xE):
        self.words.append(branch(self.pc, to, cond))

    def bytes(self):
        words = list(self.words)
        for i, rd, value in self.lits:
            words[i] = 0xE59F0000 | rd << 12 | (4 * (len(words) - i) - 8)
            words.append(value)
        return struct.pack("<%dI" % len(words), *words)


def branch(at, to, cond=0xE):
    """The ARM ``b`` at *at* to *to*."""
    off = to - at - 8
    if off & 3 or not -(1 << 25) <= off < (1 << 25):
        raise BatchError("a stub is out of a branch's reach")
    return cond << 28 | 0x0A000000 | (off >> 2) & 0xffffff


def _places(emu, fns):
    """``(code, data)`` addresses of *emu*'s stub page and buffer, mapped the
    first time: unmapped until now, the code within a branch of *fns*."""
    got = getattr(emu, "_batch_places", None)
    if got is None:
        taken = [(lo, hi) for lo, hi, _perm in emu.mu.mem_regions()]

        def free(lo, size):
            return all(lo + size - 1 < a or lo > b for a, b in taken)
        # a round address in the low memory or, where the program fills that
        # (Led Zeppelin's ends at 0x42ed000), the gap after one of its segments
        gaps = [hi + 1 for lo, hi in taken if lo]
        code = next((a for a in [*range(0x01F00000, 0x00100000, -0x100000), *gaps]
                     if free(a, _CODE_SIZE)
                     and all(abs(a - fn) < 0x1F00000 for fn in fns)), None)
        data = next((a for a in range(0x1A000000, 0x1F000000, 0x1000000)
                     if free(a, _DATA_SIZE)), None)
        if code is None or data is None:
            raise BatchError("no room for the stubs")
        emu.mu.mem_map(code, _CODE_SIZE)
        emu.mu.mem_map(data, _DATA_SIZE)
        got = emu._batch_places = (code + _CODE_SKIP, data)
    return got


class BlockBatch:
    """An open batch on *emu* for codec *entry*; use it with ``with``.

    *sites* ``[(mul address, unicorn register), ...]`` makes it a recovery
    (:meth:`capture`); without, it is a decode (:meth:`decode`)."""

    def __init__(self, emu, p, entry, sites=()):
        from .emulator import VOL
        self.emu = emu
        self.mu = emu.mu
        self.sites = list(sites)
        chan = p["chan"]
        band = int(p.get("band", 0))
        lanes = int(p["stride"]) if band else (2 if chan == 2 else 1)
        #: body bytes from one block to the next
        self.step = 400 * lanes
        obj = bytes(emu._build_obj(p))
        voice = bytes(emu._voice(chan, band))
        if (len(obj) != 0x80 or len(voice) != 0x40 or entry & 3 or emu.PROV & 3
                or len(self.sites) > _MAX_SITES):
            raise BatchError("not a codec the stubs know")
        self._saved = []
        self._prov_hook = None
        self._proven = False
        self.code, self.data = _places(emu, (entry, emu.PROV))
        try:
            self._install(entry, VOL[chan], obj, voice)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- the stubs --------------------------------------------------------

    def _install(self, entry, vol, obj, voice):
        emu, mu, data = self.emu, self.mu, self.data
        patches = []
        out = b""
        for i, (addr, reg) in enumerate(self.sites):
            a = _Asm(self.code + len(out))
            s = _REGNO[reg]
            x, y = [r for r in range(4) if r != s][:2]
            mul = bytes(mu.mem_read(addr, 4))
            a.w(0xE92D0000 | 1 << x | 1 << y)              # push {x, y}
            a.ldr(x, data + _SITES + 4 * i)
            a.w(0xE5900000 | x << 16 | y << 12,            # ldr  y, [x]
                0xE0C000B2 | y << 16 | s << 12,            # strh s, [y], #2
                0xE5800000 | x << 16 | y << 12,            # str  y, [x]
                0xE8BD0000 | 1 << x | 1 << y,              # pop {x, y}
                struct.unpack("<I", mul)[0])               # the mul itself
            a.b(addr + 4)
            patches.append((addr, branch(addr, a.base)))
            out += a.bytes()
        # the body provider, as Spike2Emu._at_prov answers it
        a = _Asm(self.code + len(out))
        a.w(0xE92D000C)                                    # push {r2, r3}
        a.ldr(3, data)
        a.w(0xE5802000,                                    # str r2, [r0]
            0xE5932000 | _BODY, 0xE5802004,
            0xE5932000 | _K, 0xE5802008,
            0xE8BD000C, 0xE12FFF1E)                        # pop; bx lr
        patches.append((emu.PROV, branch(emu.PROV, a.base)))
        out += a.bytes()
        # the loop
        a = _Asm(self.code + len(out))
        self.loop = top = a.base
        for src, dst, n in ((_VOICE_T, emu.VOICE_VA, 2), (_OBJ_T, emu.OBJ_VA, 4)):
            a.ldr(8, data + src)
            a.ldr(9, dst)
            a.w(*[0xE8B800FF, 0xE8A900FF] * n)             # ldm r8!, stm r9!
        a.w(*[0xE3A00000 | r << 12 for r in range(8)])     # mov r0-r7, #0
        a.ldr(9, emu.ACC)
        a.ldr(8, emu.ACC + _ACC_CLEAR)
        t = a.pc
        a.w(0xE8A900FF, 0xE1590008)                        # stm r9!; cmp r9, r8
        a.b(t, 0x1)
        a.ldr(4, data)
        a.w(0xE5945000 | _CUR)
        a.ldr(0, emu.VOICE_VA)
        a.w(0xE580500C)                                    # voice.cursor
        a.ldr(1, emu.ACC + 0x80)
        a.ldr(2, vol)
        a.ldr(12, entry)
        a.w(0xE1A0E00F, 0xE12FFF1C)                        # mov lr, pc; bx ip
        a.ldr(4, data)
        if self.sites:                                     # log the pointers
            a.w(0xE5949000 | _LOGP, 0xE2848000 | _SITES, 0xE89800FF,
                0xE8A900FF)
            a.ldr(4, data)                                 # the ldm took r4
            a.w(0xE5849000 | _LOGP)
        else:                                              # keep the output
            a.w(0xE5949000 | _OUTP)
            a.ldr(8, emu.ACC + 0x80)
            a.w(0xE3A0A000 | _OUT // 32)
            t = a.pc
            a.w(0xE8B800FF, 0xE8A900FF, 0xE25AA001)
            a.b(t, 0x1)
            a.ldr(4, data)                                 # the ldm took r4
            a.w(0xE5849000 | _OUTP)
        a.w(0xE5945000 | _CUR, 0xE28550C8, 0xE5845000 | _CUR,
            0xE5946000 | _STEP)
        for var in (_BODY, _K):
            a.w(0xE5945000 | var, 0xE0855006, 0xE5845000 | var)
        a.w(0xE5945000 | _COUNT, 0xE2555001, 0xE5845000 | _COUNT)
        a.b(top, 0x1)
        a.ldr(15, emu.LAND)
        out += a.bytes()
        if len(out) > _CODE_SIZE - _CODE_SKIP:
            raise BatchError("the stubs do not fit")
        mu.mem_write(self.code, out)
        mu.mem_write(data + _VOICE_T, voice)
        mu.mem_write(data + _OBJ_T, obj)
        self._prov_hook = emu.extra.get(emu.PROV)
        emu.del_hook(emu.PROV)
        for addr, word in patches:
            self._saved.append((addr, bytes(mu.mem_read(addr, 4))))
            mu.mem_write(addr, struct.pack("<I", word))
        mu.ctl_flush_tb()

    def close(self):
        """The firmware's own words and the body provider's hook back."""
        saved, self._saved = self._saved, []
        for addr, word in saved:
            self.mu.mem_write(addr, word)
        if saved:
            self.mu.ctl_flush_tb()
        hook, self._prov_hook = self._prov_hook, None
        if hook is not None:
            self.emu.add_hook(self.emu.PROV, hook)

    # ---- a run ------------------------------------------------------------

    def _run(self, first, n):
        """Blocks *first* .. *first* + *n* - 1 of the sound.  The first run
        of all is one block with an instruction limit: code that strays runs
        on through empty memory, and without the limit that fills Unicorn's
        translation buffer and takes the process down."""
        if not self._proven and n > 1:
            self._run(first, 1)
            self._proven = True
            self.mu.ctl_flush_tb()          # drop the code that counts
        emu, mu, data = self.emu, self.mu, self.data
        at = self.step * first
        buf = data + _BUF
        ptrs = [buf + _SITE_CAP * i for i in range(_MAX_SITES)]
        mu.mem_write(data, struct.pack(
            "<7I", 200 + 200 * first, n, (emu.BB + at) & 0xffffffff, at,
            self.step, buf, data + _LOG))
        mu.mem_write(data + _SITES, struct.pack("<8I", *ptrs))
        mu.mem_write(emu.ACC, bytes(_ACC_SIZE))
        mu.reg_write(UC_ARM_REG_SP, emu.STK + emu.STKSZ - 0x80000)
        mu.reg_write(UC_ARM_REG_LR, emu.LAND)
        try:
            if self._proven:
                mu.emu_start(self.loop, emu.LAND, timeout=_TIMEOUT_US)
            else:
                mu.emu_start(self.loop, emu.LAND, count=_LIMIT)
        except (UcError, StalledRun) as e:
            raise BatchError("the codec stopped: %s" % e)
        left = struct.unpack("<I", bytes(mu.mem_read(data + _COUNT, 4)))[0]
        if left or mu.reg_read(UC_ARM_REG_PC) != emu.LAND:
            raise BatchError("the codec did not come back")
        if any(mu.mem_read(emu.ACC + _ACC_CLEAR, _ACC_SIZE - _ACC_CLEAR)):
            raise BatchError("the codec wrote past the block's output")
        last = at + self.step * (n - 1)
        emu.st["R"] = emu.st["k"] = last
        return ptrs

    def decode(self, first, n):
        """The accumulator words of *n* blocks: int32 ``[n, 200, 2]``."""
        self._run(first, n)
        return np.frombuffer(
            bytes(self.mu.mem_read(self.data + _BUF, n * _OUT)),
            dtype="<i4").reshape(n, 200, 2)

    def capture(self, first, n, frame):
        """What each site's register held, block by block, over a body whose
        every frame is *frame* (its words, repeated through every lane):
        ``[[site 0's uint16 array, site 1's, ...], ...]``."""
        emu, mu = self.emu, self.mu
        at = self.step * first
        emu._ensure_body(at + self.step * n + 0x2000)
        fill = np.asarray(frame, "<u2").tobytes()
        lo = emu.BB + at - 0x80
        if first == 0:
            emu.ensure_bb_margin()
        size = self.step * n + 0x1000
        mu.mem_write(lo, fill * (size // len(fill)))
        ptrs = self._run(first, n)
        log = np.frombuffer(bytes(mu.mem_read(self.data + _LOG, 32 * n)),
                            dtype="<u4").reshape(n, _MAX_SITES).astype(np.int64)
        sites = []
        for i, p0 in enumerate(ptrs[:len(self.sites)]):
            ends = (log[:, i] - p0) // 2
            if ends[-1] * 2 > _SITE_CAP:
                raise BatchError("a site fired more often than its buffer holds")
            got = np.frombuffer(bytes(mu.mem_read(p0, int(ends[-1]) * 2)), "<u2")
            sites.append(np.split(got, ends[:-1]))
        return [[s[j] for s in sites] for j in range(n)]
