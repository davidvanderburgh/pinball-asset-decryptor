#!/usr/bin/env python3
"""s3swap.py - put changed pictures into a Spike 3 save state (PAD-2381).

The game reads a picture once. From then on it is in the renderer's journal
(glstate.bin), in the game's memory (pages-*.img), in both, or in neither when
its scene has not been loaded yet - always as the same bytes the file holds. So
a picture of the same size is changed in a save by writing the new bytes over
every copy of the old ones, in the private unpacked copy of the save, before
anything starts from it.

A copy whose start is overwritten is common: the game has freed that buffer and
the allocator has written its own links into it. _freed() tells one from a copy
in use by the allocator's headers, and it is left alone: nothing reads it.

put() either puts all of them in or says why it cannot (Refused, plain words
for the log): the save is then not used and the game boots. It refuses when the
only copies there are broken up, when the old bytes are too plain to be told from
anything else, and when a picture that did NOT change has the same bytes.
"""
import collections
import glob
import mmap
import multiprocessing
import os
import struct

PROBE = 64
#: a copy that criu left all-zero pages out of cannot be found whole
PAGE = 4096
#: more partial finds than this: the probe is not telling this picture apart
MANY = 256
#: a search reads the whole save; past this many seconds a boot is as quick
MAX_S = 15.0
SECONDS_PER_GB = 0.16

_maps = []


class Refused(Exception):
    pass


def _blocks(data):
    return {data[i:i + 16] for i in range(0, min(len(data), 1 << 18), 16)}


def probe(data):
    """The offset of the most varied 64 bytes of a picture, or None when it is
    too plain to search for."""
    if len(data) < 256 or len(_blocks(data)) < 8:
        return None
    step = max(16, (len(data) - PROBE) // 512 // 16 * 16)
    at = max(range(0, len(data) - PROBE + 1, step), key=lambda i: len(set(data[i:i + PROBE])))
    return at if len(set(data[at:at + PROBE])) >= 12 else None


def find(m, data, at):
    """(offsets of the whole copies, offsets of the broken ones) in the map *m*."""
    whole, broken, want = [], [], data[at:at + PROBE]
    i = m.find(want)
    while i >= 0:
        start = i - at
        if start >= 0 and m[start:start + len(data)] == data:
            whole.append(start)
        else:
            broken.append(start)
            if len(broken) > MANY:
                break
        i = m.find(want, i + 1)
    return whole, broken


def _links(m, start):
    """Are the first 16 bytes the two list links malloc writes into a chunk it
    frees, where a picture would have its own first bytes?"""
    a, b = struct.unpack_from("<2Q", m, start)
    return all(p % 16 == 0 and 1 << 16 < p < 1 << 47 for p in (a, b)) and a >> 32 == b >> 32


def _freed(m, start, size):
    """Is the *size* byte buffer at *start* memory that glibc's malloc took
    back? Its own header leads to the next chunk; that one says the memory
    before it is free, and how much; and the header there agrees. Or the chunk
    has been handed out again and not written yet: malloc's links are still in
    it, and the size it wrote behind it when it was freed."""
    head = start - 16
    if head < 0 or head % 16:
        return False
    length = struct.unpack_from("<Q", m, head + 8)[0] & ~7
    after = head + length
    if length % 16 or length < size + 8 or after + 16 > len(m):
        return False
    before, flags = struct.unpack_from("<2Q", m, after)
    if flags & 1:
        return before == length and _links(m, start)
    first = after - before
    if before % 16 or before < length or first < 0:
        return False
    return struct.unpack_from("<Q", m, first + 8)[0] & ~7 == before


def _search(job):
    data, at = job
    return [find(m, data, at) for m in _maps]


def _spent(m, start, size, news, known):
    """Need nothing be written over this broken copy: it is freed memory, or a
    whole copy of a picture that only looks alike?"""
    if _freed(m, start, size):
        return True
    data = m[max(0, start):start + size]
    return start >= 0 and (data in news or known(data))


def put(folder, swaps, shared=lambda old, n: False, known=lambda data: False):
    """Write *swaps* (``.old .new .name``) into the save in *folder*. *shared(old,
    n)*: does a picture other than these *n* use the bytes *old* too? *known(data)*:
    are these the bytes of some other picture? Returns how many pictures the save
    held a copy of."""
    news = collections.defaultdict(list)
    for s in swaps:
        news[s.old].append(s.new)
    jobs = []
    for old, new in news.items():
        if len(set(new)) > 1:
            raise Refused("two pictures that were the same now differ")
        if len(old) != len(new[0]):
            raise Refused("the pictures no longer fit where they were")
        at = probe(old)
        if at is None:
            raise Refused("a changed picture was too plain to find in the saved boot")
        jobs.append((old, at))
    paths = [p for p in [os.path.join(folder, "glstate.bin")]
             + sorted(glob.glob(os.path.join(glob.escape(folder), "pages-*.img")))
             if os.path.isfile(p) and os.path.getsize(p)]
    cores = max(1, min(len(jobs), len(os.sched_getaffinity(0))))
    total = sum(map(os.path.getsize, paths))
    if len(jobs) * total / 1e9 * SECONDS_PER_GB / cores > MAX_S:
        raise Refused("too many pictures changed")
    files = [open(p, "r+b") for p in paths]
    try:
        _maps[:] = [mmap.mmap(f.fileno(), 0) for f in files]
        if len(jobs) > 3 and cores > 1:
            with multiprocessing.get_context("fork").Pool(cores) as pool:
                got = pool.map(_search, jobs, 1)
        else:
            got = [_search(j) for j in jobs]
        held, writes = 0, []
        for (old, _at), places in zip(jobs, got):
            whole = sum(len(w) for w, _b in places)
            broken = [(m, i) for m, (_w, b) in zip(_maps, places) for i in b]
            if len(broken) > MANY:
                raise Refused("a changed picture was too plain to find in the saved boot")
            broken = [(m, i) for m, i in broken if not _spent(m, i, len(old), news, known)]
            holes = b"\0" * PAGE in old
            if broken and (not whole or holes):
                raise Refused("a changed picture could not be put into the saved boot")
            if not whole:
                continue                     # not loaded yet: the game will read the file
            if shared(old, len(news[old])):
                raise Refused("a changed picture is used in another place too")
            held += 1
            writes += [(m, i, news[old][0]) for m, (w, _b) in zip(_maps, places) for i in w]
        # all found before any is written: one picture's new bytes may be another's old ones
        for m, i, new in writes:
            m[i:i + len(new)] = new
        for m in _maps:
            m.flush()
        return held
    finally:
        for m in _maps:
            m.close()
        _maps[:] = []
        for f in files:
            f.close()
