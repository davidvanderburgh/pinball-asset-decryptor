"""PAD-880: ``image.bin`` without the bodies of the game's sounds nothing plays any more.

A replaced sound longer than its slot plays from a record of its own (appended, the play
tables re-pointed at it) or from a sound bank (the game's request lists name the bank's sound
id): either way the game's own record stays, with its whole body, and ``image.bin`` is mapped
whole beside every bank the game is playing from (:data:`.spike2.soundbank.MAPPED_MAX`).  An
Iron Maiden LE 1.18 card with 23 replaced songs carried 834 MB of their stock bodies in its
1,312 MB ``image.bin``, and its songs did not fit beside it.

What the firmware needs of a record nothing plays, measured on that card:

* every record keeps its place in the master directory, its length word and its identity: a
  record's length shifts the decode parameters of every later one (:mod:`.spike2.masterdir`);
* the sound registration (the boot derive, one forward chain over every record) reads about
  1 KB of each body, in two windows spread over it, into an accumulator that sets every LATER
  record's parameters and container key: those bytes must stay, at the same distance from the
  record's body offset.  Pointing a record at other bytes moved the keys of every record after
  it;
* a body's keystream does not follow its offset: the same bytes decode the same at any
  offset (a stock body shifted by 16 bytes to 1 MB decoded identically), and moving one body
  left every other record's parameters as they were.

So a record nothing plays keeps its directory entry and its windows only: the windows go into
one sparse region, each record's body offset placed so its windows land there, and every
other byte of the file moves down as plain bytes (offsets kept to the same phase of 16).  The
directory is written at the new end.  The result is checked against the input by a full
derive (every record's parameters, its body offset aside) and by decodes, before it is used.
"""

import bisect
import collections
import os

#: Bytes kept at each end of a body that comes out: the codec reads the frame below a body
#: (``Spike2Emu._decode_with_entry`` mirrors 0x80 bytes), and a body that stays may read a
#: little past its end, so the bytes around every body that stays stay too.
MARGIN = 0x100
#: Every move keeps an offset's phase modulo this.
ALIGN = 16
#: Room between one record's windows and another's in the region.
WINDOW_GAP = 64
#: A range holding a play-table descriptor moves by a multiple of this: the resolver whitens a
#: descriptor at a keystream offset taken from its own offset's low bits (``(off ^ xor) &
#: mask``, every mask inside the 0x3F00-byte vf2 window), so the descriptor's bytes stay
#: valid where they land and only the fragment slots naming it change.
DESC_ALIGN = 0x4000
#: ``PAD_STERN_COMPACT=0`` leaves ``image.bin`` as the build made it.
ENV = "PAD_STERN_COMPACT"
#: PAD-938: how many bytes each descriptor op takes, its op byte with its arguments: the
#: game's own op table (19 handlers, each beside its argument count, which its goto op skips
#: ops by), the same on all 90 Spike 2 builds on hand.
OP_LEN = (1, 3, 3, 1, 3, 7, 1, 2, 5, 16, 2, 12, 10, 3, 5, 2, 5, 2, 9)
#: PAD-938: the op that hands a channel a sequence table: a channel byte, then the table's
#: absolute offset in image.bin (8 bytes, whitened with the rest of the descriptor).  The
#: table is plain bytes, a track count and each track's absolute offset (8 bytes), and the
#: game reads both straight out of its mapping of image.bin.  Led Zeppelin's songs carry one
#: each (sound ids 68-93 on LE 1.22): moved without its offsets, the next song crashed the game.
OP_SEQ = 0x0c
#: Where a descriptor's script starts (after its magic, two bytes and its declared length).
OPS_AT = 7
#: The most of a descriptor read for its script: they lie back to back, a few dozen bytes each.
DESC_READ = 0x400
#: What an override set's manifest records as ``image_rev``: a set holding an ``image.bin``
#: stamped lower is built again (``emulate_core.overrides_reason``).  1: PAD-938, the song
#: sequence tables moved with their offsets.  2: PAD-2710, the set's manifest names the keys its
#: replaced sounds moved to (``engine.moved_sound_keys``).  3: PAD-2078, the music modes' copies in
#: ``sounds.cfg`` name the sequence tables where they moved to.
IMAGE_REV = 3

Layout = collections.namedtuple(
    "Layout", "moves offsets region region_at region_len md_off size saved gone windows",
    defaults=({},))
"""A planned compaction.  ``moves`` ``[(src, dst, n)]`` copy the kept bytes in order;
``offsets`` ``{record: new body offset}`` for every record; ``region`` ``[(dst, src, n)]``
the windows of the records that came out (``gone``); ``md_off`` where the directory goes,
``size`` the new file's length with it, ``saved`` how much shorter that is.  ``windows``
``{record: [(rel, n)]}`` are the ones the region holds: with it a layout can be handed to a
later compaction of the same file as its *already* (PAD-2685), which cannot read them off a
file whose dropped records lie over the ones that stay."""


class CompactError(RuntimeError):
    """The compaction could not be planned, or its result is not the same card."""


def enabled():
    return os.environ.get(ENV, "1") != "0"


def windows_of(reads, off, size):
    """The windows ``[(rel, n)]`` of a body at *off*, *size* bytes long, that *reads* (a
    sorted sequence of the file offsets the derive read) holds: contiguous runs."""
    lo = bisect.bisect_left(reads, off)
    hi = bisect.bisect_left(reads, off + size)
    out = []
    for o in reads[lo:hi]:
        o = int(o)
        if out and out[-1][0] + out[-1][1] == o - off:
            out[-1][1] += 1
        else:
            out.append([o - off, 1])
    return [tuple(w) for w in out]


def _merge(spans):
    out = []
    for a, b in sorted(spans):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _up(x, phase):
    """The least offset >= *x* with *phase* modulo :data:`ALIGN`."""
    return x + ((phase - x) % ALIGN)


def plan_layout(file_size, md_off, tail_len, records, dead, windows, pinned=(), cut=None,
                already=None):
    """The :class:`Layout` that drops the bodies of *dead* records.

    *records* ``{record: (body offset, body bytes)}`` is every record of the directory at
    *md_off* (*tail_len* bytes on disk) of a file *file_size* long; *windows* ``{record:
    [(rel, n)]}`` the bytes the derive reads of each dead one.  A dead record with no window
    or a body too short to gain anything is kept whole.  A kept range holding one of the
    *pinned* offsets (the play tables' descriptors) moves by a multiple of
    :data:`DESC_ALIGN`.  PAD-1890: *cut*, when given, is where a fragment table moved to the
    file's end starts (:func:`moved_table`): it and all after it are left out, to go back on
    after the new end (:func:`moved_table_writes`).  PAD-2685: *already* is the
    :class:`Layout` an earlier compaction of this same build made: the records it took out
    have only their windows, in its region, which this one's region takes over."""
    pinned = sorted(int(o) for o in pinned)

    def holds(a, b):
        i = bisect.bisect_left(pinned, a)
        return i < len(pinned) and pinned[i] < b

    gone = {}
    for r in sorted(dead):
        off, size = records[r]
        if not windows.get(r) or size <= 4 * MARGIN:
            continue
        gone[r] = (off, size)
    if not gone:
        raise CompactError("no record's body can come out")
    came_out = dict(gone)
    if already is not None:
        windows = {**windows, **already.windows}
        gone.update((r, records[r]) for r in already.windows)
    drops = _merge([(off + MARGIN, off + size - MARGIN) for off, size in came_out.values()]
                   + [(md_off, md_off + tail_len)]
                   + ([(int(cut), file_size)] if cut is not None else [])
                   + ([(already.region_at, already.region_at + already.region_len)]
                      if already is not None else []))
    keeps, at = [], 0
    for a, b in drops:
        if a > at:
            keeps.append((at, a))
        at = max(at, b)
    if at < file_size:
        keeps.append((at, file_size))
    # each dead record's body offset P: its windows in the region, P >= 0, and its body
    # inside the file (as every record of a stock card is)
    first = {r: min(rel for rel, _n in windows[r]) for r in gone}
    need_at = max(first.values())
    moves, cursor, region_at = [], 0, None
    for a, b in keeps:
        if region_at is None and cursor >= need_at:
            region_at = _up(cursor, 0)
            cursor = region_at          # the region's length is added once it is placed
            break_at = len(moves)
        dst = (cursor + ((a - cursor) % DESC_ALIGN) if holds(a, b)
               else _up(cursor, a % ALIGN))
        moves.append((a, dst, b - a))
        cursor = dst + (b - a)
    if region_at is None:
        region_at = _up(max(cursor, need_at), 0)
        break_at = len(moves)
    # place the windows: the widest record first, each as near the region's start as its
    # phase and the windows already placed allow
    placed, offsets, region = [], {}, []
    starts = []

    def past(a, b):
        """How far *a* has to move to clear a placed window in the way of [a, b): 0, free."""
        i = bisect.bisect_right(starts, a)
        if i and placed[i - 1][1] + WINDOW_GAP > a:
            return placed[i - 1][1] + WINDOW_GAP - a
        if i < len(placed) and placed[i][0] < b + WINDOW_GAP:
            return placed[i][1] + WINDOW_GAP - a
        return 0

    for r in sorted(gone, key=lambda r: -(max(rel + n for rel, n in windows[r]) - first[r])):
        off, _size = gone[r]
        p = _up(region_at - first[r], off % ALIGN)
        # (every offset short of clearing the window in the way runs into it too, so this
        # finds the offset a search in steps of ALIGN does, with hundreds of records fast)
        while True:
            step = max(past(p + rel, p + rel + n) for rel, n in windows[r])
            if not step:
                break
            p += -(-step // ALIGN) * ALIGN
        offsets[r] = p
        for rel, n in windows[r]:
            i = bisect.bisect_left(starts, p + rel)
            starts.insert(i, p + rel)
            placed.insert(i, (p + rel, p + rel + n))
            region.append((p + rel, off + rel, n))
    region_len = max(b for _a, b in placed) - region_at
    shift = -(-region_len // DESC_ALIGN) * DESC_ALIGN
    moves = moves[:break_at] + [(a, d + shift, n) for a, d, n in moves[break_at:]]
    data_end = max([d + n for _a, d, n in moves] + [region_at + region_len])

    srcs = [a for a, _d, _n in moves]

    def new_of(off):
        i = bisect.bisect_right(srcs, off) - 1
        if i < 0:
            return None
        a, d, n = moves[i]
        return d + (off - a) if off < a + n else None

    for r, (off, _size) in records.items():
        if r in offsets:
            continue
        o = new_of(off)
        if o is None:
            raise CompactError("record %d's body (offset %d) is in no kept range" % (r, off))
        offsets[r] = o
    body_end = max(offsets[r] + records[r][1] for r in records)
    md = _up(max(data_end, body_end - tail_len), 0)
    size = md + tail_len
    return Layout(moves, offsets, sorted(region), region_at, region_len, md, size,
                  file_size - size, frozenset(gone), {r: list(windows[r]) for r in gone})


def moved_table(path, head):
    """PAD-1890: ``(offset, table bytes, home)`` of a fragment table a build moved to
    ``image.bin``'s end (:func:`.spike2.soundbank.fragment_table_move`, a card with more
    sound banks than its header names beside the table), or ``None`` for one in its place.
    It lies after the directory, so a compaction that kept it there would write its slots
    back at the old end and give the file its old length again (and the trailer a later
    build finds it by would no longer end the file)."""
    import struct
    from .spike2 import soundbank as SB
    if not SB.table_moved(head):
        return None
    at = struct.unpack_from("<I", head, SB.HDR_FRAG_TABLE)[0]
    data = struct.unpack_from("<I", head, SB.HDR_DATA)[0]
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(at)
        blob = f.read(max(0, size - at))
    if len(blob) < 12 or blob[-12:-8] != SB.MOVED_TABLE_MAGIC:
        raise CompactError("image.bin's fragment table (offset %d) is past its data block "
                           "and not where this app moves it" % at)
    home, _before = struct.unpack("<II", blob[-8:])
    if home >= data or len(blob) - 12 != data - home:
        raise CompactError("image.bin's moved fragment table (offset %d) does not fit its "
                           "home" % at)
    return at, blob[:-12], home


def moved_table_writes(layout, moved, slot_writes_at):
    """PAD-1890: ``(writes, layout)``: the moved fragment table *moved* (:func:`moved_table`)
    put back after *layout*'s end, its slots as *slot_writes_at* (:func:`slot_writes`'
    ``{offset in the old file: word}``) name the descriptors, ``hdr[0x28]`` pointing at it,
    and its trailer naming the compacted file without it as the size a later build cuts the
    file back to; *layout* with the size and saving that count it."""
    import struct
    from .spike2 import soundbank as SB
    old_at, table, home = moved
    table = bytearray(table)
    for off, word in slot_writes_at.items():
        rel = off - old_at
        if not 0 <= rel <= len(table) - len(word):
            raise CompactError("a fragment slot write (offset %d) is outside the moved "
                               "table" % off)
        table[rel:rel + len(word)] = word
    base = layout.size
    at = -(-base // SB.MOVED_TABLE_ALIGN) * SB.MOVED_TABLE_ALIGN
    blob = (bytes(at - base) + bytes(table) + SB.MOVED_TABLE_MAGIC
            + struct.pack("<II", home, base))
    size = base + len(blob)
    return ({base: blob, SB.HDR_FRAG_TABLE: struct.pack("<I", at)},
            layout._replace(size=size, saved=layout.size + layout.saved - size))


def translate(layout, off):
    """Where a kept byte at *off* of the old file is in the new one (``None``: dropped)."""
    for a, d, n in layout.moves:
        if a <= off < a + n:
            return d + (off - a)
    return None


def write_layout(src_path, dst_path, layout, tail_writes, chunk=8 << 20):
    """Write the compacted file: the kept bytes, the region's windows, the directory
    (*tail_writes* ``{offset: bytes}``, :func:`.spike2.masterdir.write_directory`'s).

    PAD-2595: the length is set last.  Set first, Windows took 2.1 s over the 1.7 GB of a
    Godzilla card where writing it straight on takes 0.6 s."""
    with open(src_path, "rb") as fi, open(dst_path, "wb") as fo:
        for a, d, n in layout.moves:
            fi.seek(a)
            fo.seek(d)
            left = n
            while left:
                b = fi.read(min(chunk, left))
                if not b:
                    raise CompactError("%s ended at %d, before %d" % (src_path, fi.tell(), a + n))
                fo.write(b)
                left -= len(b)
        for d, a, n in layout.region:
            fi.seek(a)
            fo.seek(d)
            fo.write(fi.read(n))
        for off, data in sorted(tail_writes.items()):
            fo.seek(off)
            fo.write(data)
        fo.truncate(layout.size)


#: What may differ between a record's derived row before and after: where its body is.
MOVES = ("body_off", "_rawobj")


def rows_differ(before, after, layout):
    """``[(record, field, before, after)]`` where a derive of the compacted file is not the
    input's: every row's every field, its body offset aside (which must be the layout's)."""
    bad = []
    b = {int(r["idx"]): r for r in before}
    a = {int(r["idx"]): r for r in after}
    if set(a) != set(b):
        return [(None, "records", len(b), len(a))]
    for i, r in sorted(b.items()):
        q = a[i]
        for k in set(r) | set(q):
            if k in MOVES:
                continue
            if r.get(k) != q.get(k):
                bad.append((i, k, r.get(k), q.get(k)))
        if q.get("body_off") != layout.offsets.get(i):
            bad.append((i, "body_off", layout.offsets.get(i), q.get("body_off")))
        ob, oa = bytes(r.get("_rawobj") or b""), bytes(q.get("_rawobj") or b"")
        if ob[4:] != oa[4:]:
            bad.append((i, "_rawobj", ob.hex(), oa.hex()))
    return bad


def _side_workers():
    """How many threads work beside the caller's: one emulator each, as many as memory has
    room for (one still runs every job, in turn)."""
    from .spike2.parallel import emulator_commit, emulators_that_fit
    return max(1, emulators_that_fit(emulator_commit(), 4) - 1)


def compact(fw_path, src_path, dst_path, dead, log, firmware_for=None, samples=8,
            written=None, known=None, already=None, rows_out=None):
    """Compact *src_path* (a finished ``image.bin``) into *dst_path* without the bodies of
    the *dead* records, and check it.  Returns ``(layout, firmware)``.

    *dead* is a set of record numbers, or of container keys (8 bytes): the records the
    derive registers under them.

    *fw_path* is the program the input is played with (the blip-free cave's, when there is
    one: its derive is the machine's).  *firmware_for(layout)*, when given, returns the
    program the output is played with (a cave rebuilt for the new offsets); the check derives
    the output under it.  Raises :class:`CompactError` when the result is not the same card:
    a record whose parameters moved, or a sound that decodes differently.

    *written(dst_path)*, when given, is called once the output's bytes are final, beside the
    checks (the build's checksums of it).

    PAD-2595: what does not wait for something else runs side by side, each on an emulator
    of its own.  *known* ``(rows, reads)``, when given, is what the build already knows of
    the input: its rows (:func:`known_rows`) and the file offsets the derive reads.  The
    output is then laid out and written from it while the input is derived, and kept only
    when that derive says the same of every body and every check holds; otherwise all of it
    is done again from the input's own derive.  Every check is made either way.

    PAD-2685: *already* is the :class:`Layout` this build's earlier compaction of the same
    file made (:func:`plan_layout`), and *rows_out* a list to put the output's derived rows
    in."""
    from concurrent.futures import ThreadPoolExecutor

    from .spike2 import masterdir as MD

    with open(src_path, "rb") as f:
        head = f.read(0x100)
    count = MD.header_geometry(head)[1]
    tries = [None]
    if known and known[1] is not None and set(known[0]) == set(range(count)):
        tries.insert(0, known)
    for k in tries:
        try:
            with ThreadPoolExecutor(_side_workers(), thread_name_prefix="compact") as pool:
                # (leaving the block waits for what is still running, so no file is left
                # open)
                return _compact(fw_path, src_path, dst_path, dead, log, firmware_for,
                                samples, written, pool, head, k, already, rows_out)
        except Exception as e:                                  # noqa: BLE001
            if k is None:
                raise
            log("image.bin is laid out again from the game's own derive of it (%s)." % e,
                "info")


def known_rows(params):
    """``{record: row}`` of a grown bank from the build's collapsed *params*
    (:func:`.spike2.emulator.collapse_shadowed`): a grown sound's row is its appended
    record's, and the record it retired has the stock key and length."""
    out = {}
    for r in params:
        i = int(r["idx"])
        if r.get("shadows") is None:
            out[i] = r
            continue
        out[int(r["shadows"])] = r
        out[i] = dict(r, findkey=r.get("stock_findkey"), length=r.get("stock_length") or 0)
    return out


def _sorted_offsets(reads):
    import numpy as np
    if not isinstance(reads, np.ndarray):
        reads = np.fromiter(reads, dtype=np.int64, count=len(reads))
    return np.sort(reads)


def _bodies(by, d, dead, md_off, file_size, already=()):
    """``(records, dead)``: ``{record: (body offset, body bytes)}`` of directory *d* with the
    derive's rows *by*, and the numbers of the *dead* records whose body is their own.  The records of *already*
    have no body any more (PAD-2685): they lie over the others, and are none of them."""
    from .spike2.emulator import frame_bytes
    if any(isinstance(k, bytes) for k in dead):
        dead = {i for i, r in by.items() if bytes(r.get("findkey") or b"") in dead}
    ends = sorted(int(d.body_off(i)) for i in range(d.count) if i not in already) + [md_off]
    records = {}
    for i in range(d.count):
        off = int(d.body_off(i))
        size = frame_bytes(by[i]) * int(by[i]["length"])
        nxt = ends[bisect.bisect_right(ends, off)] if off < ends[-1] else file_size
        if off < md_off and i not in already:
            size = min(size, nxt - off)
        records[i] = (off, size)
    spans = sorted(v for i, v in records.items() if i not in already)
    for (a, n), (b, _m) in zip(spans, spans[1:]):
        if a + n > b and (a, n) != (b, _m):
            raise CompactError(
                "two records' bodies overlap (offsets %d and %d): this image.bin "
                "was laid out by an earlier build" % (a, b))
    # (a body another record shares stays: PAD-880 drops only a body of its own)
    # (and two that overlap are the same span: the check above)
    holders = collections.Counter(spans)
    dead = {r for r in dead if r in records and r not in already
            and (holders[records[r]] == 1 or not records[r][1])}
    return records, dead


def _picked(by, records, dead, gone, samples):
    """The sounds that stay, decoded before and after: the shortest few and the first after
    the first body that comes out."""
    first_gone = min(records[r][0] for r in dead)
    live = sorted((i for i in records if i not in gone and int(by[i]["length"]) > 4000),
                  key=lambda i: records[i][0])
    pick = [i for i in live if records[i][0] > first_gone][:samples // 2]
    return pick + sorted(live, key=lambda i: by[i]["length"])[:samples - len(pick)]


def _compact(fw_path, src_path, dst_path, dead, log, firmware_for, samples, written, pool,
             head, known, already=None, rows_out=None):
    """One try of :func:`compact`.  (A job of *pool* waits only for jobs handed in before
    it, so one worker is enough.)"""
    import numpy as np

    from . import engine as E
    from .spike2 import masterdir as MD
    from .spike2.emulator import Spike2Emu

    md_off, count = MD.header_geometry(head)
    file_size = os.path.getsize(src_path)
    gone_before = frozenset(already.windows) if already is not None else frozenset()
    opened = []             # every emulator that outlives its job

    def booted():
        emu = Spike2Emu(fw_path, src_path)
        opened.append(emu)
        emu.boot()
        return emu

    def directory():
        emu = booted()
        return (emu, MD.read_directory(src_path, emu)) + tuple(
            fragment_slots(src_path, head, emu))

    def derived():
        """The input's own rows, and what their derive read when nothing else says."""
        emu = booted()
        reads = hh = None
        if known is None:
            reads, hh = E._install_consumed_hook(emu)
        rows = emu.derive_params()
        if hh is not None:
            emu.mu.hook_del(hh)
        return emu, rows, reads

    def decoded(pick):
        emu, rows, _reads = deriving.result()
        by = {int(r["idx"]): r for r in rows}
        return {i: emu.decode(by[i], max_secs=1.0) for i in pick}

    opening = pool.submit(directory)
    names = pool.submit(song_sequences, fw_path, src_path, md_off)
    deriving = pool.submit(derived)
    before_names = pool.submit(resolve_all, fw_path, src_path)
    decoding = None

    def input_bodies():
        """``(rows by number, records, dead)`` as the input's own derive has them."""
        by = {int(r["idx"]): r for r in deriving.result()[1]}
        if len(by) != d.count or set(by) != set(range(d.count)):
            raise CompactError("the derive gave %d rows for %d records" % (len(by), d.count))
        for i in range(d.count):
            if int(d.body_off(i)) != int(by[i]["body_off"]):
                raise CompactError("record %d: the directory says %d, the derive %d"
                                   % (i, d.body_off(i), by[i]["body_off"]))
        return (by,) + _bodies(by, d, dead, md_off, file_size, gone_before)

    try:
        keys, d, slots, vf2 = opening.result()
        if known is None:
            by, records, gone = input_bodies()
            reads = deriving.result()[2]
        else:
            by, reads = known
            records, gone = _bodies(by, d, dead, md_off, file_size, gone_before)
        if not gone:
            raise CompactError("every body that could come out shares its bytes")
        reads = _sorted_offsets(reads)
        windows = {r: windows_of(reads, *records[r]) for r in gone}
        # PAD-1890: a fragment table moved past the directory goes back on after the
        # new end, not where the old end was
        moved = moved_table(src_path, head)
        layout = plan_layout(file_size, md_off, MD.tail_len(count), records, gone,
                             windows, pinned=set(slots.values()),
                             cut=moved[0] if moved else None, already=already)
        pick = _picked(by, records, gone, layout.gone, samples)
        recs = bytearray(d.records)
        for i, off in layout.offsets.items():
            recs[i * MD.RECORD_SIZE:(i + 1) * MD.RECORD_SIZE] = MD.set_geometry(
                d.record(i), body_off=off)
        d2 = d.with_records(bytes(recs), d.count)
        d2.md_off = layout.md_off
        tail = MD.write_directory(d2, keys)
        if moved:
            table_writes, layout = moved_table_writes(
                layout, moved, slot_writes(head, slots, vf2, layout))
            tail.update(table_writes)
        else:
            tail.update(slot_writes(head, slots, vf2, layout))
        with open(src_path, "rb") as f:
            fields, tables = names.result()
            tail.update(sequence_writes(layout, fields, tables, lambda o, n: _read(f, o, n)))
        decoding = pool.submit(decoded, pick)
        write_layout(src_path, dst_path, layout, tail)
        summing = pool.submit(written, dst_path) if written is not None else None
        fw_out = firmware_for(layout) if firmware_for is not None else fw_path
        after_names = pool.submit(resolve_all, fw_out, dst_path)
        emu = Spike2Emu(fw_out, dst_path)
        opened.append(emu)
        emu.boot()
        rows2 = emu.derive_params()
        if known is not None:
            by, records1, gone1 = input_bodies()
            if records1 != records or gone1 != gone or _picked(
                    by, records, gone, layout.gone, samples) != pick:
                raise CompactError("the derive has other bodies than the build kept")
        rows = deriving.result()[1]
        bad = rows_differ(rows, rows2, layout)
        if bad:
            raise CompactError(
                "%d record field(s) derive differently from the compacted image.bin "
                "(first: record %s %s %r -> %r)" % ((len(bad),) + tuple(bad[0])))
        by2 = {int(r["idx"]): r for r in rows2}
        for i, got in decoding.result().items():
            now = emu.decode(by2[i], max_secs=1.0)
            same = (got is None and now is None) or (
                got is not None and now is not None
                and np.array_equal(got[0], now[0]) and np.array_equal(got[1], now[1]))
            if not same:
                raise CompactError("idx %d decodes differently from the compacted image.bin"
                                   % i)
        n = check_descriptors(src_path, layout, before_names.result(), after_names.result(),
                              fields)
        if summing is not None:
            summing.result()
    finally:
        # (a job that boots an emulator after this would leave it open: wait for them)
        for job in (opening, deriving, decoding):
            if job is not None and not job.cancel():
                job.exception()
        for emu in opened:
            emu.close()
    seqs = check_sequences(src_path, dst_path, layout, fields, tables, fw_out)
    if rows_out is not None:
        rows_out[:] = rows2
    log("image.bin without the bodies nothing plays: %d record(s) checked by a full derive, "
        "%d sound(s) decoded the same, %d sound id(s) resolved to the same descriptor and "
        "%d song sequence table(s) found where they moved."
        % (len(rows2), len(pick), n, seqs), "info")
    return layout, fw_out


def fragment_slots(path, head, emu):
    """``({slot: descriptor offset}, vf2)``: what every slot of ``image.bin``'s fragment
    table (``hdr[0x28]``, ``hdr[0x5c]`` fragments of :func:`.spike2.soundbank.fragment_stride`
    slots, each an offset whitened with four vf2 bytes at
    :func:`~.spike2.soundbank.slot_vf2_offset`) names, read with *emu*'s keystream.  The
    descriptors sit at the end of the bodies, just before the directory, and the game finds
    them only through these slots: moved without them, no sound id resolves and the game
    plays none of image.bin's sounds (PAD-880's first rig run)."""
    import struct
    from .spike2 import soundbank as SB
    table = struct.unpack_from("<I", head, SB.HDR_FRAG_TABLE)[0]
    nfrag = struct.unpack_from("<I", head, SB.HDR_FRAGMENTS)[0]
    stride = SB.fragment_stride(head)
    vf2 = bytes(emu.mu.mem_read(emu.VF2_VA, SB.VF2_WINDOW + 0x100))
    size = os.path.getsize(path)
    out = {}
    with open(path, "rb") as f:
        f.seek(table)
        raw = f.read(nfrag * stride * SB.FRAG_SLOT)
    for slot in range(len(raw) // SB.FRAG_SLOT):
        word = struct.unpack_from("<I", raw, slot * SB.FRAG_SLOT)[0]
        off = word ^ struct.unpack_from("<I", vf2, SB.slot_vf2_offset(slot))[0]
        if 0 < off < size:
            out[slot] = off
    return out, vf2


def slot_writes(head, slots, vf2, layout):
    """``{file offset: bytes}``: the fragment slots naming a descriptor *layout* moved, each
    naming it where it lands (a move of a multiple of :data:`DESC_ALIGN`, so the descriptor
    stays whitened right)."""
    import struct
    from .spike2 import soundbank as SB
    table = struct.unpack_from("<I", head, SB.HDR_FRAG_TABLE)[0]
    out = {}
    for slot, off in slots.items():
        new = translate(layout, off)
        if new is None:
            raise CompactError("fragment slot %d's descriptor (offset %d) would be dropped"
                               % (slot, off))
        if (new - off) % DESC_ALIGN:
            raise CompactError("fragment slot %d's descriptor moves by %d, not a multiple of "
                               "%#x" % (slot, new - off, DESC_ALIGN))
        if new != off:
            word = new ^ struct.unpack_from("<I", vf2, SB.slot_vf2_offset(slot))[0]
            out[table + slot * SB.FRAG_SLOT] = struct.pack("<I", word & 0xFFFFFFFF)
    return out


def script_ops(desc):
    """``[(position, op)]`` - descriptor *desc*'s script (:data:`OP_LEN`) through its end op
    (0x00), a byte that is no op, or the end of *desc*."""
    p, out = OPS_AT, []
    while p < len(desc):
        op = desc[p]
        if op >= len(OP_LEN) or p + OP_LEN[op] > len(desc):
            break
        out.append((p, op))
        if op == 0:
            break
        p += OP_LEN[op]
    return out


def sequence_fields(descs):
    """PAD-938: ``{file offset: table offset}`` - every sequence op (:data:`OP_SEQ`) of the
    descriptors *descs* ``{descriptor offset: de-whitened bytes}``: where its 8-byte offset
    field is in the file, and the table it names."""
    import struct
    out = {}
    for off, desc in descs.items():
        for p, op in script_ops(desc):
            if op == OP_SEQ:
                out[off + p + 2] = struct.unpack_from("<Q", desc, p + 2)[0]
    return out


def sequence_tables(read, fields, end):
    """PAD-938: ``{table offset: [track offset, ...]}`` for the tables *fields* names, read
    with *read(offset, n)*; every one of them must lie before *end* (the directory)."""
    import struct
    out = {}
    for table in sorted(set(fields.values())):
        head = read(table, 1) if 0 < table < end else b""
        if not head or not head[0] or table + 8 * (head[0] + 1) > end:
            raise CompactError("a song's sequence table (offset %d) does not read" % table)
        raw = read(table, 8 * (head[0] + 1))
        tracks = [struct.unpack_from("<Q", raw, 8 * (k + 1))[0] for k in range(head[0])]
        if not all(0 < t < end for t in tracks):
            raise CompactError("a song's sequence table (offset %d) names a track outside "
                               "image.bin" % table)
        out[table] = tracks
    return out


def sequence_writes(layout, fields, tables, read):
    """PAD-938: ``{file offset: bytes}`` that keep every sequence table *layout* moves named
    where it lands: each descriptor's offset field (whitened: the bytes on the card XORed
    with the old offset and the new one, the descriptor's keystream being the same where it
    moved) and each table's track offsets (plain).  A table and its tracks must move
    together, so the bytes between them stay as they were."""
    import struct
    new = {}
    for table, tracks in tables.items():
        moved = {at: translate(layout, at) for at in [table, table + 8 * len(tracks)] + tracks}
        if None in moved.values() or len({b - a for a, b in moved.items()}) != 1:
            raise CompactError("a song's sequence table (offset %d) and its tracks do not "
                               "move together" % table)
        new[table] = moved[table]
    out = {}
    for at, table in fields.items():
        dst = translate(layout, at)
        if dst is None:
            raise CompactError("a song's descriptor (offset %d) would be dropped" % at)
        if (dst - at) % DESC_ALIGN:
            raise CompactError("a song's descriptor (offset %d) moves by %d, not a multiple "
                               "of %#x" % (at, dst - at, DESC_ALIGN))
        if new[table] != table:
            disk = read(at, 8)
            out[dst] = bytes(a ^ b ^ c for a, b, c in zip(
                disk, struct.pack("<Q", table), struct.pack("<Q", new[table])))
    for table, tracks in tables.items():
        if new[table] != table:
            out[new[table] + 8] = b"".join(
                struct.pack("<Q", translate(layout, t)) for t in tracks)
    return out


def moved_copy(desc, layout):
    """PAD-2078: a copy of a descriptor kept outside image.bin (``sounds.cfg``'s, which the
    runtime hands the game) with the sequence table it names (:data:`OP_SEQ`) named where
    *layout* put it.  A copy left as it was sent the game to other bytes: Led Zeppelin crashed
    at the first song a music mode played."""
    import struct
    d = bytearray(desc)
    for p, op in script_ops(desc):
        if op == OP_SEQ:
            at = struct.unpack_from("<Q", desc, p + 2)[0]
            new = translate(layout, at)
            if new is None:
                raise CompactError("a song's sequence table (offset %d) would be dropped" % at)
            struct.pack_into("<Q", d, p + 2, new)
    return bytes(d)


def moved_sounds_cfg(text, layout):
    """PAD-2078: ``sounds.cfg``'s *text* with every ``sound`` line's descriptor
    :func:`moved_copy`'d.  No other line holds a script."""
    out = []
    for line in text.split("\n"):
        f = line.split("\t")
        if f[0] == "sound" and len(f) > 3:
            f[3] = moved_copy(bytes.fromhex(f[3]), layout).hex()
            line = "\t".join(f)
        out.append(line)
    return "\n".join(out)


def without_sequence(desc):
    """PAD-2078: *desc* with its sequence ops (:data:`OP_SEQ`) taken out, as long as it was
    (zeros after the end).  A descriptor in a sound bank has its table looked up in that bank,
    where there is none: the table is image.bin's."""
    ops = script_ops(desc)
    if not any(op == OP_SEQ for _p, op in ops):
        return bytes(desc)
    out, at = bytearray(desc[:OPS_AT]), OPS_AT
    for p, op in ops:
        at = p + OP_LEN[op]
        if op != OP_SEQ:
            out += desc[p:at]
    out += desc[at:]
    return bytes(out) + bytes(len(desc) - len(out))


def read_descriptors(emu, path, md_off):
    """``{offset: de-whitened bytes}`` - every descriptor the game's resolver finds in *path*
    (*emu*, booted on it), read through to where the next one (or the directory, at
    *md_off*) starts."""
    import struct

    from .spike2 import sfx_names as SN
    res, buf = SN._find_resolver(emu)
    if res is None:
        raise CompactError("the game's descriptor resolver could not be located")
    keys = {}
    with emu.narrow_calls():
        for sid in range(SN.sid_ceiling(path) + 1):
            r = SN.resolve_descriptor(emu, res, buf, sid)
            if r is not None:
                keys[r[0]] = struct.unpack("<I", bytes(emu.mu.mem_read(buf, 4)))[0] - emu.VF2_VA
    order = sorted(keys)
    out = {}
    for off, nxt in zip(order, order[1:] + [md_off]):
        n = max(0, min(DESC_READ, nxt - off))
        body = bytes(emu.mm[off:off + n])
        vf2 = bytes(emu.mu.mem_read(emu.VF2_VA + keys[off], len(body)))
        out[off] = bytes(a ^ b for a, b in zip(body, vf2))
    return out


def _read(f, off, n):
    f.seek(off)
    return f.read(n)


def song_sequences(fw_path, path, md_off):
    """PAD-938: ``(fields, tables)`` of *path* played by *fw_path*: :func:`sequence_fields`
    of every descriptor and :func:`sequence_tables` of what they name."""
    from .spike2.emulator import Spike2Emu
    emu = Spike2Emu(fw_path, path)
    try:
        emu.boot()
        fields = sequence_fields(read_descriptors(emu, path, md_off))
    finally:
        emu.close()
    with open(path, "rb") as f:
        return fields, sequence_tables(lambda o, n: _read(f, o, n), fields, md_off)


def check_sequences(src_path, dst_path, layout, fields, tables, fw_out):
    """PAD-938: the compacted file read back: its descriptors name every sequence table
    where *layout* put it, and each table and its tracks hold the same bytes there (but for
    the track offsets, which name the tracks where they moved).  Returns how many tables."""
    if not fields:
        return 0
    got, moved = song_sequences(fw_out, dst_path, layout.md_off)
    want = {translate(layout, at): translate(layout, t) for at, t in fields.items()}
    if got != want:
        raise CompactError("%d song sequence reference(s) name another place in the compacted "
                           "image.bin" % len(set(got.items()) ^ set(want.items())))
    with open(src_path, "rb") as a, open(dst_path, "rb") as b:
        for table, tracks in tables.items():
            nt = translate(layout, table)
            if moved.get(nt) != [translate(layout, t) for t in tracks]:
                raise CompactError("a song's sequence table (offset %d) names other tracks "
                                   "in the compacted image.bin" % table)
            if _read(a, table, 1) != _read(b, nt, 1):
                raise CompactError("a song's sequence table (offset %d) has another track "
                                   "count in the compacted image.bin" % table)
            for t in tracks:
                n = min(256, table - t) if t < table else 256
                if _read(a, t, n) != _read(b, translate(layout, t), n):
                    raise CompactError("a song's sequence track (offset %d) holds other "
                                       "bytes in the compacted image.bin" % t)
    return len(tables)


def resolve_all(fw, path):
    """``{sound id: (descriptor offset, its bytes de-whitened)}`` of *path*, asked of the
    game's own resolver in the program *fw*."""
    from .spike2 import sfx_names as SN
    from .spike2.emulator import Spike2Emu
    emu = Spike2Emu(fw, path)
    try:
        emu.boot()
        res, out = SN._find_resolver(emu)
        if res is None:
            raise CompactError("the game's descriptor resolver could not be located")
        got = {}
        with emu.narrow_calls():
            for sid in range(SN.sid_ceiling(path)):
                r = SN.resolve_descriptor(emu, res, out, sid)
                if r is not None:
                    got[sid] = (r[0], bytes(r[2]))
        return got
    finally:
        emu.close()


def check_descriptors(src_path, layout, a, b, fields=None):
    """The input's (*a*) and the output's (*b*) sound ids (:func:`resolve_all`): the same
    descriptor bytes, where *layout* put them (but for the sequence offsets *fields*
    ``{file offset: table offset}``, which name the tables where they moved).  Returns how
    many resolved; raises :class:`CompactError` on the first that does not match."""
    import struct

    if set(a) != set(b):
        raise CompactError("%d sound id(s) resolve on one file and not the other"
                           % len(set(a) ^ set(b)))
    with open(src_path, "rb") as f:
        md_off = struct.unpack_from("<I", f.read(0x48), 0x40)[0]
    for sid, (off, desc) in sorted(a.items()):
        noff, ndesc = b[sid]
        # (the resolver's window runs on past the last descriptor into the directory,
        # which is not the same bytes where it moved)
        n = max(0, min(len(desc), md_off - off))
        want = bytearray(desc[:n])
        for at, table in (fields or {}).items():
            # (the window may hold the next descriptor's field, or part of it, de-whitened
            # with this one's keystream: either way its bytes moved by old ^ new)
            old, new = struct.pack("<Q", table), struct.pack("<Q", translate(layout, table))
            for k in range(max(at, off), min(at + 8, off + n)):
                want[k - off] ^= old[k - at] ^ new[k - at]
        if noff != translate(layout, off) or ndesc[:n] != bytes(want):
            raise CompactError("sound id %d resolves to another descriptor on the compacted "
                               "image.bin (offset %d -> %d)" % (sid, off, noff))
    if not a:
        raise CompactError("no sound id resolved")
    return len(a)

