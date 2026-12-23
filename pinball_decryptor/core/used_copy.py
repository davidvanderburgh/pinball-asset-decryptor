"""One pass over the USED bytes of an ext partition: copy them, digest them and
hash every file in them, reading each byte once (PAD-2329).

A multi-boot build read a 14.5 GB games partition three times over (hash every
file, copy the partition, checksum it) and its verify three times more, though
the filesystem holds under 5 GB.  Here one walk of the disk does all of it:

* :func:`copy_ranges` - what there is to read, from :mod:`ext4_used`;
* :func:`file_maps` - where each file's bytes lie, by inode;
* :func:`schedule` - the order to read it in: disk order, except that a file
  whose pieces lie out of order on the disk is read in the file's own order,
  so its hash can be fed as the bytes go by;
* :func:`run_pass` - the pass itself.  With ``write`` it is a copy; without,
  a check.  It returns a digest per piece and the sha256 of each file.

Nothing here knows a maker, a card layout or where partitions live: offsets
are from the partition's start and the caller supplies the reads and writes.
"""

import bisect
import collections
import concurrent.futures
import hashlib
import itertools
import os
from collections import namedtuple

from .ext4_used import fs_used_ranges, merge_ranges

#: The most one digest covers.  Also what a patched card re-reads to refresh one.
PIECE = 8 << 20
#: What is read before any of it is written: source and output are often on one
#: spinning disk, and a head that moves for every 8 MiB spends its time moving.
BATCH = 128 << 20
#: Free space no wider than this is read along with its neighbours.
JOIN = 1 << 20

#: Reads under way at once, all in disk order.  Off an SSD over WSL's 9p one image hashes in
#: 9 s with four and 14 to 27 s with one (PAD-2329).
READERS = 4

#: One file: ``key`` (its inode number), its size, and ``runs`` in file order,
#: ``[(file_off, part_off, n)]``.  What no run covers reads as zeros.
FileMap = namedtuple("FileMap", "key size runs")

_ZEROS = bytes(1 << 20)
_ZERO_PIECE = bytes(PIECE)


def copy_ranges(read, part_len, join=JOIN):
    """``[(offset, length)]`` of the partition to copy: what its filesystem has
    in use, small gaps joined.  ``None`` means "copy all of it" (see
    :func:`ext4_used.fs_used_ranges`)."""
    used = fs_used_ranges(read, part_len)
    return None if used is None else merge_ranges(used, join)


def file_map(reader, ino, node):
    """The :class:`FileMap` of one regular file, as an ``Ext4Reader`` maps it."""
    bs, size = reader.block_size, node["size"]
    runs = []
    for log, phys, count, unwritten in reader._runs_flagged(node):
        n = min(count * bs, size - log * bs)
        if n <= 0 or unwritten:
            continue
        foff, off = log * bs, phys * bs
        last = runs[-1] if runs else None
        if last and last[0] + last[2] == foff and last[1] + last[2] == off:
            runs[-1] = (last[0], last[1], last[2] + n)      # ext3 lists every block on its own
        else:
            runs.append((foff, off, n))
    return FileMap(ino, size, runs)


def file_maps(reader, root_ino=2, skip=()):
    """A :class:`FileMap` per regular file under *root_ino*, one per INODE (a
    file with several names is one file)."""
    out = {}
    for _rel, kind, ino, node in reader.iter_tree(root_ino, skip=skip):
        if kind == "file" and ino not in out:
            out[ino] = file_map(reader, ino, node)
    return list(out.values())


def hash_files(reader, files, moved=None):
    """``{key: sha256}`` of *files*, read off the disk in disk order."""
    read = reads(reader.f, reader.base) if hasattr(reader, "base") else reader._read
    return run_pass(read, schedule(file_ranges(files), files), files, moved=moved, digests=False)[1]


def _subtract(piece, taken, starts):
    """The parts of *piece* no range of *taken* (sorted, disjoint) covers."""
    off, end = piece[0], piece[0] + piece[1]
    i = max(0, bisect.bisect_right(starts, off) - 1)
    while off < end and i < len(taken) and taken[i][0] < end:
        t0, t1 = taken[i][0], taken[i][0] + taken[i][1]
        if t1 > off:
            if t0 > off:
                yield off, t0 - off
            off = max(off, t1)
        i += 1
    if off < end:
        yield off, end - off


def _split(off, length):
    while length > 0:
        n = min(PIECE, length)
        yield off, n
        off += n
        length -= n


def schedule(ranges, files):
    """The pieces to read, ``[(offset, length)]``, none over :data:`PIECE`:
    every byte of *ranges* exactly once, each file's bytes in file order."""
    stray = {}                              # first disk offset -> that file's runs, in file order
    for f in files:
        at = [r[1] for r in f.runs]
        if any(a > b for a, b in zip(at, at[1:])):
            stray[min(at)] = [(r[1], r[2]) for r in f.runs]
    taken = merge_ranges([r for runs in stray.values() for r in runs])
    starts = [r[0] for r in taken]
    # merge_ranges can only shrink the sum when two runs overlap: two files that
    # claim the same block.  Then no order serves both; the pass hashes those
    # files on their own.
    if sum(r[1] for r in taken) != sum(r[1] for runs in stray.values() for r in runs):
        stray, taken, starts = {}, [], []
    todo = [(off, [(off, n)]) for r in ranges for off, n in _subtract(r, taken, starts)]
    todo += list(stray.items())
    out = []
    for _first, runs in sorted(todo, key=lambda t: t[0]):
        for off, n in runs:
            out.extend(_split(off, n))
    return out


class _FileFeed:
    """The sha256 of each file, fed from pieces of the disk as they go by."""

    def __init__(self, files):
        self.files = files
        self.pos = [0] * len(files)         # how much of the file is hashed
        self.next = [0] * len(files)        # the run it waits for
        self.sha = [None] * len(files)
        self.lost = set()                   # files whose bytes came in another order
        self.segs = sorted((off, n, i, k, foff) for i, f in enumerate(files)
                           for k, (foff, off, n) in enumerate(f.runs))
        self.starts = [s[0] for s in self.segs]
        # two files on one block (a damaged filesystem): the look-back below
        # would miss one, so neither is trusted to the feed
        for a, b in zip(self.segs, self.segs[1:]):
            if a[0] + a[1] > b[0]:
                self.lost.update((a[2], b[2]))

    def _zeros(self, i, upto):
        while self.pos[i] < upto:
            n = min(len(_ZEROS), upto - self.pos[i])
            self.sha[i].update(memoryview(_ZEROS)[:n])
            self.pos[i] += n

    def feed(self, off, data):
        end = off + len(data)
        view = memoryview(data)
        j = max(0, bisect.bisect_right(self.starts, off) - 1)
        while j < len(self.segs) and self.segs[j][0] < end:
            s_off, n, i, k, foff = self.segs[j]
            j += 1
            a, b = max(off, s_off), min(end, s_off + n)
            if a >= b or i in self.lost:
                continue
            at = foff + (a - s_off)
            if k != self.next[i] or (a > s_off and at != self.pos[i]):
                self.lost.add(i)
                continue
            if self.sha[i] is None:
                self.sha[i] = hashlib.sha256()
            self._zeros(i, at)
            self.sha[i].update(view[a - off:b - off])
            self.pos[i] = at + (b - a)
            if b == s_off + n:
                self.next[i] += 1

    def finish(self):
        """-> ({key: sha256 hex}, [FileMap] still to be hashed on their own)."""
        done, left = {}, []
        for i, f in enumerate(self.files):
            if i in self.lost or self.next[i] != len(f.runs):
                left.append(f)
                continue
            if self.sha[i] is None:
                self.sha[i] = hashlib.sha256()
            self._zeros(i, f.size)
            done[f.key] = self.sha[i].hexdigest()
        return done, left


def _hash_alone(read, f):
    h = hashlib.sha256()
    pos = 0

    def zeros(upto):
        nonlocal pos
        while pos < upto:
            n = min(len(_ZEROS), upto - pos)
            h.update(memoryview(_ZEROS)[:n])
            pos += n
    for foff, off, n in f.runs:
        zeros(foff)
        for o, m in _split(off, n):
            h.update(_read_all(read, o, m))
            pos += m
    zeros(f.size)
    return h.hexdigest()


def reads(f, base=0):
    """``read(offset, length)`` of the partition at byte *base* of the open file
    *f*.  Its ``readers`` says how many :func:`run_pass` may have under way:
    several only where a read needs no shared file position, and never on a file
    open for writing, whose buffer such a read would not see."""
    if hasattr(os, "pread") and not f.writable():
        try:
            fd = f.fileno()
        except (OSError, AttributeError):       # bytes in memory
            fd = None
        if fd is not None:
            def read(off, n):
                return os.pread(fd, n, base + off)
            read.readers = READERS
            return read

    def read(off, n):                           # noqa: F811
        f.seek(base + off)
        return f.read(n)
    read.readers = 1
    return read


def _read_all(read, off, n):
    b = read(off, n)
    if len(b) == n:
        return b
    parts = [b]
    got = len(b)
    while got < n:                          # a read may stop short; end of file may not
        b = read(off + got, n - got)
        if not b:
            raise EOFError("short read at byte %d" % (off + got))
        parts.append(b)
        got += len(b)
    return b"".join(parts)


def _arrivals(pool, read, group, ahead):
    """The group's bytes in order, with up to *ahead* reads under way while the
    caller works on the last one."""
    waiting, todo = collections.deque(), iter(group)
    for piece in itertools.islice(todo, ahead):
        waiting.append((piece, pool.submit(_read_all, read, *piece)))
    while waiting:
        piece, got = waiting.popleft()
        data = got.result()
        for following in itertools.islice(todo, 1):
            waiting.append((following, pool.submit(_read_all, read, *following)))
        yield piece, data


def _blank(data):
    return data == (_ZERO_PIECE if len(data) == PIECE else bytes(len(data)))


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def run_pass(read, pieces, files=(), write=None, moved=None, batch=BATCH, readers=None, digests=True):
    """Read *pieces* in order -> ``(digests, hashes)``: the sha256 of each piece
    and ``{key: sha256}`` of each file.

    *read(offset, length)* is called from another thread, and from several at
    once when *readers* (by default what :func:`reads` says of it, else 1) is over 1.  *write(offset, data)*, if given, is called for every
    piece that is not all zeros, a batch at a time: the output must be a fresh
    hole.  *moved(n)* is told of each piece read."""
    readers = readers or getattr(read, "readers", 1)
    feed = _FileFeed(list(files))
    out = []
    with concurrent.futures.ThreadPoolExecutor(max(1, readers)) as reading, \
            concurrent.futures.ThreadPoolExecutor(2) as pool:
        i = 0
        while i < len(pieces):
            group, size = [], 0
            while i < len(pieces) and (not group or size + pieces[i][1] <= batch):
                group.append(pieces[i])
                size += pieces[i][1]
                i += 1
            held, sums = [], []
            for (off, n), data in _arrivals(reading, read, group, max(1, readers)):
                if digests:
                    sums.append(pool.submit(_digest, data))
                feed.feed(off, data)
                if write is not None and not _blank(data):
                    held.append((off, data))
                if moved is not None:
                    moved(n)
            for off, data in held:
                write(off, data)
            out.extend(s.result() for s in sums)
    hashes, left = feed.finish()
    for f in left:
        hashes[f.key] = _hash_alone(read, f)
    return out, hashes


def file_ranges(files):
    """The bytes the files themselves occupy: what a pass reads that only wants
    their hashes."""
    return merge_ranges([(off, n) for f in files for _foff, off, n in f.runs])


def refresh(read, pieces, digests, writes):
    """*digests* with every piece that *writes* (``[(offset, length)]``) touched
    read and digested again: what a small patch after the copy costs.  A write
    outside every piece is an error, since nothing would then vouch for it."""
    out = list(digests)
    order = sorted(range(len(pieces)), key=lambda k: pieces[k][0])
    starts = [pieces[k][0] for k in order]
    stale = set()
    for off, n in writes:
        end = off + n
        while off < end:
            j = bisect.bisect_right(starts, off) - 1
            k = order[j] if j >= 0 else None
            if k is None or off >= pieces[k][0] + pieces[k][1]:
                raise ValueError("a write at byte %d lies outside what was copied" % off)
            stale.add(k)
            off = pieces[k][0] + pieces[k][1]
    for k in stale:
        out[k] = _digest(_read_all(read, *pieces[k]))
    return out
