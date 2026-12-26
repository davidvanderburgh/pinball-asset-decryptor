"""Put changed pictures or sounds into a frozen emulator state (PAD-2381, PAD-2502).

A game reads such a file once. From then on it lives in the state criu made of
the game (pages-*.img; on Spike 3 also the renderer's journal), as the very
bytes the file holds. So one of the same size is changed in a state by writing
the new bytes over every copy of the old ones, in a private copy of the state,
before anything starts from it.

A copy whose start is overwritten is common: the game has freed that buffer and
the allocator has written its own links into it. _freed() tells one from a copy
in use by glibc's headers, and it is left alone: nothing reads it. Those headers
are the GAME's: *word* is 8 for a 64-bit game, 4 for a 32-bit one.

put() either puts all of them in or says why it cannot (Refused, plain words
for the log): the state is then not used and the game boots. It refuses when the
only copies there are broken up, when the old bytes are too plain to be told from
anything else, and when something that did NOT change has the same bytes.

Standard library alone: the rigs run it with whatever Python their Linux has.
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


def _links(m, start, word=8):
    """Are the first bytes the two list links malloc writes into a chunk it
    frees, where a picture would have its own first bytes?"""
    a, b = struct.unpack_from("<2Q" if word == 8 else "<2I", m, start)
    top = 1 << (47 if word == 8 else 32)
    return all(p % (2 * word) == 0 and 1 << 16 < p < top for p in (a, b)) and a >> 32 == b >> 32


def _freed(m, start, size, word=8):
    """Is the *size* byte buffer at *start* memory that glibc's malloc took
    back? Its own header leads to the next chunk; that one says the memory
    before it is free, and how much; and the header there agrees. Or the chunk
    has been handed out again and not written yet: malloc's links are still in
    it, and the size it wrote behind it when it was freed."""
    one, two = ("<Q", "<2Q") if word == 8 else ("<I", "<2I")
    pair = 2 * word                     # a chunk's header, and its alignment
    head = start - pair
    if head < 0 or head % pair:
        return False
    length = struct.unpack_from(one, m, head + word)[0] & ~7
    after = head + length
    if length % pair or length < size + word or after + pair > len(m):
        return False
    before, flags = struct.unpack_from(two, m, after)
    if flags & 1:
        return before == length and _links(m, start, word)
    first = after - before
    if before % pair or before < length or first < 0:
        return False
    return struct.unpack_from(one, m, first + word)[0] & ~7 == before


def _search(job):
    data, at = job
    return [find(m, data, at) for m in _maps]


def _spent(m, start, size, news, known, word=8):
    """Need nothing be written over this broken copy: it is freed memory, or a
    whole copy of a picture that only looks alike?"""
    if _freed(m, start, size, word):
        return True
    data = m[max(0, start):start + size]
    return start >= 0 and (data in news or known(data))


def put(folder, swaps, shared=lambda old, n: False, known=lambda data: False,
        what="picture", word=8, late=True):
    """Write *swaps* (``.old .new .name``) into the state in *folder*. *shared(old,
    n)*: does a file other than these *n* use the bytes *old* too? *known(data)*:
    are these the bytes of some other file? *what*: the word for one in the log.
    *late*: one the state holds no copy of is read by the game later (else it is
    a reason to refuse). Returns how many of them the state held a copy of."""
    news = collections.defaultdict(list)
    for s in swaps:
        news[s.old].append(s.new)
    jobs = []
    for old, new in news.items():
        if len(set(new)) > 1:
            raise Refused("two %ss that were the same now differ" % what)
        if len(old) != len(new[0]):
            raise Refused("the %ss no longer fit where they were" % what)
        at = probe(old)
        if at is None:
            raise Refused("a changed %s was too plain to find in the saved boot" % what)
        jobs.append((old, at))
    paths = [p for p in [os.path.join(folder, "glstate.bin")]
             + sorted(glob.glob(os.path.join(glob.escape(folder), "pages-*.img")))
             if os.path.isfile(p) and os.path.getsize(p)]
    cores = max(1, min(len(jobs), len(os.sched_getaffinity(0))))
    total = sum(map(os.path.getsize, paths))
    if len(jobs) * total / 1e9 * SECONDS_PER_GB / cores > MAX_S:
        raise Refused("too many %ss changed" % what)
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
                raise Refused("a changed %s was too plain to find in the saved boot" % what)
            broken = [(m, i) for m, i in broken if not _spent(m, i, len(old), news, known, word)]
            holes = b"\0" * PAGE in old
            if broken and (not whole or holes):
                raise Refused("a changed %s could not be put into the saved boot" % what)
            if not late and all(_freed(m, i, len(old), word)
                                for m, (w, _b) in zip(_maps, places) for i in w):
                raise Refused("a changed %s could not be found in the saved boot" % what)
            if not whole:
                continue                     # not loaded yet: the game will read the file
            if shared(old, len(news[old])):
                raise Refused("a changed %s is used in another place too" % what)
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
