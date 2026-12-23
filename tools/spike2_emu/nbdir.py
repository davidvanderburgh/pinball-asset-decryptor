"""nbdir.py - read a title's NODE DIRECTORY out of its own game ELF, and emit
the per-node identity claims the shim should make on the node bus.

    python3 nbdir.py <game-elf> [--hexdir DIR] [--out FILE] [--check-godzilla]
    python3 nbdir.py <game-elf> --out F --reuse F   # skip the scan if F is current
    python3 nbdir.py <game-elf> --dump      # every field, for reading by eye

WHY THIS FILE EXISTS. hwshim.c answers the game's 0xfe identity request from
nb_idents[], and that table is GODZILLA'S node set hard-coded - measured on one
title and claimed on every title, which its own comment calls out. On
star_wars_le (nodes 10/11/13/15 unknown to the table, node 12 a coil4node the
table claims as ws2812node) the game grades the claims against its own
firmware files, fails, shows "UPDATING NODE BOARD RUNTIME N / UPDATE FAILED"
over attract forever, and re-asks every board's identity in bursts of six for
the whole run (item 51's trace: 215-226 `fe` per node in five minutes).

THE TITLE DECLARES ITS OWN NODES, STATICALLY, IN THE GAME BINARY. Two
structures in the RW .data segment, found and decoded on star_wars_le and
godzilla_pro (item 51), godzilla's agreeing 100% with what hwshim measured
from game memory at runtime:

  NODE DIRECTORY - 16-byte records:
      u32 flags
      u32 handler      code pointer (RX segment); node-board records share
                       one handler, the CPU/bridge record has its own
      u32 name_cell    pointer to a 5-language name cell (RW segment)
      u32 w3           byte2 = NODE ID (0..63), low u16 = board-model CODE
  preceded by an all-zero sentinel record pointing at the "INVALID" cell.

  BOARD-MODEL CATALOG - 0x14-byte records, and THE RECORD STARTS AT THE PART
  NUMBER, not at the type name:
      u32 part_number  pointer to "520-XXXX-XX" (RX segment)
      u32 part_value   the same number as an integer x100: 520853000 is
                       "520-8530-00". It is what a real board reports in its
                       f9 00 runtime-info reply, bytes 8..11, and what the
                       game formats "%09d" and splits into "ddd-dddd-dd"
                       (mando_le 1.44.0: parser 0x5239a0, reader 0x4172dc)
      u32 type_name    pointer to "pinnode"/"ws2812node"/... (RX segment)
      u32 name_cell
      u32 flags
  indexed by the directory's CODE MINUS 2 (two reserved entries precede it;
  validated on both titles: the CPU record's code lands on the SPIKE2 CPU
  entry on both). find_catalog() anchors on the TYPE-NAME word, so a row's
  part fields sit 8 and 4 bytes BEFORE its anchor - catalog_part() reads them.

  MEASURED 2026-09-05 on mando_le 1.44.0 (item 67), three ways: the game's
  own node table keeps a pointer to each board's catalog record, and that
  pointer lands on the part-number word (node 12 -> 0x68f5bc = "520-8530-XX",
  520853000, "hdmi_ws2812node"); the table's first record is {"520-5319-XX",
  pinnode}; its CPU record is {"520-7031-XX", NULL name, "SPIKE2 CPU" cell}.
  The first framing of this file put the name first and so credited every
  type with the NEXT row's part number ("code 2 -> pinnode 520-6967" was
  that error; it is 520-5319). Nothing downstream read the part until the
  topper check needed it, which is how it stood for the rig's whole life.

POINTER BIASES, the trap that made this look like garbage on first read: the
RX LOAD segment maps file+0x8000, the RW LOAD segment maps file+0x10000 (both
read from the program headers here, never assumed). A pointer into .data
resolves with the RW bias; a pointer to a string resolves with the RX bias.

WHAT THE CLAIM MUST SATISFY (the game's grading, RE'd on godzilla and
annotated in hwshim.c 2728-2799): the claimed PART ID picks a CPU CLASS
(1 LPC1112_101, 2 LPC1112_201, 3 LPC1113_302, 4 LPC1124_303, 5 LPC1313,
6 LPC812, 7 RP235x); the game then wants ./<type>-<CLASS>-<its version>.hex
to exist, and compares the claimed firmware version and variant byte against
the DECRYPTED image (variant at flash 0x1008, version at 0x1009..0x100b). So
this file chooses, per node:
  - a class whose part id is KNOWN and whose <type>-<class>-*.hex the title
    actually ships (the known part ids are the three hwshim measured;
    claiming a class with an unknown part id would fail registration
    entirely, which is worse than a version mismatch);
  - the firmware version from THAT file's own filename (per node - the old
    nb_fw_title() took the first *.hex readdir returned, globally);
  - the variant from measured priors per type. pinnode 0x01, ws2812node
    0x05, node4 0x98 are measured (godzilla's [nbhex] dump); anything else
    defaults to 0x01 and is MARKED "guess" in the output. The shim logs
    identity refusals per node, so a wrong guess names itself in one run.

Output (default $PAD_TABLES-style tables dir is the caller's business; this
writes wherever --out points):

    # nbdir v2 elf=<basename> nodes=<n> src=<what it was built from>
    node=1 type=pinnode code=2 part=0x00020023 class=1 variant=0x01 fw=0x011d00 hexver=1.29.0 hex=... group=5 name=CABINET
    ...
    # skipped node=5 type=magsensornode reason=no-usable-class

`group=` and `name=` (v2, PAD-500) are the board's place in the directory and
its English name - see board_groups() for what the place means. `name=` is
LAST because it carries spaces; a reader takes it as the rest of the line.

The shim (hwshim.c) reads this through /dump/tables/<PAD_GAME>/node_ident.txt
inside the guest and falls back to the built-in godzilla table when absent -
so a title with no derived table behaves exactly as before this file existed.
"""
import hashlib
import io
import os
import re
import struct
import sys

#: The table's first line, and its version: v2 added group= and name= (PAD-500).
HEADER = "# nbdir v2"

# Known type-name strings (the game's own 43-entry type table carries these;
# search anchors, not an exhaustive claim about what exists).
TYPE_NAMES = [
    b"pinnode", b"ws2812pinnode", b"ws2812node", b"coil4_lednode",
    b"coil4node", b"lcdnode", b"hdminode", b"hdmi_ws2812node", b"afnode",
    b"magsensornode", b"node4", b"tmc2590node", b"tmc5041node", b"netbridge",
]

# MCU part ids the game's 28-entry descriptor table recognises, of the ones
# hwshim has MEASURED (claiming an unmeasured id risks failing registration,
# which is strictly worse than a graded mismatch). class index per hwshim.c.
PART_BY_CLASS = {
    1: 0x00020023,   # LPC1112_101  (pinnode et al)
    3: 0x00030030,   # LPC1113_302  (lcdnode) - MEASURED off batman's own
                     #   descriptor table (item 82): record at file 0x6736c4
                     #   reads part=0x00030030 class=3 name "LPC1113FBD48/303".
                     #   Without this row the lcdnode "VILLAIN VISION" board 24
                     #   was dropped as no-usable-class, and hwshim's default
                     #   pinnode identity manufactured its RUNTIME INFO grade.
    4: 0x00140040,   # LPC1124_303  (node4)
    5: 0x2C40102B,   # LPC1313      (ws2812node, coil4node, ...)
}
CLASS_NAMES = {1: "LPC1112_101", 2: "LPC1112_201", 3: "LPC1113_302",
               4: "LPC1124_303", 5: "LPC1313", 6: "LPC812", 7: "RP235x"}
CLASS_BY_NAME = {v: k for k, v in CLASS_NAMES.items()}

# Measured variants per type - tmc5041node and node4 read 2026-08-22 with
# hexreg.py off the LIVE game's registry on the Heisei card, pinnode/ws2812
# from godzilla's [nbhex] dump (header and buffer agree for those).
#
# ★ node4 is 0x03, NOT the 0x98 this table carried: 0x98 was the image
# BUFFER's byte at flash 0x1008, but the game's version reader 0x5a8644
# grades node4 images against their parsed HEADER (node[+32] selector set ->
# variant at node+26), which says 0x03. The 0x98 claim held slot 4 at
# status 7 = Checksum on every boot; see the node4 comment in derive().
# tmc5041node's 0x01 guess before 2026-08-22 cost godzilla_le ~80 s of
# failed "UPDATING NODE BOARD RUNTIME" retries per boot.
#
# ★ coil4node is 0x04, measured 2026-08-23 with hexreg.py off a LIVE
# turtles_pro game (item 55). It was absent from this table, so it took
# VARIANT_DEFAULT = 0x01 and turtles' node 12 sat at status 7 = Checksum on
# every boot while all seven other slots graded 2 - the "UPDATING NODE BOARD
# RUNTIME / UPDATE FAILED" banner David reported. All three coil4node classes
# in the registry (1, 2 and 5) report 0x04; node 12 uses class 5.
# The same scan reproduced ws2812node 0x05, node4 0x03 and pinnode 0x01
# unchanged, which is what makes the new row trustworthy rather than another
# guess - three known-correct answers came back correct in the same pass.
#
# NOTE hwshim's nb_hexreg_answer() is supposed to correct a wrong guess at
# runtime and did NOT fire for turtles' node 12: the run that measured this
# logged no hexreg correction at all. That gap is real and is recorded in
# item 55; this prior fixes the symptom, not that.
#
# ★ lcdnode is 0x02, measured 2026-08-24 with hexreg.py off a LIVE batman
# game mid "UPDATING NODE BOARD RUNTIME" walk (item 82): the registry's
# decrypted class-3 image reads variant=0x02 version=1.19.0, stable across
# two samples 30 s apart, with pinnode 0x01 / ws2812node 0x05 / node4 0x03
# reconfirmed in the same pass - the item-55 trust rule. The 0x01 guess
# graded VILLAIN VISION (board 24) as a mismatched image and put every boot
# through the failed-update walk.
#
# ★ hdmi_ws2812node is 0x0c, measured 2026-09-05 with hexreg.py off a LIVE
# mando_le 1.44.0 game (item 67): the registry's decrypted class-5 image reads
# variant=0x0c version=1.19.0, with pinnode 0x01 (classes 1, 2 and 5),
# ws2812node 0x05 and node4 0x03 (classes 4 and 6) reconfirmed in the same
# pass - the item-55 trust rule again. It is the TOPPER's board ("HDMI SPI
# WS2812": the holographic topper's HDMI display control plus its 32 RGB
# LEDs), node 12 on that title. The 0x01 guess graded it status 7 and put the
# boot through the "UPDATING NODE BOARD RUNTIME / UPDATE FAILED / 12" walk -
# and the topper display (display 2) stayed an empty scene while it did.
# Unlike the two rows above, hwshim's nb_hexreg_answer() COULD NOT have
# caught this one: its one scan ran at node 1's claim, when the game had
# decrypted only two images, and the topper image was decrypted later. The
# shim rescans on a miss now; this prior is still what a first boot uses.
#
# ★ coil4_lednode is 0x10, measured 2026-09-06 with hexreg.py off a LIVE
# uncanny_xmen_le 0.97.0 game (item 80 sweep): the registry's decrypted
# class-5 image reads variant=0x10 version=1.30.0, with pinnode 0x01
# (classes 1, 2 and 5), ws2812node 0x05 and node4 0x03 (classes 4 and 6)
# reconfirmed in the same pass - the item-55 trust rule. It is the TOPPER's
# board on that title (node 12, part 520-6998-00, the three "TOPPER - OPTO"
# switches), and the 0x01 guess graded it status 7 and put the boot through
# "UPDATING NODE BOARD RUNTIME / RESETTING 12 / UPDATE FAILED 12" - David's
# two screenshots. Same shape as mando's row above: the image is decrypted
# after the shim's first registry scan, so the prior is what a boot needs.
#
# Everything else is a GUESS the output marks as one.
VARIANT_PRIOR = {"pinnode": 0x01, "ws2812node": 0x05, "node4": 0x03,
                 "tmc5041node": 0x0d, "coil4node": 0x04, "lcdnode": 0x02,
                 "hdmi_ws2812node": 0x0c, "coil4_lednode": 0x10}
VARIANT_DEFAULT = 0x01

# Class preference PER TYPE, measured pair first: the variant byte lives
# INSIDE the per-class image, and the priors above were measured against
# these exact (type, class) pairs on godzilla - substituting another class
# whose file also happens to ship would grade the prior against an image
# nobody has read. Unlisted types fall back to (5, 1, 4).
CLASS_PREF = {
    "pinnode":    (1, 5),
    "ws2812node": (5,),
    "node4":      (4,),
    "coil4node":  (5, 1),
    "lcdnode":    (3,),      # the only class any card ships it in (item 82);
                             # variant stays a marked GUESS until hexreg or a
                             # live registry read measures it
    "hdmi_ws2812node": (5,), # the only class mando_le ships it in, and the
                             # class the 0x0c above was measured on (item 67)
    "coil4_lednode": (5,),   # the only class uncanny_xmen_le ships it in, and
                             # the class the 0x10 above was measured on
}
CLASS_PREF_DEFAULT = (5, 1, 4)

# BOARDS THAT KEEP SETTINGS IN THEIR OWN FLASH need the class-5 (LPC1313) chip
# (PAD-1768). King Kong's Kong SPI boards (node 10 playfield, node 13 topper)
# hold the mech calibration in a 64-byte config block on the board, read with
# cmd f2 <offset> and written by reflashing the runtime with the block
# patched in. The game's identify (0x312a58 on king_kong_le 1.01) marks a
# board as able to hold one ONLY when its part descriptor is class 5 and its
# firmware is past 1.21 - so a board claiming the class-1 LPC1112 never gets
# its calibration read back, and every restart showed all six Kong limits as
# NOT SET. The card ships pinnode-LPC1313 beside the LPC1112 image, and the
# pinnode variant 0x01 above was measured on class 5 too. Keyed on the board's
# English name: these two are the only "SPI" boards on any Spike 2 title.
SETTINGS_BOARD_NAMES = ("SPI Board",)
SETTINGS_BOARD_PREF = (5, 1)

#: Bumped when a rule above changes what derive() answers for the SAME files,
#: so reuse() re-derives tables an older rule wrote (it is part of src=).
RULES = "r2"

# TOMBSTONE: NODE4_FW_AS_READ = 0x7C6B00 ("124.107.0, the version the node4
# image reports") lived here until 2026-08-22 and was a MISREAD - that number
# is the image buffer's bytes at flash 0x1008, which on node4 images is not a
# version block at all. The game grades node4 against the parsed HEADER
# (1.35.0, i.e. the filename), so node4 takes the same filename rule as every
# other type now. See derive()'s node4 comment for the measurement.

# THE FLAGS WORD IS A STATIC PER-NODE ATTRIBUTE, AND IT IS THE SAME ON A TITLE
# THAT BOOTS AND ONE THAT WEDGES (item 52, 2026-08-16). That is a negative
# result and it is the point of printing it.
#
# stranger_things_le wedges on "LOCATING NODE BOARDS / 1 8 9 / NODES NOT FOUND",
# recorded as "1, 8 and 9 are the ONLY boards the game cannot find" - i.e. as
# though 2/4/12 had been found and something were specific to the pinnodes.
# Measured on both titles' own directories:
#
#   node   stranger_things_le          godzilla_pro (boots clean)
#     1    0x8  CABINET                0x8  Cabinet
#     8    0x8  LOWER PLAYFIELD        0x8  Lower Playfield
#     9    0x8  PLAYFIELD              0x8  Upper Playfield
#     2    0xc  CABINET LIGHTS         0xc  Cabinet Lights
#    12    0xc  TOPPER (OPTIONAL)      0xc  Topper
#     4    0x4  QR SCANNER             0x0  QR Scanner
#
# IDENTICAL for every node the two titles share. So the flags word cannot be
# what distinguishes ST's failure from godzilla's success, and nothing the
# title declares statically singles out its pinnodes.
#
# What the value DOES track on ST is exactly which nodes the screen names:
# 0x8 named, 0xc and 0x4 not - so bit 2 (0x4) clear, bit 3 (0x8) set. That is
# ONE title's screen against one boot, so it is written down as an observation
# and NOT as a decoded meaning: godzilla never wedges, so there is no second
# screen to test it against. Do not build on it without one.
#
# The load-bearing consequence: "1 8 9" is not evidence that 2/4/12 registered.
# The bus census for that same run says nothing registered at all - no
# addressed subcommand at or below 0xef reached ANY node. Do not read that
# screen as naming the failures.
SCREEN_NAMED_ON_ST = 0x8


def load_segments(elf):
    """(rx, rw) as (file_off, file_size, vaddr) triples from program headers.

    The FIRST of each: those are the game's own. A program PAD has grown
    (longer display text, blip-free callouts) carries further ones after them,
    and keeping the last read the catalog out of the added piece, found
    nothing, and left the slot on the previous game's boards (PAD-2336)."""
    if elf[:4] != b"\x7fELF":
        raise SystemExit("not an ELF: %r" % elf[:4])
    if elf[4] != 1:
        raise SystemExit("not ELF32")
    e_phoff, = struct.unpack_from("<I", elf, 28)
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 42)
    rx = rw = None
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        p_type, p_offset, p_vaddr, _pa, p_filesz, _msz, p_flags, _al = \
            struct.unpack_from("<8I", elf, o)
        if p_type != 1:          # PT_LOAD
            continue
        if p_flags & 2:          # writable -> RW (.data)
            rw = rw or (p_offset, p_filesz, p_vaddr)
        else:                    # RX (text + rodata)
            rx = rx or (p_offset, p_filesz, p_vaddr)
    if not rx or not rw:
        raise SystemExit("missing LOAD segment (rx=%r rw=%r)" % (rx, rw))
    return rx, rw


def va_to_off(va, seg):
    off, size, base = seg
    if base <= va < base + size:
        return off + (va - base)
    return None


def in_seg(va, seg):
    return va_to_off(va, seg) is not None


def cstr(elf, off, cap=64):
    end = elf.find(b"\0", off, off + cap)
    if end < 0:
        return None
    s = elf[off:end]
    try:
        return s.decode("ascii")
    except UnicodeDecodeError:
        return None


def find_catalog(elf, rx, rw):
    """The board-model catalog: 0x14-stride records whose word0 points at a
    type-name string. Returns (base_file_off, entries) where entries[i] is the
    resolved type name or a part-number-bearing placeholder."""
    # All file offsets of known type-name strings, as their RX virtual addrs.
    anchors = {}
    for t in TYPE_NAMES:
        start = rx[0]
        while True:
            i = elf.find(t + b"\0", start, rx[0] + rx[1])
            if i < 0:
                break
            # left boundary: previous byte NUL or segment start, so
            # "ws2812pinnode" does not also anchor as "pinnode"
            if i == 0 or elf[i - 1] == 0:
                anchors[rx[2] + (i - rx[0])] = t.decode()
            start = i + 1
    if not anchors:
        raise SystemExit("no type-name strings in RX segment")

    # Scan RW for runs of 0x14-stride records with word0 in anchors.
    best = None
    data_lo, data_n = rw[0], rw[1]
    for off in range(data_lo, data_lo + data_n - 0x14, 4):
        va0, = struct.unpack_from("<I", elf, off)
        if va0 not in anchors:
            continue
        # walk backwards to the run's start
        base = off
        while base - 0x14 >= data_lo:
            v, = struct.unpack_from("<I", elf, base - 0x14)
            if v in anchors or _plausible_cat_entry(elf, base - 0x14, rx, rw):
                base -= 0x14
            else:
                break
        # walk forwards to the end
        end = off
        while end + 0x14 <= data_lo + data_n - 0x14:
            v, = struct.unpack_from("<I", elf, end + 0x14)
            if v in anchors or _plausible_cat_entry(elf, end + 0x14, rx, rw):
                end += 0x14
            else:
                break
        n = (end - base) // 0x14 + 1
        if n >= 8 and (not best or n > best[1]):
            best = (base, n)
        if best and off > best[0] + best[1] * 0x14:
            break
    if not best:
        raise SystemExit("no board-model catalog found")
    base, n = best
    entries = []
    for i in range(n):
        va0, = struct.unpack_from("<I", elf, base + i * 0x14)
        entries.append(anchors.get(va0))
    return base, entries


def catalog_part(elf, cat_base, idx, rx):
    """(part string, part value) of catalog row `idx`: the two words BEFORE
    the type-name anchor find_catalog() returns (see the module docstring).
    (None, 0) for a row with no readable part string."""
    off = cat_base + idx * 0x14 - 8
    if off < 0 or off + 8 > len(elf):
        return None, 0
    pstr_va, pval = struct.unpack_from("<2I", elf, off)
    po = va_to_off(pstr_va, rx) if pstr_va else None
    return (cstr(elf, po) if po is not None else None), pval


def _plausible_cat_entry(elf, off, rx, rw):
    """A catalog row whose type-name pointer is not one of the known anchors
    (reserved rows, CPU row): word0 and word3 look like RX string pointers,
    word1 like an RW pointer."""
    w0, w1, _f, w3, _h = struct.unpack_from("<5I", elf, off)
    return (in_seg(w0, rx) and in_seg(w1, rw) and
            (w3 == 0 or in_seg(w3, rx)))


def find_node_directory(elf, rx, rw, full=None):
    """Runs of 16-byte records {flags, handler(RX), name_cell(RW), w3} where
    byte2 of w3 is a node id < 64. Node records share a handler; the CPU
    record differs, so a run may carry at most a few distinct handlers.
    Returns list of (node_id, code) sorted by node id.

    Pass a list as `full` to also collect every field, as
    (node_id, code, flags, handler, name_cell, w3, file_off). The derivation
    itself needs only (id, code), but the FLAGS word is evidence - see
    REQUIRED_FLAG below - and re-scanning for it in a second script is the
    "two places defining one fact" this rig forbids.
    """
    data_lo, data_n = rw[0], rw[1]
    runs = []
    off = data_lo
    end_off = data_lo + data_n - 16
    while off <= end_off:
        rec = []
        o = off
        while o <= end_off:
            fl, hand, cell, w3 = struct.unpack_from("<4I", elf, o)
            nid = (w3 >> 16) & 0xFF
            code = w3 & 0xFFFF
            # w3's TOP byte is a per-node FLAG, not padding: star_wars node 8
            # carries 0x04 there and requiring zero broke the run at exactly
            # that record, silently costing 7 of its 13 nodes. Do not test it.
            if not (in_seg(hand, rx) and in_seg(cell, rw)
                    and nid < 64 and 0 < code < 0x100):
                break
            rec.append((nid, code, hand, fl, cell, w3, o))
            o += 16
        if len(rec) >= 5:
            # node ids must be unique and the handlers few
            ids = [r[0] for r in rec]
            if len(set(ids)) == len(ids) and len(set(r[2] for r in rec)) <= 3:
                runs.append(rec)
        off = o + 16 if o > off else off + 4
    if not runs:
        raise SystemExit("no node directory found")
    rec = max(runs, key=len)
    if full is not None:
        full.extend(sorted((nid, code, fl, hand, cell, w3, o)
                           for nid, code, hand, fl, cell, w3, o in rec))
    return sorted((nid, code) for nid, code, _h, _f, _c, _w, _o in rec)


def hex_inventory(hexdir):
    """{(type, class_index): (version_word, 'maj.min.patch', filename)}"""
    inv = {}
    if not hexdir or not os.path.isdir(hexdir):
        return inv
    pat = re.compile(r"^(.+)-([A-Za-z0-9_]+)-(\d+)_(\d+)_(\d+)\.hex$")
    for nm in os.listdir(hexdir):
        m = pat.match(nm)
        if not m:
            continue
        typ, cls_name = m.group(1), m.group(2)
        cls = CLASS_BY_NAME.get(cls_name)
        if cls is None:
            continue
        maj, mnr, pat_ = int(m.group(3)), int(m.group(4)), int(m.group(5))
        if maj > 255 or mnr > 255 or pat_ > 255:
            continue
        inv[(typ, cls)] = ((maj << 16) | (mnr << 8) | pat_,
                           "%d.%d.%d" % (maj, mnr, pat_), nm)
    return inv


def board_groups(elf, rx, rw, full):
    """{node: (group, name)} - each board's DEVICE-TABLE GROUP and its English
    name, from one find_node_directory(full=) walk (PAD-500).

    ★ A DEVICE ROW'S `group` IS ITS BOARD'S PLACE IN THIS DIRECTORY, counted
    from 1 in the order the records sit in the binary (not by node id). Read off
    the 58 binaries on this disk against every map coilmap.group_node() could
    derive for them: 212 of 223 measured groups agree, and the rest are Foo
    Fighters' 0x40 | node groups (65, 72, 73, 76 - another encoding, which
    agrees too read that way) and one group on each of sword_of_rage (8: the
    measured map says node 13, the place node 12, both TOPPER boards) and
    guardians_le 1.15 (9: 10 against 11, where the measured side is the
    ascending inference). So it is a strong fallback and not the authority:
    a reader takes a measured map first and asks this only where that has no
    answer. What it settles is the cabinet's own lighting, which no other
    source could place - on every title the directory runs Cabinet Lights
    (node 2, the expressive-lighting blades, group 1), QR Scanner (4, group 2),
    Topper Lights (14, group 3 - the universal topper), the CPU (0, group 4),
    the Cabinet (1, group 5), and then the title's own boards: Rush's speaker
    lights are group 6 at node 7, "Backbox Speaker Lights".
    """
    out = {}
    for k, (nid, _code, _fl, _hand, cell, _w3, _off) in enumerate(
            sorted(full, key=lambda r: r[6])):
        name = node_name(elf, rx, rw, cell) or ""
        name = "".join(c if " " <= c <= "~" else "?" for c in name).strip()
        out[nid] = (k + 1, name)
    return out


def derive(elf_path, hexdir, boards=None):
    """(rows, skipped) for this title's node directory. Pass a dict as
    `boards` to have it filled with board_groups() from the same walk."""
    elf = io.open(elf_path, "rb").read()
    rx, rw = load_segments(elf)
    cat_base, cat = find_catalog(elf, rx, rw)
    full = []
    nodes = find_node_directory(elf, rx, rw, full=full)
    groups = board_groups(elf, rx, rw, full)
    if boards is not None:
        boards.update(groups)
    inv = hex_inventory(hexdir)

    rows, skipped = [], []
    for nid, code in nodes:
        idx = code - 2                      # two reserved entries precede
        typ = cat[idx] if 0 <= idx < len(cat) else None
        if typ is None:
            # the CPU/bridge record and reserved rows land here - real nodes
            # always resolve to a type name
            skipped.append((nid, code, "no-type (CPU/bridge or reserved)"))
            continue
        # choose a class: the measured pair for this type first, then any
        # class with a KNOWN part id whose hex the title ships
        pick = None
        pref = CLASS_PREF.get(typ, CLASS_PREF_DEFAULT)
        name = (groups.get(nid) or (0, ""))[1] or ""
        if typ == "pinnode" and any(k in name for k in SETTINGS_BOARD_NAMES):
            pref = SETTINGS_BOARD_PREF
        for cls in pref:
            if (typ, cls) in inv and cls in PART_BY_CLASS:
                pick = cls
                break
        if pick is None:
            have = [c for (t, c) in inv if t == typ]
            skipped.append((nid, code,
                            "no-usable-class type=%s shipped=%s" %
                            (typ, [CLASS_NAMES.get(c, c) for c in have])))
            continue
        fw_word, fw_str, fname = inv[(typ, pick)]
        # node4 used to be forced to NODE4_FW_AS_READ here. WRONG, and the
        # misread stood for the rig's whole life: 124.107.0 was read off the
        # image BUFFER at flash 0x1008 ([nbhex]'s only path), but the game's
        # version reader 0x5a8644 takes a DIFFERENT branch when the image
        # node's [+32] selector is set - which it is on BOTH node4 images -
        # and grades against the parsed HEADER (the encrypted 06/07 records:
        # maj/min/patch at node+16/18/20, variant at node+26). Measured live
        # on the Heisei card 2026-08-22: header says 1.35.0 variant 0x03,
        # matching the FILENAME, and the 124.107.0 claim is why slot 4 has
        # graded status 7 = Checksum on every godzilla boot ever dumped -
        # which this LE build punishes with an endless "UPDATING NODE BOARD
        # RUNTIME" walk over attract. The filename rule is right for node4
        # too; nothing special-cases it any more.
        var = VARIANT_PRIOR.get(typ, VARIANT_DEFAULT)
        guess = typ not in VARIANT_PRIOR
        # THE STERN PART NUMBER of the board the directory expects here, from
        # the catalog row of its type (item 67). The shim answers it in the
        # f9 00 runtime-info reply; mando_le renders its holographic topper
        # only when node 12 reports the number its own catalog gives node
        # 12's type, 520-8530-XX. Zero when the row carries none.
        _pstr, partno = catalog_part(elf, cat_base, idx, rx)
        rows.append((nid, typ, code, PART_BY_CLASS[pick], pick, var,
                     fw_word, fw_str, fname, guess, partno))
    return rows, skipped


def source_id(elf_path, hexdir):
    """What a derived table was built FROM, as one line, from stat() alone.

    THE POINT IS TO SKIP A SCAN THAT CANNOT HAVE CHANGED ITS ANSWER.
    find_node_directory() walks the whole RW segment four bytes at a time,
    which is a few hundred milliseconds on an ordinary title and NINE SECONDS
    on rush_le, whose `.data` is 184.6 MB (godzilla_le's entire binary is 8.0).
    That walk runs on every single start of a card whose binary has not moved,
    so `--reuse` compares this line against the one in an existing table and
    copies it instead. Measured on rush_le 1.18.0: 11.2 s -> 0.05 s.

    ★ THE HEX FILES ARE PART OF THE SOURCE, not just the ELF. Half of every row
    here (variant, fw, hexver, hex) comes from the firmware images NEXT TO the
    binary, and PAD's own blip-free patch REWRITES those - so a key naming only
    the ELF would serve a table describing firmware that is no longer on the
    card. Names and sizes, not contents: a patched image changes size or name
    in practice, and reading 8 MB of hex to decide whether to skip a 9 s scan
    would give most of the saving back.

    Sizes rather than mtimes for the ELF, for the reason devicexy.binary_id()
    records: a card's files carry the IMAGE's mtimes, not the copy's, so a
    different card for the same title is routinely OLDER than the table built
    from a previous one and a timestamp never sees the swap.

    ★ THE HEXES ARE HASHED, NOT LISTED, BECAUSE THIS LINE HAS A C READER.
    Listing them by name spelled rush_le's header out to 604 bytes, and
    hwshim.c's nb_fident_load() reads this file through `char line[256]`: fgets
    would hand it the header in three pieces, of which only the first starts
    with the `#` that makes the parser skip it. The other two went on to the
    `node=` test and were saved only by the accident that a hex filename spells
    `node-` and `node4-` but never `node=`. The count stays in the clear so a
    reader can still see what was weighed.
    """
    try:
        parts = ["%s %d bytes" % (os.path.basename(elf_path),
                                  os.path.getsize(elf_path))]
    except (OSError, TypeError):
        return None
    hexes = []
    try:
        for nm in sorted(os.listdir(hexdir or "")):
            if nm.endswith(".hex"):
                hexes.append("%s:%d" % (nm, os.path.getsize(
                    os.path.join(hexdir, nm))))
    except OSError:
        return None
    parts.append("hex[%d files sha1:%s]"
                 % (len(hexes),
                    hashlib.sha1(",".join(hexes).encode()).hexdigest()[:12]))
    parts.append("rules[%s]" % RULES)
    return " ".join(parts)


def reuse(existing, out, elf_path, hexdir):
    """True when `existing` was derived from exactly this source and has been
    copied to `out`. Anything unexpected answers False and the caller derives,
    which is the safe direction: a re-derivation costs seconds, a wrong table
    costs the node identities the shim answers with."""
    want = source_id(elf_path, hexdir)
    if not want or not existing or not os.path.exists(existing):
        return False
    try:
        with io.open(existing, "r", encoding="ascii", errors="replace") as f:
            head = f.readline()
            # a v1 table has no group=/name= (PAD-500): derive once, so the
            # playfield's cabinet lights can find their boards
            if not head.startswith(HEADER + " "):
                return False
            if head.partition(" src=")[2].rstrip("\n") != want:
                return False
            body = head + f.read()
    except OSError:
        return False
    if "\nnode=" not in body and not body.startswith("node="):
        return False               # a table with no rows proves nothing
    if not out:
        sys.stdout.write(body)
        return True
    try:
        with io.open(out, "w", encoding="ascii", newline="\n") as w:
            w.write(body)
    except OSError:
        return False
    # SAY SO, because the caller's log line does. "8 boards derived from this
    # title's own node directory" is what watch.sh prints, and a table that was
    # copied was not derived this run - the reader who is trying to work out
    # why a board claims what it claims needs to know which start built it.
    sys.stdout.write("reused\n")
    return True


def emit(rows, skipped, elf_path, out, src=None, boards=None):
    w = io.open(out, "w", encoding="ascii", newline="\n") if out else sys.stdout
    # `src=` is LAST because it contains spaces - reuse() reads it as the rest
    # of the line, so nothing here may be appended after it.
    w.write("%s elf=%s nodes=%d src=%s\n"
            % (HEADER, os.path.basename(elf_path), len(rows), src or "unknown"))
    for (nid, typ, code, part, cls, var, fw, fw_str, fname, guess,
         partno) in rows:
        # `part=0x` is the MCU part id (an LPC chip id, the class key);
        # `partno=` is the Stern board part number x100. hwshim's parser
        # finds each by its own key, so the order here is for the reader.
        # `group=` and `name=` (PAD-500) go last, `name=` very last for its
        # spaces; the line stays well inside hwshim's 256-byte buffer.
        grp = (boards or {}).get(nid)
        w.write("node=%d type=%s code=%d part=0x%08x partno=%u class=%d "
                "variant=0x%02x%s fw=0x%06x hexver=%s hex=%s%s\n"
                % (nid, typ, code, part, partno, cls, var,
                   " variant_guess=1" if guess else "", fw, fw_str, fname,
                   " group=%d name=%s" % (grp[0], grp[1][:60]) if grp else ""))
    for nid, code, why in skipped:
        # a skipped board keeps its place too: the CPU is group 4 on every
        # title, and a board with no usable firmware class is still where
        # the device table's rows point
        grp = (boards or {}).get(nid)
        w.write("# skipped node=%d code=%d reason=%s%s\n"
                % (nid, code, why,
                   " group=%d name=%s" % (grp[0], grp[1][:60]) if grp else ""))
    if out:
        w.close()


def check_godzilla(rows):
    """The labelled example: godzilla's directory must reproduce hwshim's
    runtime-measured nb_idents[] claims EXACTLY - type, part, variant, fw.
    (fw 0x012300 in the C table is 1.35.0, which is also what the hex
    filenames carry, so filename-derived fw must equal it here.)"""
    want = {  # nid: (type, part, variant, fw)
        1:  ("pinnode",    0x00020023, 0x01, 0x012300),
        8:  ("pinnode",    0x00020023, 0x01, 0x012300),
        9:  ("pinnode",    0x00020023, 0x01, 0x012300),
        2:  ("ws2812node", 0x2C40102B, 0x05, 0x012300),
        7:  ("ws2812node", 0x2C40102B, 0x05, 0x012300),
        12: ("ws2812node", 0x2C40102B, 0x05, 0x012300),
        14: ("ws2812node", 0x2C40102B, 0x05, 0x012300),
        # node4: HEADER values (1.35.0 / 0x03), not the buffer misread
        # (124.107.0 / 0x98) hwshim's runtime table carried until 2026-08-22 -
        # so this check now pins the CORRECTED claim, not the historical one.
        4:  ("node4",      0x00140040, 0x03, 0x012300),
    }
    got = {r[0]: (r[1], r[3], r[5], r[6]) for r in rows}
    for nid, (typ, part, var, fw) in want.items():
        g = got.get(nid)
        if g != (typ, part, var, fw):
            raise SystemExit(
                "GODZILLA CHECK FAILED node %d: want %s/0x%08x/0x%02x/0x%06x "
                "got %r" % (nid, typ, part, var, fw, g))
    extra = set(got) - set(want)
    if extra:
        raise SystemExit("GODZILLA CHECK FAILED: unexpected nodes %s" % extra)
    print("godzilla check OK: %d nodes reproduce hwshim's measured claims "
          "exactly" % len(want))


def node_name(elf, rx, rw, cell):
    """The English name in a directory record's 5-language name cell
    ("Lower Playfield", "TOPPER (OPTIONAL)"), or None."""
    co = va_to_off(cell, rw)
    if co is None:
        return None
    p, = struct.unpack_from("<I", elf, co)
    po = va_to_off(p, rx)
    return cstr(elf, po) if po is not None else None


def dump(elf_path):
    """Print the directory and the catalog with every field, for reading by
    eye. This is the diagnostic half: derive() answers "what should the shim
    claim", this answers "what does the title actually say about its boards",
    which is what item 52 needed and what the flags table above was measured
    with. Run it on two titles and diff: that is how it earns its keep."""
    elf = io.open(elf_path, "rb").read()
    rx, rw = load_segments(elf)
    cat_base, cat = find_catalog(elf, rx, rw)
    full = []
    find_node_directory(elf, rx, rw, full=full)

    print("# nbdir dump elf=%s" % os.path.basename(elf_path))
    print("# catalog: %d rows at file offset 0x%x" % (len(cat), cat_base))
    for i, t in enumerate(cat):
        fl, = struct.unpack_from("<I", elf, cat_base + i * 0x14 + 8)
        pstr, pval = catalog_part(elf, cat_base, i, rx)
        print("cat[%2d] code=%-3d type=%-16s flags=%08x part=%-14s value=%09u"
              % (i, i + 2, t or "-", fl, pstr or "-", pval))
    print("# node directory: %d records at file offset 0x%x"
          % (len(full), full[0][6] if full else 0))
    for nid, code, fl, _hand, cell, w3, _o in full:
        idx = code - 2
        typ = cat[idx] if 0 <= idx < len(cat) else None
        print("node=%-3d code=%-3d type=%-14s flags=%08x%s w3=%08x name=%s"
              % (nid, code, typ or "-", fl,
                 " screen-named-on-ST" if fl == SCREEN_NAMED_ON_ST else "",
                 w3, node_name(elf, rx, rw, cell) or "?"))


def main(argv):
    elf_path = None
    hexdir = None
    out = None
    existing = None
    check = False
    want_dump = False
    it = iter(argv[1:])
    for a in it:
        if a == "--hexdir":
            hexdir = next(it)
        elif a == "--out":
            out = next(it)
        elif a == "--reuse":
            existing = next(it)
        elif a == "--check-godzilla":
            check = True
        elif a == "--dump":
            want_dump = True
        else:
            elf_path = a
    if not elf_path:
        raise SystemExit(__doc__)
    if want_dump:
        dump(elf_path)
        return
    if hexdir is None:
        hexdir = os.path.dirname(os.path.abspath(elf_path))
    # --reuse is checked BEFORE --check-godzilla so the labelled example keeps
    # deriving for real: `nbdir.py --check-godzilla` is the test, and a test
    # that can be answered out of a cache is not one.
    if existing and not check and reuse(existing, out, elf_path, hexdir):
        return
    boards = {}
    rows, skipped = derive(elf_path, hexdir, boards=boards)
    if check:
        check_godzilla(rows)
    emit(rows, skipped, elf_path, out, source_id(elf_path, hexdir), boards)


if __name__ == "__main__":
    main(sys.argv)
