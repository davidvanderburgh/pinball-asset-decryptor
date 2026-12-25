#!/usr/bin/env python3
"""A game's root partition as independent packed pieces (PAD-2454).

JJP's installer puts a partition back with ``cat sda3.ext4-ptcl-img.gz.a? | gunzip -c |
partclone.restore``.  Packed the way Clonezilla does it, that is one gzip stream cut every
gigabyte, so a changed byte near the start changes every piece after it.  Here each piece
holds a fixed range of the disk's blocks and is made of gzip members of its own:

* joined, the pieces are exactly the stream ``partclone.ext4 -c -a 0`` writes (no running
  checksum between blocks; every gzip member still carries its CRC32), so JJP's own
  installer reads them as ever;
* a piece whose blocks did not change is the same piece, and stays where it is;
* packing and unpacking use every core.

The installer's ``a?`` allows 26 pieces (aa to az).  The first one is kept small: it holds the
partition's header and block map, which nearly every change touches.
"""
import collections
import concurrent.futures
import hashlib
import os
import queue
import re
import struct
import subprocess
import tempfile
import threading
import zlib

try:
    from isoedit import Source, file_source
except ImportError:                                     # imported as tools.jjp_emu.rootpieces
    from .isoedit import Source, file_source

HEAD = 110                                              # partclone's v2 header, before the block map
MEMBER = 8 << 20                                        # unpacked bytes in one gzip member
CHUNK = 1 << 20
PIECES = 25
GROUP = 32768                                           # ranges end where an ext4 block group does
#: a piece's unpacked bytes, at most: packed it can never reach the stick's 4 GiB file limit
PIECE_MAX = 3 << 30
SUFFIXES = ["a" + chr(ord("a") + i) for i in range(26)]


class PieceError(Exception):
    pass


def workers():
    try:
        n = len(os.sched_getaffinity(0))
    except AttributeError:
        n = os.cpu_count() or 1
    return max(1, min(12, n))


# ============================================================================= the block map
_BITS = [bytes((b >> i) & 1 for i in range(8)) for b in range(256)]


class Layout:
    """partclone's header and block map: which blocks of the partition are in the image."""

    def __init__(self, head):
        if head[:15] != b"partclone-image" or len(head) < HEAD:
            raise PieceError("not a partclone image")
        self.device_size, self.total, _used, _bused = struct.unpack_from("<QQQQ", head, 52)
        self.block_size, = struct.unpack_from("<I", head, 84)
        self.size = HEAD + (self.total + 7) // 8 + 4
        self.head = bytes(head[:self.size])
        self.map = None

    def ready(self):
        if len(self.head) != self.size:
            raise PieceError("the partition's block map is cut short")
        self.map = b"".join([_BITS[b] for b in self.head[HEAD:self.size - 4]])[:self.total]
        return self

    @property
    def checksums(self):
        return struct.unpack_from("<H", self.head, 96)[0]

    def used(self, first=0, count=None):
        return self.map.count(1, first, self.total if count is None else first + count)

    def runs(self, first, count):
        """The used runs of a block range as ``(byte offset, byte length)``."""
        bs = self.block_size
        return [(m.start() * bs, (m.end() - m.start()) * bs)
                for m in re.compile(b"\x01+").finditer(self.map, first, first + count)]


def _crc(data):
    """partclone's CRC32: zlib's without the final inversion."""
    return struct.pack("<I", zlib.crc32(data) ^ 0xFFFFFFFF)


def plain_head(head):
    """The header saying "no checksums between blocks", what ``-a 0`` writes (an older
    partclone has no such option)."""
    if _crc(head[:106]) != head[106:110]:
        raise PieceError("partclone's header is not the kind this tool knows")
    out = bytearray(head)
    struct.pack_into("<HHI", out, 96, 0, 0, 0)
    out[106:110] = _crc(bytes(out[:106]))
    return bytes(out)


def read_layout(raw):
    """The Layout of the ext4 image *raw*, from partclone itself."""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(["partclone.ext4", "-c", "-s", raw, "-o", "-"], stdout=subprocess.PIPE, stderr=err)
        try:
            head = p.stdout.read(HEAD)
            if len(head) == HEAD:
                lay = Layout(head)
                lay.head = plain_head(head) + p.stdout.read(lay.size - HEAD)
                if len(lay.head) == lay.size:
                    return lay.ready()
        finally:
            p.kill()
            p.stdout.close()
            p.wait()
        err.seek(0)
        raise PieceError("partclone.ext4 could not read %s\n%s"
                         % (raw, err.read().decode("utf-8", "replace").replace("\r", "\n")[-1200:]))


def choose_ranges(lay, pieces=PIECES):
    """``[[first block, blocks]]``: a small first piece, then even shares of the used blocks."""
    total_used = lay.used()
    first = max(1, total_used // 64)
    goals = [first] + [first + (total_used - first) * i // (pieces - 1) for i in range(1, pieces - 1)]
    cuts, seen = [], 0
    for g in range(0, lay.total, GROUP):
        n = lay.used(g, min(GROUP, lay.total - g))
        seen += n
        if len(cuts) < len(goals) and seen >= goals[len(cuts)]:
            cuts.append(min(g + GROUP, lay.total))
            while len(cuts) < len(goals) and seen >= goals[len(cuts)]:
                goals.pop(len(cuts))
    edges = [0] + [c for c in cuts if c < lay.total] + [lay.total]
    return [[a, b - a] for a, b in zip(edges, edges[1:])]


def ranges_fit(lay, record):
    """Whether *record*'s ranges still cut this partition into pieces that go on a stick."""
    try:
        ranges = record["ranges"]
        return (record["block_size"] == lay.block_size and 1 <= len(ranges) <= 26
                and sum(n for _f, n in ranges) == lay.total
                and max(lay.used(f, n) for f, n in ranges) * lay.block_size <= PIECE_MAX)
    except (KeyError, TypeError, ValueError):
        return False


def _members(runs):
    """*runs* shared out into gzip members: lists of ``(offset, length)`` of MEMBER bytes."""
    out, cur, room = [], [], MEMBER
    for off, n in runs:
        while n:
            take = min(n, room)
            cur.append((off, take))
            off, n, room = off + take, n - take, room - take
            if not room:
                out.append(cur)
                cur, room = [], MEMBER
    if cur:
        out.append(cur)
    return out


def _gz(data):
    c = zlib.compressobj(1, zlib.DEFLATED, 31)
    return c.compress(data) + c.flush()


def _read_segs(fd, segs):
    parts = []
    for off, n in segs:
        while n:
            b = os.pread(fd, n, off)
            if not b:
                b = bytes(n)                            # a used block past the end of a sparse file
            parts.append(b)
            off, n = off + len(b), n - len(b)
    return parts[0] if len(parts) == 1 else b"".join(parts)


# ============================================================================= packing
def pack(raw, out_dir, name, old=None, ready=None, progress=None):
    """The pieces of the ext4 image *raw* that differ from *old* (a record this returned) as
    ``out_dir/name + suffix``.  *ready(piece name, path)* is told of each as it is finished.

    -> ``(record, [names of all the pieces], [names of those written])``.  The record is
    ``{"block_size", "ranges", "content"}``, content being a sha256 of each piece's blocks."""
    lay = read_layout(raw)
    keep = bool(old) and ranges_fit(lay, old) and len(old.get("content") or ()) == len(old["ranges"])
    ranges = [list(r) for r in old["ranges"]] if keep else choose_ranges(lay)
    if max(lay.used(f, n) for f, n in ranges) * lay.block_size > PIECE_MAX:
        raise PieceError("this game is too big to go on a USB stick in %d pieces" % len(ranges))
    names = [name + s for s in SUFFIXES[:len(ranges)]]
    jobs = [_members(lay.runs(f, n)) for f, n in ranges]
    total = sum(n for segs in jobs for seg in segs for _o, n in seg)
    done = [0]
    lock = threading.Lock()
    n_work = workers()
    os.makedirs(out_dir, exist_ok=True)
    fd = os.open(raw, os.O_RDONLY)

    def tell(n):
        with lock:
            done[0] += n
        if progress is not None:
            progress(done[0], total)

    def digest_of(i, shas):
        return hashlib.sha256((hashlib.sha256(lay.head).digest() if i == 0 else b"") + b"".join(shas)).hexdigest()

    def look(segs):
        return hashlib.sha256(_read_segs(fd, segs)).digest()

    def squeeze(segs):
        data = _read_segs(fd, segs)
        out = hashlib.sha256(data).digest(), _gz(data)
        return out + (len(data),)

    content, written = [None] * len(ranges), []
    pool = concurrent.futures.ThreadPoolExecutor(n_work)
    try:
        want = list(range(len(ranges)))
        if keep:
            looks = [[pool.submit(look, segs) for segs in job] for job in jobs]
            for i, futs in enumerate(looks):
                content[i] = digest_of(i, [f.result() for f in futs])
            want = [i for i in want if content[i] != old["content"][i]]
            with lock:
                done[0] = sum(n for i in range(len(jobs)) if i not in want for seg in jobs[i] for _o, n in seg)
        # every piece's members go through one window, so the pool never waits for a piece to end
        flat = collections.deque((i, k) for i in want for k in range(max(1, len(jobs[i]))))
        window = collections.deque()
        out = None
        shas = []
        while flat or window:
            while flat and len(window) < n_work * 2:
                i, k = flat.popleft()
                window.append((i, k, pool.submit(squeeze, jobs[i][k] if jobs[i] else [])))
            i, k, fut = window.popleft()
            sha, data, n = fut.result()
            if k == 0:
                shas = []
                out = open(os.path.join(out_dir, names[i]), "wb")
                if i == 0:
                    out.write(_gz(lay.head))
            out.write(data)
            if jobs[i]:
                shas.append(sha)
            tell(n)
            if k == max(1, len(jobs[i])) - 1:
                out.close()
                out = None
                content[i] = digest_of(i, shas)
                written.append(names[i])
                if ready is not None:
                    ready(names[i], os.path.join(out_dir, names[i]))
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        os.close(fd)
    return (collections.OrderedDict([("block_size", lay.block_size), ("ranges", ranges), ("content", content)]),
            names, written)


# ============================================================================= unpacking
def _as_source(p):
    return p if isinstance(p, Source) else file_source(p)


def _chunks(sources, tell=None):
    for s in map(_as_source, sources):
        left = s.size
        with open(s.path, "rb", buffering=0) as f:
            f.seek(s.offset)
            while left:
                b = f.read(min(CHUNK, left))
                if not b:
                    raise PieceError("%s ends too soon" % s.path)
                left -= len(b)
                if tell is not None:
                    tell(len(b))
                yield b


def inflate(sources, tell=None):
    """The unpacked bytes of *sources* joined (any number of gzip members), checked as gunzip
    checks them: a bad CRC, a cut end or something that is not gzip is a PieceError."""
    d, begun = zlib.decompressobj(31), False
    try:
        for b in _chunks(sources, tell):
            while b:
                if d.eof:
                    d, begun = zlib.decompressobj(31), False
                if not begun and not b.strip(b"\0"):
                    break                               # zeros after the last member: padding
                begun = True
                out = d.decompress(b)
                b = d.unused_data
                if out:
                    yield out
    except zlib.error as e:
        raise PieceError("the packed data is damaged (%s)" % e)
    if begun and not d.eof:
        raise PieceError("the packed data is cut short")


def inflate_ahead(sources, tell=None, depth=8):
    """:func:`inflate` with the reading and unpacking in a thread of its own."""
    q, stop = queue.Queue(depth), threading.Event()

    def put(x):
        while not stop.is_set():
            try:
                q.put(x, timeout=0.2)
                return True
            except queue.Full:
                pass
        return False

    def run():
        try:
            for b in inflate(sources, tell):
                if not put(b):
                    return
            put(None)
        except BaseException as e:                      # noqa: BLE001 - raised again by the reader
            put(e)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    try:
        while True:
            x = q.get()
            if x is None:
                return
            if isinstance(x, BaseException):
                raise x
            yield x
    finally:
        stop.set()
        t.join()


def unpack(pieces, record, dest, progress=None):
    """The pieces :func:`pack` made (paths or Sources, in order) into the sparse file *dest*,
    several at once."""
    pieces = [_as_source(p) for p in pieces]
    if len(pieces) != len(record["ranges"]):
        raise PieceError("%d of the game's %d pieces are there" % (len(pieces), len(record["ranges"])))
    head = b""
    for b in inflate(pieces[:1]):
        head += b
        if len(head) >= HEAD and len(head) >= Layout(head).size:
            break
    lay = Layout(head).ready()
    if lay.checksums or lay.block_size != record["block_size"] or \
            sum(n for _f, n in record["ranges"]) != lay.total:
        raise PieceError("the game's pieces are not the ones this ISO's record describes")
    stop, lock, done = threading.Event(), threading.Lock(), [0]

    def tell(n):
        if stop.is_set():
            raise PieceError("stopped")
        with lock:
            done[0] += n
        if progress is not None:
            progress(done[0])
    with open(dest, "wb") as f:
        f.truncate(max(lay.device_size, lay.total * lay.block_size))

    def one(i):
        runs = lay.runs(*record["ranges"][i])
        skip = lay.size if i == 0 else 0
        fd = os.open(dest, os.O_WRONLY)
        try:
            at = 0
            pos, left = runs[0] if runs else (0, 0)
            for b in inflate([pieces[i]], tell):
                view = memoryview(b)
                if skip:
                    n = min(skip, len(view))
                    view, skip = view[n:], skip - n
                while view:
                    if not left:
                        raise PieceError("a piece holds more than its blocks")
                    n = os.pwrite(fd, view[:left], pos)
                    view, pos, left = view[n:], pos + n, left - n
                    if not left:
                        at += 1
                        pos, left = runs[at] if at < len(runs) else (0, 0)
            if left or skip:
                raise PieceError("a piece holds less than its blocks")
        finally:
            os.close(fd)
    pool = concurrent.futures.ThreadPoolExecutor(workers())
    try:
        futs = [pool.submit(one, i) for i in sorted(range(len(pieces)), key=lambda i: -pieces[i].size)]
        for f in concurrent.futures.as_completed(futs):
            f.result()
    except BaseException:
        stop.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return dest


def copy_sparse(src, dst, progress=None):
    """*src* copied to *dst* with its holes kept, several stretches at once."""
    fd = os.open(src, os.O_RDONLY)
    try:
        size, jobs, at = os.fstat(fd).st_size, [], 0
        while at < size:
            try:
                at = os.lseek(fd, at, os.SEEK_DATA)
            except OSError:                             # nothing but hole to the end
                break
            end = os.lseek(fd, at, os.SEEK_HOLE)
            while at < end:
                n = min(4 * MEMBER, end - at)
                jobs.append((at, n))
                at += n
        with open(dst, "wb") as out:
            out.truncate(size)
            done, lock = [0], threading.Lock()

            def one(job):
                pos, left = job
                while left:
                    n = os.pwrite(out.fileno(), os.pread(fd, min(4 * CHUNK, left), pos), pos)
                    if not n:
                        raise OSError("the copy ended early")
                    pos, left = pos + n, left - n
                    with lock:
                        done[0] += n
                    if progress is not None:
                        progress(done[0])
            with concurrent.futures.ThreadPoolExecutor(min(4, workers())) as pool:
                for _ in pool.map(one, jobs):
                    pass
    finally:
        os.close(fd)
