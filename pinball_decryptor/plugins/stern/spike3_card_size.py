"""PAD-2509: build a Stern Spike 3 card for a bigger SD card (the Spike 3 side of
:mod:`.card_size`, whose words, refusal and free-space arithmetic it uses).

Stern writes every Spike 3 card from one 64 GB layout: a boot partition, two LUKS2 system
partitions, then an extended partition with /connectivity (p5) and /games (p6).  /games is
the last thing on the card, so making room there moves nothing: the three table entries that
say how long it is get bigger (the extended partition in the MBR, the link to p6 in the first
EBR, p6 itself in the second), the image gets longer, and resize2fs grows the filesystem
through the decrypted volume.  The LUKS header stays as it is: its data segment is
"dynamic", as long as its partition, and the machine unlocks it without naming a size.

Only the boot image is signed, not the tables, and the machine's own start-up unlocks p6,
checks it and mounts it read-only whatever its size.
"""

from __future__ import annotations

import collections
import os
import struct
import time

from . import card_size as _cs
from . import spike3 as _s3
from .card_size import CardSizeError, Cancelled, a_words, size_words, supported

SECTOR = 512
#: Stern's image, in bytes: every Spike 3 title's.
STERN = 61_924_705_792
#: The sizes a card can have, smallest first.  The two bigger ones are Stern's image twice and
#: four times over, which leaves the same margin its own has on a card sold at that size.
CARD_SIZES = collections.OrderedDict([
    ("64G", STERN), ("128G", 2 * STERN), ("256G", 4 * STERN)])
#: The sizes a build can be asked to grow to.
CHOICES = ("128G", "256G")

Layout = collections.namedtuple(
    "Layout", "size laid_out ext_start ext_count ebr2 link_count p6_start p6_count")
# size       the file's size in bytes
# laid_out   where the last partition ends, in bytes
# ext_*      the extended partition (its start is the first EBR's sector)
# ebr2       the sector of the EBR that names p6
# link_count the length the first EBR's link to it gives
# p6_*       the games partition


def requested():
    """The bigger size the build is asked for, or ``None``.  The Write tab's setting is one for
    both kinds of card: a Spike 2 size left there means "same as the original" here."""
    v = os.environ.get(_cs.ENV, "")
    return v if v in CHOICES and supported() else None


def size_of(layout):
    """The name of the size *layout* is laid out for, or ``None`` when it is not one of ours."""
    return next((c for c, n in CARD_SIZES.items() if n == layout.laid_out), None)


def read_layout(f):
    """The :class:`Layout` of the open Spike 3 card *f*.  Raises :class:`CardSizeError` for a
    card laid out any other way than Stern's (or one PAD has grown before)."""
    def odd(why):
        return CardSizeError("its partitions are not laid out the way Stern's Spike 3 cards "
                             "are (%s)" % why)
    f.seek(0, os.SEEK_END)
    size = f.tell()
    parts = _s3.parse_partitions(f)
    # parity: dispatch, card_size.read_layout reads a Spike 2 card
    if not _s3.is_spike3_card_parts(parts):
        raise CardSizeError("it is not a Stern Spike 3 card")
    if [p["index"] for p in parts] != [1, 2, 3, 4, 5, 6]:
        raise odd("%d partitions" % len(parts))
    ext, p5, p6 = parts[3], parts[4], parts[5]
    if ext["ptype"] not in _cs.EXT_TYPES or not p6["luks"]:
        raise odd("no encrypted games partition at the end")
    f.seek(ext["start_lba"] * SECTOR)
    link = f.read(SECTOR)[446 + 16: 446 + 32]
    rel, link_count = struct.unpack_from("<II", link, 8)
    ebr2 = ext["start_lba"] + rel
    end = p6["start_lba"] + p6["sectors"]
    if (p5["start_lba"] + p5["sectors"] > ebr2 or p6["start_lba"] <= ebr2
            or max(p["start_lba"] + p["sectors"] for p in parts) != end):
        raise odd("the games partition is not the last one")
    if ebr2 + link_count != end or ext["start_lba"] + ext["sectors"] != end:
        raise odd("its partition tables do not agree")
    if size < end * SECTOR:
        raise CardSizeError("the file ends before its last partition does, so it is not a "
                            "whole card")
    return Layout(size, end * SECTOR, ext["start_lba"], ext["sectors"], ebr2, link_count,
                  p6["start_lba"], p6["sectors"])


def _dynamic(f, layout):
    """Raise unless the games volume takes its length from its partition, the way Stern makes
    it: a fixed one would not see the new room."""
    seg = _s3.read_luks_header(f, layout.p6_start).segment("0")
    if seg.get("size") != "dynamic":
        raise CardSizeError("its encrypted games partition has a fixed length")


def plan(layout, target):
    """The :class:`Layout` of the card grown to *target*, or ``None`` when it is that big
    already."""
    d = (CARD_SIZES[target] - layout.laid_out) // SECTOR
    if d <= 0:
        return None
    laid = layout.laid_out + d * SECTOR
    return layout._replace(size=max(layout.size, laid), laid_out=laid,
                           ext_count=layout.ext_count + d, link_count=layout.link_count + d,
                           p6_count=layout.p6_count + d)


def target_for(original_path, target=None):
    """The size a build of *original_path* comes out at when *target* (or the build option,
    when None) is asked for, or ``None`` when the card does not grow.  Raises
    :class:`CardSizeError` when it can't be grown."""
    target = target or requested()
    if target not in CHOICES:
        return None
    try:
        with _s3.open_card_file(original_path) as f:
            layout = read_layout(f)
            _dynamic(f, layout)
    except (CardSizeError, ValueError, KeyError) as e:
        raise CardSizeError("This card can't be built for %s SD card: %s."
                            % (a_words(target), e)) from None
    return target if plan(layout, target) else None


def tools_here():
    """Raise :class:`CardSizeError` (the reason) unless this computer can grow a card."""
    from ...core import ext4_grow
    if not ext4_grow.luks_userspace():
        _cs._E2fs()
        return
    from ...core.executor import create_executor
    ex = create_executor()
    ok, msg = ex.check_available()
    if not ok:
        raise CardSizeError(msg)
    try:
        out = ex.run("command -v resize2fs >/dev/null && command -v e2fsck >/dev/null && "
                     "echo tools", timeout=120)
    except Exception as e:  # noqa: BLE001 - CommandError / timeout
        out = str(e)
    if "tools" not in out:
        raise CardSizeError("it has no tool to grow a filesystem (e2fsprogs' resize2fs)")


def check_tools(target):
    """:func:`tools_here`, said as the refusal of a build for *target*."""
    try:
        tools_here()
    except CardSizeError as e:
        raise CardSizeError("This card can't be built for %s SD card on this computer: %s."
                            % (a_words(target), e)) from None


def preflight(original_path, target, tools=True):
    """Everything :func:`expand_image` needs, checked before the card is copied.  Returns the
    size the build will come out at (``None``: the original's own)."""
    t = target_for(original_path, target)
    if t and tools:
        check_tools(t)
    return t


def offered(original_path):
    """The bigger sizes *original_path* can be built for on this computer."""
    out = []
    for c in CHOICES if supported() else ():
        try:
            if target_for(original_path, c):
                out.append(c)
        except (CardSizeError, OSError):
            continue
    return out


# ---------------------------------------------------------------------------
# room
# ---------------------------------------------------------------------------

def usable_bytes(reader, part_bytes=None, segment=0):
    """Bytes a build may still put on the games filesystem *reader* is open on, once its
    partition is *part_bytes* long (as it is now when None)."""
    space = _cs.p3_space(reader)
    nb = (part_bytes - segment) // space.block_size if part_bytes else None
    return _cs.usable_blocks(space, nb) * space.block_size


def room(reader, original_path):
    """``(current, {size: usable bytes})`` of the card at *original_path*, whose games volume
    *reader* is open on: its own size first (*current*, ``None`` for one that is not ours and
    then not listed), then the bigger ones this computer can grow it to."""
    with _s3.open_card_file(original_path) as f:
        layout = read_layout(f)
        segment = int(_s3.read_luks_header(f, layout.p6_start).segment("0")["offset"])
    own = size_of(layout)
    out = collections.OrderedDict()
    if own:
        out[own] = usable_bytes(reader)
    for c in offered(original_path):
        out[c] = usable_bytes(reader, plan(layout, c).p6_count * SECTOR, segment)
    return own, out


def probe(path):
    """What the Write tab's SD card size control needs to know about the Spike 3 card at *path*,
    in the shape of its Spike 2 probe (webui/tabs/write.py): ``None`` for a file that is not one
    or is laid out another way.  Its games partition is encrypted, so without the card's key
    there are sizes but no figures for the room."""
    from . import spike3_card
    from .ext4 import Ext4Reader
    try:
        with _s3.open_card_file(path) as f:
            layout = read_layout(f)
    except (CardSizeError, OSError, ValueError, KeyError):
        return None
    why = {}
    for c in CHOICES:
        try:
            at = target_for(path, c)
            why[c] = (at, "", plan(layout, at).size if at else None)
        except CardSizeError as e:
            why[c] = (None, str(e), None)
    by_size = {}
    try:
        with spike3_card.open_games(path) as vol:
            by_size = dict(room(Ext4Reader(vol, 0, vol.size), path)[1])
    except Exception:  # noqa: BLE001 - no key for this card, or it can't be read: no figures
        pass
    return {"own": size_of(layout), "size": layout.size, "why": why, "room": by_size,
            "fit": None, "laid_out": layout.laid_out}


def smallest_fit(need, by_size, above=None):
    """The smallest size of *by_size* (:func:`room`) that is bigger than *above* and holds
    *need* bytes, or ``None``."""
    floor = CARD_SIZES.get(above, 0)
    return next((c for c, have in by_size.items()
                 if c in CHOICES and CARD_SIZES[c] > floor and need <= have), None)


class WontFit(_cs.WontFit):
    """A Spike 3 build that does not fit its card: :class:`.card_size.WontFit` (so the app's
    one-click "build it for a bigger card" takes it) with the Spike 3 sizes and words."""

    SIZES = CARD_SIZES
    OFFERED = CHOICES

    @staticmethod
    def target_for(original_path, size):
        return target_for(original_path, size)

    def _sentence(self):
        w = size_words
        floor = "at least " if self.early else ""
        msg = ("This build does not fit the card. It adds %s%s and the card's games partition "
               "has %s free%s, so it is %s%s too big."
               % (floor, w(self.need), w(self.avail),
                  " on %s SD card" % a_words(self.at) if self.at else "",
                  floor, w(self.need - self.avail)))
        if self.fits and self.fixed:
            msg += (" The port builds it again for %s SD card, so the machine needs an SD card "
                    "that big." % a_words(self.fits))
        elif self.fits:
            msg += (" Build it for %s SD card if the SD card in the machine is that big or "
                    "bigger (SD card size on the Write tab: %s free there). Otherwise use fewer "
                    "or smaller replacements." % (a_words(self.fits), w(self.fits_room)))
        elif self.largest:
            msg += (" Even %s SD card has only %s free there, so use fewer or smaller "
                    "replacements." % (a_words(self.largest), w(self.largest_room)))
        else:
            msg += " Use fewer or smaller replacements."
        big = [(n, rel) for n, rel in self.items if n > 0][:5]
        if big:
            msg += " Biggest: %s." % ", ".join("%s (+%s)" % (rel, w(n)) for n, rel in big)
        return msg


def wont_fit(need, avail, items, by_size, at=None, current=None, early=False):
    """The :class:`WontFit` for a build that adds *need* bytes where *avail* are free.
    *by_size*, *current*: :func:`room`'s answer.  *at*: the size the build grows the card to."""
    measured = at or current
    fits = smallest_fit(need, by_size, above=measured)
    bigger = [c for c in by_size if CARD_SIZES[c] > CARD_SIZES.get(measured, 0) and c in CHOICES]
    largest = bigger[-1] if bigger and not fits else None
    return WontFit(need, avail, items, fits=fits, fits_room=by_size.get(fits),
                   largest=largest, largest_room=by_size.get(largest), at=at,
                   fixed=_cs.size_fixed(), early=early, current=measured)


# ---------------------------------------------------------------------------
# the expansion
# ---------------------------------------------------------------------------

def _set_count(f, lba, entry, count):
    """Set the length of partition-table *entry* (0-based) in the sector at *lba*."""
    f.seek(lba * SECTOR)
    sec = bytearray(f.read(SECTOR))
    struct.pack_into("<I", sec, 446 + 16 * entry + 12, int(count))
    f.seek(lba * SECTOR)
    f.write(bytes(sec))


def write_tables(f, new):
    """Make the open card *f* the length *new* says and point its tables at it.  The MBR goes
    last: until then Linux still sees the partition it saw."""
    f.seek(0, os.SEEK_END)
    _cs._grow_file(f, f.tell(), new.size)
    f.flush()
    os.fsync(f.fileno())
    _set_count(f, new.ebr2, 0, new.p6_count)
    _set_count(f, new.ext_start, 1, new.link_count)
    f.flush()
    os.fsync(f.fileno())
    _set_count(f, 0, 3, new.ext_count)
    f.flush()
    os.fsync(f.fileno())
    if read_layout(f) != new:
        raise CardSizeError("the rewritten partition tables do not read back as planned")


def _file_blocks(vol):
    """``{path: (size, where it sits)}`` for every file on the open games volume *vol*."""
    from .ext4 import Ext4Reader
    r = Ext4Reader(vol, 0, vol.size)
    return {p: (int(n.get("size") or 0), r.mapped_ranges(n) if n.get("size") else None)
            for p, _i, n in r.iter_regular_files(min_size=0)}


def expand_image(path, target, key_source=None, log=None, cancel=None):
    """Grow the Spike 3 card image at *path* IN PLACE to *target*.  Returns True when it grew,
    False when it was that big already.  Raises :class:`CardSizeError` (:class:`Cancelled` when
    *cancel* says so); the image has to be thrown away then."""
    from . import spike3_card
    from ...core import ext4_grow
    log = log or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)
    t0 = time.monotonic()
    with open(_cs._lp(path), "r+b") as f:
        old = read_layout(f)
        _dynamic(f, old)
        new = plan(old, target)
        if new is None:
            return False
        with spike3_card.open_games(path, key_source=key_source) as vol:
            luks = {"key": vol.master_key, "offset": vol.segment_offset,
                    "sector_size": vol._sector,
                    "cipher": vol.header.segment("0")["encryption"]}
            before = _file_blocks(vol)
        log("Making the card %s card: the games partition grows from %s to %s."
            % (a_words(target), size_words(old.p6_count * SECTOR),
               size_words(new.p6_count * SECTOR)), "info")
        write_tables(f, new)
    if cancel():
        raise Cancelled("cancelled")
    part = new.p6_count * SECTOR
    grown = part - luks["offset"]

    def steps(dev, undo, epoch):
        return ['echo "PAD_E2 loop 0"'] + _cs.resize_steps(dev, grown, epoch, undo=undo)
    try:
        ext4_grow.run_on_luks_device(
            path, new.p6_start * SECTOR, steps, luks, part, log=log,
            check=lambda out: _cs.check_steps(_cs.parse_steps(out)))
    except ext4_grow.Ext4GrowError as e:
        raise CardSizeError("the games partition could not be grown: %s" % e) from e
    with open(_cs._lp(path), "rb") as f:
        if read_layout(f) != new:
            raise CardSizeError("the partition tables do not read back as planned after the "
                                "games partition grew")
    with spike3_card.open_games(path, key_source=key_source) as vol:
        after = _file_blocks(vol)
    moved = next((p for p in sorted(before) if after.get(p) != before[p]), None)
    if moved or len(after) != len(before):
        raise CardSizeError("growing the games partition moved a file on it (%s)"
                            % (moved or "a new one appeared"))
    log("The card is %s card now (%s). All %d files on it are where they were."
        % (a_words(target), _cs._fmt(time.monotonic() - t0), len(before)), "success")
    return True
