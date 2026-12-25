"""PAD-2457: how a card rewrite knows that what it left alone is still what it checked last time.

After a write that finished, the app remembers each chunk's hash (PAD-1584, ``rawdevice.CardRecord``) and puts a MARK on
the card: 48 random-looking bytes that name that one record.  The next write takes a chunk's place on the card as read
already only when nothing can have changed it since:

* the mark is there, so no whole-card write by anything else came after ours (one rewrites the gap it sits in, and
  this app removes it before its own first write and puts a new one on last);
* the partition table is the one recorded;
* the partition the chunk is in has the same WITNESS: the parts of a filesystem's own header that a writable mount
  moves.  The machine checks its filesystems at each boot, which moves others (write time, kilobytes written), so
  those are left out: a card back from the machine is not a changed card;
* and the chunk was read back, or compared, when it was recorded.

Anything else (the FAT boot partition, gaps, unknown filesystems, changed partitions) is read and compared as before.

NOT CAUGHT, and what "Check the whole card" is for: a backup of a marked card that another tool changed and wrote back,
and an older version of this app on another PC patching files in place.  Neither moves anything looked at here."""

import bisect
import hashlib
import json
import os
import struct

MAGIC = b"PADCARD1"
MARK_LEN = 48
SECTOR = 512
#: how many sectors before the first partition are looked at for a free one
_WINDOW = 128
#: a partition's first bytes are never trusted, always read
HEAD = 1 << 20
#: where the mark goes in sector 0 of a card with no gap: past every field a FAT boot sector has, so nothing takes the
#: sector for one
BOOT_AT = 256
_EXTENDED = (0x05, 0x0F, 0x85)


def new_mark():
    rnd = os.urandom(16)
    return MAGIC + rnd + hashlib.sha256(MAGIC + rnd).digest()[:MARK_LEN - len(MAGIC) - 16]


def is_mark(buf):
    buf = bytes(buf[:MARK_LEN])
    return (len(buf) == MARK_LEN and buf.startswith(MAGIC)
            and hashlib.sha256(buf[:24]).digest()[:MARK_LEN - 24] == buf[24:])


def _primaries(read):
    from .rawdevice import _mbr_primaries
    return _mbr_primaries(read(0, SECTOR))


def _gap(read):
    """``(offset, bytes)`` of the end of the gap before the first partition; ``(0, b"")`` when there is none."""
    prim = _primaries(read)
    first = min((lba for _i, _t, lba, _c in prim), default=0)
    if first < 2 or read(SECTOR, 8) == b"EFI PART":
        return 0, b""
    lo = max(1, first - _WINDOW)
    return lo * SECTOR, read(lo * SECTOR, (first - lo) * SECTOR)


def find(read):
    """``[(offset, mark)]`` of every mark on the card or in the image; *read(offset, length)* returns its bytes."""
    out = []
    head = read(BOOT_AT, MARK_LEN)
    if is_mark(head):
        out.append((BOOT_AT, bytes(head)))
    at, gap = _gap(read)
    for o in range(0, len(gap), SECTOR):
        if is_mark(gap[o:o + MARK_LEN]):
            out.append((at + o, bytes(gap[o:o + MARK_LEN])))
    return out


def place(read):
    """Where a mark can go without touching anything in use, or None: the last empty sector before the first
    partition, else (a card with no gap, Spike 3) the boot-code area of sector 0 when it is empty."""
    if not _primaries(read):
        return None
    at, gap = _gap(read)
    for o in range(len(gap) - SECTOR, -1, -SECTOR):
        sec = gap[o:o + SECTOR]
        if is_mark(sec):
            sec = sec[MARK_LEN:]
        if not any(sec):
            return at + o
    if gap:
        return None
    boot = blank(read(0, 440), 0, find(read))
    return None if any(boot) else BOOT_AT


def blank(buf, at, marks):
    """*buf*, the bytes from offset *at*, with every mark of *marks* (:func:`find`) in it zeroed."""
    for pos, mark in marks:
        lo, hi = max(at, pos), min(at + len(buf), pos + len(mark))
        if lo < hi:
            out = bytearray(buf)
            out[lo - at:hi - at] = bytes(hi - lo)
            buf = bytes(out)
    return buf


def blanking(read, marks=None):
    """*read* of an image or a card, giving zeroes where it holds a mark: a mark belongs to one card, so it is never
    copied into an image, nor out of one."""
    known = [marks]

    def blanked(pos, n):
        if known[0] is None:                # on the thread that reads the card
            known[0] = find(read)
        return blank(read(pos, n), pos, known[0])
    return blanked


def layout(read):
    """``[[type, offset, length]]`` in bytes of every partition, the logical ones included; ``[]`` for no table."""
    from .rawdevice import _ebr_chain
    out = []
    for _i, ptype, lba, count in _primaries(read):
        out.append([ptype, lba * SECTOR, count * SECTOR])
        if ptype in _EXTENDED:
            out += [[lt, ls * SECTOR, lc * SECTOR]
                    for _e, lt, ls, lc in _ebr_chain(lambda s: read(s * SECTOR, SECTOR), lba)]
    return out


def _ext_witness(read, off, sb):
    """The fields of an ext superblock a writable mount moves, and the block group descriptors (an offline edit moves
    their counts).  LEFT OUT because a boot check moves them on an unchanged filesystem (measured, e2fsck -p): the
    write time (0x30) and the kilobytes written (0x178).  A journal waiting to be replayed is no reason to give up (Cactus Canyon's own image has
    one): the flag is in the features, so a replay moves it, and a mount moves its time and count."""
    incompat = struct.unpack_from("<I", sb, 0x60)[0]
    blocks, first, log_bs = (struct.unpack_from("<I", sb, o)[0] for o in (0x04, 0x14, 0x18))
    per_group = struct.unpack_from("<I", sb, 0x20)[0]
    if not per_group or log_bs > 6 or blocks <= first:
        return None
    bs = 1024 << log_bs
    desc = struct.unpack_from("<H", sb, 0xFE)[0] if incompat & 0x80 else 32
    size = -(-(blocks - first) // per_group) * max(desc, 32)
    if size > 4 << 20:
        return None
    groups = read(off + (first + 1) * bs, size)
    if len(groups) != size:
        return None
    h = hashlib.sha256(b"ext")
    h.update(sb[0x68:0x78])                               # uuid
    h.update(sb[0x04:0x08] + sb[0x0C:0x14])               # blocks, free blocks, free inodes
    h.update(sb[0x2C:0x30] + sb[0x34:0x36] + sb[0x40:0x44])   # mount time, mount count, last full check
    h.update(sb[0x5C:0x68])                               # features
    h.update(groups)
    return h.hexdigest()


def _luks_witness(read, off, head):
    """The LUKS header, and the encrypted bytes over the inner filesystem's superblock: the same key and place give the
    same bytes, so they move when the superblock does."""
    version = struct.unpack_from(">H", head, 6)[0]
    if version == 1:
        inner = struct.unpack_from(">I", head, 104)[0] * SECTOR
        header = head[:4096]
    elif version == 2:
        header = read(off, 16384)
        try:
            meta = json.loads(header[4096:].split(b"\0", 1)[0].decode("utf-8"))
            inner = min(int(s["offset"]) for s in meta["segments"].values())
        except (KeyError, TypeError, ValueError):
            return None
    else:
        return None
    body = read(off + inner, 4096)
    if len(body) != 4096:
        return None
    return hashlib.sha256(b"luks" + header + body).hexdigest()


def cuts(parts, sector=SECTOR):
    """Where a write is cut into chunks besides every 16 MiB, as sorted offsets: at each partition's start and end and
    after its :data:`HEAD`.  A chunk is then in one partition, and only the head is read again when nothing changed."""
    out = set()
    for ptype, off, length in parts:
        if ptype not in _EXTENDED:
            out.update(p for p in (off, off + HEAD, off + length) if p % sector == 0)
    return sorted(out)


def split(spans, step, at=()):
    """*spans* ``[(offset, length)]`` cut at every multiple of *step* and at the offsets *at* (sorted), so the same part
    of a card is the same chunk whatever is free around it."""
    out = []
    for off, length in spans:
        pos, end = off, off + length
        while pos < end:
            stop = min(end, pos - pos % step + step)
            i = bisect.bisect_right(at, pos)
            if i < len(at):
                stop = min(stop, at[i])
            out.append((pos, stop - pos))
            pos = stop
    return out


def witness(read, off, length):
    """What says the partition at *off* has not been written to, as a hex digest; None when nothing can."""
    if length < 65536:
        return None
    head = read(off, 4096)
    if len(head) < 4096:
        return None
    if head[:6] == b"LUKS\xba\xbe":
        return _luks_witness(read, off, head)
    sb = head[1024:2048]
    if sb[0x38:0x3A] == b"\x53\xef":
        return _ext_witness(read, off, sb)
    return None


def witnesses(read, parts):
    """``{offset: digest}`` for the partitions of *parts* (:func:`layout`) that have a :func:`witness`."""
    out = {}
    for ptype, off, length in parts:
        w = None if ptype in _EXTENDED else witness(read, off, length)
        if w is not None:
            out[off] = w
    return out
