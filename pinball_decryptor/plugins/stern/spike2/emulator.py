"""Boot ``game_real`` in unicorn and use it as the Spike 2 audio codec oracle.

This is the self-contained merge of the proven reverse-engineering harness:

  * boots the firmware from the parsed ELF (segments + GOT import stubs);
  * lets the firmware's own boot build the vf2 keystream **and** the runtime
    tables (no captured ``vf2_table.bin`` / ``cap8_rt_*`` files);
  * serves ``image.bin`` to the firmware loader through an offset-identity mmap
    window paged on demand (so the native asset registration runs and we can
    derive every sound's decode params straight from the card);
  * decodes a sound by driving the scale-selected codec function and feeding the
    body through the shared body-provider hook (synthesized voice — the codec
    only reads ``voice[0]`` = obj ptr and ``voice[0xc]`` = cursor; the volume is
    the passed constant).

Everything derives from ``game_real`` + ``image.bin``; nothing is bundled.  The
only firmware-version coupling is the set of hardcoded addresses below (stable
across games on the same Spike 2 build).
"""

import contextlib
import copy
import mmap
import os
import struct
import threading

from unicorn import (UC_ARCH_ARM, UC_HOOK_BLOCK, UC_HOOK_CODE,
                     UC_HOOK_MEM_FETCH_UNMAPPED, UC_HOOK_MEM_READ,
                     UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED,
                     UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ,
                     UcError)
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                               UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
                               UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12,
                               UC_ARM_REG_SP)

from . import rbtree as RB
from .batch import BATCH, BATCH_MIN, BatchError, BlockBatch
from .lanes import LANES_MIN, LanesError, decode_blocks
from .window import StalledRun, WindowUc
from .elf import parse_elf
from .netbridge import BoardFirmwareError  # noqa: F401  (the engine's)

# r0..r12 as an explicit ordered list (don't assume the unicorn const ids are
# contiguous).  Index 9 = r9, etc.
_R = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
      UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
      UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12]
# r0..r15 (sp=13, lr=14, pc=15) for decoding LDREX/STREX register fields.
_R16 = _R + [UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC]

# LDREX/STREX family (ARM A1, cond=0xE) -> (is_store, byte-width).  unicorn's
# bare ARM core has no exclusive monitor, so these raise; in a single-threaded
# emulation they are correct as plain load / store-returns-success.
_ATOMIC = {0x01900090: (False, 4), 0x01d00090: (False, 1), 0x01f00090: (False, 2),
           0x01b00090: (False, 8), 0x01800090: (True, 4), 0x01c00090: (True, 1),
           0x01e00090: (True, 2), 0x01a00090: (True, 8)}

def _atomic_kind(w):
    return _ATOMIC.get(w & 0x0FF000F0) if (w >> 28) == 0xE else None


def _rotimm(w):
    """Value of an ARM data-processing modified immediate (the low 12 bits of
    *w*): an 8-bit constant rotated right by twice the 4-bit rotate field."""
    imm8 = w & 0xFF
    rot = ((w >> 8) & 0xF) * 2
    return ((imm8 >> rot) | (imm8 << (32 - rot))) & 0xFFFFFFFF if rot else imm8


PAGE = 0x1000
#: How much heap is mapped at a time as alloc() hands it out (PAD-777).
HEAP_STEP = 16 << 20


def _algn(x, a=PAGE):
    return (x + a - 1) & ~(a - 1)


def _u16(b, o=0):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o=0):
    return struct.unpack_from("<I", b, o)[0]


def _next_prime(n):
    """Smallest prime >= n (libstdc++ _M_next_bkt semantics; n capped sanely)."""
    n = max(2, int(n) & 0xffffffff)
    if n > 1 << 24:            # absurd request -> a fixed large prime
        return 16777259
    if n <= 2:
        return 2
    n |= 1                     # primes > 2 are odd
    while True:
        if all(n % d for d in range(3, int(n ** 0.5) + 1, 2)):
            return n
        n += 2


# --- firmware addresses (this Spike 2 build) --------------------------------
VF2_VA = 0x5bb97c          # vf2 keystream base
REG_BASE = 0x6c33f8        # runtime register block (rt table ptrs at +0xac4/8/c)
DESC_BASE = 0x703da000     # image.bin offset-identity window anchor
PROV = 0x3e8e9c            # shared codec body-provider
DISPATCH = 0x539d00        # codec dispatch: render base; decode = +0x20
QMUL_TABLE = 0x530af8      # mem16[QMUL_TABLE + 2*VOL] = volume multiply
BOOT_LO, BOOT_HI = 0x348198, 0x348408   # boot: build keystream + rt tables
CAT0_REGISTER = 0x3e7008   # register category 0
RBTREE_HDR = 0x6c7a8c      # registry rb-tree header node
RBTREE_ACC = 0x6c7a80      # byte accumulator
MASTERDIR_DECODE = 0x346d2c  # decode master directory + per-record band build
MASTERDIR_MALLOC = 0x346d74  # after malloc: r0 = dir buffer, r5 = record count
BANDLOOP = 0x347944        # per-record band-build loop head
BANDOBJ = 0x3480a8         # band-build epilogue: r7 = built codec obj
CHAIN_STUBS = (0x4bda28, 0x4bdad0, 0x348550)  # stubbed to 0 during the chain
CONTAINER_FIND = 0x348550  # of those, the sound-container find: r1 = the record's key
LENGTH_XOR = 0x5572ae9b    # length = this ^ record[16]

VOL = {1: 28, 2: 11}       # mono / stereo mixer volume -> QMUL 22294 / 42905
RET_SENTINEL = 0xdeadbee0  # even ``call()`` return trap (interwork-safe; see call())

# The codec emits in 200-sample blocks driven from a cursor that starts at 200,
# and within the block at cursor C it emits sample i only while ``C + i < length``
# (measured register-level on mono+stereo, validated + generic builds).  So a
# sound's true decoded output is exactly ``length - BLOCK`` samples — the first
# block is a cursor lead-in — and any block past that emits nothing (the decode
# scratch stays zero).  Decoding/encoding the full ``length`` would tack on (or
# silently drop) up to ~200 trailing zero samples, which is inaudible on a
# one-shot SFX but clicks at the loop point of looping music.
BLOCK = 200

# Sane master-directory record-count ceiling.  The largest shipped catalog is
# D&D's ~10.5k sounds, so 65536 has ~6x headroom; the per-category count gate
# uses the same bound.  Anything above it is a mis-read register, not a card.
MAX_RECORDS = 1 << 16

# The largest image.bin the game can open, in bytes.  The firmware opens its
# sound bank with the 32-bit file calls -- ``open``, ``__fxstat``, ``mmap``,
# never their ``64`` variants -- and a 32-bit kernel refuses a file past 2 GiB
# to a program that did not ask for large ones.  Run here, the same firmware
# reads the size back negative and loads no records at all: a bank padded to
# 2**31 - 1 bytes derives, and one byte more does not (Godzilla LE 1.16,
# PAD-175, PAD-176).  Only a build that grows the sound bank can get near it.
#
# RAISING THIS (the "2.5 GB" ask, PAD-181): this is the ONE place the ceiling
# lives, so the budget in _grows_within_bank_limit follows it.  But the number
# cannot move on its own.  It is the game program's own limit, not PAD's: the
# firmware here (and the real machine) still can't open a bigger file, so a
# higher value alone just moves the failure from "trimmed to fit" back to the
# derive reading no records.  Lifting it needs the game program itself to open
# its bank with the large-file calls -- the same kind of program change the
# blip-free option already ships and that has been confirmed on real machines
# -- and then this value re-measured against that changed program, and a real
# machine booted with a card over 2 GB before anyone relies on it.  Even then
# a 32-bit program maps the whole file into a ~3 GB address space shared with
# its code, libraries and buffers, so the practical ceiling is roughly
# 2.5-2.8 GB (about 1.5-2 h of lengthened stereo), never "no limit".
MAX_IMAGE_BYTES = (1 << 31) - 1


def emitted_length(length):
    """True decoded sample count for a sound of header ``length`` (see BLOCK)."""
    return max(0, int(length) - BLOCK)


# MULTI-BAND RECORDS (PAD-637).  A record whose codec obj says N bands (+0x1c)
# and a frame of stride = N * chan words (+0x1a) holds N variants of one sound,
# interleaved frame by frame: frame i is variant 1's sample i (one word mono,
# the u0/u1 pair stereo), variant 2's sample i, ... variant N's.  The game plays one variant per voice -- the band
# number at voice+0x20, 1-based, chosen from a table of game-state tests when
# the voice starts (0x1d5f50 on Led Zeppelin Pro 1.22) and switched live through
# voice+0x21, which the codec crossfades into.  Mono band k reads word
# ``k - 1 + N * i`` with keystream index ``seed + k - 1 + N * cursor``: an
# ordinary mono sound is the N = 1 case at band 0, which is why it reads one word
# below its body (delta = -1).  The voice setup gives these records codec
# functions of their own (locate.find_band_codecs).  Led Zeppelin LE/Pro 1.22
# carry ten mono ones (N = 12 or 24: a sound stepped through twelve pitches, the
# 24 ones in left / right pairs), Foo Fighters LE/Pro 1.04 one stereo song in two
# mixes (N = 2); no other build derived on this machine has any.  Read as one
# plain sound they came out as stationary noise.  Extract writes a record as its
# variants one after another, in band order; Write encodes each variant into its
# own lane.

def bands_of(p):
    """How many variants record *p* interleaves (1 for a plain sound): its
    frame is ``stride`` words, ``chan`` words per variant."""
    chan = int(p.get("chan", 1))
    if chan not in (1, 2):
        return 1
    st = int(p.get("stride", chan) or chan)
    if st <= chan or st % chan:
        return 1
    n = st // chan
    raw = p.get("_rawobj")
    if raw and len(raw) > 0x1c and raw[0x1c] != n:
        return 1                 # bands not stride / chan: a layout not seen
    return n


def band_params(p, band):
    """*p* narrowed to its variant *band* (1-based): a mono sound of the same
    length whose decode / keystream recovery drives the codec with that band."""
    return dict(p, band=int(band))


def frame_bytes(p):
    """Bytes one sample frame of record *p* takes in the bank: 2 mono, 4
    stereo, ``2 * stride`` for a multi-band record (all its variants)."""
    if bands_of(p) > 1:
        return 2 * int(p["stride"])
    return 4 if int(p.get("chan", 1)) == 2 else 2


def emitted_total(p):
    """Samples a record decodes to: every variant's emitted run, back to back."""
    return emitted_length(p.get("length", 0)) * (
        1 if "band" in p else bands_of(p))


def _md_record_count(eng, dst):
    """Record count at the master-directory malloc-return PC (where the
    MASTERDIR_MALLOC hook sits, ``dst`` = the returned buffer in r0).

    Most builds still hold the raw count in r5 there (the ``*24`` size is built
    in a scratch register).  Deadpool Pro 1.16 is the first observed build that
    REUSES r5 for the aligned byte size it passes to malloc
    (``add r5, r7, #0xf ; bic r5, r5, #0xf``), so r5 reads ~24x high — which
    chained the derive through tens of thousands of garbage records (the
    "Deriving codec parameters" hang a field report sat on for 24+ minutes).
    The import stub SERVED that malloc, so its recorded ``(ptr, size)`` is
    ground truth: when ``dst`` is that ptr, ``size // 24`` is the record count
    regardless of which register the build kept it in (the 16-byte alignment
    pad is < 24, so the floor division is exact).  r5 stays as the fallback for
    an allocation the stub didn't serve."""
    la = getattr(eng, "_last_alloc", None)
    if la and la[0] == dst and la[1] >= 24:
        return la[1] // 24
    return eng.mu.reg_read(UC_ARM_REG_R5)


def _accept_masterdir_malloc(cap, dst, n):
    """First-hit capture for the master-directory record-array malloc hook.

    Accepts ``(dst, n)`` into ``cap`` and returns True only when ``n`` is a
    sane record count (``n`` from :func:`_md_record_count`).  A wild value
    means the hook landed on the wrong PC — a firmware build newer than the
    locator knows.  Accepting it anyway disarms the fail-fast watchdog
    and sends the derive into ``_ensure_range``/``mem_read`` over ``n * 24``
    bytes — gigabytes of page churn that a field report saw as "Deriving codec
    parameters" sitting for 24+ minutes with no error.  Rejecting keeps the
    watchdog armed (a later sane hit can still win), so an unmapped build bails
    within ~1-2 min with the clear unmapped-build error; the bogus count is
    kept in ``cap["badrec"]`` so that error names it."""
    if cap["mddst"] is not None:
        return False
    if not (1 <= n <= MAX_RECORDS):
        cap["badrec"] = n
        return False
    cap["mddst"] = dst
    cap["nrec"] = n
    return True


def pick_slot(pool, tie):
    """The codec entry to use out of ``pool`` = ``[(fn_va, specflat), ...]`` in
    dispatch-slot order: the FIRST one scoring within *tie* of the best.

    Ranking purely by specflat is unstable, because the pool routinely holds the
    same codec twice.  Sub-slots 0/2 (stereo) and 1/3 (mono) reach one codec by
    two entries that decode the same stream -- one of them starting a body word
    earlier -- so their scores differ only by measurement jitter (<=6e-5
    measured), and ``min`` hands the decision to that jitter.  Since the pool is
    built in dispatch order and the wrong codec never scores within *tie*
    (>=0.0993 away measured), taking the first qualifying entry resolves an
    equivalent pair the same way every time, on the lower sub-slot the validated
    build itself uses.  Returns None for an empty pool."""
    if not pool:
        return None
    floor = min(sf for _fn, sf in pool)
    for fn, sf in pool:
        if sf <= floor + tie:
            return fn
    return pool[0][0]


PROGRESS_UPDATES = 200


def _progress_step(nrec):
    """Report every Nth record so a catalog of any size gets about
    :data:`PROGRESS_UPDATES` updates.

    The chain calls back from inside its hot loop, so this bounds how often a
    slow consumer (a GUI marshalling to its main thread) is entered: without it
    Deadpool Pro 1.16 would fire 8175 times.  Never 0 -- a 0 step would mean
    ``idx % step`` raises and the derive dies for a small catalog.

    Rounds the step UP: floor division leaves a step fractionally too small and
    overshoots the budget (8175 // 200 = 40 gives 205 updates, not 200)."""
    n = int(nrec)
    return max(1, -(-n // PROGRESS_UPDATES))


def collapse_shadowed(rows):
    """Rows with the dead half of each duplicated sound removed.

    A card whose sound bank has been grown carries TWO records for a grown
    sound: the stock one, still pointing at the old short body, and an appended
    one pointing at the longer body past the old end of the file.  Both build a
    codec object and both register with the game's sound container, each
    under a key of its own; the build re-points the play tables that named
    the stock record at the appended one, so the stock record is dead weight
    -- and leaving it in the params would name the dead slot ``idxN.wav`` on
    the next Extract and encode a later edit of that file into a body nothing
    plays.

    So: keep the LAST row of each identity, give it the FIRST's index (that is
    the number the sound has always had), and record the index it actually came
    from in ``row["shadows"]``.  Rows on a stock card are all distinct, so this
    returns them unchanged."""
    first, last, order = {}, {}, []
    for r in rows:
        ident = r.get("identity")
        if ident is None:                 # a row that faulted; keep it as is
            ident = ("idx", r.get("idx"))
        if ident not in first:
            first[ident] = r.get("idx")
            order.append(ident)
        last[ident] = r
    if len(order) == len(rows):
        return rows
    out = []
    for ident in order:
        r = last[ident]
        if r.get("idx") != first[ident]:
            r = dict(r, idx=first[ident], shadows=r.get("idx"))
        out.append(r)
    return out


def _record_write_addr(md_range, r9, rec_idx=None):
    """Where the chain replay may write a master-directory record, or None.

    :meth:`Spike2Emu._drive_step` hands each record back to the band build by
    writing it at ``r9 - 8``.  That is right on the validated build, where r9 at
    the loop head is the record cursor.  It is NOT right on newer builds: their
    loop head opens ``and r1, sb, #1`` — r9 is a packed data word, so ``r9 - 8``
    is a pseudo-random 32-bit address and the replay maps a page and scribbles
    24 bytes of live guest memory once per record.  Deadpool Pro 1.16 throws
    8175 such darts; one lands at record 4714, and from there every record's
    predictor (obj+0x18) is built from corrupted state — 3461 of its 8175 sounds
    decoded to stationary noise (spectral flatness ~0.67 / rms ~6400, the
    wrong-codec signature).  Big catalogs get hit hardest because each record is
    another dart: TMNT 1.58 (2067 sounds) lost only ~0.7%.

    The record already sits in the record array, and the ONE address where
    writing it back is provably a no-op is its own slot — ``lo + rec_idx*24``,
    which is where the validated build's cursor points on every record
    (measured: TMNT 1.58 writes slot N on record N, all N).  Anywhere else is
    corruption, INCLUDING inside the array: bounding the dart to the record
    array was not enough, because a misaligned hit straddles two records and
    rewrites them with a third record's bytes.  Beatles 1.29 threw exactly one
    accepted dart in 933 records, during record 66, at ``md+10062`` — slot
    419.25 — clobbering slots 419 and 420.  Record 419's band object came out
    structurally impossible (length 3011441464, stride 8, band-0 key offset 0)
    and the chain never recovered: all 514 records from 419 to the end of the
    catalog decoded to stationary noise, 55% of the card, which is what made a
    user's mods for those sounds fail to transfer onto it (PAD-108).

    So: allow the write only when it lands exactly on *rec_idx*'s own slot
    inside ``md_range`` (``(lo, hi)``, the record array; ``(0, 0)`` when
    unknown, which allows nothing).  ``rec_idx`` omitted -> nothing is allowed,
    since without it no address can be shown to be a no-op."""
    lo, hi = md_range
    if hi <= lo or rec_idx is None:
        return None
    dst = (r9 - 8) & 0xffffffff
    slot = lo + rec_idx * 24
    if dst == slot and lo <= dst and dst + 24 <= hi:
        return dst
    return None

# Byte signatures (ARM function prologues) of the supported firmware build at a
# few of the hardcoded addresses above.  The codec oracle is pinned to this
# exact build; a card whose ``game`` ELF doesn't match is a *different* Spike 2
# build (different title/version) whose codec lives at other addresses, so its
# keystream can't be built from these constants.  Video extraction is fully
# data-driven and still works; audio decode needs this map to match.
_BUILD_SIG = {
    BOOT_LO:       bytes.fromhex("f0432de9"),   # stmdb sp!, {r4-r9, lr}
    CAT0_REGISTER: bytes.fromhex("f0402de9"),   # stmdb sp!, {r4-r7, lr}
    PROV:          bytes.fromhex("f04f2de9"),   # stmdb sp!, {r4-r11, lr}
}


def _build_supported_raw(raw):
    try:
        segs, _ = parse_elf(raw)
    except Exception:
        return False

    def _at(va, n):
        for vaddr, off, filesz, _memsz in segs:
            if vaddr <= va < vaddr + filesz:
                return raw[off + (va - vaddr): off + (va - vaddr) + n]
        return b""

    return all(_at(va, len(sig)) == sig for va, sig in _BUILD_SIG.items())


def firmware_build_supported(game_real_path):
    """True if the card's ``game`` firmware is the validated (TMNT 1.58) build
    the codec oracle's hardcoded addresses were mapped from.  Cheap: parses the
    ELF program headers and compares a few prologue bytes; never boots."""
    try:
        raw = open(game_real_path, "rb").read()
    except Exception:
        return False
    return _build_supported_raw(raw)


def audio_decode_supported(game_real_path):
    """True if this firmware's audio can be decoded: either the validated build
    (above) or a *different* build whose codec addresses locate generically
    (see :mod:`.locate`).  A game program they don't locate in (one no build
    in the library is like: a program changed outside PAD, a build the
    locator has never met) returns False, so the engine skips audio
    gracefully; :func:`audio_decode_missing` says what wasn't found."""
    return not audio_decode_missing(game_real_path)


def audio_decode_missing(game_real_path):
    """What keeps this firmware's audio from decoding: ``[]`` when it decodes,
    else the names :func:`.locate.missing` gives (``["unreadable: <why>"]``
    when the file can't be read)."""
    try:
        raw = open(game_real_path, "rb").read()
    except Exception as e:
        return ["unreadable: %s" % e]
    if _build_supported_raw(raw):
        return []
    from . import locate
    return locate.missing(raw=raw)


def board_bus(game_real_path):
    """The bus addresses of a board-keyed program (``BUS_XCHG``, ``BUS_SEED``,
    ``BUS_SEEDS``; see :mod:`.netbridge`), or None for a program that carries
    its own key.  The engine uses it to copy the board's program off the card
    beside ``game_real``, where :class:`Spike2Emu` looks for it."""
    try:
        raw = open(game_real_path, "rb").read()
        st = _static_analysis(raw, parse_elf(raw)[0])
    except Exception:
        return None
    a = st.addrs or {}
    if not a.get("BUS_XCHG"):
        return None
    return {k: a[k] for k in ("BUS_XCHG", "BUS_SEED", "BUS_SEEDS")}


class _Static:
    """What :class:`Spike2Emu` reads off a game program before it boots it."""
    __slots__ = ("generic", "addrs", "audio_supported", "atomic_pcs", "plt_entry")

    def __init__(self, generic, addrs, audio_supported, atomic_pcs, plt_entry):
        self.generic = generic
        self.addrs = addrs
        self.audio_supported = audio_supported
        self.atomic_pcs = atomic_pcs
        self.plt_entry = plt_entry


#: game program digest -> :class:`_Static`, newest last (see _static_analysis)
_STATIC = {}
_STATIC_KEEP = 4
#: guards _STATIC: an Extract and a build in the same app process can each
#: make an emulator at the same moment
_STATIC_LOCK = threading.Lock()


def _scan_words(raw, off, size):
    """The offsets from *off* of the words of ``raw[off:off + size]`` that are an
    LDREX/STREX (as :func:`_atomic_kind` has it) and of those that are a
    ``ldr pc, [ip, #imm]!``, both in order.  A game program can be 190 MB (its
    data is inside), and word by word in Python that was 11 s of every emulator
    made of it (PAD-2598)."""
    import numpy as np
    exclusive, jumps = [], []
    step = 1 << 20
    for at in range(0, size, step):
        w = np.frombuffer(raw, "<u4", min(step, size - at) // 4, off + at)
        # all eight forms of _ATOMIC, unconditional
        hit = np.flatnonzero((w & np.uint32(0xFF8000F0)) == np.uint32(0xE1800090))
        exclusive += (at + 4 * hit).tolist()
        hit = np.flatnonzero((w & np.uint32(0xFFFFF000)) == np.uint32(0xE5BCF000))
        jumps += (at + 4 * hit).tolist()
    return exclusive, jumps


def kept_static():
    """What :func:`_static_analysis` has worked out in this process, to hand to
    another one (:func:`share_static`)."""
    with _STATIC_LOCK:
        return dict(_STATIC)


def share_static(kept):
    """Start this process with another's :func:`kept_static`.  It is kept by the
    program's digest, so it can only answer for the same program."""
    with _STATIC_LOCK:
        _STATIC.update(kept)


def _static_analysis(raw, segs):
    """The firmware's addresses (:func:`.locate.locate_all` on a generic build),
    every LDREX/STREX and every PLT thunk entry of *raw*, worked out once per
    game program in this process.

    A build makes five or more emulators of the same program (the grown derive,
    the chain encode's two, the integrity check, the final decode), and each
    spent about 0.65 s of its 1.1 s setup scanning the program word by word.
    The answer depends on the program's bytes alone, so it is kept by their
    digest; each emulator gets its own copies of the tables."""
    import hashlib
    key = hashlib.sha1(raw).digest()
    with _STATIC_LOCK:
        got = _STATIC.pop(key, None)
    if got is None:
        # worked out outside the lock: two threads on the same new program
        # both do the work once and keep the same answer
        generic = not _build_supported_raw(raw)
        if generic:
            from . import locate
            addrs = locate.locate_all(raw=raw)
            supported = addrs is not None
        else:
            addrs, supported = None, True
        atomic, plt = set(), {}
        # ELF PLT thunk entries (`add ip, pc, #.. ; [add ip, ip, #..] ; ldr
        # pc, [ip, #..]!`) -> the absolute GOT slot the thunk loads PC from.
        # unicorn mistranslates the `ldr pc` terminator on some builds (it
        # returns to the caller AND clobbers r0 instead of loading the GOT),
        # silently no-op'ing every call through that thunk (e.g. Led Zeppelin
        # LE 1.22.0's boot-time memcpy that fills the sound catalog).  We
        # intercept at the *entry* and branch through the precomputed GOT
        # ourselves, so the bad instruction never runs -- see _plt_branch.
        for vaddr, off, filesz, _memsz in segs:
            # index every LDREX/STREX so the global hook can emulate them
            # inline (the firmware's C++ runtime uses atomics heavily; the boot
            # runs under the global hook, which steps past each one itself).
            exclusive, jumps = _scan_words(raw, off, filesz & ~3)
            atomic.update(vaddr + i for i in exclusive)
            for i in jumps:
                w = _u32(raw, off + i)
                # `ldr pc, [ip, #imm]!` terminating a thunk: walk the preceding
                # `add ip, ip` chain back to the `add ip, pc` entry and fold the
                # (constant) immediates into the absolute GOT address.
                j = i - 4
                while j >= 0 and (_u32(raw, off + j) & 0xFFFFF000) == 0xE28CC000:
                    j -= 4
                if j < 0 or (_u32(raw, off + j) & 0xFFFFF000) != 0xE28FC000:
                    continue
                got_va = (vaddr + j + 8) & 0xFFFFFFFF
                for k in range(j, i, 4):
                    got_va = (got_va + _rotimm(_u32(raw, off + k))) & 0xFFFFFFFF
                plt[vaddr + j] = (got_va + (w & 0xFFF)) & 0xFFFFFFFF
        got = _Static(generic, dict(addrs) if addrs is not None else None, supported,
                      frozenset(atomic), plt)
    with _STATIC_LOCK:
        _STATIC.pop(key, None)
        _STATIC[key] = got
        while len(_STATIC) > _STATIC_KEEP:
            _STATIC.pop(next(iter(_STATIC)), None)
    return got


def _raw_read_hook(mu, fn, begin, end):
    """Register *fn* as a ``UC_HOOK_MEM_READ`` over ``[begin, end]`` straight
    through unicorn's C API (see :meth:`Spike2Emu.add_read_hook`); raises when
    the binding's private attributes are not where this expects them, before
    anything is registered."""
    import ctypes

    from unicorn.unicorn_py3 import unicorn as _U
    callbacks = mu._callbacks                 # where hook_del looks; checked first
    fptr = _U.HOOK_MEM_ACCESS_CFUNC(fn)
    hh = _U.uc_hook_h()
    status = _U.uclib.uc_hook_add(
        mu._uch, ctypes.byref(hh), UC_HOOK_MEM_READ, fptr,
        ctypes.c_void_p(0), ctypes.c_uint64(begin), ctypes.c_uint64(end))
    if status != 0:
        raise UcError(status)
    callbacks[hh.value] = fptr                # kept alive; hook_del drops it
    return hh.value


#: ``PAD_DERIVE_HOOKS=global`` runs a generic build's params derive under the
#: per-instruction code hook it used before the narrow derive (a comparison
#: switch: both give the same rows, the narrow one 2-17x sooner).
DERIVE_HOOKS_ENV = "PAD_DERIVE_HOOKS"
#: ``PAD_BOOT_HOOKS=global`` boots a generic build under the per-instruction
#: code hook it used before PAD-609 (a comparison switch: the same machine state).
BOOT_HOOKS_ENV = "PAD_BOOT_HOOKS"
#: appended to a narrow derive's failure (see :meth:`Spike2Emu.derive_params`)
NARROW_DERIVE_HINT = ("(Sound derive ran under narrow hooks; %s=global runs "
                      "the older, slower derive.)" % DERIVE_HOOKS_ENV)


class _ExtraHooks(dict):
    """:attr:`Spike2Emu.extra`, ``{address: handler}``.

    Under the global code hook every address is looked up here on every
    instruction, so a plain ``extra[addr] = fn`` is enough to be called there.
    Under narrow (address-filtered) hooks an address fires only when it has a
    hook of its own; while :attr:`watch` is set (a narrow derive) assigning a
    handler registers that hook too, so the derive's own ``extra[...] = ...``
    and a caller's handler set before the derive both keep working."""

    __slots__ = ("watch",)

    def __init__(self):
        super().__init__()
        self.watch = None

    def __setitem__(self, addr, fn):
        super().__setitem__(addr, fn)
        if self.watch is not None:
            self.watch(addr)


def plt_branches(plt_entry, generic, handlers):
    """The PLT thunk entries :meth:`Spike2Emu._plt_branch` sends through their GOT
    slots: every one on a generic build; on the validated build all but those its
    own :attr:`Spike2Emu.PLT` handlers emulate whole. PAD-645: branching through
    the GOT after such a handler ran the import a second time (operator new on
    its own pointer), and TMNT Pro 1.58's derive stopped at 7 of its 2053
    sounds (since 6c5c0c15)."""
    out = dict(plt_entry)
    if not generic:
        for a in handlers:
            out.pop(a, None)
    return out


class Spike2Emu:
    # memory layout (no region overlaps; see module docstring)
    STK = 0x20000000; STKSZ = 0x00400000
    HEAP = 0x30000000; HEAPSZ = 0x20000000          # 0x30000000..0x50000000
    IMPORT = 0x60000000
    LAND = 0x10000000                               # decode return sentinel
    OBJ_VA = 0x18000000; VOICE_VA = 0x18001000      # codec obj + voice
    ACC_VA = 0x19000000                             # decode scratch (fixed; see setup_decode)
    BB = 0x50000000                                 # body buffer (grown lazily)

    def __init__(self, game_real_path, image_path, card_copy=False):
        # PAD-777: *card_copy* for an emulator that will write the card (the
        # Write's integrity check lays the re-encoded sounds over it): its window
        # is a copy-on-write view from the start, as every emulator's was
        self._card_copy = bool(card_copy)
        raw = open(game_real_path, "rb").read()
        self._gr_path = game_real_path   # re-read on demand for SFX-name mining
        segs, relocs = parse_elf(raw)
        self._segs = segs   # (vaddr, off, filesz, memsz) — for fn-ptr validation
        # Firmware addresses: the validated (TMNT) build uses the hardcoded
        # module constants; any other build's codec lives elsewhere, so locate
        # every address generically (see :mod:`.locate`).  ``audio_supported``
        # is False for a build that doesn't locate (engine skips audio).
        st = _static_analysis(raw, segs)
        self._generic = st.generic
        self.audio_supported = st.audio_supported
        self._set_addrs(copy.deepcopy(st.addrs) if st.addrs is not None else None)
        # PAD-777: the card windows are read-only views that take writes in pages
        # of their own (spike2.window), so mapping image.bin commits nothing
        mu = WindowUc(UC_ARCH_ARM, UC_MODE_ARM)
        self.mu = mu
        # every LDREX/STREX, so the global hook can emulate them inline, and
        # the ELF PLT thunk entries -> their GOT slots (see _static_analysis)
        self._atomic_pcs = set(st.atomic_pcs)
        self._plt_entry = plt_branches(st.plt_entry, st.generic, self.PLT)
        for vaddr, off, filesz, memsz in segs:
            b = vaddr & ~0xfff
            e = _algn(vaddr + memsz)
            mu.mem_map(b, e - b)
            mu.mem_write(vaddr, raw[off:off + filesz])
        mu.mem_map(self.STK, self.STKSZ)
        # PAD-777: the heap is mapped as alloc() hands it out (HEAP_STEP at a
        # time), not 512 MB up front: Unicorn commits a region's whole size
        self._heap_mapped = self.HEAP
        self._map_heap(self.HEAP + 0x100000 + HEAP_STEP)
        mu.mem_map(self.IMPORT & ~0xfff, 0x4000)
        mu.mem_map(self.LAND & ~0xfff, PAGE)
        self.heap = self.HEAP + 0x100000

        # image.bin backing (offset-identity window; keep the handle alive).
        self._imgf = open(image_path, "rb")
        self.mm = mmap.mmap(self._imgf.fileno(), 0, access=mmap.ACCESS_READ)
        self.imgsize = self.mm.size()
        self.mapped_pages = set()
        self._cardf = None          # private COW view backing the guest window
        self._cardbuf = None        # ctypes handle on it (must outlive the map)
        self._card_lo = self._card_hi = 0
        # (mapped below, once self.log exists for its best-effort diagnostic)

        # GOT import stubs: point each slot at a per-name sentinel address.
        self.name2sent = {}; self.imports = {}
        sent = self.IMPORT
        for got_va, name in relocs:
            if name not in self.name2sent:
                self.name2sent[name] = sent
                self.imports[sent] = name
                sent += 4
            try:
                mu.mem_write(got_va, struct.pack("<I", self.name2sent[name]))
            except UcError:
                pass
        mu.mem_write(self.IMPORT, b"\x00" * 0x4000)

        self.fds = {}; self.nextfd = 10
        self.faults = []; self.ondemand = 0
        self.extra = _ExtraHooks(); self.log = []
        # Before _hooks(): its unmapped-memory handler calls _ensure_page, which
        # must already know the card window is backed in one piece.
        self._map_card_window()
        # Optional per-instruction watchdog (set only during params derivation).
        # The global code hook calls it each instruction so a mis-located build
        # can bail early instead of burning the whole instruction cap.
        self._watchdog = None
        self._hooks()
        # PAD-674: a board-keyed program gets the CPU board's answers from the
        # board's own program, copied off the card beside game_real
        self.board = None
        if self.BUS:
            from . import netbridge
            self.board = netbridge.beside(game_real_path)
            self.extra[self.BUS["xchg"]] = self._at_bus

        # decode scratch (set up lazily by setup_decode)
        self.BBSZ = 0
        self.ACC = None
        self._decode_ready = False
        self._mapped = set()
        self.st = {"R": 0, "k": 0}
        self._slot_cache = {}   # (scale, chan) -> resolved codec entry (generic)
        # PAD-1551: an entry no sound of the key has read as clear audio through
        # yet (see _resolve_entry): used until one does, never trusted over it
        self._slot_weak = {}
        # (lo, hi) of the master-directory record array, set by the chain that
        # is replaying it; bounds the record write-back (see _record_write_addr).
        self._md_range = (0, 0)

    def _set_addrs(self, addrs):
        """Bind every firmware address as an instance attribute.  Defaults are
        the validated (TMNT) module constants; ``addrs`` (from :mod:`.locate`)
        overrides them for any other build.  ``OBJREG`` is the band-build's
        codec-obj pointer register (TMNT r7); ``FIND_BL`` is the band-template
        lookup ``bl`` skipped on generic builds (None on the validated build,
        whose real lookup already works)."""
        self.BOOT_LO = BOOT_LO; self.BOOT_HI = BOOT_HI
        self.VF2_VA = VF2_VA; self.REG_BASE = REG_BASE
        self.PROV = PROV; self.DISPATCH = DISPATCH; self.QMUL_TABLE = QMUL_TABLE
        self.CAT0_REGISTER = CAT0_REGISTER
        self.RBTREE_HDR = RBTREE_HDR; self.RBTREE_ACC = RBTREE_ACC
        self.MASTERDIR_DECODE = MASTERDIR_DECODE
        self.MASTERDIR_MALLOC = MASTERDIR_MALLOC
        self.BANDLOOP = BANDLOOP; self.BANDOBJ = BANDOBJ
        self.CHAIN_STUBS = CHAIN_STUBS; self.LENGTH_XOR = LENGTH_XOR
        # PAD-674: a board-keyed program's bus exchange, slot setter and the
        # four slot seeds (see netbridge.py); None on a program with its own key
        self.BUS = None
        self.OBJREG = 7
        self.FIND_BL = None
        # Where the record count is provably live (see locate._find_internal_pcs).
        # None on the validated TMNT 1.58 build, whose size computation uses a
        # SPARE register (`add r6,r8,#0xf`) and so leaves r5 = the count at the
        # malloc-return PC — the capture there is correct for it.
        self.MASTERDIR_COUNT = None
        self.COUNTREG = None
        # Cipher sites for the on-disk master directory (see :mod:`.masterdir`).
        # Optional: None here just means that module locates them itself from
        # the ELF, and a build where they can't be found still decodes audio.
        self.MASTERDIR_CRYPTO = None
        # Multi-band records' render functions (locate.find_band_codecs);
        # None: they decode through the slot the scale resolves to.
        self.BAND_RENDER = None
        if addrs:
            for k in ("BOOT_LO", "BOOT_HI", "VF2_VA", "REG_BASE", "PROV",
                      "DISPATCH", "QMUL_TABLE", "CAT0_REGISTER", "RBTREE_HDR",
                      "RBTREE_ACC", "MASTERDIR_DECODE", "MASTERDIR_MALLOC",
                      "BANDLOOP", "BANDOBJ", "FIND_BL"):
                setattr(self, k, addrs[k])
            self.MASTERDIR_COUNT = addrs.get("MASTERDIR_COUNT")
            self.COUNTREG = addrs.get("COUNTREG")
            self.MASTERDIR_CRYPTO = addrs.get("MASTERDIR_CRYPTO")
            self.BAND_RENDER = addrs.get("BAND_RENDER")
            if addrs.get("BUS_XCHG"):
                self.BUS = dict(xchg=addrs["BUS_XCHG"], seed=addrs["BUS_SEED"],
                                seeds=tuple(addrs["BUS_SEEDS"]))
            self.OBJREG = addrs["OBJREG"]
            # generic derive skips the template lookup (find-skip) instead of
            # stubbing the chain helpers, and takes the length from the raw obj.
            self.CHAIN_STUBS = ()
            self.LENGTH_XOR = 0

    # ---- card window --------------------------------------------------------
    def _map_card_window(self):
        """Back the whole offset-identity card window with ONE zero-copy region.

        The fallback below pages the card in 4 KiB at a time, which makes every
        later guest memory access search an ever-growing pile of tiny unicorn
        regions: per-record derive cost is linear in the number of mapped pages,
        so the derive is QUADRATIC in catalog size.  Measured on Deadpool Pro
        1.16 (8175 sounds, 1.5 GiB image): 11.2 ms/record at record 100 rising
        to 54.5 ms by record 3000, and 18.8 min for the full derive -- against a
        flat 11.0 ms/record and ~1.5 min mapping the window in one piece.

        PAD-777: a READ-ONLY view, which commits nothing, until something writes
        the card (the game never does; the Write's integrity check does): then
        the whole window becomes a private copy-on-write view, so a write never
        reaches image.bin (:class:`.window.WindowUc`).  The copy-on-write view
        every emulator used to map committed image.bin's whole size on Windows
        (1.3 GB of Iron Maiden's 1.9 GB emulator), and three bank encoders side
        by side ran a user's PC out of memory.  Pages only materialise when
        touched (peak RSS 81 MB on the Deadpool derive).

        Best effort: any build/platform where this doesn't take keeps the paging
        path, which is still correct, just slower on big catalogs."""
        span = self.imgsize & ~(PAGE - 1)     # whole pages; tail keeps paging
        if span <= 0 or DESC_BASE + span > 0x1_0000_0000:
            return                            # would leave the 32-bit guest space
        try:
            self.mu.map_window(DESC_BASE, span, self._imgf, UC_PROT_READ | UC_PROT_EXEC,
                               copy=self._card_copy)
        except Exception as e:
            self.log.append(("card_map_ptr", str(e)))
            return
        self._card_lo, self._card_hi = DESC_BASE, DESC_BASE + span

    # ---- on-demand paging ---------------------------------------------------
    def _backing_byte_offset(self, addr):
        if DESC_BASE <= addr < DESC_BASE + self.imgsize + 0x10000:
            return addr - DESC_BASE
        return None

    def _ensure_page(self, addr):
        base = addr & ~(PAGE - 1)
        if self._card_lo <= base < self._card_hi:
            return True            # already backed by the one-piece card region
        if base in self.mapped_pages:
            return True
        try:
            self.mu.mem_map(base, PAGE)
        except UcError:
            self.mapped_pages.add(base)
            return True
        self.mapped_pages.add(base)
        fo = self._backing_byte_offset(base)
        if fo is not None and 0 <= fo < self.imgsize:
            n = min(PAGE, self.imgsize - fo)
            self.mu.mem_write(base, self.mm[fo:fo + n])
        return True

    def _ensure_range(self, addr, length):
        """Page-in everything a host-side mem_read/write will touch (the
        unmapped hook only fires for CPU accesses, not host-side ones)."""
        if length <= 0:
            return
        a = addr & ~(PAGE - 1)
        end = addr + length
        while a < end:
            self._ensure_page(a)
            a += PAGE

    def _hooks(self):
        mu = self.mu

        # Boot + params use a single global code hook (fires per instruction,
        # dispatching by address).  It's simple and proven; the ~1-2 min params
        # derivation runs once.  Decode/encode then switch to narrow,
        # address-filtered hooks (see _switch_to_narrow_hooks) so the codec body
        # runs at full JIT speed instead of paying a Python callback on every
        # one of its ~13k instructions per block (~100x faster decode).  A
        # generic build's params derive runs narrow too (_narrow_derive_begin).
        self._global_hook = mu.hook_add(UC_HOOK_CODE, self._global_code)
        self._narrow = False
        self._extra_handles = {}

        # PLT-thunk fixup: a persistent narrow hook over the thunk-entry region
        # so it runs under BOTH the global boot hook and the narrow decode hooks.
        # Registered after the global hook so, at an entry, the global hook
        # (which does nothing there) runs first.
        if self._plt_entry:
            mu.hook_add(UC_HOOK_CODE, self._plt_branch,
                        begin=min(self._plt_entry), end=max(self._plt_entry) + 4)

        def inv(mu, t, addr, sz, val, u):
            self.ondemand += 1
            if len(self.faults) < 200:
                self.faults.append((t, hex(addr), hex(mu.reg_read(UC_ARM_REG_PC))))
            try:
                self._ensure_page(addr)
                return True
            except Exception:
                return False
        mu.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED
                    | UC_HOOK_MEM_FETCH_UNMAPPED, inv)

    def _global_code(self, mu, addr, size, ud):
        """The global code hook: every instruction, dispatched by address."""
        w = self._watchdog
        if w is not None:
            w()
        if addr in self._atomic_pcs:
            self._emu_atomic(addr)
            return
        if addr in self.imports:
            self._imp(addr)
            return
        h = self.PLT.get(addr)
        if h:
            h(self)
            return
        fn = self.extra.get(addr)
        if fn:
            fn(self)

    # ---- narrow (address-filtered) hooks for the hot decode/encode path -----
    def _on_import(self, mu, addr, size, ud):
        if addr in self.imports:
            self._imp(addr)

    def _on_plt(self, mu, addr, size, ud):
        h = self.PLT.get(addr)
        if h:
            h(self)
            if addr in self._plt_entry:
                # PAD-609: on an older build the validated build's stub address can
                # be one of this build's own PLT thunks (Deadpool's __fxstat64 sits
                # at TMNT 1.58's munmap).  Under the global hook the thunk branch
                # runs AFTER the handler and wins; this hook is added after the
                # branch's, so it would have the last word and skip the import.
                # Branching again here gives the global hook's run exactly.
                self._plt_branch(mu, addr, size, ud)

    def _on_extra(self, mu, addr, size, ud):
        fn = self.extra.get(addr)
        if fn:
            fn(self)

    def _plt_branch(self, mu, addr, size, ud):
        """Take over an ELF PLT thunk at its entry: load PC from the thunk's GOT
        slot ourselves and jump there, so unicorn never executes the thunk's
        ``ldr pc`` -- which it mistranslates on some builds into a bare return
        that also clobbers r0, silently no-op'ing the imported call (e.g. Led
        Zeppelin LE 1.22.0's boot-time ``memcpy`` that fills the sound catalog).
        The thunk only leaves ip (r12, a scratch reg) holding the GOT address, so
        setting that + PC reproduces the thunk's whole effect; on builds unicorn
        handles correctly this lands on the same target, so it's a no-op."""
        got = self._plt_entry.get(addr)
        if got is None:
            return
        try:
            tgt = struct.unpack("<I", bytes(mu.mem_read(got, 4)))[0]
        except UcError:
            return
        mu.reg_write(UC_ARM_REG_R12, got)
        mu.reg_write(UC_ARM_REG_PC, tgt)

    def _switch_to_narrow_hooks(self):
        """Drop the global per-instruction code hook and replace it with hooks
        scoped to just the addresses we care about, so the codec runs natively.
        Called once, after boot/params, before the first decode."""
        if self._narrow:
            return
        mu = self.mu
        mu.hook_del(self._global_hook)
        self._global_hook = None
        # all GOT import stubs live in one contiguous sentinel block
        lo = self.IMPORT
        hi = self.IMPORT + 4 * max(1, len(self.imports)) + 4
        mu.hook_add(UC_HOOK_CODE, self._on_import, begin=lo, end=hi)
        for a in self.PLT:
            mu.hook_add(UC_HOOK_CODE, self._on_plt, begin=a, end=a)
        self._narrow = True
        # re-register any extra hooks added before the switch
        for a in list(self.extra):
            if a not in self._extra_handles:
                self._extra_handles[a] = mu.hook_add(
                    UC_HOOK_CODE, self._on_extra, begin=a, end=a)

    # ---- narrow hooks for the params derive (generic builds) ----------------
    def narrow_derive(self):
        """Whether :meth:`derive_params` runs under narrow hooks: on every
        generic build unless :data:`DERIVE_HOOKS_ENV` says ``global``.  The
        validated TMNT 1.58 path keeps the global hook it was validated with."""
        return bool(self._generic) and os.environ.get(DERIVE_HOOKS_ENV, "") != "global"

    def _narrow_derive_begin(self, addrs):
        """Run the derive under address-filtered hooks instead of the global
        per-instruction one.

        The global hook is a Python call on EVERY guest instruction (about 101
        million per Godzilla derive, 119 of its 155 s under a profiler); the
        derive only ever acts at the import sentinels, the PLT table and the
        handful of addresses in :attr:`extra`, so hooks on just those give the
        same run with the rest of the code at JIT speed: Godzilla LE 1.16 74 s
        to 4.2 s, Deadpool Pro 1.16 204 s to 27 s, Beatles 1.29 31 s to 13 s,
        every row the same.  LDREX/STREX run natively (unicorn 2 keeps the
        exclusive monitor), as they already do in the narrow decode.

        *addrs* are the derive's own handler addresses, hooked up front; any
        handler assigned while this lasts is hooked when it is set
        (:class:`_ExtraHooks`).  Returns the state :meth:`_narrow_derive_end`
        takes to put the hooks back exactly as they were, so a caller that goes
        on to set ``extra[...]`` directly under the global hook is unaffected."""
        mu = self.mu
        was_narrow = self._narrow
        base = []
        if not was_narrow:
            mu.hook_del(self._global_hook)
            self._global_hook = None
            lo = self.IMPORT
            hi = self.IMPORT + 4 * max(1, len(self.imports)) + 4
            base.append(mu.hook_add(UC_HOOK_CODE, self._on_import, begin=lo, end=hi))
            for a in self.PLT:
                base.append(mu.hook_add(UC_HOOK_CODE, self._on_plt, begin=a, end=a))
            self._narrow = True
        own = {}

        def watch(addr):
            if addr is None or addr in own or addr in self._extra_handles:
                return
            own[addr] = mu.hook_add(UC_HOOK_CODE, self._on_extra, begin=addr, end=addr)
        for a in list(self.extra) + [a for a in addrs if a is not None]:
            watch(a)
        self.extra.watch = watch
        return was_narrow, base, own

    def _narrow_derive_end(self, state):
        """Undo :meth:`_narrow_derive_begin`: drop the hooks it added and, when
        the emulator was on the global hook before, put that hook back."""
        was_narrow, base, own = state
        mu = self.mu
        self.extra.watch = None
        for hh in list(own.values()) + base:
            try:
                mu.hook_del(hh)
            except UcError:
                pass
        if not was_narrow:
            self._narrow = False
            self._global_hook = mu.hook_add(UC_HOOK_CODE, self._global_code)
        else:
            # already narrow before the derive (a decode was set up first): the
            # handlers still in ``extra`` keep hooks, as add_hook gives them
            for a in list(self.extra):
                if a not in self._extra_handles:
                    self._extra_handles[a] = mu.hook_add(
                        UC_HOOK_CODE, self._on_extra, begin=a, end=a)

    def _watchdog_block_hook(self):
        """Under narrow hooks the derive's fail-fast watchdog cannot count
        instructions one by one; a basic-block hook counts them a block at a
        time (``size // 4``, ARM words) instead, and takes itself out as soon
        as the watchdog is cleared, so a good build pays for it only until the
        record-array malloc is caught.  Returns ``{"hh": handle}`` (emptied
        once the hook has taken itself out) for the caller's cleanup."""
        mu = self.mu
        box = {}

        def on_block(mu_, addr, size, ud):
            w = self._watchdog
            if w is None:
                hh = box.pop("hh", None)
                if hh is not None:
                    mu_.hook_del(hh)
                return
            w(max(1, size >> 2))
        box["hh"] = mu.hook_add(UC_HOOK_BLOCK, on_block)
        return box

    # ---- import stubs -------------------------------------------------------
    def _emu_atomic(self, addr):
        """Emulate the LDREX*/STREX* at *addr* as a plain load / store-success,
        then step past it (correct for single-threaded emulation)."""
        mu = self.mu
        w = _u32(bytes(mu.mem_read(addr, 4)))
        k = _atomic_kind(w)
        if k is not None:
            is_store, width = k
            base = mu.reg_read(_R16[(w >> 16) & 0xf])
            try:
                if not is_store:
                    rt = (w >> 12) & 0xf
                    d = bytes(mu.mem_read(base, width))
                    if width == 8:
                        lo, hi = struct.unpack("<II", d)
                        mu.reg_write(_R16[rt], lo); mu.reg_write(_R16[rt + 1], hi)
                    else:
                        mu.reg_write(_R16[rt], int.from_bytes(d, "little"))
                else:
                    rd = (w >> 12) & 0xf; rt = w & 0xf
                    if width == 8:
                        mu.mem_write(base, struct.pack(
                            "<II", mu.reg_read(_R16[rt]) & 0xffffffff,
                            mu.reg_read(_R16[rt + 1]) & 0xffffffff))
                    else:
                        mu.mem_write(base, (mu.reg_read(_R16[rt])
                                            & ((1 << (8 * width)) - 1)).to_bytes(width, "little"))
                    mu.reg_write(_R16[rd], 0)
            except UcError:
                pass
        mu.reg_write(UC_ARM_REG_PC, addr + 4)

    def _ret(self, val=0):
        self.mu.reg_write(UC_ARM_REG_R0, val & 0xffffffff)
        self.mu.reg_write(UC_ARM_REG_PC, self.mu.reg_read(UC_ARM_REG_LR))

    def _imp(self, sent):
        mu = self.mu; nm = self.imports[sent]; r0 = mu.reg_read(UC_ARM_REG_R0)
        if nm in ("malloc", "calloc", "_Znwj", "operator new(unsigned int)",
                  "operator new[](unsigned int)", "_Znaj"):
            n = r0 if nm != "calloc" else r0 * mu.reg_read(UC_ARM_REG_R1)
            p = self.alloc(max(16, n))
            self._last_alloc = (p, n)   # ground truth for _md_record_count
            self._ret(p)
            return
        if nm in ("free", "_ZdlPv", "operator delete(void*)", "_ZdaPv",
                  "operator delete[](void*)"):
            self._ret(0); return
        if nm in ("memcpy", "memmove"):
            d = r0; s = mu.reg_read(UC_ARM_REG_R1); n = mu.reg_read(UC_ARM_REG_R2)
            self._ensure_range(s, n); self._ensure_range(d, n)
            try:
                mu.mem_write(d, bytes(mu.mem_read(s, n)))
            except UcError as ex:
                self.log.append(("memcpy_fail", hex(d), hex(s), n, str(ex)))
            self._ret(d); return
        if nm == "memset":
            d = r0; v = mu.reg_read(UC_ARM_REG_R1) & 0xff; n = mu.reg_read(UC_ARM_REG_R2)
            n = min(n, 0x800000)
            self._ensure_range(d, n)
            try:
                mu.mem_write(d, bytes([v]) * n)
            except UcError:
                pass
            self._ret(d); return
        if nm == "strlen":
            self._ensure_range(r0, 256)
            try:
                b = bytes(mu.mem_read(r0, 256))
                self._ret(b.index(0) if 0 in b else 256)
            except UcError:
                self._ret(0)
            return
        if nm in ("mlock", "munlock"):
            self._ret(0); return
        if nm in ("open", "open64", "openat"):
            self._open(); return
        if nm in ("__fxstat", "__xstat", "fstat", "stat",
                  "__fxstat64", "__xstat64", "fstat64", "stat64"):
            # 64-bit variants matter for the per-category banks (the loader reads
            # the fstat size for the mmap length); cat-0 is offset-identity and
            # doesn't depend on it, but routing them is harmless there.
            self._fstat(); return
        if nm in ("mmap", "mmap64"):
            self._mmap(); return
        if nm in ("munmap", "close", "read", "pread", "lseek", "lseek64"):
            self._ret(0); return
        # ``.dynsym`` names are mangled (``_ZSt29_Rb_tree_insert_and_rebalance``);
        # accept the demangled spelling too.  (On TMNT the hardcoded PLT stub
        # masked this; other builds reach it only by name via the GOT path.)
        if (nm.startswith("_ZSt29_Rb_tree_insert_and_rebalance")
                or nm.startswith("std::_Rb_tree_insert_and_rebalance")):
            self._rbinsert_regs(); return
        # std::_Rb_tree_increment / _decrement (in-order successor / predecessor)
        # -- both overloads (P... and PK... = const) mangle with this prefix.
        # Needed by builds that iterate a non-empty registry map during the
        # master-directory decode (Led Zeppelin LE 1.22.0); the old ret-0 stub
        # made that iteration loop forever off node 0.
        if (nm.startswith("_ZSt18_Rb_tree_increment")
                or nm.startswith("std::_Rb_tree_increment")):
            self._ret(RB.increment(mu, r0)); return
        if (nm.startswith("_ZSt18_Rb_tree_decrement")
                or nm.startswith("std::_Rb_tree_decrement")):
            self._ret(RB.decrement(mu, r0)); return
        # std::__detail::_Prime_rehash_policy::_M_next_bkt(unsigned n) const
        # returns the next prime >= n for a std::unordered_map's bucket count.
        # Returning 0 (the default stub) leaves bucket_count==0, so a later
        # bucket = hash % bucket_count divides by zero and the firmware's
        # band-template lookup throws.  Return a real prime so the map works.
        if nm.startswith("_ZNKSt8__detail20_Prime_rehash_policy11_M_next_bkt"):
            self._ret(_next_prime(mu.reg_read(UC_ARM_REG_R1))); return
        self._ret(0)

    def _read_cstr(self, va, maxn=96):
        self._ensure_range(va, maxn)
        try:
            b = bytes(self.mu.mem_read(va, maxn))
            return b.split(b"\x00")[0].decode("latin1")
        except Exception:
            return "?"

    def _open(self):
        fn = self._read_cstr(self.mu.reg_read(UC_ARM_REG_R0))
        fd = self.nextfd; self.nextfd += 1
        self.fds[fd] = fn
        self._ret(fd)

    def _fstat(self):
        mu = self.mu; fd = mu.reg_read(UC_ARM_REG_R1); sb = mu.reg_read(UC_ARM_REG_R2)
        # cat-0 only needs image.bin; any fd reports the image size (offset
        # identity makes that the correct backing for every served file).
        try:
            mu.mem_write(sb, b"\x00" * 0x60)
            mu.mem_write(sb + 0x2c, struct.pack("<Q", self.imgsize))
        except UcError:
            pass
        self._ret(0)

    def _mmap(self):
        mu = self.mu
        sp = mu.reg_read(UC_ARM_REG_SP)
        off = struct.unpack("<I", bytes(mu.mem_read(sp + 4, 4)))[0]
        self._ret(DESC_BASE + off)   # offset identity: base + rel == image[off+rel]

    def _sprintf(self):
        mu = self.mu
        buf = mu.reg_read(UC_ARM_REG_R0)
        fmt = self._read_cstr(mu.reg_read(UC_ARM_REG_R1))
        arg = mu.reg_read(UC_ARM_REG_R2)
        try:
            s = (fmt % arg).encode() + b"\x00"
        except Exception:
            s = fmt.encode() + b"\x00"
        try:
            mu.mem_write(buf, s)
        except UcError:
            pass
        self._ret(len(s) - 1)

    def _opnew(self):
        n = self.mu.reg_read(UC_ARM_REG_R0)
        p = self.alloc(max(16, n))
        self._last_alloc = (p, n)       # ground truth for _md_record_count
        self._ret(p)

    def _rbinsert_regs(self):
        mu = self.mu
        il = mu.reg_read(UC_ARM_REG_R0); x = mu.reg_read(UC_ARM_REG_R1)
        p = mu.reg_read(UC_ARM_REG_R2); h = mu.reg_read(UC_ARM_REG_R3)
        try:
            RB.insert_and_rebalance(mu, il & 1, x, p, h)
        except Exception as e:
            self.log.append(("rbinsert_err", str(e)))
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    # PLT stub address -> handler (this firmware build).
    PLT = {
        0x15744: lambda s: s._open(),
        0x14a78: lambda s: s._fstat(),
        0x15a74: lambda s: s._mmap(),
        0x155d0: lambda s: s._ret(0),     # close
        0x15dc8: lambda s: s._ret(0),     # munmap
        0x1b420: lambda s: s._sprintf(),
        0x1632c: lambda s: s._rbinsert_regs(),
        0x156b4: lambda s: s._opnew(),
    }

    def alloc(self, n):
        p = self.heap
        self.heap = p + _algn(max(16, n), 16) + 64
        if self.heap > self._heap_mapped:
            self._map_heap(self.heap)
        return p

    def _map_heap(self, top):
        """Map the heap up to *top* (in HEAP_STEP pieces, never past the HEAP
        window: a boot that asks for more, as Led Zeppelin 1.21's does, runs on
        into pages mapped on demand as it always has)."""
        end = min(self.HEAP + self.HEAPSZ, _algn(top, HEAP_STEP))
        if end <= self._heap_mapped:
            return
        try:
            self.mu.mem_map(self._heap_mapped, end - self._heap_mapped)
        except UcError:
            # a page the guest already faulted in there: page by page
            self._ensure_range(self._heap_mapped, end - self._heap_mapped)
        self._heap_mapped = end

    def add_hook(self, addr, fn):
        self.extra[addr] = fn
        if self._narrow and addr not in self._extra_handles:
            self._extra_handles[addr] = self.mu.hook_add(
                UC_HOOK_CODE, self._on_extra, begin=addr, end=addr)

    def del_hook(self, addr):
        self.extra.pop(addr, None)
        hh = self._extra_handles.pop(addr, None)
        if hh is not None:
            self.mu.hook_del(hh)

    def patch_card(self, off, data):
        """Lay *data* over the card at image offset *off* in THIS emulator's
        view only: the window is a private copy-on-write map (or pages copied
        in), so the file on disk never changes.  The same bytes a copy of
        ``image.bin`` patched on disk would show the firmware, without the
        copy (1.65 GB on Godzilla).  Call before :meth:`boot` to have the whole
        run see them, as a patched file would.  Raises ``ValueError`` for a
        range past the end of the image: a patched copy would have grown, and
        the size the firmware is told (fstat) would not match."""
        n = len(data)
        if off < 0 or off + n > self.imgsize:
            raise ValueError("patch 0x%x+%d is outside the %d-byte image"
                             % (off, n, self.imgsize))
        if not n:
            return
        self._ensure_range(DESC_BASE + off, n)
        self.mu.mem_write(DESC_BASE + off, bytes(data))

    def patch_cards(self, patches):
        """:meth:`patch_card` for every ``{off: data}`` of *patches*, in order (the
        first makes the card window a copy-on-write view of its own: PAD-777)."""
        for off in sorted(patches):
            self.patch_card(off, patches[off])

    def add_read_hook(self, fn, begin, end):
        """A ``UC_HOOK_MEM_READ`` hook over ``[begin, end]`` calling
        ``fn(uc_or_handle, access, address, size, value, user_data)``; returns
        a handle ``self.mu.hook_del`` takes.

        A hook that fires millions of times (the consumed-read map sees every
        guest read of the card) spends most of its time in the binding's own
        layers: its exception guard and the closure that re-orders the
        arguments are two Python frames per read.  Registering *fn* straight
        through unicorn's C API as a ctypes callback leaves one.  *fn* gets the
        raw engine handle, not the ``Uc``, as its first argument, and must not
        raise (ctypes reports and ignores an exception, where the binding stops
        the emulation).  If the private attributes this reaches for ever move,
        it falls back to the ordinary ``hook_add``, which calls *fn* the same
        way with the ``Uc`` first."""
        try:
            return _raw_read_hook(self.mu, fn, begin, end)
        except Exception:
            return self.mu.hook_add(UC_HOOK_MEM_READ, fn, begin=begin, end=end)

    @property
    def fast_reg_read(self):
        """``(uc_reg_read C function, uc handle)`` for reading a register
        straight through unicorn's C API from inside a hot hook, or ``None`` if
        this unicorn build doesn't expose them.

        The keystream-recovery capture fires a code hook once per output sample
        (hundreds of thousands of times for a long song) and reads one register
        each time; the normal ``mu.reg_read`` Python wrapper re-selects the
        register class and allocates a fresh ctypes object every call, which
        profiling showed to be ~30% of the whole re-encode.  Bypassing it (the
        caller reuses one buffer + this bound C function) is a pure speedup with
        a safe fallback: if the private attributes ever move, this returns
        ``None`` and the caller keeps using ``mu.reg_read``."""
        cached = getattr(self, "_fast_reg_cache", False)
        if cached is False:
            try:
                from unicorn.unicorn_py3.unicorn import uclib
                cached = (uclib.uc_reg_read, self.mu._uch)
            except Exception:
                cached = None
            self._fast_reg_cache = cached
        return cached

    # ---- boot ---------------------------------------------------------------
    def _build_keystream(self):
        mu = self.mu
        mu.reg_write(UC_ARM_REG_SP, self.STK + self.STKSZ - 0x20000)
        mu.reg_write(UC_ARM_REG_LR, 0xdeadbeef)
        try:
            mu.emu_start(self.BOOT_LO, self.BOOT_HI, count=50_000_000)
        except UcError as e:
            self.log.append(("keystream_err", str(e)))
        vf2 = bytes(mu.mem_read(self.VF2_VA, 0x4000))
        if self._generic:
            # The rt-table pointer at REG_BASE+0xac4 is populated only on the
            # validated build; other builds keep the codec's runtime tables
            # elsewhere (e.g. Godzilla leaves +0xac4 == 0 yet decodes fine), so
            # the keystream being built is the only universal success signal.
            return any(vf2)
        rt = _u32(bytes(mu.mem_read(self.REG_BASE + 0xac4, 4)))
        return any(vf2) and rt != 0

    def _init_rbtree(self):
        mu = self.mu; hdr = self.RBTREE_HDR
        mu.mem_write(hdr + 0,    struct.pack("<I", 0))      # color red
        mu.mem_write(hdr + 4,    struct.pack("<I", 0))      # root null
        mu.mem_write(hdr + 8,    struct.pack("<I", hdr))    # left = &header
        mu.mem_write(hdr + 0xc,  struct.pack("<I", hdr))    # right = &header
        mu.mem_write(hdr + 0x10, struct.pack("<I", 0))      # node_count
        mu.mem_write(self.RBTREE_ACC, b"\x00" * 8)

    def call(self, fn, args=(), limit=200_000_000):
        mu = self.mu
        mu.reg_write(UC_ARM_REG_SP, self.STK + self.STKSZ - 0x40000)
        for i, a in enumerate(args):
            mu.reg_write([UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                          UC_ARM_REG_R3][i], a)
        # EVEN return sentinel: a callee returning via ``bx lr`` (older builds,
        # e.g. Star Wars) interworks on bit0, so an odd sentinel would land in
        # Thumb one byte before it and the ``until`` stop never matches; an even
        # sentinel traps both ``bx lr`` and ``pop {pc}``/``mov pc, lr`` returns.
        mu.reg_write(UC_ARM_REG_LR, RET_SENTINEL)
        try:
            mu.emu_start(fn, RET_SENTINEL, count=limit)
            return ("ok", mu.reg_read(UC_ARM_REG_R0))
        except UcError as e:
            return ("err", (str(e), hex(mu.reg_read(UC_ARM_REG_PC)), self.faults[-6:]))

    def narrow_boot(self):
        """Whether :meth:`boot` runs under narrow hooks (PAD-609): on every
        generic build unless :data:`BOOT_HOOKS_ENV` says ``global``, as
        :meth:`narrow_derive` does for the derive."""
        return bool(self._generic) and os.environ.get(BOOT_HOOKS_ENV, "") != "global"

    def boot(self):
        """Build the keystream + rt tables, init the registry, register cat 0.

        A generic build boots under narrow hooks (:meth:`narrow_boot`): the
        global hook made the boot a Python call on each of its ~870,000 guest
        instructions, 0.65 s a boot on Godzilla, and a Write with modes' sound
        banks boots 57 emulators.  The boot acts only at the import sentinels
        and the PLT table, so the narrow hooks leave every mapped byte and
        register as the global hook does (tests/test_pad609_build_speed.py),
        in a fraction of the time.  The hooks are as they were afterwards."""
        if not self.narrow_boot():
            return self._boot()
        state = self._narrow_derive_begin(())
        try:
            return self._boot()
        finally:
            self._narrow_derive_end(state)

    @contextlib.contextmanager
    def narrow_calls(self):
        """Runs many short calls (:meth:`call`) of the game's own code under narrow hooks
        (PAD-2595), as :meth:`boot` runs: asking the resolver for every sound id
        of a Godzilla card was 1.7 million Python calls under the global hook.
        The hooks are as they were afterwards."""
        if not self.narrow_boot():
            yield self
            return
        state = self._narrow_derive_begin(())
        try:
            yield self
        finally:
            self._narrow_derive_end(state)

    def _at_bus(self, eng):
        """The game's bus exchange ``(frame, reply, len) -> ok`` answered by the
        board (:mod:`.netbridge`): a ``0d 05 <op> <word>`` frame gets the
        board's 4-byte answer written to the reply buffer; anything else is
        refused, as the rig's hwshim refuses it."""
        mu = self.mu
        frame = bytes(mu.mem_read(mu.reg_read(UC_ARM_REG_R0), 8))
        if frame[0] != 0x0d or frame[1] != 5:
            self._ret(0)
            return
        rep = self.board.ask(frame[2], struct.unpack_from("<I", frame, 3)[0])
        out = mu.reg_read(UC_ARM_REG_R1)
        if rep is not None and out:
            mu.mem_write(out, struct.pack("<I", rep))
        self._ret(1)

    def _seed_board(self):
        """What the game does before its sound init on a board-keyed program:
        set each of the board's four slots and seed its own reply mask for
        the slot with the same constant, through the game's slot setter."""
        for slot, seed in enumerate(self.BUS["seeds"]):
            st = self.call(self.BUS["seed"], (slot << 4, seed), limit=2_000_000)
            if st[0] != "ok":
                raise RuntimeError("Spike 2 boot: the bus slot %d seed failed: %r" % (slot, st))

    def _boot(self):
        """:meth:`boot` itself, under whichever hooks are in place."""
        if self.board is not None:
            self._seed_board()
        if not self._build_keystream():
            raise RuntimeError("Spike 2 boot: keystream/rt build failed")
        if self._generic:
            # A nonzero unordered_map bucket count so the band-template lookup's
            # ``hash % bucket_count`` (run before the find we skip) can't divide
            # by zero.  Re-asserted in derive_params (boot may zero this bss).
            try:
                self.mu.mem_write(self.REG_BASE + 0xad8, struct.pack("<I", 11))
            except UcError:
                pass
        self._init_rbtree()
        st = self.call(self.CAT0_REGISTER, (0,), limit=5_000_000)
        if st[0] != "ok":
            raise RuntimeError("Spike 2 boot: cat-0 register failed: %r" % (st,))
        return self

    def qmul(self, chan):
        v = VOL[chan]
        return _u16(bytes(self.mu.mem_read(self.QMUL_TABLE + 2 * v, 2)))

    # ---- params derivation (chain) -----------------------------------------
    def derive_params(self, progress=None, after_step=None):
        """Cold-derive the decode-params table for every cat-0 sound, straight
        from ``game_real`` + ``image.bin``.  Returns a list of dicts:
        ``{idx, body_off, length, pred16, seed_a, band0_keyoff_rel, stride,
        chan, scale}``.

        *after_step* ``(idx, row, redo)`` is called after each record's step
        (item 150's chain-aware encode of appended records).  It may change the
        card bytes in this emulator's memory and call ``redo()``, which runs the
        same record's step again from the same chain state and returns the new
        ``(obj, next_state)``; returning that pair makes the chain carry on from
        the new state, so every later record sees the changed bytes.  The redo
        must build the SAME codec object (a record's own windows set only the
        records after it); a different one raises.  Returning None keeps the
        chain as it was.

        ``progress(done, total, message)`` is called as the record chain runs
        (throttled to ~200 updates).  Cost scales with the catalog: measured
        ~19 s of chain for TMNT 1.58's 2067 records against ~19 min for Deadpool
        Pro 1.16's 8175.  The chain is strictly sequential and cannot be split
        across processes -- each record's band build starts from the emulator
        state the previous record left, so record N is not reachable without
        having run 0..N-1 (replaying a late record from the initial state
        produces no object at all).

        A generic build runs it under narrow hooks (:meth:`narrow_derive`), the
        same rows many times sooner; the hooks are as they were afterwards.
        A failure there names :data:`DERIVE_HOOKS_ENV`, the way back to the
        global hook.  It is not retried in place: the failed run has already
        moved this emulator's heap and the firmware's own state, so a second
        run on it would not be the same derive.
        """
        if not self.narrow_derive():
            return self._derive_params(progress, after_step)
        want = [self.MASTERDIR_MALLOC, self.BANDLOOP, self.BANDOBJ, self.FIND_BL]
        if self.COUNTREG is not None:
            want.append(self.MASTERDIR_COUNT)
        want.extend(self.CHAIN_STUBS or ())
        state = self._narrow_derive_begin(want)
        try:
            return self._derive_params(progress, after_step)
        except RuntimeError as e:
            if type(e) is not RuntimeError or self.imgsize > MAX_IMAGE_BYTES:
                # a caller's own error from after_step/progress, or a bank too
                # big for the game to open, which no hook choice changes
                raise
            raise RuntimeError("%s %s" % (e, NARROW_DERIVE_HINT)) from e
        except UcError as e:
            if hasattr(e, "add_note"):
                e.add_note(NARROW_DERIVE_HINT)
            raise
        finally:
            self._narrow_derive_end(state)

    def _derive_params(self, progress, after_step):
        """:meth:`derive_params` itself, under whichever hooks are in place."""
        mu = self.mu
        cap = {"mddst": None, "nrec": None, "state": None, "badrec": None,
               "count_at_src": None}

        def at_count(eng):
            # The *24 size computation's `add rD,rN,rN,lsl#1`: rN holds the
            # record count HERE, on every build shape, whether or not the build
            # goes on to reuse rN for the malloc size (see MASTERDIR_COUNT).
            if cap["count_at_src"] is None:
                cap["count_at_src"] = eng.mu.reg_read(_R[eng.COUNTREG])

        def at_md(eng):
            dst = eng.mu.reg_read(UC_ARM_REG_R0)
            n = cap["count_at_src"]
            if n is None:
                n = _md_record_count(eng, dst)
            if _accept_masterdir_malloc(cap, dst, n):
                eng._watchdog = None      # located OK -> stop the fail-fast count

        def at_bb(eng):
            if cap["state"] is None:
                m = eng.mu; sp = m.reg_read(UC_ARM_REG_SP)
                cap["state"] = dict(
                    regs=[m.reg_read(r) for r in _R] + [sp, m.reg_read(UC_ARM_REG_LR)],
                    sp=sp, frame=bytes(m.mem_read(sp, 0x2a0)))
                m.emu_stop()

        if self._generic:
            # find-skip scratch + nonzero bucket count (see boot()/_drive_step).
            self._blank_buf = self.alloc(0x100)
            self._blank_node = self.alloc(0x10)
            mu.mem_write(self._blank_buf, b"\x00" * 0x100)
            mu.mem_write(self._blank_node, struct.pack("<I", self._blank_buf))
            try:
                mu.mem_write(self.REG_BASE + 0xad8, struct.pack("<I", 11))
            except UcError:
                pass

        if self.MASTERDIR_COUNT is not None and self.COUNTREG is not None:
            self.extra[self.MASTERDIR_COUNT] = at_count
        self.extra[self.MASTERDIR_MALLOC] = at_md
        self.extra[self.BANDLOOP] = at_bb
        # Generous cap: at_bb emu_stops the instant BANDLOOP is reached, so this
        # only bounds the master-directory decode.  Big catalogs (e.g. D&D's
        # ~10.5k sounds across image-scNN segments) need more than the ~120M a
        # ~2k-sound card uses.
        #
        # Fail-fast watchdog: the record-array malloc (MASTERDIR_MALLOC, caught
        # by at_md) sits at the very top of the decode on every mapped build, so
        # mddst is set within the first instructions regardless of catalog size.
        # If a newer/unrecognised build's addresses locate to the wrong PCs the
        # hook never fires — or fires somewhere r5 is NOT the record count (see
        # _accept_masterdir_malloc) — and without this the emulation would burn
        # the whole 600M-instruction cap (~19 min on real HW) before failing.
        # at_md clears the watchdog the moment a sane capture lands, so a good
        # build pays ~nothing; a bad one bails after a wide margin (~1-2 min)
        # with the error below.
        wd = {"n": 0}

        def _wd(n=1):
            wd["n"] += n
            if wd["n"] >= 40_000_000 and cap["mddst"] is None:
                mu.emu_stop()
        self._watchdog = _wd
        # Under narrow hooks nothing calls the watchdog per instruction; a
        # block hook counts for it until at_md clears it.
        blocks = self._watchdog_block_hook() if self._narrow else None
        if progress is not None:
            # The record count is not known until the decode has run a while,
            # so this stretch reports its name without a fraction.
            progress(0, 0, "Reading the game's sound directory...")
        try:
            self.call(self.MASTERDIR_DECODE, (0,), limit=600_000_000)
        finally:
            self._watchdog = None
            if blocks and blocks.get("hh") is not None:
                try:
                    mu.hook_del(blocks.pop("hh"))
                except UcError:
                    pass
            if self.MASTERDIR_COUNT is not None:
                self.extra.pop(self.MASTERDIR_COUNT, None)
            self.extra.pop(self.MASTERDIR_MALLOC, None)
            self.extra.pop(self.BANDLOOP, None)
        if cap["state"] is None or cap["mddst"] is None or not cap["nrec"]:
            if self.imgsize > MAX_IMAGE_BYTES:
                # Not an unmapped build: the firmware read no records because
                # the file is too big for it to open (see MAX_IMAGE_BYTES).
                raise RuntimeError(
                    "Spike 2 params: the sound bank (image.bin) is %d bytes, "
                    "past the %d the game can open, so the firmware read no "
                    "sounds from it." % (self.imgsize, MAX_IMAGE_BYTES))
            raise RuntimeError(
                "Spike 2 params: registration did not reach band-build "
                "(cap=%r). The engine could not map this firmware build's audio "
                "codec -- most likely a newer game update than this version of "
                "the app recognizes." % ({k: v for k, v in cap.items()
                                          if k != "state"},))
        nrec = cap["nrec"]
        self._ensure_range(cap["mddst"], nrec * 24)
        md = bytes(mu.mem_read(cap["mddst"], nrec * 24))
        self._md_range = (cap["mddst"], cap["mddst"] + nrec * 24)

        # chain forward from states[0]: stub a few helpers and cap bulk copies
        # so each per-record band-build runs cheaply.
        def _stub(eng):
            eng.mu.reg_write(UC_ARM_REG_R0, 0)
            eng.mu.reg_write(UC_ARM_REG_PC, eng.mu.reg_read(UC_ARM_REG_LR))
        def _stub_find(eng):
            # PAD-2078: this build's own container find (r1: the 8-byte key), the call
            # a generic build skips at FIND_BL: its key noted the same way
            if self._last_find_key is None:
                try:
                    self._last_find_key = bytes(eng.mu.mem_read(
                        eng.mu.reg_read(UC_ARM_REG_R1), 8))
                except UcError:
                    pass
            _stub(eng)
        for a in self.CHAIN_STUBS:
            self.extra[a] = _stub_find if a == CONTAINER_FIND else _stub
        _orig_imp = self._imp

        def _capped(sent):
            nm = self.imports.get(sent)
            if nm in ("memcpy", "memmove", "memset"):
                n = self.mu.reg_read(UC_ARM_REG_R2)
                if n > 0x40000:
                    self.mu.reg_write(UC_ARM_REG_R2, 0x40000)
            return _orig_imp(sent)
        self._imp = _capped

        rows = []
        cur = dict(regs=list(cap["state"]["regs"]), sp=cap["state"]["sp"],
                   frame=cap["state"]["frame"])
        # The record count is known here (the malloc hook caught it in the first
        # instructions), so the chain can report real progress instead of
        # leaving one indeterminate "Deriving codec parameters..." on screen for
        # the whole run.  A big catalog takes many minutes -- Deadpool Pro 1.16
        # is 8175 records and ~19 min -- and a silent progress bar for that long
        # is what a field report read as an indefinite hang.  Throttled so a
        # slow GUI callback can't dominate the loop.
        step = _progress_step(nrec)
        try:
            for idx in range(nrec):
                if progress is not None and (idx % step == 0 or idx == nrec - 1):
                    progress(idx + 1, nrec,
                             "Deriving codec parameters (sound %d of %d)..."
                             % (idx + 1, nrec))
                rec = md[idx * 24: idx * 24 + 24]
                dw0 = _u32(rec, 0)
                length = (self.LENGTH_XOR ^ _u32(rec, 16)) & 0xffffffff
                obj, nxt = self._drive_step(cur, rec, rec_idx=idx)
                if obj is None:
                    break
                row = dict(
                    idx=idx, body_off=dw0, length=length,
                    pred16=_u16(obj, 0x18), seed_a=_u32(obj, 0x14),
                    band0_keyoff_rel=(_u32(obj, 0x0c) - self.VF2_VA) & 0xffffffff,
                    stride=obj[0x1a], chan=obj[0x1b], scale=obj[0x1d],
                    # The record bytes that are NOT its geometry.  Two records
                    # with the same identity are one sound whose bank has been
                    # grown -- the appended copy of a stock record -- which is
                    # how Extract retires the stock slot in favour of the copy
                    # (see collapse_shadowed).  It is NOT what the game looks
                    # a sound up by: that is the container key below, which
                    # moves with the geometry.  Measured unique across every
                    # record of all 53 shipped cards examined, so collapsing
                    # on it cannot merge two genuinely different sounds.
                    identity=rec[4:16] + rec[20:24])
                # Sound-container identity key snapshotted at the skipped find
                # (generic builds only) — pairs this idx with the play-time
                # descriptor for SFX auto-naming (spike2.sfx_names).  None for
                # any record whose read faulted; naming degrades to unnamed for those.
                fk = getattr(self, "_last_find_key", None)
                row["key0"] = _u32(fk, 0) if fk and len(fk) >= 4 else None
                # The whole 8-byte key, for a build that has to re-point a
                # play-time descriptor at an appended record (the descriptor
                # carries all eight bytes, not just the low word).
                row["findkey"] = bytes(fk) if fk and len(fk) >= 8 else None
                if self._generic:
                    # The generic decode replays the raw band-build obj verbatim
                    # (no per-build field reassembly), with body_off / length /
                    # scale / chan read straight from it (no LENGTH_XOR).
                    row["_rawobj"] = obj
                    row["body_off"] = _u32(obj, 0x00)
                    row["length"] = _u32(obj, 0x10)
                    row["scale"] = obj[0x1d]
                    row["chan"] = obj[0x1b]
                if after_step is not None:
                    def redo(_cur=cur, _rec=rec, _idx=idx):
                        return self._drive_step(_cur, _rec, rec_idx=_idx)
                    got = after_step(idx, row, redo)
                    if got is not None:
                        obj2, nxt2 = got
                        if obj2 is None or obj2[:0x20] != obj[:0x20]:
                            raise RuntimeError(
                                "record %d built a different codec object when "
                                "its own body changed; the chain-aware encode "
                                "assumes a record's windows set only the "
                                "records after it" % idx)
                        nxt = nxt2
                        # the container key is the one the redo registered
                        fk2 = getattr(self, "_last_find_key", None)
                        if fk2 and len(fk2) >= 8:
                            row["key0"] = _u32(fk2, 0)
                            row["findkey"] = bytes(fk2)
                rows.append(row)
                if nxt is None:
                    break
                cur = dict(regs=nxt[0], sp=nxt[1], frame=nxt[2])
        finally:
            self._imp = _orig_imp
            for a in self.CHAIN_STUBS:
                self.extra.pop(a, None)
        return rows

    def _drive_step(self, cur, record_bytes, limit=4_000_000, rec_idx=None):
        mu = self.mu
        sp = cur["sp"]
        self._ensure_range(sp, 0x2a0)
        mu.mem_write(sp, cur["frame"])
        for i, r in enumerate(_R):
            mu.reg_write(r, cur["regs"][i])
        mu.reg_write(UC_ARM_REG_SP, sp)
        mu.reg_write(UC_ARM_REG_LR, cur["regs"][14])
        rec_at = _record_write_addr(self._md_range, cur["regs"][9], rec_idx)
        if rec_at is not None:
            self._ensure_range(rec_at, 24)
            mu.mem_write(rec_at, record_bytes)
        cap = {"obj": None, "next": None, "hits": 0}

        def at_bl(eng):
            cap["hits"] += 1
            if cap["hits"] >= 2:
                m = eng.mu; nsp = m.reg_read(UC_ARM_REG_SP)
                cap["next"] = (
                    [m.reg_read(r) for r in _R] + [nsp, m.reg_read(UC_ARM_REG_LR)],
                    nsp, bytes(m.mem_read(nsp, 0x2a0)))
                m.emu_stop()

        objreg = _R[self.OBJREG]

        def at_bd(eng):
            m = eng.mu
            try:
                cap["obj"] = bytes(m.mem_read(m.reg_read(objreg), 0x80))
            except UcError:
                pass

        # generic builds skip the band-template std::unordered_map lookup: inject
        # a blank writable scratch node and step past the find `bl`.  The build
        # only *writes* the codec-obj fields into the node (never reads the
        # template), so a blank node is bit-exact (validated on TMNT too).
        find_skip = self._generic and self.FIND_BL is not None
        self._last_find_key = None
        if find_skip:
            def at_find(eng):
                # The skipped `bl` is the sound-container find/insert: r2 points at
                # the 8-byte identity key the firmware later uses to look this
                # sound up from a play-time descriptor (op11 payload).  Snapshot it
                # (read-only, before the skip) so a caller can pair each record's
                # idx with its key for the SFX-name mapping (see spike2.sfx_names);
                # it has no effect on the codec-obj the decode consumes.
                try:
                    eng._last_find_key = bytes(eng.mu.mem_read(
                        eng.mu.reg_read(UC_ARM_REG_R2), 8))
                except UcError:
                    eng._last_find_key = None
                eng.mu.reg_write(UC_ARM_REG_R0, self._blank_node)
                eng.mu.reg_write(UC_ARM_REG_PC, self.FIND_BL + 4)
            self.extra[self.FIND_BL] = at_find
        self.extra[self.BANDLOOP] = at_bl
        self.extra[self.BANDOBJ] = at_bd
        try:
            # The last record leaves the loop and returns to RET_SENTINEL:
            # stopping there saves running the limit out over empty pages,
            # ten seconds a bank or more (PAD-2451, PAD-2455).
            mu.emu_start(self.BANDLOOP, RET_SENTINEL, count=limit)
        except UcError:
            pass
        if find_skip:
            self.extra.pop(self.FIND_BL, None)
        self.extra.pop(self.BANDLOOP, None)
        self.extra.pop(self.BANDOBJ, None)
        return cap["obj"], cap["next"]

    # ---- decode -------------------------------------------------------------
    def setup_decode(self):
        if self._decode_ready:
            return
        mu = self.mu
        self._switch_to_narrow_hooks()   # codec runs at full JIT speed now
        try:
            mu.reg_write(UC_ARM_REG_C1_C0_2,
                         mu.reg_read(UC_ARM_REG_C1_C0_2) | (0xf << 20))
            mu.reg_write(UC_ARM_REG_FPEXC, 0x40000000)
        except Exception:
            pass
        # Decode scratch (accumulator) at a FIXED dedicated address, NOT from
        # the bump allocator: some large builds' boot legitimately requests a
        # huge working buffer (e.g. Led Zeppelin 1.21.0's master-directory
        # decode asks for ~800 MB) that runs the heap pointer past the HEAP
        # window.  A heap-allocated ACC would then land unmapped and the
        # host-side mem_writes below would fault -- which _slot_metrics swallows,
        # so every sound silently decodes to None ("Decoded 0/N").  A fixed
        # mapped page is position-independent and equivalent for the codec.
        self.ACC = self.ACC_VA
        self._ensure_range(self.ACC, 0x10000)
        # map the obj + voice page(s).  Page-by-page (not one bulk mem_map) so a
        # page the firmware already faulted into this region during boot/derive
        # (some builds, e.g. Metallica, touch 0x18000000 via on-demand paging)
        # doesn't make the map fail -- _ensure_page skips already-mapped pages.
        base = self.OBJ_VA & ~0xfff
        for pg in range(base, _algn(self.VOICE_VA + 0x80), PAGE):
            self._ensure_page(pg)
        self.add_hook(self.PROV, self._at_prov)
        self._decode_ready = True

    def _at_prov(self, eng):
        m = self.mu
        rr0 = m.reg_read(UC_ARM_REG_R0)
        r2 = m.reg_read(UC_ARM_REG_R2)
        m.mem_write(rr0, struct.pack("<III", r2,
                                     (self.BB + self.st["R"]) & 0xffffffff,
                                     self.st["k"]))
        m.reg_write(UC_ARM_REG_PC, m.reg_read(UC_ARM_REG_LR))

    def ensure_bb_margin(self):
        """Map one page immediately BELOW the body buffer.  On builds whose
        body pointer is ``base - 1`` (the delta=-1 keys, see
        ``GenRecover._calibrate``), the first output sample of the FIRST block
        reads one word/frame below ``BB`` — real hardware reads the card word
        below ``body_off`` there, so the emulation needs that address mapped
        (and filled by the caller) instead of faulting or reading stale
        memory."""
        if getattr(self, "_bb_margin", False):
            return
        try:
            self.mu.mem_map(self.BB - PAGE, PAGE)
        except UcError:
            pass                       # already mapped (or overlapping) — fine
        self._bb_margin = True

    def _ensure_body(self, span):
        # Grow the body buffer with ONE bulk mem_map.  Mapping page-by-page here
        # is O(pages^2) -- unicorn inserts each region in O(region-count), so a
        # long sound's huge body (a 12-min stereo track is ~134 MB = ~33k pages)
        # spends minutes churning in mem_map *before any block decodes*, which
        # looked like a hang stuck at 0%.  One contiguous region is O(1).
        # Fallback: if a stray page already faulted into the BB region (e.g.
        # Metallica's on-demand paging during boot) the bulk map raises on the
        # overlap, so drop back to the page-by-page path (which skips the
        # already-mapped pages individually).
        span = _algn(span)
        if span <= self.BBSZ:
            return
        addr = self.BB + self.BBSZ
        length = span - self.BBSZ
        try:
            self.mu.mem_map(addr, length)
            for pg in range(addr, addr + length, PAGE):
                self.mapped_pages.add(pg)
        except UcError:
            self._ensure_range(addr, length)
        self.BBSZ = span

    def _build_obj(self, p):
        # generic builds replay the raw band-build obj verbatim (proven correct
        # by hardware capture); the validated build reassembles it from fields.
        if self._generic:
            return p["_rawobj"]
        obj = bytearray(0x80)
        struct.pack_into("<I", obj, 0x00, p["body_off"])
        struct.pack_into("<I", obj, 0x0c, (self.VF2_VA + p["band0_keyoff_rel"]) & 0xffffffff)
        struct.pack_into("<I", obj, 0x10, p["length"] & 0xffffffff)
        struct.pack_into("<I", obj, 0x14, p["seed_a"] & 0xffffffff)
        struct.pack_into("<I", obj, 0x18,
                         (p["pred16"] | (p["stride"] << 16) | (p["chan"] << 24)) & 0xffffffff)
        obj[0x1c] = 0x01
        obj[0x1d] = p["scale"]
        return bytes(obj)

    def _voice(self, chan, band=0):
        v = bytearray(0x40)
        struct.pack_into("<I", v, 0x00, self.OBJ_VA)   # obj pointer
        struct.pack_into("<I", v, 0x30, VOL[chan])     # volume
        v[0x20] = band & 0xff                          # multi-band variant
        return bytes(v)

    def codec_fns(self, scale, chan):
        """Return ``(render_fn, decode_fn)`` for a sound's scale/chan from the
        firmware dispatch table (render slot base, decode slot at +0x20)."""
        mu = self.mu
        sub = 0 if chan == 2 else 1
        render = _u32(bytes(mu.mem_read(self.DISPATCH + scale * 0x40 + sub * 4, 4)))
        decode = _u32(bytes(mu.mem_read(self.DISPATCH + 0x20 + scale * 0x40 + sub * 4, 4)))
        return render, decode

    def recover_entry(self, p):
        """Codec entry function that the keystream recovery / re-encode path must
        drive — identical to what :meth:`decode` runs for this sound.  On a
        generic build the audio fn sits at a build-specific dispatch sub-slot
        (the channel->slot parity flips per build), so resolve it the same way
        decode does (:meth:`_resolve_entry`, cached per scale/chan).  The
        validated build keeps the dispatch render/decode fn (bit-exact path).
        ``codec_fns`` alone is wrong here: it predates the slot-parity fix and
        returns the noise slot on flipped builds."""
        if p.get("band"):
            fn = self._band_entry(p)
            if fn is not None:
                return fn
        if self._generic:
            return self._resolve_entry(p)
        render_fn, decode_fn = self.codec_fns(p["scale"], p["chan"])
        return render_fn if p["chan"] == 2 else decode_fn

    def _band_entry(self, p):
        """The render function the game's voice setup picks for a multi-band
        record's scale and channel count (``BAND_RENDER``), or None."""
        if self.BAND_RENDER is None:
            return None
        addr = (self.DISPATCH + self.BAND_RENDER + 0x40 * int(p["scale"])
                + (4 if int(p["chan"]) == 1 else 0))
        try:
            fn = _u32(bytes(self.mu.mem_read(addr, 4)))
        except UcError:
            return None
        return fn if fn and self._backing_off(fn) is not None else None

    def decode(self, p, max_secs=None, cancel=None, progress=None):
        """Decode one sound to ``(L, R, stereo)`` int64 arrays (mono consumers
        use only L).  Returns None if cancelled or no codec entry resolved.

        ``progress`` (if given) is called ``(cur, nmax)`` once per decoded block
        (samples-so-far / total) so a caller can surface live per-sound progress
        for the long music tracks; it's cheap, so the caller throttles.

        A multi-band record decodes to its variants one after another (see
        :func:`bands_of`); ``max_secs`` caps the whole run."""
        nb = 1 if "band" in p else bands_of(p)
        if nb > 1:
            return self._decode_bands(p, nb, max_secs, cancel, progress)
        if p.get("band"):
            entry = self.recover_entry(p)
            if entry is None:
                return None
        elif self._generic:
            entry = self._resolve_entry(p)
            if entry is None:
                return None
        else:
            render_fn, decode_fn = self.codec_fns(p["scale"], p["chan"])
            entry = render_fn if p["chan"] == 2 else decode_fn
        return self._decode_with_entry(p, entry, max_secs=max_secs, cancel=cancel,
                                       progress=progress)

    def _decode_bands(self, p, nb, max_secs, cancel, progress):
        """A multi-band record's variants decoded in band order and joined:
        each is cut to its emitted run, so variant k starts at sample
        ``(k - 1) * emitted_length(length)`` of the result."""
        import numpy as np
        n = emitted_length(p["length"])
        total = n * nb
        want = total if max_secs is None else min(total, int(44100 * max_secs))
        stereo = int(p["chan"]) == 2
        Ls, Rs = [], []
        got = 0
        for k in range(1, nb + 1):
            if got >= want:
                break
            secs = min(n, want - got) / 44100.0 + (BLOCK + 1) / 44100.0
            prog = None
            if progress is not None:
                def prog(cur, _nmax, _base=got):
                    progress(_base + min(cur, n), total)
            res = self.decode(band_params(p, k), max_secs=secs, cancel=cancel,
                              progress=prog)
            if res is None:
                return None
            take = min(n, want - got)
            for out, ch in ((Ls, res[0]), (Rs, res[1])):
                a = np.asarray(ch, np.int64)[:take]
                if len(a) < take:
                    a = np.concatenate([a, np.zeros(take - len(a), np.int64)])
                out.append(a)
            got += take
        if not Ls:
            return None
        L = np.concatenate(Ls)
        R = np.concatenate(Rs) if stereo else L.copy()
        return L, R, stereo

    @staticmethod
    def _specflat(x):
        """Spectral flatness of a signal: ~0.8+ for white noise, <0.45 for real
        audio.  Used to pick the audio-producing codec slot on generic builds."""
        import numpy as np
        x = np.asarray(x, float)
        if len(x) < 64 or np.std(x) < 1e-6:
            return 1.0
        n = 1 << int(np.floor(np.log2(len(x))))
        X = np.abs(np.fft.rfft((x[:n] - x[:n].mean()) * np.hanning(n)))[1:]
        X = np.maximum(X, 1e-9)
        return float(np.exp(np.mean(np.log(X))) / np.mean(X))

    # Per-scale dispatch sub-slots (stride 0x40 = 16 u32 fn pointers per scale)
    # to probe for the audio codec on a generic build.  The audio fn lives in
    # one of the low slots, but WHICH one varies by build: the channel->slot
    # parity is even on some builds (TMNT/Godzilla/Led Zeppelin: mono=slot1,
    # stereo=slot0) and FLIPPED on others (Avengers/Iron Maiden: mono=slot0,
    # stereo=slot1).  Probing 0..3 in order finds the right slot on every
    # observed build (slots 0/2 and 1/3 alias the two real codecs).
    _PROBE_SLOTS = (0, 1, 2, 3)

    # Dispatch ROWS to search, as a delta on the sound's own scale row, in order.
    # The old code searched only the sound's own row, which is not where every
    # build keeps the entry.  Mapped by brute-forcing the whole table against
    # real sounds (rows that decode to band-limited audio, per scale S):
    #
    #   Godzilla Pro 1.15   mono S (odd sub-slots)    stereo S      (even)
    #   Star Wars LE 1.30   mono S-1, S (odd)         stereo S-1, S (even)
    #   Venom LE 1.07       mono S-1, S (even)        stereo S-1    (odd)
    #
    # Venom keeps NO stereo entry in the sound's own row, so every one of its
    # 1374 stereo sounds decoded to white noise -- 34.5% of the card, the whole
    # stereo half of it (PAD-52).  Row S-1 rescues them, and searching the own
    # row FIRST keeps every card that already worked on exactly the entry it
    # already used, at exactly the cost it already paid (pass 1 stops at the
    # first clearly-audio candidate).  Row S-1 of scale 0 sits before DISPATCH,
    # which is still inside the firmware image and is where Venom really keeps
    # scale 0's stereo codec, so the row index is deliberately not clamped at 0.
    _PROBE_ROWS = (0, -1)

    # Jurassic Park LE 1.13 (PAD-674, a board-keyed build) packs its table at
    # HALF the stride: 8 entries (0x20 bytes) a scale, so scale S's codecs
    # are at DISPATCH + S * 0x20, stereo on the even sub-slots and mono on the
    # odd ones.  Mapped by decoding a mono and a stereo sound of scales 6, 18,
    # 19, 22 and 31 through every entry of the table: each one's audio entries
    # were exactly there (row S/2, sub-slots 0-7 for an even scale, 8-15 for
    # an odd one), and rows S and S-1 read as noise.  Probed after the rows
    # above, so every build that resolved before resolves the same.
    _HALF_STRIDE = 0x20

    # The WRONG codec for a sound (a mono codec fed a stereo body, or vice
    # versa) decodes to near-white noise at roughly a third of full scale --
    # measured stable across every build at specflat ~0.85 / rms ~12.4k
    # (stereo) and ~0.66 / rms ~6.4k (mono).  Real audio tops out around
    # specflat 0.6 even when loud, and a CORRECT codec on a quiet passage is
    # flat but quiet.  So a slot that is BOTH very flat AND loud is the wrong
    # codec -- never the right one.  This lets a correct-but-quiet slot
    # (silence, rms~0) beat the wrong loud-noise slot, which a bare "lowest
    # specflat wins" cannot (silence reads flatter than noise).  That bare rule
    # on a 0.5s probe window is exactly why music tracks with a silent intro
    # used to decode to static.
    _NOISE_SF = 0.70
    _NOISE_RMS = 7000.0

    # PAD-2685: a body that holds no audio is noise through its best entry too,
    # flatter than this and half as loud as the wrong codec's (_NOISE_RMS) at least.
    _NOISE_BODY_SF = 0.60

    # Two of the four probed sub-slots are the SAME codec reached a second way:
    # they decode the same stream, one of them starting a body word earlier.
    # Measured over 200 sounds of Star Wars LE 1.30, their specflat scores differ
    # by at most 6e-5 (median 0), while the genuinely wrong codec sits at least
    # 0.0993 away (median 0.63).  So a tie window this wide always ties the
    # equivalent pair and never ties the wrong codec -- see _resolve_entry.
    _SLOT_TIE = 0.02

    # Sub-slots 0/1 are the codec proper (stereo / mono); 2/3 are that SAME
    # codec reached a second way, one of them emitting the layout
    # predecessor's body word first.  Only a sub-slot below this may be taken
    # on the cheap first pass -- see _resolve_entry.
    _ALIAS_SUB = 2

    def _slot_metrics(self, p, fnv, secs):
        """``(specflat, rms)`` of decoding ``p`` with codec ``fnv`` over the
        first ``secs`` -- or None if it doesn't decode.  Stereo takes the WORSE
        channel of each, since a mono codec fed a stereo body can yield an
        audio-looking L with a garbage R."""
        import numpy as np
        try:
            res = self._decode_with_entry(p, fnv, max_secs=secs, limited=True)
        except Exception:
            return None
        if res is None:
            return None
        sf = self._specflat(res[0])
        rms = float(np.sqrt(np.mean(np.asarray(res[0], float) ** 2)))
        if p["chan"] == 2:
            sf = max(sf, self._specflat(res[1]))
            rms = max(rms, float(np.sqrt(np.mean(np.asarray(res[1], float) ** 2))))
        return sf, rms

    #: How many stock sounds of a key :meth:`warm_slots_for_grown` asks before
    #: it settles for an entry none of them read as clear audio through.
    WARM_TRIES = 12

    def warm_slots_for_grown(self, params, edited=()):
        """Resolve the codec entry of every GROWN sound, and of every sound in
        *edited* (the idx a Write is about to re-encode), from another sound of
        the same ``(scale, chan)`` before anything decodes the sound itself.

        :meth:`_resolve_entry` chooses between codec sub-slots by decoding the
        sound and scoring the result, and caches the winner per ``(scale,
        chan)``.  A grown sound's body is a scaffold -- its stock bytes
        repeated -- and scored from THAT the probe picks a different entry than
        the same key resolves to from real card audio.  Measured on Led
        Zeppelin LE 1.22: every re-encode of the grown sound then failed to
        decode back to the audio it was given, while the very same sound at its
        stock length was bit-exact; seeded from a stock sound it was bit-exact
        too.

        An edited sound is the same trap on a card PAD already built: its body
        is the replacement the last build wrote, and loud, dense audio there
        (flat AND loud is what the probe takes for the wrong codec) settled
        the key on the noise entry.  Every re-encode of that sound then failed
        its bit-exact self-test and was skipped, so the earlier replacement
        stayed on the card whatever the user picked or reverted to, and a
        project changing only that sound got "Nothing could be written"
        (PAD-331, Godzilla LE 1.16).  Cheap and harmless when nothing is grown
        or edited."""
        edited = set(edited)
        want = {(p["scale"], p["chan"]) for p in params
                if p.get("grown") or p["idx"] in edited}
        for key in sorted(want - set(self._slot_cache)):
            # PAD-1551: the first stock sound of the key is not always one to
            # learn from (see _resolve_entry: a record that is noise through
            # every entry), so walk on until one reads as clear audio.  None
            # in WARM_TRIES: the key keeps what the first one gave, as before.
            tried = 0
            for q in params:
                if (q["scale"], q["chan"]) == key and not q.get("grown") \
                        and q["idx"] not in edited \
                        and q.get("length", 0) > 8000:
                    try:
                        self._resolve_entry(q)
                    except Exception:
                        pass
                    tried += 1
                    if key in self._slot_cache or tried >= self.WARM_TRIES:
                        break
            if key not in self._slot_cache and key in self._weak_slots():
                self._slot_cache[key] = self._weak_slots().pop(key)

    def _weak_slots(self):
        """The entries no sound of their key has read as clear audio through
        yet (PAD-1551, :meth:`_resolve_entry`); made on first use, so an
        emulator built without ``__init__`` (the tests' stand-ins) has one."""
        return self.__dict__.setdefault("_slot_weak", {})

    def _resolve_entry(self, p):
        """Pick the codec function that actually decodes audio for a generic
        build.  The audio fn lives at a build-specific dispatch sub-slot (see
        :data:`_PROBE_SLOTS`); they're indistinguishable statically (all
        reference PROV/QMUL), so probe and measure.  Cached per (scale, chan).

        Two passes.  Pass 1 (cheap, 0.6s): take the first slot that's clearly
        audio (specflat < 0.45) -- the common case, loud sounds resolve
        instantly.  Pass 2 (only if none was clearly audio -- a quiet/silent
        intro): re-probe over a longer window, drop the wrong loud-noise codec
        (see :data:`_NOISE_RMS`) so a correct-but-quiet slot beats it instead of
        losing to it, then take the FIRST remaining slot in dispatch order among
        those scoring within :data:`_SLOT_TIE` of the best.

        That last tie-break is what makes the result reproducible.  Slots 0/2
        and 1/3 are the same codec reached two ways -- same audio, one of them
        emitting the layout predecessor's body word first -- so ranking them by
        raw specflat let a difference of ~1e-5 decide, and the winner flipped
        with whichever sound happened to seed the key.  Extract fans the catalog
        across worker processes that each cache their own (scale, chan) map, so
        the same card could decode a scale one way in one run and the other way
        in the next: every sound of that scale gained a lone full-scale sample
        at the head of its WAV (Star Wars LE 1.30 idx0088: 11326 of 21452 full
        scale, in front of an otherwise silent head) and shifted by one sample.
        Taking the lowest qualifying sub-slot instead is both stable and the
        convention the validated build follows in :meth:`codec_fns` (stereo sub
        0, mono sub 1), which is where 98.5% of sounds already landed.

        THE SAME RULE HAS TO GOVERN PASS 1, and the candidate ORDER has to be
        the dispatch table's, not a hint's -- both learned on Godzilla LE 1.13
        (PAD-77), where 29 of 2523 sounds decoded differently depending only on
        how the catalog happened to split across workers:

        * A sound whose first 0.6 s is DIGITAL SILENCE scores 1.0 on the
          correct entry (:meth:`_specflat`'s flat-signal guard) and 0.0 on the
          alias, whose lone predecessor word is a click in that silence.  Pass
          1 read the alias as "clearly audio" and took it, so pass 2 -- the
          stabilised path built for exactly this quiet-intro case -- never ran.
          Hence pass 1 may only settle on a sub-slot below :data:`_ALIAS_SUB`;
          an alias-only hit falls through to pass 2, which scores the pair over
          3.5 s (identical, as they must be) and keeps the lower sub-slot.
        * Whatever won was then remembered per channel and probed FIRST for
          every later scale, where the pair scores a dead tie and "first
          qualifying" hands the decision to the probe order.  One quiet-intro
          sound therefore flipped every later mono sound in that worker onto
          the alias.  A hint that reorders the pool cannot be allowed to decide
          it, so the search is always the dispatch order; the full eight-place
          walk it was saving costs ~0.3 s (measured)."""
        key = (p["scale"], p["chan"])
        if key in self._slot_cache:
            return self._slot_cache[key]
        if "band" not in p and bands_of(p) > 1:
            # scored whole, the interleave reads as noise on every slot
            p = band_params(p, 1)
        cands = self._slot_candidates(p)
        where = {fnv: place for fnv, place in cands}
        order = [fnv for fnv, _place in cands]
        # Pass 1: a short window resolves loud sounds immediately.  Aliases sit
        # this pass out (above): on a silent head they are the only thing that
        # reads as audio, and taking one there is what flipped a whole worker.
        best = None
        for fnv in order:
            place = where.get(fnv)
            if place is not None and place[1] >= self._ALIAS_SUB:
                continue
            m = self._slot_metrics(p, fnv, 0.6)
            if m is not None and m[0] < 0.45:
                best = fnv
                break
        if best is not None:
            self._weak_slots().pop(key, None)
            self._slot_cache[key] = best
            return best
        # PAD-1551: no entry reads as clear audio through THIS sound, so what
        # it settles is kept apart (_slot_weak) and the next sound of the key
        # that does read clearly decides.  Heisei V2.3 (a Godzilla retheme)
        # carries three mono records that are noise through every entry
        # (specflat 0.82-0.85 on the mono codec, 0.66 on the stereo one), each
        # the first long sound of its (scale, chan): pass 2 took the stereo
        # codec for them as the least flat noise, the key kept it, and every
        # new sound that landed on scales 12, 29 or 30 failed its bit-exact
        # self-test ("cannot re-encode bit-exact on the chain's parameters").
        # PAD-2685: unless the sound that settled it is noise through every entry
        # (a sound whose audio was taken out of the card): that says nothing of
        # the codec, so a sound that is only hard to read probes for itself.
        # D&D LE 1.11 without 1,500 sounds lost 5 of the other 9,039 to it.
        noise = self.__dict__.setdefault("_slot_noise", set())
        if key in self._weak_slots() and key not in noise:
            return self._weak_slots()[key]
        # Pass 2: nothing was clearly audio -- the sound has a quiet/silent
        # intro.  Re-probe longer, reject the loud-noise codec, take lowest sf.
        if best is None:
            scored = []
            for fnv in order:
                m = self._slot_metrics(p, fnv, 3.5)
                if m is not None:
                    scored.append((fnv, m[0], m[1]))
            survivors = [(f, sf) for f, sf, rms in scored
                         if not (sf > self._NOISE_SF and rms > self._NOISE_RMS)]
            pool = survivors if survivors else [(f, sf) for f, sf, _ in scored]
            if pool:
                best = pick_slot(pool, self._SLOT_TIE)
        if any(f == best and sf > self._NOISE_BODY_SF and rms > self._NOISE_RMS / 2
               for f, sf, rms in scored):
            if key in noise:
                return self._weak_slots()[key]
            noise.add(key)
        else:
            noise.discard(key)
        self._weak_slots()[key] = best
        return best

    def _slot_candidates(self, p):
        """``[(fn_va, (row_delta, sub_slot)), ...]`` to probe for this sound, in
        DISPATCH-TABLE order and de-duplicated by function pointer.

        The sound's own dispatch row leads, then the rows in
        :data:`_PROBE_ROWS`, each low sub-slot first -- so a card whose entry is
        where it has always been still resolves on the first probe or two and,
        more importantly, every sound of a (scale, chan) resolves the same way
        no matter which one gets there first.  This list used to lead with the
        place that won for the last scale of the same channel count, which made
        the answer depend on a worker's history: see :meth:`_resolve_entry` for
        the extract that decoded 29 sounds differently because of it.

        Last come the half-stride places (:data:`_HALF_STRIDE`), as
        ``("half", sub_slot)``."""
        scale = p["scale"]
        places = []
        for d in self._PROBE_ROWS:
            for s in self._PROBE_SLOTS:
                places.append(((d, s), self.DISPATCH + (scale + d) * 0x40 + s * 4))
        for s in self._PROBE_SLOTS:
            places.append((("half", s), self.DISPATCH + scale * self._HALF_STRIDE + s * 4))
        out, seen = [], set()
        for place, addr in places:
            try:
                fnv = _u32(bytes(self.mu.mem_read(addr, 4)))
            except UcError:
                continue          # a row off the end of the mapped table
            if fnv and fnv not in seen and self._backing_off(fnv) is not None:
                seen.add(fnv)
                out.append((fnv, place))
        return out

    def _backing_off(self, va):
        """File offset of a firmware vaddr (None if not in a load segment) —
        used to sanity-check a dispatch-slot fn pointer before probing it."""
        for vaddr, off, filesz, _memsz in self._segs:
            if vaddr <= va < vaddr + filesz:
                return off + (va - vaddr)
        return None

    def _decode_with_entry(self, p, entry, max_secs=None, cancel=None,
                           progress=None, limited=False):
        """Decode one sound by driving codec ``entry``; see :meth:`decode`.

        *limited* holds each block to 20 million instructions, for trying an
        entry that may be the wrong one and loop for ever.  Without it the
        blocks run 3.5 times faster (see :meth:`.window.WindowUc.emu_start`),
        and a block that never returns fails the sound."""
        import numpy as np
        self.setup_decode()
        if getattr(self, "_capture_owners", None):
            # PAD-609: a recovery's per-sample capture hooks off for the decode
            from .codec import drop_captures
            drop_captures(self)
        mu = self.mu
        chan = p["chan"]; stereo = (chan == 2); length = p["length"]
        Rmul, Roff = (4, 800) if stereo else (2, 400)
        band = int(p.get("band", 0))
        if band:
            # one variant of a multi-band record: its frames are stride words
            st = int(p["stride"])
            Rmul, Roff = 2 * st, 400 * st
        OBJ = self._build_obj(p)
        VOICE = self._voice(chan, band)
        vol = VOL[chan]
        bo = p["body_off"]; bodysz = Rmul * length
        span = _algn(min(bodysz + 0x4000, 0x10000000))
        self._ensure_body(span)
        mu.mem_write(self.BB, self.mm[bo:bo + span])
        # Mirror the card bytes just BELOW the window too: on delta=-1 keys the
        # first sample of the first block reads one word/frame below the body,
        # and the real machine sees the actual card byte there (this is where
        # a tester's start-of-callout click lived — the word is part of the
        # sound's true read window).  Keeps extraction + the re-encode
        # self-test hardware-faithful at the boundary.
        self.ensure_bb_margin()
        pre = min(bo, 0x80)
        if pre:
            mu.mem_write(self.BB - pre, self.mm[bo - pre:bo])
        r1 = self.ACC + 0x80
        nmax = length if max_secs is None else min(int(44100 * max_secs), length)
        Ls = []; Rs = []; cur = 200
        # PAD-2451: a whole decode runs its blocks a batch at a time.  A capped
        # one may be trying the wrong entry (_slot_metrics), where a block can
        # run away: those keep the instruction limit of the ordinary drive.
        end = min(nmax, -(-(span - 0x2000 + Roff) // Rmul))
        total = max(0, -(-(end - 200) // 200))
        batch = None; batched = max_secs is None and total >= BATCH_MIN
        # PAD-2598: a long sound's blocks run side by side in numpy
        side_by_side = max_secs is None and total >= LANES_MIN
        while cur < nmax and (Rmul * cur - Roff) < span - 0x2000:
            if cancel is not None and cancel():
                if batch is not None:
                    batch.close()
                return None
            if side_by_side and cur > 200:
                side_by_side = False
                try:
                    got = decode_blocks(self, p, entry, total,
                                        np.stack((Ls[0], Rs[0]), 1), cancel, progress)
                except LanesError:
                    continue            # the emulator decodes it, as below
                if got is None:
                    return None
                got = got.astype(np.int64)
                Ls = [got[:, 0]]; Rs = [got[:, 1]]
                break
            if batched and cur > 200:
                k = cur // 200 - 1
                try:
                    if batch is None:
                        batch = BlockBatch(self, p, entry)
                        # block 0 again, against the ordinary drive's
                        got = batch.decode(0, min(BATCH, total))
                        if not (np.array_equal(got[0, :, 0], Ls[0])
                                and np.array_equal(got[0, :, 1], Rs[0])):
                            raise BatchError("block 0 decodes differently")
                        got = got[1:]
                    else:
                        got = batch.decode(k, min(BATCH, total - k))
                except (BatchError, UcError):
                    # whatever it was, the ordinary drive has the last word
                    batched = False
                    if batch is not None:
                        batch.close()
                        batch = None
                    continue
                got = got.reshape(-1, 2).astype(np.int64)
                Ls.append(got[:, 0]); Rs.append(got[:, 1])
                cur += len(got)
                if progress is not None:
                    progress(cur, nmax)
                continue
            mu.mem_write(self.OBJ_VA, OBJ)
            mu.mem_write(self.VOICE_VA, VOICE)
            R = max(0, Rmul * cur - Roff)
            self.st["R"] = R; self.st["k"] = R
            mu.mem_write(self.VOICE_VA + 0xc, struct.pack("<I", cur))
            mu.mem_write(self.ACC, b"\x00" * 0x8000)
            mu.reg_write(UC_ARM_REG_R0, self.VOICE_VA)
            mu.reg_write(UC_ARM_REG_R1, r1)
            mu.reg_write(UC_ARM_REG_R2, vol)
            mu.reg_write(UC_ARM_REG_SP, self.STK + self.STKSZ - 0x80000)
            mu.reg_write(UC_ARM_REG_LR, self.LAND)
            try:
                # a sound about to go in batches keeps the limit on this, its
                # first block: the batch drops the translations anyway
                mu.emu_start(entry, self.LAND,
                             count=20_000_000 if limited or batched else 0)
            except UcError:
                break
            except StalledRun:
                return None
            o = np.frombuffer(bytes(mu.mem_read(r1 - 0x10, 204 * 8)),
                              dtype="<i4").astype(np.int64)
            Ls.append(o[0::2][2:202])
            Rs.append(o[1::2][2:202])
            cur += 200
            if progress is not None:
                progress(cur, nmax)
        if batch is not None:
            batch.close()
        if not Ls:
            return None
        L = np.concatenate(Ls); R = np.concatenate(Rs)
        # Trim the trailing decode-scratch padding: the codec only ever emits
        # ``length - BLOCK`` real samples (see emitted_length); the last decoded
        # block(s) carry zero padding past that.  A capped (max_secs) run keeps
        # everything it decoded (it never reaches the padding).
        n = min(len(L), emitted_length(length))
        return L[:n], R[:n], stereo

    def close(self):
        # The engine and its card window go first: unicorn is pointing
        # straight at the view, and its exported pointer makes the view's
        # close raise until it is dropped.  Ending the engine whole is 3 ms;
        # unmapping the card window alone was 330 (PAD-1777).
        mu = getattr(self, "mu", None)
        if mu is not None:
            try:
                mu.close()
            except Exception:
                pass
        self._card_lo = self._card_hi = 0
        self._cardbuf = None
        self._cardf = None
        try:
            self.mm.close()
        except Exception:
            pass
        try:
            self._imgf.close()
        except Exception:
            pass
