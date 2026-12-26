"""Edit a card's game partition without moving the partition (PAD-2332).

A Chicago Gaming installer card holds the game three layers down: a partition
(P3, ext4), a file on it (``/emmc.img``), and a partition (ext4) inside that
file.  Writing used to copy the whole card and then carry P3, the file and the
inner partition out to a scratch folder and back again, 10 to 25 GB of disk
traffic to change one sound.

Every byte of the inner partition has a fixed place on the card, though,
because ``emmc.img`` is fully allocated.  So:

1. :class:`Stage` makes a SPARSE file that stands in for a partition.  It
   holds only the BOOKKEEPING, that is every block in use except the data of
   regular files, a few hundred MB at most.  ``debugfs`` and ``e2fsck`` read
   and write nothing else, apart from the files they are asked to add, whose
   data then lies in the stage too.
2. :func:`changes` compares the edited stage with the original and names the
   blocks that differ, plus the data of the files that were written.
3. :class:`Delta` turns those into ranges of the CARD, and writes them.

A build is then *the original plus a delta*.  The delta is always worked out
from the original, with the tools' clock held still, so it is the same bytes
whether it lands on a fresh copy of the original or on the last build (which
first gets the original's bytes back wherever the last delta wrote and this
one does not).

.. warning:: A regular file's data is NOT on the stage unless this build wrote
   it; it reads as zeros.  Read a card file through the original instead
   (``WritePipeline._card_file``), never with ``debugfs dump`` on a stage.
"""

import bisect
import hashlib
import os
import struct
import threading
from concurrent.futures import ThreadPoolExecutor

from ...core import sparse_card
from ..stern.ext4 import Ext4Error, Ext4Reader

#: Delta ranges are cut where the card's offset crosses a multiple of this, so
#: a change in one place leaves the ranges around it, and their digests, alone.
CELL = 1 << 20
_IO = 4 << 20
#: Blocks this close together are read in one go (a hard disk's seek costs
#: more than reading past them).
_GAP = 256 << 10

_S_IFREG = 0x8000
_EXTENTS_FL = 0x80000
_EA_INODE_FL = 0x200000
_INLINE_DATA_FL = 0x10000000


class Unsupported(Exception):
    """This card can't be edited in place; build it the long way.  The message
    is the reason, in a form the log can print."""


class MappedFile:
    """A stretch of bytes scattered over a file, seen as one file.

    *runs* are ``(offset here, offset in f, length)``.  Read only.  With
    *holes*, a stretch no run covers is a hole: it reads as zeros, and
    :meth:`pieces` gives it ``None`` for a place (an older PAD build left
    such holes in emmc.img where a file was all zeros)."""

    def __init__(self, f, runs, size, holes=False):
        self.f = f
        self.holes = holes
        if holes:
            whole_, at = [], 0
            for off, disk, n in sorted(runs, key=lambda r: r[0]):
                if off > at:
                    whole_.append((at, None, off - at))
                whole_.append((off, disk, n))
                at = off + n
            if at < size:
                whole_.append((at, None, size - at))
            runs = whole_
        self.runs = sorted(runs, key=lambda r: r[0])
        self.size = size
        self._starts = [r[0] for r in self.runs]
        self._pos = 0
        at = 0
        for off, _disk, n in self.runs:
            if off != at:
                raise Unsupported("part of the game partition has no place "
                                  "on the card")
            at += n
        if at < size:
            raise Unsupported("part of the game partition has no place on "
                              "the card")

    def pieces(self, off, n):
        """``[off, off+n)`` as ``(offset in f, length)`` pieces, in order."""
        i = bisect.bisect_right(self._starts, off) - 1
        while n > 0:
            start, disk, length = self.runs[i]
            take = min(n, start + length - off)
            yield (None if disk is None else disk + off - start), take
            off += take
            n -= take
            i += 1

    def part(self, start, size):
        """The partition at *start* in this file, as a file of its own."""
        if start < 0 or start + size > self.size:
            raise Unsupported("the game partition runs past the end of the "
                              "file that holds it")
        runs, at = [], 0
        for disk, n in self.pieces(start, size):
            runs.append((at, disk, n))
            at += n
        return MappedFile(self.f, runs, size, self.holes)

    def seek(self, off):
        self._pos = off

    def read(self, n):
        n = max(0, min(n, self.size - self._pos))
        out = []
        for disk, take in self.pieces(self._pos, n):
            if disk is None:
                out.append(bytes(take))
                continue
            self.f.seek(disk)
            out.append(self.f.read(take))
        self._pos += n
        return out[0] if len(out) == 1 else b"".join(out)

    def read_at(self, off, n):
        self.seek(off)
        b = self.read(n)
        if len(b) != n:
            raise Unsupported("the card is shorter than its partition table "
                              "says")
        return b


def whole(f, size):
    """*f* itself, from its first byte, as a :class:`MappedFile`."""
    return MappedFile(f, [(0, 0, size)], size)


_BITS = [bytes((b >> i) & 1 for i in range(8)) for b in range(256)]


def _runs_of(marks):
    """The runs of 1 in *marks* (a byte per block): ``(first, count)``."""
    out = []
    i = marks.find(1)
    while i >= 0:
        j = marks.find(0, i)
        if j < 0:
            j = len(marks)
        out.append((i, j - i))
        i = marks.find(1, j)
    return out


def _either(a, b):
    n = len(a)
    return bytearray((int.from_bytes(a, "little")
                      | int.from_bytes(b, "little")).to_bytes(n, "little"))


class Bookkeeping:
    """What an ext4 partition says about itself: which blocks are in use for
    anything but regular files' data (``use``, a byte per block) and the inode
    of every regular file (``files``, number -> raw bytes).

    *sink*, when given, is handed every ``(offset, bytes)`` read on the way,
    so staging a partition reads it only once."""

    def __init__(self, src, sink=None, cancel=None):
        self.src = src
        self._sink = sink
        self._cancel = cancel or (lambda: None)
        sb = src.read_at(1024, 1024)
        if sb[0x38:0x3A] != b"\x53\xEF":
            raise Unsupported("a partition on it is not ext4")
        u32 = lambda o: struct.unpack_from("<I", sb, o)[0]      # noqa: E731
        u16 = lambda o: struct.unpack_from("<H", sb, o)[0]      # noqa: E731
        compat, incompat, ro = u32(0x5C), u32(0x60), u32(0x64)
        if incompat & 0x10 or ro & 0x200 or compat & 0x200:
            # meta_bg, bigalloc, sparse_super2: block groups laid out in ways
            # no card of this maker uses, and that this does not read
            raise Unsupported("its filesystem is laid out in a way this app "
                              "does not edit in place")
        self.block_size = bs = 1024 << u32(0x18)
        self.first = first = u32(0x14)
        # the latest time the filesystem itself knows: the clock the tools are
        # given, so what they write is the same whenever the build runs
        self.clock = max(1, u32(0x2C), u32(0x30), u32(0x40))
        wide = incompat & 0x80
        self.blocks = u32(4) | ((u32(0x150) << 32) if wide else 0)
        if self.blocks * bs > src.size:
            raise Unsupported("its filesystem says it is larger than the "
                              "partition that holds it")
        desc = max(32, u16(0xFE)) if wide else 32
        self.per_group = bpg = u32(0x20)
        self.inodes_per_group = ipg = u32(0x28)
        self.inode_size = isz = u16(0x58) or 128
        groups = (self.blocks - first + bpg - 1) // bpg
        gdt_blocks = (groups * desc + bs - 1) // bs
        itable = (ipg * isz + bs - 1) // bs
        self.reader = Ext4Reader(src, 0, src.size)

        use = bytearray(self.blocks)
        fixed = [(0, first + 1 + gdt_blocks + u16(0xCE))]
        for g in range(1, groups):
            if not ro & 1 or _has_backup(g):
                fixed.append((first + g * bpg, 1 + gdt_blocks + u16(0xCE)))
        gdt = src.read_at((first + 1) * bs, groups * desc)
        want, plan = [], []
        for g in range(groups):
            d = gdt[g * desc:(g + 1) * desc]
            bb, ib, it = struct.unpack_from("<III", d)
            if desc >= 64:
                hi = struct.unpack_from("<III", d, 0x20)
                bb, ib, it = (lo | (h << 32)
                              for lo, h in zip((bb, ib, it), hi))
            flags = struct.unpack_from("<H", d, 0x12)[0]
            if max(bb, ib, it + itable - 1) >= self.blocks:
                raise Unsupported("its filesystem's own index is damaged")
            plan.append((g, bb, ib, it, flags))
            want += [(bb, 1), (ib, 1), (it, itable)]
        read = self._fetch(want)
        self.files = {}
        regular = []
        for g, bb, ib, it, flags in plan:
            base = first + g * bpg
            n = min(bpg, self.blocks - base)
            if not flags & 2:
                use[base:base + n] = b"".join(
                    map(_BITS.__getitem__, read(bb, 1)))[:n]
            if flags & 1:
                continue
            table = read(it, itable)
            for i, on in enumerate(b"".join(
                    map(_BITS.__getitem__, read(ib, 1)))[:ipg]):
                if not on:
                    continue
                o = i * isz
                if (table[o + 1] & 0xF0) << 8 != _S_IFREG or not (
                        table[o + 26] or table[o + 27]):
                    continue
                ino = g * ipg + i + 1
                raw = table[o:o + isz]
                if ino < (u32(0x54) or 11) or struct.unpack_from(
                        "<I", raw, 0x20)[0] & _EA_INODE_FL:
                    continue            # the journal and friends: bookkeeping
                self.files[ino] = raw
                regular.append(raw)
        for at, n in want + fixed:
            n = min(n, self.blocks - at)
            use[at:at + n] = b"\1" * n
        self.use = use
        for raw in regular:
            for at, n in self.data_runs(raw):
                use[at:at + n] = bytes(n)

    def data_runs(self, raw):
        """The blocks a regular file's data lies in, ``[(block, count)]``."""
        flags = struct.unpack_from("<I", raw, 0x20)[0]
        if flags & _INLINE_DATA_FL:
            return []
        i_block = raw[0x28:0x28 + 60]
        try:
            if flags & _EXTENTS_FL:
                magic, entries, _max, depth = struct.unpack_from(
                    "<4H", i_block)
                if magic == 0xF30A and depth == 0 and entries <= 4:
                    out = []
                    for e in range(entries):
                        n, hi, lo = struct.unpack_from(
                            "<HHI", i_block, 16 + e * 12)
                        out.append((lo | hi << 32,
                                    n - 32768 if n > 32768 else n))
                else:
                    out = [(p, n) for _l, p, n
                           in self.reader._extent_runs(i_block)]
            else:
                size = (struct.unpack_from("<I", raw, 4)[0]
                        | struct.unpack_from("<I", raw, 0x6C)[0] << 32)
                out = [(p, n) for _l, p, n
                       in self.reader._classic_runs(i_block, size)]
        except (Ext4Error, struct.error) as e:
            raise Unsupported("a file's place on it could not be read (%s)"
                              % e)
        for at, n in out:
            if at + n > self.blocks:
                raise Unsupported("a file on it points outside its partition")
        return out

    def _fetch(self, want):
        """Read block runs *want* in disk order; returns ``read(block, n)``."""
        bs, spans = self.block_size, []
        for at, n in sorted(want):
            if spans and at <= spans[-1][0] + spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], at + n - spans[-1][0])
            else:
                spans.append([at, n])
        starts, got = [], []
        for at, n in spans:
            self._cancel()
            b = self.src.read_at(at * bs, n * bs)
            if self._sink:
                self._sink(at * bs, b)
            starts.append(at)
            got.append(b)

        def read(at, n):
            i = bisect.bisect_right(starts, at) - 1
            o = (at - starts[i]) * bs
            return got[i][o:o + n * bs]
        return read


def _has_backup(group):
    """sparse_super: groups 0, 1 and the powers of 3, 5 and 7 carry a copy of
    the superblock and the group table."""
    if group < 2:
        return True
    for p in (3, 5, 7):
        n = p
        while n < group:
            n *= p
        if n == group:
            return True
    return False


class _Writers:
    """Writes to the file at *path* on a few threads, so that the card is read
    on while a slow folder (WSL's disk, seen from Windows) takes its time.  In
    no order: only for writes that are the same bytes wherever they overlap."""

    def __init__(self, path, threads=4):
        self._path = path
        self._pool = ThreadPoolExecutor(threads)
        self._room = threading.Semaphore(threads * 4)
        self._own = threading.local()
        self._files = []
        self._error = None

    def __enter__(self):
        return self

    def __call__(self, off, b):
        if self._error:
            raise self._error
        self._room.acquire()
        self._pool.submit(self._write, off, bytes(b))

    def _write(self, off, b):
        try:
            if self._error is None:
                f = getattr(self._own, "f", None)
                if f is None:
                    f = self._own.f = open(self._path, "r+b", buffering=0)
                    self._files.append(f)
                f.seek(off)
                if f.write(b) != len(b):
                    raise OSError("the temporary folder's drive is full")
        except OSError as e:
            self._error = e
        finally:
            self._room.release()

    def __exit__(self, kind, _value, _tb):
        self._pool.shutdown(wait=True)
        for f in self._files:
            f.close()
        if kind is None and self._error:
            raise self._error


class Stage:
    """The sparse stand-in for the partition *src* (a :class:`MappedFile`),
    at *path*, with its bookkeeping in place."""

    def __init__(self, src, path, cancel=None):
        self.src = src
        self.path = path
        self._cancel = cancel or (lambda: None)
        with open(path, "w+b") as f:
            # WSL's own disk (a network path from here) leaves gaps by itself
            if (not path.startswith("\\\\")
                    and not sparse_card._set_sparse(f)):
                raise Unsupported("the temporary folder's drive can't hold "
                                  "sparse files")
            # one byte at the end, not truncate(): on Windows that writes the
            # whole length out as zeros
            f.seek(src.size - 1)
            f.write(b"\0")
        with _Writers(path) as sink:
            self.before = before = Bookkeeping(src, sink, cancel)
            bs = before.block_size
            spans = []
            for at, n in _runs_of(before.use):
                if spans and (at - spans[-1][0] - spans[-1][1]) * bs <= _GAP:
                    spans[-1][1] = at + n - spans[-1][0]
                else:
                    spans.append([at, n])
            for at, n in spans:
                off, end = at * bs, (at + n) * bs
                while off < end:
                    self._cancel()
                    b = src.read_at(off, min(_IO, end - off))
                    sink(off, b)
                    off += len(b)
            # the boot sector of a filesystem with 1 KB blocks, and the rest
            # of the first block of one with larger ones
            sink(0, src.read_at(0, min(4096, src.size)))

    def scan(self):
        """The stage's bookkeeping as it is now."""
        with open(self.path, "rb") as f:
            return Bookkeeping(whole(f, self.src.size), cancel=self._cancel)

    def changes(self, tidied, written=()):
        """The ``[(card offset, offset on the stage, length)]`` that differ
        from the original.

        *tidied* is the :meth:`scan` taken before the first edit.  A regular
        file's data belongs to the change when it is in *written* (inode
        numbers), or its blocks are not the ones it had on the tidied stage.
        Any other difference in an inode is bookkeeping, and the data is NOT
        on the stage: on Medieval Madness e2fsck corrects the inodes of
        thousands of files, and replacing one of two hard-linked names lowers
        the other's link count.  Copying those would write zeros over them."""
        bs = self.before.block_size
        with open(self.path, "rb") as f:
            now = whole(f, self.src.size)
            after = Bookkeeping(now, cancel=self._cancel)
            take = bytearray(after.blocks)
            for at, n in _runs_of(_either(self.before.use, after.use)):
                off, end = at * bs, (at + n) * bs
                while off < end:
                    self._cancel()
                    size = min(_IO, end - off)
                    a, b = now.read_at(off, size), self.src.read_at(off, size)
                    if a != b:
                        for i in range(0, size, bs):
                            if a[i:i + bs] != b[i:i + bs]:
                                take[(off + i) // bs] = 1
                    off += size
            for ino, raw in after.files.items():
                if (ino in written or tidied.files.get(ino, b"")[0x28:0x64]
                        != raw[0x28:0x64]):
                    for at, n in after.data_runs(raw):
                        take[at:at + n] = b"\1" * n
        out = []
        for at, n in _runs_of(take):
            off = at * bs
            for card, length in self.src.pieces(off, n * bs):
                if card is None:
                    raise Unsupported("a changed file needs a place its "
                                      "emmc.img has no room set aside for")
                out.append((card, off, length))
                off += length
        return out


class Delta:
    """The card ranges a build changes, and the bytes they get.

    *parts* is ``[(stage path, [(card offset, stage offset, length)])]``.
    ``ranges`` is what the build record keeps: ``[card offset, length, md5]``,
    in card order, none crossing a :data:`CELL` boundary."""

    def __init__(self, parts=(), cancel=None):
        self._cancel = cancel or (lambda: None)
        pieces = []
        for path, changed in parts:
            for card, off, n in changed:
                while n > 0:
                    take = min(n, CELL - card % CELL)
                    pieces.append((card, path, off, take))
                    card, off, n = card + take, off + take, n - take
        pieces.sort()
        self._chunks = []
        for piece in pieces:
            card, _path, _off, n = piece
            last = self._chunks[-1] if self._chunks else None
            if last and last[0] + last[1] > card:
                raise Unsupported("two parts of the build want the same "
                                  "place on the card")
            if last and last[0] + last[1] == card and card % CELL:
                last[1] += n
                last[2].append(piece)
            else:
                self._chunks.append([card, n, [piece]])
        self.ranges = []
        self._files = {}
        try:
            for card, n, chunk in self._chunks:
                self._cancel()
                self.ranges.append(
                    [card, n, hashlib.md5(self._bytes(chunk)).hexdigest()])
        finally:
            self._close()

    def _bytes(self, chunk):
        out = []
        for _card, path, off, n in chunk:
            f = self._files.get(path)
            if f is None:
                f = self._files[path] = open(path, "rb")
            f.seek(off)
            out.append(f.read(n))
        return b"".join(out)

    def _close(self):
        while self._files:
            self._files.popitem()[1].close()

    @property
    def size(self):
        return sum(n for _o, n, _d in self.ranges)

    def put_on(self, card, progress=None):
        """Write every range onto the open *card* itself (PAD-2504).  Never
        stops for a Cancel: half of the changes is a card that may not boot."""
        done, total = 0, self.size
        try:
            for (off, n, digest), (_o, _n, chunk) in zip(self.ranges,
                                                         self._chunks):
                b = self._bytes(chunk)
                if hashlib.md5(b).hexdigest() != digest:
                    raise OSError("the prepared changes were altered while "
                                  "they were being written")
                card.seek(off)
                card.write(b)
                done += n
                if progress:
                    progress(done, total)
            card.flush()
        finally:
            self._close()
        return total

    def wrong_on(self, card, progress=None):
        """Read every range back off *card*; the ones that are not what was
        written, ``[(offset, length)]``."""
        out, done, total = [], 0, self.size
        for off, n, digest in self.ranges:
            card.seek(off)
            if hashlib.md5(card.read(n)).hexdigest() != digest:
                out.append((off, n))
            done += n
            if progress:
                progress(done, total)
        return out

    def apply(self, original, output, last=(), progress=None):
        """Write the delta onto the image *output*.

        *last* is the ``ranges`` of the build that is there now: the
        original's bytes go back wherever it wrote and this one does not, and
        a range it wrote with the same bytes is left alone.  Empty for a
        fresh copy of the original.  Returns the bytes written."""
        back = _minus([(o, n) for o, n, _d in last],
                      [(o, n) for o, n, _d in self.ranges])
        same = {tuple(r) for r in last}
        todo = [(r, c) for r, c in zip(self.ranges, self._chunks)
                if tuple(r) not in same]
        total = sum(n for _o, n in back) + sum(r[1] for r, _c in todo)
        done = 0
        try:
            with open(original, "rb") as src, open(output, "r+b") as out:
                for off, n in back:
                    while n > 0:
                        self._cancel()
                        src.seek(off)
                        b = src.read(min(_IO, n))
                        if not b:
                            raise OSError("the original image is shorter "
                                          "than the last build's record says")
                        out.seek(off)
                        out.write(b)
                        off, n, done = off + len(b), n - len(b), done + len(b)
                        if progress:
                            progress(done, total)
                for (off, n, digest), (_o, _n, chunk) in todo:
                    self._cancel()
                    b = self._bytes(chunk)
                    if hashlib.md5(b).hexdigest() != digest:
                        raise OSError("the prepared changes were altered "
                                      "while they were being written")
                    out.seek(off)
                    out.write(b)
                    done += n
                    if progress:
                        progress(done, total)
                out.flush()
                os.fsync(out.fileno())
        finally:
            self._close()
        return total


def _minus(old, new):
    """The parts of the ranges *old* that no range of *new* covers.  Both are
    ``[(offset, length)]``, sorted, without overlaps of their own."""
    out, j = [], 0
    for off, n in old:
        end = off + n
        while j < len(new) and new[j][0] + new[j][1] <= off:
            j += 1
        k = j
        while off < end:
            if k == len(new) or new[k][0] >= end:
                out.append((off, end - off))
                break
            if new[k][0] > off:
                out.append((off, new[k][0] - off))
            off = new[k][0] + new[k][1]
            k += 1
    return out
