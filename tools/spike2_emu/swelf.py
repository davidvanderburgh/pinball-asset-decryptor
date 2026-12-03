#!/usr/bin/env python3
"""swelf.py <game.elf> [title] - the switch list, READ STRAIGHT OUT OF THE ELF.

    swelf.py /home/david/i52/st_game stranger_things_le

WHY THIS EXISTS ALONGSIDE swtable.py. swtable.py reads the shim's `[sw]` dump
out of a run log, which is the right source when the shim can find the game's
switch table - and on stranger_things_le it cannot, and never could. The shim
hunts by SHAPE: sw_run_len()/sw_entry_ok() walk `base + k*32` and read the node
at +20 and the bit at +18, which is Godzilla Pro's record. stranger_things'
entries are 44 bytes and carry NEITHER field; node and bit live in a separate
device table. So the hunt is looking for a structure this title does not have,
the log never gets a `[sw]` line, switch_list.txt is never written, and the
virtual playfield window sits on "No tables for stranger_things_le yet" for
ever. That is not a timing problem and no amount of waiting fixes it.

It is all static, though. Three tables, all reachable from three .data roots:

    entry(id) = *(ENT) + 44*id      +24 u16 num      +26 u16 device index
    dev(i)    = *(DEV) + 24*i       +12 -> 5-language name cell (English first)
                                    +16 u16 slot     +18 u16 bit
                                    +20 u16 kind     (7 = switch)
    board(s)  = *(BRD) + 16*s       +14 u16 node id  (slot -> node)

HOW THIS WAS VALIDATED, because a table of numbers is easy to produce and hard
to trust. Three independent checks, all of which had to pass before it shipped:

  * David photographed stranger_things' TECH ALERTS screen, which named eight
    switches by NUMBER. All eight come out of this walk with the same number and
    the same name: #7 LEFT SLINGSHOT, #8 RIGHT SLINGSHOT, #9 LEFT FLIPPER
    BUTTON, #10 RIGHT FLIPPER BUTTON, #11 LEFT FLIPPER EOS, #12 RIGHT FLIPPER
    EOS, #15 TROUGH 6, #22 SHOOTER LANE - and all eight land on node 8.
  * An earlier pass established independently that ids 17..24 are DIP 1..DIP 8
    at NODE 0, BITS 0..7 and that id 25 is SERVICE SELECT at node 0 bit 8. This
    walk reproduces exactly that, through the slot->node indirection rather than
    by assuming it.
  * The entry table's length is not guessed. `ENT + 44*100 == DEV` exactly, so
    there are precisely 100 entries with id 0 a dummy. The count word the game
    itself uses lives in .bss and cannot be read statically at all.

ADDRESSES ARE PER-TITLE and there is no search here, so a title that is not in
ROOTS gets nothing rather than a plausible-looking table built from another
title's pointers. Everything below also self-checks - the slot must resolve to a
node, the kind must say switch, the name must decode - and rows() returns [] the
moment the shape disagrees. Producing an empty file is recoverable; producing a
wrong one sends the next reader somewhere that does not exist.

★ 2026-08-19, aerosmith_le/avengers_infinity_le: SAME THREE STRUCTS, but ENT
has no root of its own on these titles - exhaustively checked, zero literal
references anywhere in the binary to any address that looks like the entry
table's start, unlike DEV/BRD, which both have one (found the same way: the
whole .data segment cross-referenced for a literal pointer to the candidate
array's own address - the identical trick that finds a device's NAME from a
pointer, run one level up, on the array instead of a string). The table is
still there, still runs right up to DEV, just reached only via
`dev - stride*count` arithmetic in the compiled code rather than through a
second global. `_ent_by_walkback()` derives it by walking backward from the
(already-dereferenced) DEV address; pass `None` as a title's entry-root in
ROOTS to use it. Validated against GROUND TRUTH, not just self-consistency:
avengers_infinity_le's derived table reproduces the real, standard Stern
switch numbers at their real ids - DIP 1..8 at num=1..8, SERVICE SELECT/PLUS/
MINUS/BACK at 9-12, COIN DOOR INTERLOCK at 25, LOCKDOWN BUTTON at 70, START
BUTTON at 73, TILT PENDULUM at 81 - the exact numbering scheme real Stern
manuals use across machines. No coincidental byte pattern reproduces a whole
manual's numbering by accident.

★ Same session, widened to 9 titles total (batman, foo_fighters_le,
guardians_le, iron_maiden_le, jurassic_park_le, mando_le, rush_le added
alongside the two above) by turning the method above into a repeatable
pipeline: derive the title's valid node set from `nbdir.py` (also static,
also no run), then DEV/BRD/ENT as above. Every one of the nine reproduces
the same real Stern numbering on LEFT/RIGHT FLIPPER BUTTON, TROUGH 1..6,
LEFT/RIGHT SLINGSHOT. Surveyed but NOT solved this pass - the device-name
table itself was found (same keyword fingerprint), but no literal reference
to its own address exists anywhere in the binary, so it could not be
trusted the way DEV/BRD are elsewhere: james_bond_le, king_kong_le,
led_zeppelin_le, metallica_spike, munsters_le, sword_of_rage_le, turtles_le,
uncanny_xmen_le, venom_le. Full detail and the discovery scripts' shape are
in the old task queue under item 57.
"""
import os
import collections
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# title -> (entry-array root, device-table root, board-table root).
# entry-array root is None where the title has no independent pointer to it -
# see _ent_by_walkback(). dev/board roots below are POINTER SLOTS (each has
# TWO in the binary that hold the same value; either works, one was picked),
# found by cross-referencing the whole .data segment for a literal reference
# to the array address itself - the same trick that finds a switch/LED name
# by its address, run one level up. Method and verification: item 57,
# 2026-08-18/19 (the old task queue).
ROOTS = {
    "stranger_things_le": (0x724608, 0x7260b8, 0x725aac),
    "aerosmith_le": (None, 0x599f0c, 0x599eb8),
    "avengers_infinity_le": (None, 0x5fcc1c, 0x5fcbc8),
    "batman": (None, 0x6d8780, 0x6d8714),
    "foo_fighters_le": (None, 0x5be464, 0x5be410),
    "guardians_le": (None, 0x569e30, 0x569ddc),
    "iron_maiden_le": (None, 0x530c88, 0x530c34),
    "jurassic_park_le": (None, 0x62d248, 0x62d1f4),
    "mando_le": (None, 0x6591c4, 0x659170),
    "rush_le": (None, 0x5a1880, 0x5a182c),
}

# title -> (dev array address, brd array address). BOTH are the array's OWN
# address, not a pointer-slot to dereference (unlike ROOTS above) - neither
# has ever been found with a literal reference on these two titles, so there
# is no root variable to point at; the array address itself is trusted the
# same way ENT's walkback result is, by matching real Stern names at
# plausible slots rather than by a GOT-style reference.
#
# ★ 2026-08-19, sword_of_rage_le/munsters_le: these two fail the RUNTIME's
# own switch hunt too (`[swfind] no switch table yet ... (node,bit) not
# distinct`) - the exact failure class item 52 built this whole file for -
# so they are not a "different generation" the way the 48-byte-stride
# titles above turned out to be irrelevant noise; they need this file's
# fallback for real. Their DEV record is NOT the ROOTS-shape struct: the
# name pointer sits at the record's OWN start (+0), not +12, so `slot`/
# `bit`/`kind` land at +4/+6/+8 instead of +16/+18/+20. Found by scanning a
# wide offset window for a field that stayed small and repeated in blocks
# across many records (the tell that gave away the ORIGINAL struct's kind
# field too) - see `sor_decode.py`/`stride48_probe.py` in the item 57
# writeup for the discovery. Validated against real Stern names AND real
# Stern numbering has NOT been possible: no ENT-equivalent table exists for
# either title (walkback finds only garbage immediately before DEV; an
# exhaustive independent stride/shape search across `.data` found several
# candidate runs, none of which decode to real switch names through the
# confirmed DEV array). `swtable.py`'s own `read()` never uses `num` for
# anything (`for sid, _num, node, bit, name in rows` - the leading
# underscore is Python's "deliberately unused" convention), so ROWS_NONUM
# below serves the switches with a **placeholder num** rather than either a
# guessed one (this file's own rule: a wrong number is worse than an
# honestly missing one) or blocking on a table that plainly is not there.
#
# TRAP that cost real time finding this: the array's start is NOT always
# `min(hits)`. sword_of_rage_le's hit-address scan turns up two ISOLATED
# matches (1144 and 1560 bytes apart from each other and from the real run)
# before the true, densely-packed 24-byte-stride array begins - almost
# certainly one or two devices allocated separately from the main table.
# Blindly taking the minimum decoded record 0 plausibly ("FLAIL MOTOR OPTO
# 2") and then garbage from record 1 on, because record 1 under that wrong
# anchor was 1144 bytes into unrelated memory, not the array's real second
# entry. The tell was in data already on hand: stride_diag.py's own delta
# histogram for this title reported "delta=24 count=270, delta=1144
# count=1, delta=1560 count=1" - the two outlier deltas ARE the two
# isolated hits, and they should have been read as "skip past these," not
# shrugged off as noise. The fix: anchor on the first hit that begins an
# actually-dense run of 24-byte-stride neighbours, not the lowest address.
#
# ★ 2026-08-19, munsters_le: shares this title's exact DEV struct (same
# offsets, decodes just as cleanly), but its BRD table needed a DIFFERENT
# search - the bijective bare-address scan that found sword_of_rage_le's
# turned up nothing trustworthy here; the same scan restricted to addresses
# that have at least one literal reference elsewhere in `.data` (a much
# smaller, much cleaner universe - 6,858 candidates instead of every
# 4-byte-aligned offset in the segment) found exactly ONE with distinct
# valid nodes across slots 2-7, at a genuine TWO-reference root
# (0x5512e4 - the same "usually exactly 2" pattern every other confirmed
# root in this file has). One slot (5, the busiest by far - 92 of the
# title's DEV records - almost certainly the main lower-playfield board)
# read as 1032 instead of a plausible node, which is exactly 0x0408: a
# valid node (8, unused by any other slot) in the LOW byte with an
# unrelated nonzero flag byte sitting above it - a byte-width mismatch,
# not a wrong address. Confirmed by masking every slot's read to `& 0xFF`
# (harmless for the other 15 slots, whose values were already under 256)
# and rebuilding the full table: 103/103 rows named, all 18 ground-truth
# keyword rows (LEFT/RIGHT FLIPPER BUTTON, LEFT/RIGHT SLINGSHOT, TROUGH
# 1-6) land on node 8 - the slot the raw u16 read alone could not resolve.
ROOTS_NONUM = {
    "sword_of_rage_le": (0x5de4f4, 0x5db848),
    "munsters_le": (0x553f50, 0x5512e4),
}

NONUM_DEV_STRIDE = 24
NONUM_BOARD_STRIDE = 16
NUM_PLACEHOLDER = 0   # not a real Stern number - see ROOTS_NONUM's docstring

ENTRY_STRIDE = 44
DEV_STRIDE = 24
BOARD_STRIDE = 16
KIND_SWITCH = 7


class Elf:
    """Just enough ELF to turn a virtual address into a file offset.

    A single constant bias does NOT work here: this image has two PT_LOADs with
    different biases (0x8000 for the text segment, 0x10000 for the data one) and
    every pointer this walk follows lands in the second.
    """

    def __init__(self, path):
        self.d = open(path, "rb").read()
        d = self.d
        phoff = struct.unpack_from("<I", d, 0x1c)[0]
        phentsize = struct.unpack_from("<H", d, 0x2a)[0]
        phnum = struct.unpack_from("<H", d, 0x2c)[0]
        self.segs = []
        for i in range(phnum):
            o = phoff + i * phentsize
            typ, off, va, _pa, filesz = struct.unpack_from("<IIIII", d, o)
            if typ == 1 and filesz:
                self.segs.append((va, off, filesz))

    def off(self, va):
        for base, off, size in self.segs:
            if base <= va < base + size:
                return off + (va - base)
        return None

    def u32(self, va):
        o = self.off(va)
        return struct.unpack_from("<I", self.d, o)[0] if o is not None else None

    def u16(self, va):
        o = self.off(va)
        return struct.unpack_from("<H", self.d, o)[0] if o is not None else None

    def cstr(self, va, cap=80):
        o = self.off(va)
        if o is None:
            return None
        end = self.d.find(b"\x00", o, o + cap)
        if end < 0:
            return None
        raw = self.d[o:end]
        if not raw or any(c < 0x20 for c in raw):
            return None
        # names are UTF-8 on this title ("TRAP 'EM", "WHERE'S BARB?")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")


def _entry_ok(e, va, dev_bound):
    """Does a 44-byte record at `va` look like a plausible entry?

    Generous on purpose - this is used to WALK, not to validate a single
    guess, and a false accept just gets overwritten by the real boundary a
    few records later while a false reject cuts a real table short.
    """
    num = e.u16(va + 24)
    devidx = e.u16(va + 26)
    return num is not None and devidx is not None and 0 <= devidx < dev_bound and num < 1024


def _ent_by_walkback(e, dev, dev_bound=2048, min_count=16):
    """Derive the entry table's address when it has NO root of its own.

    ★ aerosmith_le/avengers_infinity_le, 2026-08-19: titles where the entry
    table is never referenced by an independent GOT-style pointer anywhere in
    the binary (checked exhaustively - zero literal references to any
    candidate address), unlike `dev_root`/`brd_root`, which both are. The
    entry table still sits immediately before the device table in memory
    ("runs right up to" it, same as when a root exists) - the compiler
    apparently reaches it only via `dev - stride*count` arithmetic, with no
    separate global holding its own address. So: walk backward from the
    ALREADY-DEREFERENCED `dev` address at ENTRY_STRIDE until a record stops
    looking plausible, and the far end of that run is the table's start.

    VALIDATED on both titles against ground truth, not just self-consistency:
    avengers_infinity_le's derived table reproduces the REAL, standard Stern
    switch numbers at their real ids - DIP 1..8 at num=1..8, SERVICE SELECT/
    PLUS/MINUS/BACK at 9-12, COIN DOOR INTERLOCK at 25, LOCKDOWN BUTTON at 70,
    START BUTTON at 73, TILT PENDULUM at 81 - the same numbering scheme real
    Stern manuals use across machines, which no coincidental byte pattern
    would reproduce this exactly. `dev_bound` is deliberately generous (the
    real device count is not known yet at this point in the walk); `min_count`
    guards against accepting a short run of coincidental noise as the table.
    """
    va = dev - ENTRY_STRIDE
    n = 0
    while _entry_ok(e, va, dev_bound):
        n += 1
        # ★ STOP AT THE DUMMY (PAD-367). It is entry 0 - `_rows_roots` skips
        # sid 0 as "a dummy with a null name" - so the table starts at it, and
        # walking on lands one record early whenever the record in front still
        # passes _entry_ok. On foo_fighters_le 1.03.0 it does: a descriptor
        # pointing at the table reads as device 35, and every id came out one
        # too high (READY at 2, the coin door at 34). See `_gen2_entry_ids`.
        if _dummy_entry(e, va, ENTRY_STRIDE):
            return va if n >= min_count else None
        va -= ENTRY_STRIDE
    return (va + ENTRY_STRIDE) if n >= min_count else None


def _rows_nonum(e, dev, brd, max_dev=400):
    """ROOTS_NONUM's reader - see its docstring for why this struct and this
    title bucket exist. No ENT indirection at all: DEV is walked directly by
    index (there is no separate entry id/num layer to go through), each
    record's own index doubles as `id`, and `num` is NUM_PLACEHOLDER.

    Bounded by `max_dev` and stopped early the moment a record's `kind`
    field cannot be read at all (`None`) - that is the array running off
    the mapped segment, the same end-of-table signal `rows()` gets for free
    from ENT's span check on the ROOTS path.

    Node is masked to its low byte (`& 0xFF`) - see `ROOTS_NONUM`'s
    munsters_le note: one slot's raw u16 read carries an unrelated nonzero
    flag in its high byte, and the node itself is the byte below it. Every
    OTHER slot on both titles in this bucket was already under 256, so the
    mask is a no-op for them - this is a generalisation, not a special case
    bolted onto one title.
    """
    slot_node = {}
    for s in range(16):
        n = e.u16(brd + NONUM_BOARD_STRIDE * s + 14)
        if n is None:
            break
        slot_node[s] = n & 0xFF

    out = []
    for i in range(max_dev):
        base = dev + NONUM_DEV_STRIDE * i
        kind = e.u16(base + 8)
        if kind is None:
            break
        if kind != KIND_SWITCH:
            continue
        slot = e.u16(base + 4)
        bit = e.u16(base + 6)
        node = slot_node.get(slot)
        if node is None or node > 63 or bit is None or bit > 255:
            continue
        p1 = e.u32(base)
        p2 = e.u32(p1) if p1 else None
        name = e.cstr(p2) if p2 else None
        out.append((i, NUM_PLACEHOLDER, node, bit, name or "?"))

    named = sum(1 for r in out if r[4] != "?")
    if len(out) < 16 or named < len(out) // 2:
        return []
    return out


# --------------------------------------------------------------------------
# ★ THE 48-BYTE GENERATION, AND IT IS DERIVED - NO ADDRESS IS STORED FOR IT.
#
# Everything above is keyed on an address measured from ONE build of a title,
# and a new build of the SAME title moves every one of them. That is not
# hypothetical: munsters_le 1.28.0 and foo_fighters_le 1.04.0 both return
# nothing at all from the tables above, while 1.27.0 and 1.03.0 return 103 and
# 105 rows - which is what "the switch list is incomplete" in a 2026-09-07
# field report turned out to mean. An address table cannot be right about a
# build it has never seen, and this rig ships to people whose machines run
# newer code than anything on this disk.
#
# So this half finds the arrays by SHAPE and by the title's own declarations,
# and stores nothing per title. Measured on both new builds:
#
#     +0   u32  the switch NUMBER - the number in the Stern manual, which the
#               24-byte shape above does not carry at all (ROOTS_NONUM serves
#               NUM_PLACEHOLDER instead). This generation has it.
#     +4   u32  -> the English name, directly
#     +8   u32  -> the 5-language name cell (English first), as the old shape
#     +12  u32  }  one shared pointer, the same value on every record
#     +16  u32  }
#     +20  u16  slot (low)  u16 bit (high)
#     +24  u16  kind (low): 1 = switch, 2 = coil, 3 = lamp
#
# ★ KIND CHANGED VALUE. A switch is 7 in the old shape and 1 in this one, so a
# reader that kept the old constant and merely fixed the offsets would return a
# confident, wrong table of coils. That is why the anchor below is a NAME and
# not a field: the names are the one thing that did not move.
#
# HOW EACH ARRAY IS FOUND, and neither is a guess:
#
#   * THE DEVICE ARRAY, from a name every Spike 2 machine has. Find the string,
#     find the cell that points at it, find the record that points at the cell,
#     then walk out to both ends of the run of records whose own name cells
#     resolve. Nothing about the address is assumed - the array identifies
#     itself by containing LEFT SLINGSHOT.
#   * THE BOARD ARRAY (slot -> node), by item 57's method, which still works:
#     among the addresses something in the image holds a literal pointer to,
#     take the one whose table maps every slot the switches actually use to a
#     DISTINCT node that this title's own node directory declares. nbdir.py
#     supplies that node set from the same binary, so no run and no card is
#     involved. Measured: EXACTLY ONE address satisfies it on each of the two
#     titles - and on munsters_le 1.28.0 it is the same address, and the same
#     map, that the previous build's trusted switch list pins by name.
#
# The board struct itself did NOT change: 16-byte stride, node at +14, exactly
# as above. Only its address moved.
# --------------------------------------------------------------------------

GEN2_STRIDE = 48
GEN2_NUM, GEN2_CELL, GEN2_SLOTBIT, GEN2_KIND = 0, 8, 20, 24
GEN2_KIND_SWITCH = 1

#: ★ AND THE SAME ANCHOR FINDS THE OLDER SHAPES TOO, which matters because the
#: 48-byte generation is not the only one a new build moves out from under the
#: stored addresses. jurassic_park_le is in ROOTS and reads 107 rows on 1.15.0
#: and NOTHING on 1.16.0 - the 24-byte shape, same title, addresses all moved -
#: and nobody had reported it, because a title only looks broken once someone
#: runs the build that broke it. So the layout is a parameter and every known
#: shape is tried, in the order they were measured. Fields:
#:
#:      (stride, name cell, slot|bit word, kind word, the kind that means
#:       SWITCH, the offset of the real switch number or None)
#:
#: `slot` is the LOW half of the slot|bit word and `bit` the high half on all
#: three - the old readers spell those as two u16s at +16/+18 and +4/+6, which
#: is the same two halves of the same word.
DERIVED_LAYOUTS = (
    # ★ THE 48-BYTE GENERATION DOES NOT CARRY ITS OWN NUMBER, and this said it
    # did until 2026-09-08. The u32 at the record's start reads 0 on
    # foo_fighters_le 1.04.0 and elvira3 1.13.0, and on munsters_le 1.28.0 it
    # reads values that are not Stern's - 145 on TILT PENDULUM, which every
    # Stern manual numbers 81. The real number rides in the ENTRY table beside
    # the id, where `_rows_roots` has always read it; `_gen2_entry_ids` fetches
    # both. None here, so a build whose entry table cannot be found publishes
    # an honestly absent number instead of a wrong one.
    dict(stride=48, cell=8, slotbit=20, kind=24, switch=1, num=None),
    # ROOTS' shape: number lives in the separate entry table, not the record
    dict(stride=24, cell=12, slotbit=16, kind=20, switch=7, num=None),
    # ROOTS_NONUM's shape: no number anywhere - see that table's docstring
    dict(stride=24, cell=0, slotbit=4, kind=8, switch=7, num=None),
)

#: Switch names every Spike 2 machine carries. More than one, so a title that
#: spells any single one differently still anchors.
GEN2_ANCHORS = (b"LEFT SLINGSHOT", b"RIGHT SLINGSHOT", b"SHOOTER LANE",
                b"TROUGH 1", b"LEFT FLIPPER BUTTON")


def _gen2_name(e, rec, lay=None):
    cell = e.u32(rec + (GEN2_CELL if lay is None else lay["cell"]))
    if not cell:
        return None
    first = e.u32(cell)
    return e.cstr(first) if first else None


def _gen2_words(e):
    """{value: [va, ...]} over the loaded image, in one pass.

    Only values that could be a pointer INTO the image are kept: on a title
    whose data segment is hundreds of megabytes (rush_le's is 184.6 MB) an
    index of every distinct word would cost more than the walk it serves.
    """
    lo = min(b for b, _o, _s in e.segs)
    hi = max(b + s for b, _o, s in e.segs)
    idx = {}
    for base, off, size in e.segs:
        for i in range(off, off + size - 4, 4):
            v = struct.unpack_from("<I", e.d, i)[0]
            if lo <= v < hi:
                idx.setdefault(v, []).append(base + (i - off))
    return idx


def _gen2_va_of(e, off):
    for base, o, size in e.segs:
        if o <= off < o + size:
            return base + (off - o)
    return None


def _gen2_find_dev(e, idx, lay):
    """(start, count) of the device array under `lay`, or None."""
    for anchor in GEN2_ANCHORS:
        off = e.d.find(anchor + b"\x00")
        if off < 0:
            continue
        sva = _gen2_va_of(e, off)
        if sva is None:
            continue
        for cell in idx.get(sva, []):
            for cellref in idx.get(cell, []):
                rec = cellref - lay["cell"]
                if _gen2_name(e, rec, lay) is None:
                    continue
                start = rec
                while _gen2_name(e, start - lay["stride"], lay) is not None:
                    start -= lay["stride"]
                n = 0
                while _gen2_name(e, start + n * lay["stride"], lay) is not None:
                    n += 1
                if n >= 32:
                    return start, n
    return None


def _gen2_find_board(e, idx, slots, nodes):
    """The board table, and ONLY if exactly one address qualifies.

    Two candidates means the evidence does not pick one, and this file's
    standing rule is that an honestly missing table beats a plausible wrong
    one - see ROOTS's docstring.
    """
    hit = None
    for va in idx:
        if e.off(va) is None:
            continue
        got = {}
        for s in slots:
            v = e.u16(va + BOARD_STRIDE * s + 14)
            if v is None or (v & 0xFF) not in nodes:
                got = None
                break
            got[s] = v & 0xFF
        if got and len(set(got.values())) == len(got):
            if hit is not None:
                return None
            hit = va
    return hit


def _rows_gen2(e, require_ids=False):
    """The switch list, derived entirely - no stored address for this build.

    Every known record layout is tried and the FIRST that yields a coherent
    table wins. Coherent is not "decodes": the board table has to be the one
    and only referenced address that maps the slots these switches use into
    the node set the title's own directory declares, and enough rows have to
    come out named. A layout that half-fits produces nothing rather than a
    partial table, which is this file's standing rule.

    `require_ids` refuses a reading whose ids are device-array positions rather
    than the game's own switch ids - see `_gen2_entry_ids`. It is how `rows()`
    asks whether this reader can beat a stored-address one that has no ids of
    its own, without having to guess.
    """
    try:
        import nbdir
        rx, rw = nbdir.load_segments(e.d)
        nodes = {nid for nid, _c in nbdir.find_node_directory(e.d, rx, rw)}
    except (OSError, SystemExit, ValueError, ImportError):
        return []
    if not nodes:
        return []
    idx = _gen2_words(e)
    for lay in DERIVED_LAYOUTS:
        out = _rows_for_layout(e, idx, nodes, lay, require_ids=require_ids)
        if out:
            return out
    return []


#: The ENTRY table's record. Its INDEX is the switch id - the number the game
#: uses in its own switch array, which is what a poke writes to and what a key
#: bind resolves to - and these two fields sit at the same offsets on both
#: strides seen so far. `_rows_roots` has read this shape at stride 44 since
#: item 57; the 48-byte device generation carries the same record at 40.
ENTRY_STRIDES = (44, 40)
ENTRY_NUM_OFF = 24
ENTRY_DEV_OFF = 26
#: A walk over zeroed memory passes the plausibility test for ever (num 0,
#: device 0), so the backward walk is capped rather than left to run to the end
#: of the segment.
ENTRY_WALK_CAP = 4096


def _entry_plausible(e, va, stride, dev_count):
    """Does a `stride`-byte record at `va` look like an entry?

    ★ THE DEVICE-0 RULE, and it is what stops the walk in the right place
    (2026-09-08). A dummy entry - device 0, no number - is real and appears
    INSIDE the table: every title measured has exactly one, immediately before
    its first switch. But "device 0, number 0" is also what UNRELATED memory in
    front of the table reads as, and elvira3 1.13.0 has a descending u32 array
    right there whose 15 records all pass that test. Walking through them put
    every id 15 too low - Service Select at 40, where item 73's sweep of the
    real switch lists measured 25.

    A dummy is EMPTY, and that is what separates them: it carries at most one
    non-zero word, the name pointer that says "INVALID" (munsters_le 1.27.0 and
    sword_of_rage_le have that pointer, foo_fighters_le 1.04.0, munsters_le
    1.28.0 and elvira3 are blank all through), while the arrays that abut the
    table read as five to ten non-zero words.

    WHAT THE RULE IS WORTH, measured rather than argued: with it, all eight
    titles whose Service Select id item 73 established from their own real
    lists come back with that id - aerosmith 26, batman 28, elvira3 25,
    foo_fighters 26, guardians 26, iron maiden 26, mando 26, rush 26 - and
    munsters_le's two builds agree with each other where they did not before.
    """
    num = e.u16(va + ENTRY_NUM_OFF)
    dev = e.u16(va + ENTRY_DEV_OFF)
    if num is None or dev is None or dev >= dev_count or num >= 1024:
        return False
    if dev == 0 and not _dummy_entry(e, va, stride):
        return False
    return True


def _dummy_entry(e, va, stride):
    """Is the `stride`-byte entry at `va` the table's DUMMY - device 0, and
    otherwise empty: at most one non-zero word (the pointer that says INVALID,
    or on the 44-byte generation the tail of the record in front)?

    Entry 0 of every switch table measured is this record, so wherever a walk
    meets it, the table starts there. See `_gen2_entry_ids`.
    """
    if e.u16(va + ENTRY_DEV_OFF) != 0:
        return False
    off = e.off(va)
    if off is None:
        return False
    raw = e.d[off:off + stride]
    if len(raw) < stride:
        return False
    return sum(1 for i in range(0, stride - 3, 4)
               if struct.unpack_from("<I", raw, i)[0]) <= 1


def _gen2_entry_ids(e, dev_start, dev_count, switch_devs):
    """{device index: (switch id, stern num)} from the title's own entry
    table, or {} when it cannot be found and checked.

    ★ WHY THIS EXISTS (2026-09-08, PAD-115). The derived reader used to report
    each row's position in the DEVICE array as its id, because it had no entry
    table to take one from. Those are different numbers: `padsw.MAX_ID` is 256
    and a device position runs to 847 on foo_fighters_le 1.04.0, so 89 of its
    105 switches had an "id" the rig cannot address - no live state, no click,
    no key bind - and reading the coin door's crashed the playfield window.

    foo_fighters_le PROVES they are different rather than merely bigger,
    because one machine answers twice: 1.03.0 has a stored address, is read
    through its 44-byte entry table, and puts the coin door at id 33; 1.04.0's
    addresses have moved, it falls through to here, and its device position is
    583. This walk gives 1.04.0 ids 1..105 against 1.03.0's 1..105 - the same
    numbering for the same 105 switches, matched wire for wire.

    ★ Both readings said 2..106 (coin door 34) until PAD-367, and agreeing
    with each other proved nothing: both walks stepped one record past the
    dummy, onto the same descriptor. A live run on foo_fighters_pro 1.04.0
    found the door and the service buttons one switch off, and every one of
    them right with each id one lower. See the dummy note in the walk below.

    HOW IT IS FOUND, and it is the method `_ent_by_walkback` already uses for
    the 44-byte generation: the table sits immediately before the device array,
    so walk backward from there while the records stay plausible. What is new
    is that the 48-byte generation does NOT sit flush against the array - it
    stops 12 bytes short - so a single assumed alignment misses it, and every
    even gap is tried instead.

    WHAT PICKS THE ANSWER is not the longest run, which lands on a misaligned
    one: the entry table's switch rows must reproduce the device array's own
    switch records IN ORDER, at consecutive entry indices, covering nearly all
    of them. Nothing but the real table does that, and a candidate that half
    fits produces nothing rather than an id space that is wrong by one - which
    would be worse than what it replaces, because every id would then address
    a real switch that is not the one on the row.

    Validated beyond foo_fighters_le on the `num` field, which rides in the
    same record: elvira3 1.13.0, munsters_le 1.28.0 and foo_fighters_le 1.04.0
    all come back with DIP 1..8 at num 1..8 and SERVICE SELECT / PLUS / MINUS /
    BACK at 9..12, the numbering real Stern manuals use.
    """
    if not switch_devs:
        return {}
    want = list(switch_devs)
    wanted = set(want)
    found = []
    for stride in ENTRY_STRIDES:
        # A gap of `stride` or more is the same alignment one record earlier,
        # so every distinct alignment is covered by gaps below the stride.
        for gap in range(0, stride, 2):
            va, n, base = dev_start - gap - stride, 0, None
            while n < ENTRY_WALK_CAP:
                if not _entry_plausible(e, va, stride, dev_count):
                    break
                n += 1
                # ★ THE DUMMY IS ENTRY 0, AND THE TABLE STARTS THERE. Every
                # title measured has exactly one - device 0, empty - right
                # before its first switch, so the walk must take it in; and it
                # must STOP there, because what lies in front is not the table.
                # It used to walk on until a record failed, which only stops at
                # the right place when the record in front of the dummy happens
                # to fail. On Foo Fighters (LE 1.03/1.04, Pro 1.04) it does not:
                # it is a small descriptor holding a pointer to the dummy, and
                # it reads as device 37 / number 60, so it was counted as entry
                # 0 and every id came out ONE TOO HIGH (PAD-367: the coin door
                # held as the wrong switch, Service Select acting as the next
                # button). The game's own root pointer on stranger_things_le
                # 1.12.0, which has the same layout, lands on the dummy.
                # Stopping here also covers what the old "never two dummies in
                # a row" rule was for: elvira3's zeroed run in front of its
                # table is never reached.
                if not e.u16(va + ENTRY_DEV_OFF):
                    base = va
                    break
                va -= stride
            if n < 16:
                continue
            if base is None:
                base = va + stride          # no dummy: the old boundary
            seen, out = [], {}
            for i in range(n):
                dev = e.u16(base + stride * i + ENTRY_DEV_OFF)
                if dev in wanted and dev not in out:
                    seen.append(dev)
                    out[dev] = (i, e.u16(base + stride * i + ENTRY_NUM_OFF) or 0)
            # The switch rows must be the device array's own order, at
            # consecutive entry indices, and cover nearly all of it.
            if seen != [d for d in want if d in out]:
                continue
            if len(out) < len(want) - max(2, len(want) // 20):
                continue
            ids = [out[d][0] for d in seen]
            if ids != list(range(ids[0], ids[0] + len(ids))):
                continue
            found.append(out)
    if not found:
        return {}
    best = max(found, key=len)
    # A second table is only a contradiction if it puts a DIFFERENT id on a
    # switch they both name. One that merely stops earlier is the same table
    # walked from a different starting point, and the fuller read stands.
    for other in found:
        if any(other[d] != best[d] for d in other if d in best):
            return {}
    return best


def _rows_for_layout(e, idx, nodes, lay, require_ids=False):
    dev = _gen2_find_dev(e, idx, lay)
    if not dev:
        return []
    start, count = dev
    sw = []
    for i in range(count):
        r = start + i * lay["stride"]
        if (e.u16(r + lay["kind"]) or 0) != lay["switch"]:
            continue
        slot = e.u16(r + lay["slotbit"])
        bit = e.u16(r + lay["slotbit"] + 2)
        if slot is None or bit is None or bit > 255:
            continue
        num = e.u32(r + lay["num"]) if lay["num"] is not None else 0
        sw.append((i, num or 0, slot, bit, _gen2_name(e, r, lay) or "?"))
    if len(sw) < 16:
        return []
    # THE ID AND THE NUMBER COME FROM THE ENTRY TABLE WHERE THERE IS ONE.
    # A device record the entry table does not list is a device the GAME does
    # not carry in its switch array (munsters_le 1.28.0's RIGHT SPINNER is the
    # only one in the library), so it has no id and is dropped rather than
    # given the position it used to be given: a row nothing can address is
    # what made these lists look incomplete in the first place.
    ents = _gen2_entry_ids(e, start, count, [s[0] for s in sw])
    if ents:
        sw = [(ents[i][0], ents[i][1], slot, bit, name)
              for i, _num, slot, bit, name in sw if i in ents]
    elif require_ids:
        return []
    brd = _gen2_find_board(e, idx, sorted({s[2] for s in sw}), nodes)
    if brd is None:
        return []
    slot_node = {}
    for s in range(16):
        n = e.u16(brd + BOARD_STRIDE * s + 14)
        if n is None:
            break
        slot_node[s] = n & 0xFF
    out = [(i, num, slot_node[slot], bit, name)
           for i, num, slot, bit, name in sw if slot in slot_node]
    named = sum(1 for r in out if r[4] != "?")
    if len(out) < 16 or named < len(out) // 2:
        return []
    return out


def rows(elf_path, title):
    """[(id, num, node, bit, name)] - the same tuples swtable.read() returns.

    [] for a title with no recorded roots, and [] rather than a partial table if
    any structural self-check fails.
    """
    roots = ROOTS.get(title)
    nonum_roots = ROOTS_NONUM.get(title)
    try:
        e = Elf(elf_path)
    except (OSError, struct.error):
        return []
    # THE DERIVED READER RUNS LAST, AND ONLY WHEN THE ADDRESSES FAIL. Every
    # title that works today keeps the exact table it has always produced -
    # the stored addresses are a measurement of that build and nothing here
    # second-guesses them. It is a NEW BUILD, whose addresses have all moved,
    # and a title that was never in the tables at all, that reach this.
    if nonum_roots:
        # ★ A REAL ID OUTRANKS THE PLACEHOLDER (2026-09-08). ROOTS_NONUM's
        # whole reason for reporting each row's position in the device array as
        # its id is stated in its own docstring: "no ENT-equivalent table
        # exists for either title". One does, and `_gen2_entry_ids` finds it -
        # so on sword_of_rage_le the ids become 2..99 instead of running to
        # 266, past the 256 the rig can address. The two readings were checked
        # against each other first and agree on all 98 rows, wire for wire and
        # name for name; only the id column moves. A build where the entry
        # table cannot be found falls straight back to what it does today.
        return (_rows_gen2(e, require_ids=True)
                or _rows_nonum(e, *nonum_roots)
                or _rows_gen2(e))
    if not roots:
        return _rows_gen2(e)
    return _rows_roots(e, roots) or _rows_gen2(e)


#: item 167: the device table's coil kind, the same on the 24-byte generation (switch 7, LED 4)
#: and the 48-byte one (switch 1, lamp 3)
KIND_COIL = 2
#: device_xy.txt's group for a coil row written from here: past every real group, so no
#: derivation but the connector column (which names the bus node) can map it
COIL_GROUP_BASE = 64


def coils(elf_path, title):
    """[(name, bus node, index)] - the COILS of a derived device table (the SWELF titles:
    Aerosmith, Avengers, Batman, Guardians, Iron Maiden, Mando, Rush, Stranger Things, Sword
    of Rage on the 24-byte records; Foo Fighters on the 48-byte ones), [] when anything does
    not check out.

    ★ WHY (item 167, 2026-09-26). devicexy.py finds no device records on these titles, so
    their device_xy.txt held no coil and ballfeed.py never saw the trough eject: the game
    asked for a ball that never came. The records are in the same table the switch walk
    reads: kind 2 is a coil, +16 its board slot, +18 its index on that board (TROUGH 1, AUTO
    PLUNGER 4 on every one, as on Godzilla). The BUS NODE of a slot is read off the
    switches: the switch list (rows(), the rig's own) names each switch's bus node, and the
    device table names each switch's slot, so a slot maps to the one node its switches
    share. A slot whose switches disagree, or that carries none, gives its coils no node.
    Foo Fighters LE 1.04 (the same day) had the same gap on the 48-byte records, where
    devicexy.py reads its lamps and switches but no coil: every DERIVED_LAYOUTS entry is
    tried, the first whose table places a coil wins (TROUGH slot 7 index 1 there).
    """
    rws = rows(elf_path, title)
    if not rws:
        return []
    try:
        e = Elf(elf_path)
    except (OSError, struct.error):
        return []
    idx = _gen2_words(e)
    by_name = collections.defaultdict(set)
    for _id, _num, node, _bit, name in rws:
        by_name[name].add(node)
    for lay in DERIVED_LAYOUTS:
        dev = _gen2_find_dev(e, idx, lay)
        got = _coils_in(e, dev, lay, by_name) if dev else []
        if got:
            return got
    return []


def _coils_in(e, dev, lay, by_name):
    """coils() on one layout's table: [] when it names no coil a switch's slot can place."""
    start, count = dev
    node_of = collections.defaultdict(set)
    out = []
    for i in range(count):
        r = start + i * lay["stride"]
        kind = e.u16(r + lay["kind"])
        slot = e.u16(r + lay["slotbit"])
        name = _gen2_name(e, r, lay)
        if kind == lay["switch"] and name in by_name and len(by_name[name]) == 1:
            node_of[slot] |= by_name[name]
        elif kind == KIND_COIL and name:
            out.append((name, slot, e.u16(r + lay["slotbit"] + 2)))
    got = []
    for name, slot, index in out:
        nodes = node_of.get(slot, set())
        if len(nodes) == 1 and index is not None and index < 64:
            got.append((name, next(iter(nodes)), index))
    return got


def coil_lines(elf_path, title):
    """The device_xy.txt rows for coils(): `coil NAME 0 0 0 0 <grp> <index> <bus node> -`, the
    group COIL_GROUP_BASE + node and the connector the bus node (coilmap.connector_group_node)."""
    return ["coil      %-36s %5d %5d %4d %4d %4d %5d  %-5s %s" % (name, 0, 0, 0, 0, COIL_GROUP_BASE + node, index,
                                                             str(node), "-")
            for name, node, index in coils(elf_path, title)]


def _rows_roots(e, roots):
    """The address-keyed reader: exactly what this file has always done for a
    title whose build the stored addresses were measured on."""
    ent_root, dev_root, brd_root = roots
    dev = e.u32(dev_root)
    brd = e.u32(brd_root)
    if not dev or not brd:
        return []
    # ent_root is None for titles with no independent pointer to the entry
    # table - see _ent_by_walkback(). A real root is dereferenced as usual.
    ent = _ent_by_walkback(e, dev) if ent_root is None else e.u32(ent_root)
    if not ent or dev <= ent:
        return []

    # The entry table runs right up to the device table - that is what bounds it.
    span = dev - ent
    if span % ENTRY_STRIDE:
        return []
    count = span // ENTRY_STRIDE
    if not 8 <= count <= 512:
        return []

    slot_node = {}
    for s in range(16):
        n = e.u16(brd + BOARD_STRIDE * s + 14)
        if n is None:
            break
        slot_node[s] = n

    out = []
    for sid in range(1, count):           # id 0 is a dummy with a null name
        base = ent + ENTRY_STRIDE * sid
        num = e.u16(base + 24)
        devidx = e.u16(base + 26)
        if num is None or devidx is None:
            return []
        dbase = dev + DEV_STRIDE * devidx
        if e.u16(dbase + 20) != KIND_SWITCH:
            continue                      # a coil or an LED sharing the table
        slot = e.u16(dbase + 16)
        bit = e.u16(dbase + 18)
        node = slot_node.get(slot)
        if node is None or node > 63 or bit is None or bit > 255:
            continue
        cell = e.u32(dbase + 12)
        name = e.cstr(e.u32(cell)) if cell else None
        out.append((sid, num, node, bit, name or "?"))

    # A handful of rows would mean the walk found something that merely looks
    # like the table. A real title has dozens.
    named = sum(1 for r in out if r[4] != "?")
    if len(out) < 16 or named < len(out) // 2:
        return []
    return out


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    path = sys.argv[1]
    title = sys.argv[2] if len(sys.argv) > 2 else os.path.basename(
        os.path.dirname(os.path.abspath(path)))
    r = rows(path, title)
    if not r:
        print("no switch table recovered for %r" % title, file=sys.stderr)
        return 1
    import swtable
    sys.stdout.write(swtable.text(title, r, source=swtable.SOURCE_BINARY))
    return 0


if __name__ == "__main__":
    sys.exit(main())
