#!/usr/bin/env python3
"""Device tables for every JJP title, with or without symbols (PAD-1924).

swdump.py finds the switch, coil and lamp tables by their dynamic symbols
(``switch_table``, ``hook_coil_override_table``, ``hook_lamp_table``).  A title
whose binary does not export those found nothing.  This module finds the same
tables WITHOUT names, decodes them, and writes one ``devices.json`` per title.

HOW THE TABLES ARE FOUND WITHOUT SYMBOLS
----------------------------------------
Two facts, both measured on Wonka 03.03 against its own symbols:

* The device OBJECTS are C++ statics filled in by constructors, so on disk they
  are all zeroes.  But the TABLES of pointers to them are initialised at link
  time (the binary is non-PIE, so ``&switch_001`` is a constant) and sit in the
  file filled in.  A table is therefore a run of 8-byte words in the writable
  data segment, every one pointing back INTO that segment at bytes that are
  zero on disk.  The scan below finds every such run.  On Wonka it finds all
  five device tables at exactly their symbol addresses, among ~40 runs.
* What a run holds is decided LIVE, by the objects it points at.  Each device
  type has a signature no other object shares (see ``is_switch`` and friends):
  a Switch carries its debounce pair at 48/49 (a setting at 49, never 0, and
  the game's running count at 48) with zeroes at 50/51, a valid frame
  byte/bit at 60/61 and a name pointer at 8; a Coil a name at 8, a pulse length at 16 and
  a frame byte/bit at 36/37; a Lamp a name at 48 and its inch position stored
  twice (8/12 and again at 32/36).

Every run is classified, and the devices of a type are the UNION of the
matching objects across all runs, de-duplicated by address and put in the
game's own index order.  The union matters: the game keeps several tables per
type (``coil_table`` and ``hook_coil_override_table``; ``hook_lamp_table`` and
a dozen lamp-string subsets), and a merged run can carry a stray pointer past
its table's end.  With symbols, the same union is taken over the named tables,
so the two paths must agree exactly - that is the proof (``compare``).

WHAT THE RUNNING GAME CHANGES (PAD-1928)
----------------------------------------
Measured on Wonka 03.03's game process (the fat one ``swdump.find_pid``
reads, not the small forked helper beside it, which keeps the state of the
moment it forked):

* As it starts, the game rewrites slots of ``switch_table`` and
  ``coil_table``: 52 generic placeholders (``switch_004``, ``coil_1`` ...)
  give way to the title's named objects (``switch_trough_2``,
  ``coil_vuk_gobstopper`` ...) on the SAME frame byte and bit, and nothing
  points at the placeholder any more.  The table on disk still names it, so
  a path that keeps disk and live pointers alike counted 52 switches and 37
  coils twice (each on the same frame bit as its replacement), and a scan of live memory alone (the only way into an
  encrypted title) looked as if it missed them.  ``table_swaps`` finds these
  slots and ``drop_swapped`` keeps only the device the game now uses.  Lamps
  keep both (``with_live_pointers``): the lamp the game swaps out there is a
  real lamp off the LED board.
* The Switch's offset 48 is not a constant.  It read 0x3c3c on every switch
  just after start, but byte 48 is a running debounce count: a minute into
  attract 315 of 403 read 0x3c3b, and others hold 0x1d1e, 0x090a, 0xfeff.
  Byte 49 (the setting) is never 0 and bytes 50/51 are always 0.  A test for
  0x3c3c kept 70 of 339 switches from a game that had run a while.

LED ADDRESSES
-------------
Proven on Wonka with the key attached (PAD-1924), from the game's own code and
then against the frames it sent.  Every Lamp object carries its LED CHANNEL at
offset 0x48 (on Wonka it equals the lamp index for all 216 lamps).
``LampBuffer::render_all`` writes each lamp's colour to ``buffer + 3*channel``,
and the LED board ("led", shim board 1) gets that buffer cut into pages of 21
triplets (63 bytes plus the page id 0x80|page), channel 1 first.  So:

    slot    = channel - 1
    page    = slot // 21          (page id 0x80 | page)
    triplet = slot % 21           (bytes 3*triplet .. +2 of the page)

The kind (offset 0x38, low 5 bits) picks what goes in the triplet.  Kind 7 is
an RGB lamp: bytes R, G, B.  Kinds 1, 2 and 4 are single-colour lamps: the
mean of R, G and B in byte 0, 1 or 2 alone.  Checked live: 2,518,755 lamp
readings against the frames on board 1, 21 misses, all at the edge of the
sampling window.

A title with more lamps spreads that one buffer over more boards (PAD-1927,
read out of Guns N' Roses' own senders: led_realtime, led_exec and
led_cab_realtime).  Each board takes its own run of channels, counted from its
own first channel:

    board  shim  channels     per page   sender
    led    1     1 - 500      21         led_realtime
    acc    2     501 - 800    21         led_exec
    cab    3     801 - 1400   21         led_cab_realtime
    top    4     1401 - 1700  20         led_exec
    (1701 on are LilyPad channels: no triplet.)

    page    = (channel - first) // per
    triplet = (channel - first) % per

Only the LED board reorders a triplet on the way out (page = buffer bytes 1,
2, 0, for boards below revision 500); the others copy the buffer as it is, so
their colour_bytes are the LED board's run through that reordering.  Checked
live on Guns N' Roses with its key: LED and ACC with no misses against
controls that miss 29% to 45% of the time.  TOP is from the code alone: Guns
N' Roses has no lamp there.

Every other kind comes from render_all's own switch on the kind, a 24-entry
jump table read out of the running Wonka (PAD-1929; kinds above 23 take the
default, RGB):

    kind 8        single-colour lamp on a LilyPad board.  The mean of R, G
                  and B goes to a second buffer, ONE byte per channel, which
                  led_exec copies out on the LilyPad pages
                  (jjpe_cb_lilypad_led_pages), never the LED board.  Which
                  page and byte a channel lands on depends on per-unit page
                  counts the game sets at run time, so no triplet is given.
    kinds 16, 23  RGB lamp wired G, R, B: red and green trade places.
    the rest      RGB, bytes R, G, B (kinds 0, 3, 5, 6, 9-15, 17-22, 24-31).

No live Wonka lamp has kind 8, 16 or 23 (its kinds are 4, 7 and 7 with the
0x2000 flag), so these come from the code alone.  The ten Wonka lamps with
no address are the Wonkavator lamps, kind 7, channel 0: the game swaps them
out of the render table, so they are not on the LED board at all.

The lilypad / magsense / top / acc page objects (``jjpe_cb_lilypad_0F_led_
data_page24`` ...) are a different board family and carry no lamp data on
Wonka: their frame bytes stay zero and no lamp points into them.
"""

import json
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SWITCH_SIZE = 104
COIL_SIZE = 80
LAMP_SIZE = 88
LAMP_CHANNEL_OFF = 0x48        # u32 LED channel (LampBuffer::render_all)
LED_BOARD = 'led'              # the shim's board 1
LED_PAGE_TRIPLETS = 21         # 63 data bytes per page
LED_PAGE_COUNT = 32            # JJP_LED_PAGES in jjpshm.h
MONO_BYTE = {1: 0, 2: 1, 4: 2}  # single-colour kind -> its byte in the triplet
GRB_KINDS = (16, 23)           # RGB lamps wired G, R, B
LILYPAD_MONO_KIND = 8          # one byte per channel, sent on the LilyPad pages

#: Every board fed pages cut from LampBuffer's colour buffer, as the game's
#: own senders cut it (PAD-1927, read out of a running Guns N' Roses):
#: led_realtime (LED), led_exec (ACC, TOP) and led_cab_realtime (cabinet).
#: (name, shim board in jjpshm.h, first channel, triplets per page, last
#: channel).  A channel's range picks its board; each sender cuts its pages
#: from its first channel on.
LED_BOARD_LAYOUT = (
    ('led', 1, 1, 21, 500),
    ('acc', 2, 501, 21, 800),
    ('cab', 3, 801, 21, 1400),
    ('top', 4, 1401, 20, 1700),
)
#: Channels from here on are cut into LilyPad pages, per unit.
LILYPAD_FIRST_CHANNEL = 1701
#: Channels per LilyPad unit: 19 pages of 21 RGB triplets.  Unit u (device
#: jjplp100+u) carries channels 1701 + 399u on, page 0x80 first.  Measured
#: on Godfather 02.03 (PAD-1973): every lit slot of all ten units, 410 of
#: 410, lands on a lamp's channel by this rule and by no other unit size.
LILYPAD_UNIT_CHANNELS = 399
#: led_realtime reorders each triplet for an LED board below revision 500
#: (the emulated one is): page bytes 0, 1, 2 are buffer bytes 1, 2, 0.  The
#: ACC, cabinet and TOP senders copy the buffer bytes as they are.
LED_SHUFFLE = (1, 2, 0)


def led_board(channel):
    """The LED_BOARD_LAYOUT row a channel's colour is sent on, or None."""
    for row in LED_BOARD_LAYOUT:
        if row[2] <= channel <= row[4]:
            return row
    return None


def lamp_colour(lamp_kind):
    """(colour, colour_bytes) for a lamp kind, from render_all's own switch.

    colour_bytes lists the triplet bytes that hold R, G and B in that order;
    a single-colour lamp has one byte.  Kind 8 has no triplet: its one byte
    is on a LilyPad board (see LED ADDRESSES), so its bytes are None.
    """
    kind = (7 if lamp_kind is None else lamp_kind) & 0x1f
    if kind in MONO_BYTE:
        return 'mono', [MONO_BYTE[kind]]
    if kind == LILYPAD_MONO_KIND:
        return 'mono', None
    if kind in GRB_KINDS:
        return 'grb', [1, 0, 2]
    return 'rgb', [0, 1, 2]

#: The kinds whose table slots the running game swaps (``drop_swapped``).
SWAPPED_KINDS = ('switch', 'coil')

#: The dynamic symbols of the device tables, when the binary has them.
SWITCH_TABLES = ('switch_table', 'hook_switch_override_table')
COIL_TABLES = ('coil_table', 'hook_coil_override_table')
LAMP_TABLES = ('hook_lamp_table',)
#: LED page tables: symbol -> the board family it covers.
LED_PAGE_TABLES = {
    'jjpe_cb_lilypad_led_pages': 'lilypad',
    'jjpe_cb_magsense_led_pages': 'magsense',
    'jjpe_cb_top_led_pages': 'top',
    'cb_acc_led_pages': 'acc',
}

#: The shortest run of pointers worth treating as a table.  The smallest real
#: device table seen is 16 entries; 8 keeps a small title's coil table in.
MIN_RUN = 8


# --------------------------------------------------------------------------
# Static: pointer runs in the file
# --------------------------------------------------------------------------

def data_segment(elf):
    """(vaddr, file offset, filesz, memsz) of the writable data PT_LOAD.

    The highest writable segment: on Wonka the fourth PT_LOAD at 0xb76b90,
    which holds .data and the zeroed device objects alike.
    """
    segs = [s for s in getattr(elf, 'segments', []) if s[4] & 2]
    if not segs:
        raise ValueError('no writable PT_LOAD')
    va, off, fs, ms, _fl = max(segs, key=lambda s: s[0])
    return va, off, fs, ms


def segment_encrypted(elf, sample=1 << 20):
    """Is the data segment ciphertext on disk?

    Some titles (Avatar 01.03) have the Sentinel envelope encrypt the data
    segment as well as the code: its bytes measure 8.00 bits of entropy and no
    pointer table can be read from the file.  Those are scanned live instead
    (``pointer_runs(elf, mem)``), where the key has already decrypted them.
    Plain data (Wonka, Dialed In) measures 3-4 bits.
    """
    import collections
    _va, off, fs, _ms = data_segment(elf)
    b = elf.data[off:off + min(fs, sample)]
    if not b:
        return False
    n = len(b)
    e = -sum(c / n * math.log2(c / n) for c in collections.Counter(b).values())
    return e > 7.5


def pointer_runs(elf, mem=None, min_len=MIN_RUN):
    """Every run of >= min_len pointers into the data segment.

    From the FILE (mem None) a run also needs its targets to be zero on disk -
    device objects are constructor-filled - which drops initialised tables of
    other things.  From LIVE memory (``mem``, for a title whose data segment is
    encrypted on disk) that test means nothing, so every run is kept and the
    live signatures alone decide.  Returns [(table address, [pointer, ...])].
    """
    va, off, fs, ms = data_segment(elf)
    lo, hi = va, va + ms
    pad = (-va) % 8
    base = va + pad
    nwords = (fs - pad) // 8
    data = elf.data
    if mem is None:
        words = struct.unpack_from('<%dQ' % nwords, data, off + pad)
    else:
        chunks = []
        step = 1 << 20
        end = base + nwords * 8
        for a in range(base, end, step):
            n = min(step, end - a)
            try:
                c = mem.read(a, n)
            except (OSError, ValueError, OverflowError):
                c = b''
            chunks.append(c.ljust(n, bytes(1)))
        words = struct.unpack('<%dQ' % nwords, b''.join(chunks))

    def zero_target(p):
        if mem is not None:
            return True
        o = elf.v2o(p)
        return o is None or data[o:o + 16] == bytes(16)

    runs = []
    i = 0
    while i < nwords:
        w = words[i]
        if lo <= w < hi and not w & 7:
            j = i + 1
            while j < nwords and lo <= words[j] < hi and not words[j] & 7:
                j += 1
            if j - i >= min_len:
                ptrs = list(words[i:j])
                if sum(zero_target(p) for p in ptrs) >= 0.9 * len(ptrs):
                    runs.append((base + i * 8, ptrs))
            i = j
        else:
            i += 1
    return runs


def symbol_tables(elf, names):
    """[(address, [pointer, ...])] for each named table the binary exports."""
    out = []
    for name in names:
        if name not in elf.syms:
            continue
        addr, size = elf.syms[name]
        raw = elf.read(addr, size)
        ptrs = [p for p in struct.unpack('<%dQ' % (len(raw) // 8), raw) if p]
        out.append((addr, ptrs))
    return out


def with_live_pointers(tables, mem):
    """Each table's pointers on disk plus any the running game put there.

    The game edits some tables as it starts: on Wonka, hook_lamp_table swaps
    ten Wonkavator lamps (not on the LED board, channel 0) for placeholder
    lamps holding channels 193-202.  Both sets are real objects, so keep both.
    """
    if mem is None:
        return tables
    out = []
    for addr, ptrs in tables:
        try:
            raw = mem.read(addr, 8 * len(ptrs))
        except (OSError, ValueError, OverflowError):
            raw = b''
        live = struct.unpack('<%dQ' % (len(raw) // 8), raw[:len(raw) // 8 * 8])
        seen = set(ptrs)
        out.append((addr, list(ptrs) + [p for p in live
                                         if p and p not in seen and not seen.add(p)]))
    return out


def table_swaps(tables, mem):
    """Slots the running game rewrote, and every pointer its tables hold now.

    ``tables`` as they are on disk ([(address, [pointer, ...])], zero slots
    dropped).  Returns ([(disk pointer, live pointer), ...], set of live
    pointers).  A slot counts when its live word is a different, non-zero
    pointer.  Reads nothing without ``mem``.
    """
    swaps, now = [], set()
    if mem is None:
        return swaps, now
    for addr, ptrs in tables:
        try:
            raw = mem.read(addr, 8 * len(ptrs))
        except (OSError, ValueError, OverflowError):
            continue
        live = struct.unpack('<%dQ' % (len(raw) // 8), raw[:len(raw) // 8 * 8])
        now.update(p for p in live if p)
        swaps += [(d, p) for d, p in zip(ptrs, live) if p and p != d]
    return swaps, now


def drop_swapped(found, swaps, live_now):
    """Drop the switches and coils the running game swapped out of a table.

    A disk pointer goes when the game put another object of the same kind in
    its slot and no table points at it any more: the game reads its devices
    through these tables, so an object none of them holds is not read.  On
    Wonka all 89 are placeholders on the same frame byte and bit as their
    replacement (``switch_004`` for ``switch_trough_2``).  The live-memory
    scan sees only the tables as they are now, so this is also what makes it
    agree with the symbols.  Lamps are left alone (see
    ``with_live_pointers``).  Returns how many went.
    """
    gone = 0
    for kind in SWAPPED_KINDS:
        have = found.get(kind)
        if not have:
            continue
        keep = set(have)
        for d, p in swaps:
            if d in keep and p in keep and d not in live_now:
                keep.discard(d)
                gone += 1
        found[kind] = [x for x in have if x in keep]
    return gone


def has_device_symbols(elf):
    return 'switch_table' in elf.syms


# --------------------------------------------------------------------------
# Live: object signatures
# --------------------------------------------------------------------------

_NAME_OK = re.compile(rb'^[\x20-\x7e]{1,63}$')


def read_name(mem, ptr, min_len=2):
    """The ASCII name at ptr, or None if ptr does not point at one."""
    if not ptr or ptr & 0xffff000000000000:
        return None
    try:
        b = mem.read(ptr, 64)
    except (OSError, ValueError, OverflowError):
        return None
    if not b:
        return None
    z = b.find(b'\0')
    if z < min_len:
        return None
    s = b[:z]
    return s.decode('ascii') if _NAME_OK.match(s) else None


def _one_bit(v):
    return v and not v & (v - 1)


def _pos(v):
    return v == -1 or 0 <= v < 8192


def _switch_shape(b):
    """Offsets 48-51 of a Switch: debounce setting at 49 (never 0), the
    game's running count at 48 (any value), zeroes at 50/51."""
    return len(b) >= 52 and b[49] != 0 and b[50] == 0 and b[51] == 0


def is_switch(mem, b):
    if len(b) < SWITCH_SIZE:
        return False
    if not _switch_shape(b):
        return False
    if b[60] >= 64 or not _one_bit(b[61]):
        return False
    x, y = struct.unpack_from('<ii', b, 52)
    return _pos(x) and _pos(y) and \
        read_name(mem, struct.unpack_from('<Q', b, 8)[0]) is not None


def is_coil(mem, b):
    if len(b) < COIL_SIZE:
        return False
    if b[36] >= 64 or not _one_bit(b[37]):
        return False
    if struct.unpack_from('<I', b, 16)[0] > 60000:
        return False
    x, y = struct.unpack_from('<ii', b, 24)
    if not (_pos(x) and _pos(y)):
        return False
    # A Switch is longer and would pass the checks above by accident only if
    # its offset 36/37 looked like a frame address.  classify() tries the
    # switch signature first; given a whole Switch, rule it out here too.
    if len(b) >= SWITCH_SIZE and is_switch(mem, b):
        return False
    return read_name(mem, struct.unpack_from('<Q', b, 8)[0]) is not None


def is_lamp(mem, b):
    if len(b) < LAMP_SIZE:
        return False
    x, y, x2, y2 = struct.unpack_from('<ff', b, 8) + struct.unpack_from('<ff', b, 32)
    if not all(math.isfinite(v) and -1.0 <= v <= 200.0 for v in (x, y)):
        return False
    if (x, y) != (x2, y2):
        return False
    # One character is a real lamp name: Wonka's lp_factory_tour_start is "!".
    return read_name(mem, struct.unpack_from('<Q', b, 48)[0], min_len=1) is not None


SIGNATURES = (
    ('switch', SWITCH_SIZE, is_switch),
    ('coil', COIL_SIZE, is_coil),
    ('lamp', LAMP_SIZE, is_lamp),
)


def classify(mem, tables):
    """{kind: [object address, ...]} - the union over all tables of the
    objects that match each kind's signature, de-duplicated."""
    found = {k: {} for k, _s, _f in SIGNATURES}
    cache = {}
    for _addr, ptrs in tables:
        for p in ptrs:
            if p in cache:
                kind = cache[p]
            else:
                kind = None
                for k, size, test in SIGNATURES:
                    try:
                        b = mem.read(p, size)
                    except (OSError, ValueError, OverflowError):
                        break
                    if test(mem, b):
                        kind = k
                        break
                cache[p] = kind
            if kind:
                found[kind][p] = True
    return {k: list(v) for k, v in found.items()}


def find_devices(elf, mem, use_symbols=None):
    """Object addresses per kind, and how they were found.

    ``use_symbols`` None = symbols when the binary has them, else the scan;
    False forces the scan even on a binary with symbols (the proof path).
    """
    if use_symbols is None:
        use_symbols = has_device_symbols(elf)
    if use_symbols:
        disk = symbol_tables(elf, SWITCH_TABLES + COIL_TABLES + LAMP_TABLES)
        source = 'symbols'
    else:
        disk, source = [], 'scan'
        if not segment_encrypted(elf):
            disk = pointer_runs(elf)
    tables = with_live_pointers(disk, mem)
    found = classify(mem, tables)
    if not use_symbols and not found['switch']:
        # Nothing readable on disk (an encrypted data segment): the same
        # scan over the running game's decrypted memory.  Live memory holds
        # only the pointers the game uses now, so nothing was swapped out.
        tables, source = pointer_runs(elf, mem), 'scan-live'
        return classify(mem, tables), source, len(tables)
    swaps, live_now = table_swaps(disk, mem)
    drop_swapped(found, swaps, live_now)
    return found, source, len(tables)


def compare(a, b):
    """Do two find_devices() results name the same objects?  {kind: (only_a,
    only_b)} for every kind that differs; empty means they agree."""
    out = {}
    for k in set(a) | set(b):
        sa, sb = set(a.get(k, ())), set(b.get(k, ()))
        if sa != sb:
            out[k] = (sorted(sa - sb), sorted(sb - sa))
    return out


# --------------------------------------------------------------------------
# Decoding
# --------------------------------------------------------------------------

def decode_switch(mem, elf, p):
    b = mem.read(p, SWITCH_SIZE)
    x, y = struct.unpack_from('<ii', b, 52)
    return {
        'index': struct.unpack_from('<I', b, 0)[0],
        'symbol': elf.by_addr.get(p, ''),
        'name': read_name(mem, struct.unpack_from('<Q', b, 8)[0]) or '',
        'addr': p, 'kind': 'switch',
        'x': x if x >= 0 else None, 'y': y if y >= 0 else None,
        'frame_byte': b[60], 'frame_bit': b[61],
        'live_closed': bool(b[62]),
        'group': struct.unpack_from('<I', b, 32)[0],
        'inverted': bool(struct.unpack_from('<I', b, 0x24)[0] & 0x2),
    }


def decode_coil(mem, elf, p):
    b = mem.read(p, COIL_SIZE)
    x, y = struct.unpack_from('<ii', b, 24)
    return {
        'index': struct.unpack_from('<I', b, 0)[0],
        'symbol': elf.by_addr.get(p, ''),
        'name': read_name(mem, struct.unpack_from('<Q', b, 8)[0]) or '',
        'addr': p, 'kind': 'coil',
        'x': x if x >= 0 else None, 'y': y if y >= 0 else None,
        'frame_byte': b[36], 'frame_bit': b[37],
        'pulse_ms': struct.unpack_from('<I', b, 16)[0],
        'raw': b.hex(),
    }


def decode_lamp(mem, elf, p):
    b = mem.read(p, LAMP_SIZE)
    x, y = struct.unpack_from('<ff', b, 8)
    heap = struct.unpack_from('<Q', b, 80)[0]
    try:
        hraw = mem.read(heap, 128).hex() if heap else ''
    except (OSError, ValueError, OverflowError):
        hraw = ''
    return {
        'symbol': elf.by_addr.get(p, ''),
        'name': read_name(mem, struct.unpack_from('<Q', b, 48)[0]) or '',
        'addr': p, 'kind': 'lamp',
        'index': struct.unpack_from('<I', b, 40)[0],
        'x_in': round(x, 4), 'y_in': round(y, 4),
        'lamp_kind': struct.unpack_from('<I', b, 56)[0],
        'seq': struct.unpack_from('<I', b, 68)[0],
        'channel': struct.unpack_from('<I', b, LAMP_CHANNEL_OFF)[0],
        'placed': not (x == 0.0 and y == 0.0),
        # The whole object and the block it points at, so a later pass can
        # finish decoding it without another live run.
        'raw': b.hex(), 'heap_raw': hraw,
    }


def decode_all(elf, mem, found):
    out = {
        'switches': [decode_switch(mem, elf, p) for p in found.get('switch', [])],
        'coils': [decode_coil(mem, elf, p) for p in found.get('coil', [])],
        'lamps': [decode_lamp(mem, elf, p) for p in found.get('lamp', [])],
    }
    for k in out:
        out[k].sort(key=lambda r: (r['index'], r['addr']))
    return out


# --------------------------------------------------------------------------
# LED page objects and lamp addresses
# --------------------------------------------------------------------------

def led_page_objects(elf):
    """[{family, board, page, addr, size}] for every LED page object.

    Board and page come from the object's own symbol where there is one
    (``..._0F_led_data_page24`` = board 0x0F, page 24) and otherwise from its
    slot in the page table (pages per board = table length / 16 boards).
    """
    objs = []
    for table, family in LED_PAGE_TABLES.items():
        if table not in elf.syms:
            continue
        addr, size = elf.syms[table]
        raw = elf.read(addr, size)
        ptrs = struct.unpack('<%dQ' % (len(raw) // 8), raw)
        per = max(1, len(ptrs) // 16)
        for slot, p in enumerate(ptrs):
            if not p:
                continue
            sym = elf.by_addr.get(p, '')
            m = re.search(r'_([0-9A-Fa-f]{2})_led_data_page(\d+)$', sym)
            board, page = ((int(m.group(1), 16), int(m.group(2))) if m
                           else (slot // per, slot % per))
            osize = elf.syms[sym][1] if sym in elf.syms else 0
            objs.append({'family': family, 'board': board, 'page': page,
                         'addr': p, 'size': osize or 96, 'symbol': sym})
    return objs


def lamp_channel(lamp):
    """The lamp's LED channel: decoded, or read back out of its saved bytes."""
    ch = lamp.get('channel')
    if ch is None and len(lamp.get('raw') or '') >= 2 * (LAMP_CHANNEL_OFF + 4):
        ch = struct.unpack_from('<I', bytes.fromhex(lamp['raw']), LAMP_CHANNEL_OFF)[0]
    return ch


def lamp_led_address(channel, lamp_kind=7):
    """Where a lamp's colour sits in its board's pages (see LED ADDRESSES).

    None for channel 0.  The channel picks the board (LED_BOARD_LAYOUT).  A
    kind 8 lamp is on a LilyPad board with no triplet.  A channel past the
    TOP board is on a LilyPad unit: its unit, page and triplet follow from
    LILYPAD_UNIT_CHANNELS.
    """
    if not channel:
        return None
    colour, used = lamp_colour(lamp_kind)
    if used is None:
        return {'board': 'lilypad', 'channel': channel, 'page': None,
                'page_id': None, 'triplet': None, 'byte': None,
                'colour': colour, 'colour_bytes': None, 'proof': 'kind'}
    row = led_board(channel)
    if row is None:
        # Past the TOP board: a LilyPad unit's pages (PAD-1973).
        unit, slot = divmod(channel - LILYPAD_FIRST_CHANNEL, LILYPAD_UNIT_CHANNELS)
        page, triplet = divmod(slot, LED_PAGE_TRIPLETS)
        # A LilyPad copies the buffer as it is, as the boards below do: seen
        # live on Godfather, a mode's blue 2070ff came out ff2070 unshuffled.
        used = [LED_SHUFFLE[b] for b in used]
        return {'board': 'lilypad', 'channel': channel, 'unit': unit,
                'page': page, 'page_id': 0x80 | page, 'triplet': triplet,
                'byte': 3 * triplet, 'colour': colour, 'colour_bytes': used,
                'proof': 'channel'}
    board, _shim, first, per, _last = row
    page, triplet = divmod(channel - first, per)
    if board != LED_BOARD:
        # Lamp kinds are written for the LED board's reordered triplet; the
        # other boards get the buffer bytes as they are.
        used = [LED_SHUFFLE[b] for b in used]
    return {'board': board, 'channel': channel, 'page': page,
            'page_id': 0x80 | page, 'triplet': triplet, 'byte': 3 * triplet,
            'colour': colour, 'colour_bytes': used, 'proof': 'channel'}


def led_addresses(mem, lamps, pages=None):
    """{lamp addr: address} for every lamp with an LED channel.

    ``mem`` and ``pages`` are kept for the callers; the address comes from the
    lamp's own channel field, which decode_lamp already read.
    """
    out = {}
    for l in lamps:
        a = lamp_led_address(lamp_channel(l), l.get('lamp_kind'))
        if a:
            out[l['addr']] = a
    return out


def evidence(elf, mem, samples=5, gap=0.2):
    """Everything the LED decode needs, from one live run (PAD-1924).

    The live bytes of every LED page object and the frames the shim kept per
    page (JJP5), sampled together a few times, plus every lamp's own bytes.
    Matching a page object's bytes against the frame of the same page is what
    proves the page order; the lamp -> page pointers give each lamp its slot.
    """
    import time
    found, source, _n = find_devices(elf, mem)
    lamps = decode_all(elf, mem, {'lamp': found['lamp']})['lamps']
    pages = led_page_objects(elf)
    shm = None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'jjpsw_ev', os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     'jjpsw.py'))
        jjpsw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(jjpsw)
        shm = jjpsw.SwitchShm()
    except Exception as exc:                                    # noqa: BLE001
        print(f'jjpdevices: no shared block ({exc})', file=sys.stderr)
    snaps = []
    for _ in range(samples):
        snap = {'pages': {}, 'shm': {}}
        for o in pages:
            try:
                snap['pages'][f"{o['family']}/{o['board']}/{o['page']}"] =                     mem.read(o['addr'], o['size']).hex()
            except (OSError, ValueError):
                pass
        if shm is not None:
            snap['shm'] = {f'{b}/{p & 0x7f}': bytes(v).hex()
                           for (b, p), v in shm.led_pages().items()}
        snaps.append(snap)
        time.sleep(gap)
    return {
        'elf': elf.path, 'source': source,
        'pages': pages, 'shm_pages': snaps[-1]['shm'] if snaps else {},
        'samples': snaps, 'lamps': lamps,
        'led_addresses': {str(k): v for k, v in
                          led_addresses(mem, lamps, pages).items()},
    }


# --------------------------------------------------------------------------
# Live check of the channel rule on any title (PAD-1927)
# --------------------------------------------------------------------------
#
# The Wonka proof read LampBuffer's colour buffer through a pointer at a
# Wonka-only address.  Other titles keep it elsewhere, and most have no
# symbol for it (Wonka has none either).  So the buffer is FOUND: it is the
# heap block, pointed at from the game's writable data, that holds every lit
# lamp's colour at 3*channel (render_all's layout).  Then the rule is scored
# over many frames against CONTROLS - the slot shifted by one either way, and
# pages of 20 or 22 triplets - which use the same buffer and byte order.  A
# right rule matches nearly every lit lamp; a wrong one matches few.

#: The rule and its controls: (label, slot shift, triplets per page).
RULE_VARIANTS = (('rule', 0, LED_PAGE_TRIPLETS),
                 ('slot-1', -1, LED_PAGE_TRIPLETS),
                 ('slot+1', 1, LED_PAGE_TRIPLETS),
                 ('20/page', 0, LED_PAGE_TRIPLETS - 1),
                 ('22/page', 0, LED_PAGE_TRIPLETS + 1))


def rule_variants(per=LED_PAGE_TRIPLETS):
    """RULE_VARIANTS for a board of ``per`` triplets a page (TOP has 20)."""
    return (('rule', 0, per), ('slot-1', -1, per), ('slot+1', 1, per),
            (f'{per - 1}/page', 0, per - 1), (f'{per + 1}/page', 0, per + 1))

#: Byte orders a buffer triplet might be in, as indexes into it.  Wonka's is
#: (1, 2, 0): the page's R, G, B are buffer bytes 1, 2 and 0.
BYTE_ORDERS = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))


def page_triplet(pages, board, channel, shift=0, per=LED_PAGE_TRIPLETS, first=1):
    """The three bytes a lamp's channel picks out of a board's pages, or None.

    ``first`` is the channel the board's page 0 starts at (LED_BOARD_LAYOUT).
    """
    slot = channel - first + shift
    if channel < first or slot < 0:
        return None
    page, trip = divmod(slot, per)
    if page >= LED_PAGE_COUNT:
        return None
    pl = pages.get((board, 0x80 | page))
    if pl is None or len(pl) < 3 * trip + 3:
        return None
    return bytes(pl[3 * trip:3 * trip + 3])


def buffer_colour(buf, channel, order):
    """A lamp's colour in the render buffer, put in page byte order."""
    t = buf[3 * channel:3 * channel + 3]
    if len(t) < 3:
        return None
    return bytes(t[i] for i in order)


def score_rule(history, pages, board, channels, order, shift=0,
               per=LED_PAGE_TRIPLETS, first=1):
    """Count lamps whose page triplet equals their colour in a recent buffer.

    ``history`` is the reads of the buffer around the page read: a frame on
    the wire is a little behind the buffer, so a hit in any of them counts.
    Lit = the page triplet is not all zero (an unlit lamp matches nearly any
    rule).
    """
    r = {'hit': 0, 'miss': 0, 'lit_hit': 0, 'lit_miss': 0, 'none': 0}
    for c in channels:
        got = page_triplet(pages, board, c, shift, per, first)
        if got is None:
            r['none'] += 1
            continue
        hit = any(buffer_colour(h, c, order) == got for h in history)
        lit = any(got)
        r['hit' if hit else 'miss'] += 1
        if lit:
            r['lit_hit' if hit else 'lit_miss'] += 1
    return r


def rw_ranges(pid):
    """[(start, end)] of the process's writable mappings (heap, anon, data)."""
    out = []
    with open(f'/proc/{pid}/maps') as fh:
        for line in fh:
            f = line.split()
            if len(f) >= 2 and f[1].startswith('rw'):
                a, b = (int(x, 16) for x in f[0].split('-'))
                out.append((a, b))
    return out


def buffer_candidates(elf, mem, ranges, need):
    """Distinct pointers in the live data segment to >= need writable bytes."""
    import bisect
    va, _off, _fs, ms = data_segment(elf)
    seg = mem.read(va, ms)
    starts = [a for a, _b in ranges]
    seen, out = set(), []
    for (w,) in struct.iter_unpack('<Q', seg[:len(seg) // 8 * 8]):
        if w in seen or w < 0x10000:
            continue
        i = bisect.bisect_right(starts, w) - 1
        if i >= 0 and w + need <= ranges[i][1]:
            seen.add(w)
            out.append(w)
    return out


def board_channels(channels, row):
    """The channels LED_BOARD_LAYOUT row ``row`` carries."""
    return [c for c in channels if row[2] <= c <= row[4]]


def find_colour_buffer(elf, mem, ranges, pages, channels, min_lit=8, fresh=None):
    """(buffer addr, board, byte order, score) of the render buffer, or None.

    Scored by the RULE itself: of the lamps lit in a board's pages, how many
    the candidate holds at 3*channel.  A wrong rule finds no buffer that fits.
    A title can have tens of thousands of candidates, too many to read before
    the lamps move on, so with ``fresh`` (a function returning the pages
    now) the pages are read again every 1024 candidates, and the few that
    pass the cheap first look are scored against the newest pages.
    """
    need = 3 * (max(channels) + 1)

    def lit_on(pg):
        present = {b for b, _p in pg}
        out = []
        for row in LED_BOARD_LAYOUT:
            _name, b, first, per, _last = row
            if b not in present:
                continue
            want = {}
            for c in board_channels(channels, row):
                t = page_triplet(pg, b, c, 0, per, first)
                if t and any(t):
                    want[c] = t
            if len(want) >= min_lit:
                out.append((b, want))
        return out

    boards = lit_on(pages)
    passed = []
    for i, addr in enumerate(buffer_candidates(elf, mem, ranges, need)):
        if fresh and i and not i % 1024:
            boards = lit_on(fresh())
        if not boards:
            if not fresh:
                return None
            continue
        try:
            buf = mem.read(addr, need)
        except (OSError, ValueError, OverflowError):
            continue
        # Cheap first look on a few lamps, ignoring byte order.
        for _b, want in boards:
            lit = list(want)
            probe = lit[:: max(1, len(lit) // 24)]
            if sum(sorted(buf[3 * c:3 * c + 3]) == sorted(want[c])
                   for c in probe) * 2 >= len(probe):
                passed.append(addr)
                break
    if fresh:
        boards = lit_on(fresh())
    best = None
    for addr in passed:
        buf = mem.read(addr, need)
        for b, want in boards:
            for order in BYTE_ORDERS:
                n = sum(buffer_colour(buf, c, order) == want[c] for c in want)
                key = (n / len(want), n)
                if best is None or key > best[3]:
                    best = (addr, b, order, key)
    return best


def read_burst(mem, addr, need, seconds):
    """The DISTINCT buffer contents seen while reading it for ``seconds``."""
    import time
    out, t_end = {}, time.time() + seconds
    while True:
        out[mem.read(addr, need)] = None
        if time.time() >= t_end:
            return list(out)


def best_order(history, pages, row, channels):
    """The byte order that matches most lit lamps on one board, and its hits."""
    _name, b, first, per, _last = row
    best = (0, None)
    for order in BYTE_ORDERS:
        r = score_rule(history, pages, b, channels, order, 0, per, first)
        if r['lit_hit'] > best[0]:
            best = (r['lit_hit'], order)
    return best[1], best[0]


def ledcheck(elf, mem, shm, ranges, seconds=20.0, before=0.05, after=0.01,
             tries=10):
    """Prove the channel -> board/page/triplet rule on the running title.

    Every board in LED_BOARD_LAYOUT with lamps is scored on its own: the
    lamps it carries, its byte order (found, then checked against what the
    sender is known to do) and, per rule variant, the hits and misses over
    every sample.  Each sample reads the buffer as fast as it can for
    ``before`` seconds, then the pages, then the buffer again for ``after``.
    ``passed`` needs every board that has lamps to show lit pages, and on
    each the rule to match at least 99% of lit lamp readings while every
    control does far worse.
    """
    import time
    found, source, _n = find_devices(elf, mem)
    lamps = decode_all(elf, mem, {'lamp': found['lamp']})['lamps']
    all_ch = sorted({l['channel'] for l in lamps if l['channel'] > 0})
    channels = [c for c in all_ch if led_board(c)]
    rep = {'source': source, 'lamps': len(lamps), 'channels': len(channels),
           'channel_range': [channels[0], channels[-1]] if channels else None,
           'channel_is_index': sum(l['channel'] == l['index'] for l in lamps),
           # Past the TOP board: LilyPad pages, laid out at run time.
           'lilypad_channels': [c for c in all_ch if not led_board(c)],
           'no_channel': sum(not l['channel'] for l in lamps),
           'kinds': {}, 'boards': {}, 'passed': False}
    for l in lamps:
        k = str(l['lamp_kind'] & 0x1f)
        rep['kinds'][k] = rep['kinds'].get(k, 0) + 1
    if not channels:
        rep['error'] = 'no lamp has an LED channel'
        return rep
    hit = None
    for _ in range(tries):
        pages = shm.led_pages()
        hit = find_colour_buffer(elf, mem, ranges, pages, channels,
                                 fresh=shm.led_pages) if pages else None
        if hit and hit[3][0] >= 0.5:
            break
        time.sleep(0.5)
    if not hit or hit[3][0] < 0.5:
        rep['error'] = 'no buffer holds the lit lamps at their channels'
        rep['best'] = hit and {'addr': hex(hit[0]), 'fit': hit[3][0]}
        return rep
    addr, board, order, _key = hit
    rep.update(buffer=hex(addr), board=board, byte_order=list(order))
    need = 3 * (channels[-1] + 1)
    rows = [(row, board_channels(channels, row)) for row in LED_BOARD_LAYOUT]
    rows = [(row, chans) for row, chans in rows if chans]
    # Each board's byte order, voted on by lit lamps until every board has
    # had enough (attract blacks a board out now and then), else the order
    # its sender is known to use.
    votes = {row[0]: {} for row, _c in rows}
    t_vote = time.time() + 3.0
    while time.time() < t_vote and any(sum(v.values()) < 100 for v in votes.values()):
        hist = read_burst(mem, addr, need, before)
        pages = shm.led_pages()
        hist += read_burst(mem, addr, need, after)
        for row, chans in rows:
            o, n = best_order(hist, pages, row, chans)
            if o:
                votes[row[0]][o] = votes[row[0]].get(o, 0) + n
    orders = {row[0]: max(votes[row[0]], key=votes[row[0]].get) if votes[row[0]]
              else (LED_SHUFFLE if row[0] == LED_BOARD else (0, 1, 2))
              for row, _c in rows}
    totals = {row[0]: {v[0]: {} for v in rule_variants(row[3])} for row, _c in rows}
    pages_seen = {row[0]: set() for row, _c in rows}
    samples = 0
    t_end = time.time() + seconds
    while time.time() < t_end:
        hist = read_burst(mem, addr, need, before)
        pages = shm.led_pages()
        # The frame can be newer than the last buffer read: read on a little.
        hist += read_burst(mem, addr, need, after)
        samples += 1
        for row, chans in rows:
            name, b, first, _per, _last = row
            pages_seen[name].update(p & 0x7f for bb, p in pages if bb == b)
            for label, shift, per in rule_variants(row[3]):
                r = score_rule(hist, pages, b, chans, orders[name], shift, per, first)
                t = totals[name][label]
                for k, v in r.items():
                    t[k] = t.get(k, 0) + v
    rep['samples'] = samples
    for row, chans in rows:
        name, b, first, per, last = row
        o = orders[name]
        br = {'shim_board': b, 'first_channel': first, 'per_page': per,
              'channels': len(chans), 'channel_range': [chans[0], chans[-1]],
              'byte_order': list(o), 'order_from': 'lamps',
              # What the sender is known to do (LED_SHUFFLE on the LED board).
              'expected_order': list(LED_SHUFFLE if name == LED_BOARD else (0, 1, 2)),
              'pages_seen': sorted(pages_seen[name]),
              'variants': totals[name]}
        br.update(rule_verdict(totals[name]))
        if not br['pages_seen']:
            br['passed'] = False
            br['error'] = 'the board sent no pages'
        elif not totals[name]['rule'].get('lit_hit', 0) + totals[name]['rule'].get('lit_miss', 0):
            br['passed'] = False
            br['error'] = 'none of its lamps was lit'
        if not votes[name]:
            br['order_from'] = 'sender'     # no lit lamp to vote with
        rep['boards'][name] = br
    # The LED board's numbers stay at the top, as before PAD-1927 went
    # multi-board, for the callers that print them.
    top = rep['boards'].get(LED_BOARD) or next(iter(rep['boards'].values()))
    rep['variants'] = top['variants']
    rep['pages_seen'] = top['pages_seen']
    for k in ('lit_rate', 'lit_miss_rate', 'best_control_rate',
              'least_control_miss_rate'):
        rep[k] = top.get(k)
    rep['passed'] = all(br['passed'] for br in rep['boards'].values())
    failed = [n for n, br in rep['boards'].items() if not br['passed']]
    if failed:
        rep['error'] = 'not proven on board ' + ', '.join(failed)
    return rep


def rule_verdict(totals, min_rate=0.99, control_factor=10):
    """Pass when the rule matches >= 99% of lit readings and every control
    MISSES at least ten times as often.  Hit rates alone do not separate them:
    in attract, neighbouring lamps often share a colour, so a control slot
    still lands on the right colour about half the time (Wonka: 53%)."""
    def rates(t):
        lit = t.get('lit_hit', 0) + t.get('lit_miss', 0)
        return (t.get('lit_hit', 0) / lit, t.get('lit_miss', 0) / lit) if lit else (0.0, 1.0)
    rate, miss = rates(totals.get('rule', {}))
    ctrl = [rates(t) for label, t in totals.items() if label != 'rule']
    worst = min((m for _h, m in ctrl), default=1.0)
    return {'lit_rate': round(rate, 5), 'lit_miss_rate': round(miss, 5),
            'best_control_rate': round(max((h for h, _m in ctrl), default=0.0), 5),
            'least_control_miss_rate': round(worst, 5),
            'passed': rate >= min_rate and worst >= control_factor * max(miss, 1e-6)}


# --------------------------------------------------------------------------
# devices.json
# --------------------------------------------------------------------------

def coil_kind(symbol, name, pulse_ms):
    """What sort of driver output a coil is, from its own name and pulse.

    JJP's Coil object carries no type field (decoded: index, name, pulse ms,
    X/Y, frame byte/bit), so the kind is read off the names the game gives its
    outputs - which are consistent across titles (coil_flipper_hold_left,
    coil_motor_stepper_1, coil_magnet_3) - and the pulse length.
    """
    s = f'{symbol} {name}'.lower()
    if 'stepper' in s:
        return 'stepper'
    if 'flipper' in s:
        return 'flipper_hold' if 'hold' in s else 'flipper'
    if 'servo' in s:
        return 'servo'
    if 'motor' in s or 'shaker' in s:
        return 'motor'
    if 'magnet' in s:
        return 'magnet'
    if re.search(r'lamp|flash|led|light|topper_drive', s):
        return 'lamp'
    if 'hold' in s or 'diverter' in s or pulse_ms >= 150:
        return 'hold'
    return 'pulse'


def _bitno(mask):
    return mask.bit_length() - 1 if mask else None


def _px(cal, x_in, y_in):
    if not cal or not cal.get('ok'):
        return None, None
    fx, fy = cal['x'], cal['y']
    return (round(fx['scale'] * x_in + fx['offset']),
            round(fy['scale'] * y_in + fy['offset']))


#: The generic table entries: one per input or output, on every title.
GENERIC_SWITCH = re.compile(r'd?switch_(\d+|null)$')
GENERIC_COIL = re.compile(r'coil_(\d+|null)$')


def _fill_spot(keep, other):
    """The kept record takes the other's playfield spot when it has none."""
    for k in ('x', 'y'):
        if keep.get(k) is None and other.get(k) is not None:
            keep[k] = other[k]


def merge_shared(records, generic, flag):
    """One record per frame byte/bit, the title's own name first.

    A generic entry on an input or output the title names is folded into that
    record's ``aliases``.  Two of the title's OWN names on one (Guns N' Roses:
    coil_coma_down_post, coil_coma_gate and coil_bass_light) both stay, as the
    game's table says, and each lists the others under ``flag``.  Frame byte
    255 is "not wired" and never groups.
    """
    def is_generic(r):
        return bool(generic.match(r['name'] or ''))

    out, by_key = [], {}
    for r in records:
        key = (r['frame_byte'], r['frame_bit'])
        old = None if key[0] == 255 else by_key.get(key)
        if old is None:
            by_key.setdefault(key, r)
            out.append(r)
        elif is_generic(old) and not is_generic(r):
            r['aliases'] = old.pop('aliases', []) + [old['name'] or old['label']]
            _fill_spot(r, old)
            out[out.index(old)] = by_key[key] = r
        elif is_generic(r):
            old.setdefault('aliases', []).append(r['name'] or r['label'])
            _fill_spot(old, r)
        else:
            group = [x for x in out if (x['frame_byte'], x['frame_bit']) == key
                     and not is_generic(x)] + [r]
            for x in group:
                x[flag] = [y['name'] for y in group if y is not x]
            out.append(r)
    return out


def build_devices(dump, title=None, led_addr=None, source=None):
    """swdump's dump -> the per-title device file.

    One record per device, in the game's own index order, with the address a
    driver needs (frame byte and bit for switches and coils; board, page and
    RGB triplet for an LED once known) and its spot on the playfield photo.
    """
    led_addr = led_addr or {}
    cal = dump.get('calibration')
    direct = range(0, 4)

    def sw(s):
        return {
            'name': s.get('symbol') or None, 'label': s.get('name', ''),
            'index': s.get('index'), 'board': 'io',
            'frame_byte': s['frame_byte'], 'frame_bit': s['frame_bit'],
            'bit': _bitno(s['frame_bit']),
            'active_low': s['frame_byte'] in direct,
            'inverted': bool(s.get('inverted')),
            'x': s.get('x'), 'y': s.get('y'),
        }

    def coil(c):
        return {
            'name': c.get('symbol') or None, 'label': c.get('name', ''),
            'index': c.get('index'), 'board': 'io',
            'frame_byte': c['frame_byte'], 'frame_bit': c['frame_bit'],
            'bit': _bitno(c['frame_bit']), 'pulse_ms': c.get('pulse_ms'),
            'kind': coil_kind(c.get('symbol', ''), c.get('name', ''),
                              c.get('pulse_ms') or 0),
            'x': c.get('x'), 'y': c.get('y'),
        }

    def led(l):
        x, y = _px(cal, l['x_in'], l['y_in']) if l.get('placed') else (None, None)
        a = led_addr.get(l.get('addr')) or lamp_led_address(
            lamp_channel(l), l.get('lamp_kind'))
        rec = {
            'name': l.get('symbol') or None, 'label': l.get('name', ''),
            'index': l.get('index'), 'x_in': l.get('x_in'), 'y_in': l.get('y_in'),
            'x': x, 'y': y, 'placed': bool(l.get('placed')),
            'board': None, 'channel': None, 'page': None, 'page_id': None,
            'triplet': None, 'byte': None, 'colour': None,
            'colour_bytes': None, 'address': None,
        }
        if a:
            rec.update({k: a[k] for k in ('board', 'channel', 'page', 'page_id',
                                          'triplet', 'byte', 'colour',
                                          'colour_bytes')})
            rec['unit'] = a.get('unit')
            rec['address'] = a['proof']
        return rec

    # Each kind comes from two tables: the generic one (switch_001 ..,
    # dswitch_05, coil_1 .. coil_88, the same on every title, most labelled
    # "not used") and the title's override table with its own names
    # (switch_trough_5, coil_flipper_hold_left) - separate objects, so one
    # input or output can appear twice.  A driver needs it once.
    switches = merge_shared(map(sw, dump.get('switches', [])),
                            GENERIC_SWITCH, 'shares_input_with')
    coils = merge_shared(map(coil, dump.get('coils', [])),
                         GENERIC_COIL, 'shares_output_with')
    leds = [led(l) for l in dump.get('lamps', [])]

    # Steppers: drive outputs coil_motor_stepper_N, and their sense switches
    # stepswitch_BB_NN (board BB, input NN); "not used" ones are left out.
    steppers = []
    for c in coils:
        if c['kind'] != 'stepper':
            continue
        m = re.search(r'(\d+)$', c['name'] or c['label'])
        steppers.append({'name': c['name'], 'label': c['label'],
                         'number': int(m.group(1)) if m else None,
                         'drive': {'frame_byte': c['frame_byte'],
                                   'frame_bit': c['frame_bit']}})
    step_switches = [s for s in switches
                     if (s['name'] or '').startswith('stepswitch_')
                     and s['label'].strip().lower() != 'not used']
    motors = [{'name': c['name'], 'label': c['label'],
               'frame_byte': c['frame_byte'], 'frame_bit': c['frame_bit'],
               'pulse_ms': c['pulse_ms']}
              for c in coils if c['kind'] == 'motor']
    servos = [{'name': c['name'], 'label': c['label'],
               'frame_byte': c['frame_byte'], 'frame_bit': c['frame_bit']}
              for c in coils if c['kind'] == 'servo']

    elf = dump.get('elf') or ''
    if not title:
        m = re.search(r'/gen1/([^/]+)/game$', elf)
        title = m.group(1) if m else ''
    return {
        'format': 'pad-jjp-devices/1',
        'title': title,
        'elf': elf,
        'source': source or dump.get('source') or 'symbols',
        'playfield_inches': dump.get('playfield_inches'),
        'frame': {'in_len': 64, 'out_len': 64,
                  'direct_bytes': [0, 3], 'matrix_bytes': [4, 19],
                  'note': 'bytes 0..3 of the IN frame are active low'},
        'switches': switches,
        'coils': coils,
        'leds': leds,
        'steppers': steppers,
        'stepper_switches': step_switches,
        'servos': servos,
        'motors': motors,
        'counts': {'switches': len(switches), 'coils': len(coils),
                   'leds': len(leds),
                   'leds_addressed': sum(1 for l in leds if l['address'])},
    }


def write_devices(devices, root):
    """root/<title>/devices.json; returns the path."""
    d = os.path.join(root, devices['title'] or 'unknown')
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, 'devices.json')
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(devices, fh, indent=1)
    os.replace(tmp, path)
    return path


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='Find and check JJP device tables.')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('scan', help='static: pointer runs in a game binary')
    s.add_argument('elf')
    c = sub.add_parser('compare',
                       help='live: symbol tables vs the symbol-free scan')
    c.add_argument('--elf', default=None)
    c.add_argument('--pid', type=int, default=None)
    c.add_argument('--out', default=None)
    e = sub.add_parser('evidence',
                       help='live: save what the LED decode needs, in one file')
    e.add_argument('--elf', default=None)
    e.add_argument('--pid', type=int, default=None)
    e.add_argument('--out', required=True)
    k = sub.add_parser('ledcheck',
                       help='live: prove the channel -> page/triplet rule')
    k.add_argument('--elf', default=None)
    k.add_argument('--pid', type=int, default=None)
    k.add_argument('--seconds', type=float, default=20.0)
    k.add_argument('--out', default=None)
    a = ap.parse_args(argv)

    from jjpelf import GameElf
    if a.cmd == 'scan':
        elf = GameElf(a.elf)
        runs = pointer_runs(elf)
        truth = {elf.syms[n][0]: n for n in SWITCH_TABLES + COIL_TABLES + LAMP_TABLES
                 if n in elf.syms}
        enc = segment_encrypted(elf)
        print(f'{len(runs)} pointer runs, symbols {"yes" if truth else "no"}'
              + (', data segment encrypted on disk (scan it live)' if enc else ''))
        for addr, ptrs in runs:
            print(f'{addr:#x} {len(ptrs):5d}  {truth.get(addr, "")}')
        return 0

    import swdump
    elf = GameElf(a.elf or swdump.default_elf())
    pid = a.pid or swdump.find_pid()
    if not pid:
        print('jjpdevices: no running game', file=sys.stderr)
        return 3
    mem = swdump.LiveMem(pid)
    if a.cmd == 'ledcheck':
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'jjpsw_lc', os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     'jjpsw.py'))
        jjpsw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(jjpsw)
        res = ledcheck(elf, mem, jjpsw.SwitchShm(), rw_ranges(pid), a.seconds)
        res['pid'] = pid
        res['elf'] = elf.path
        print(json.dumps(res, indent=1))
        if a.out:
            with open(a.out, 'w') as fh:
                json.dump(res, fh, indent=1)
        return 0 if res['passed'] else 1
    if a.cmd == 'evidence':
        res = evidence(elf, mem)
        res['pid'] = pid
        with open(a.out, 'w') as fh:
            json.dump(res, fh, indent=1)
        print(f"{a.out}: {len(res['pages'])} page objects, "
              f"{len(res['shm_pages'])} shm pages, {len(res['lamps'])} lamps, "
              f"{len(res['led_addresses'])} lamps have an LED address")
        return 0
    scan, src, nruns = find_devices(elf, mem, use_symbols=False)
    res = {'pid': pid, 'elf': elf.path, 'source': src, 'runs': nruns,
           'scan': {k: len(v) for k, v in scan.items()}}
    if has_device_symbols(elf):
        sym, _s, _n = find_devices(elf, mem, use_symbols=True)
        # Both symbol-free paths against the symbols: the file scan, and the
        # live scan a title with an encrypted data segment has to use.
        live = classify(mem, pointer_runs(elf, mem))
        res['symbols'] = {k: len(v) for k, v in sym.items()}
        res['agree'] = True
        for label, got in (('scan', scan), ('scan_live', live)):
            diff = compare(sym, got)
            res[label + '_counts'] = {k: len(v) for k, v in got.items()}
            res[label + '_differences'] = {
                k: {'only_symbols': len(v[0]), 'only_scan': len(v[1])}
                for k, v in diff.items()}
            res['agree'] = res['agree'] and not diff
    print(json.dumps(res, indent=1))
    if a.out:
        with open(a.out, 'w') as fh:
            json.dump(res, fh, indent=1)
    return 0 if res.get('agree', True) else 1


if __name__ == '__main__':
    sys.exit(main())
