"""PAD-2663: every file of a Spike 3 card into the store's objects, on several processor cores at once.

The store's first copy of a card was one loop: read 4 MB through /mnt, decrypt it, hash it, write it, next. A
fast drive waited for the processor and the processor for the drive. Threads do not help: Python's own lock makes
four of them decrypt slower than one. So whole files are handed to worker PROCESSES:

* :class:`Plan` walks each partition with the app's own reader and notes where on the card every file lies. Files
  are taken in the order they lie there, small neighbours in one read, so a hard disk reads forward.
* a worker reads the card itself, decrypts, hashes and writes the object. Nothing but file names passes between it
  and the build. On a Windows drive Windows does the reading (winbytes.py): /mnt is a third of the speed or less.
* the build makes the tree afterwards, from the object names (s3store.py ``link_tree``).

Measured on Fallout LE 0.83: docs/plans/spike3_emulation.md. Imports nothing of s3store.py: it is imported by it.
"""
import collections
import ctypes
import hashlib
import multiprocessing
import os
import signal
import stat
import tempfile
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool

import winbytes

#: the most read, and decrypted, at once. Readers on different big files send a hard disk back and forth, so each
#: reads a good stretch before the next has its turn: Fallout LE in 75 s, 88 s with 4 MB
CHUNK = 16 << 20
#: files with no more than this between them on the card are read together, what lies between included
GAP = 256 << 10
#: a stretch of zeros this long is left out of the object (a hole)
HOLE = 1 << 20
ZERO = bytes(HOLE)
#: worker processes at most, and how many of them may be reading the card at once
WORKERS, READS = 8, 4

#: how a partition's bytes are had: where it starts on the image, and the cipher's unit, tweak step, key and
#: decrypt call (key None: not encrypted)
Segment = collections.namedtuple("Segment", "base unit step key decrypt")
#: one file to copy; *pieces* is [(place in the partition, length, place in the file)]
File = collections.namedtuple("File", "ident size mode uid gid atime mtime pieces")


class Stopped(Exception):
    """The build is ending: a worker gives up the file it is on."""


class WorkerDied(Exception):
    """A worker process was killed, which on a PC means the memory ran out."""


# ------------------------------------------------------------------------------------- the card's bytes
class Source:
    """The image: read by Windows when it is on a Windows drive and *windows* allows it, else as any file."""

    def __init__(self, path, windows=True):
        self.path = path
        self.win = winbytes.open_file(os.path.realpath(path), helpers=1) if windows else None
        self.fd = None

    def read(self, off, n):
        """*n* bytes at *off*, fewer only where the image ends."""
        if self.win is not None:
            try:
                return self.win.read(off, n)
            except winbytes.Gone:
                self.win.close()
                self.win = None
        if self.fd is None:
            self.fd = os.open(self.path, os.O_RDONLY)
        out = bytearray()
        while len(out) < n:
            b = os.pread(self.fd, n - len(out), off + len(out))
            if not b:
                break
            out += b
        return out

    def close(self):
        if self.win is not None:
            self.win.close()
        if self.fd is not None:
            os.close(self.fd)
        self.win = self.fd = None


class Blocks:
    """A :class:`Source` as the file object the app's partition reader wants. It is asked for an inode here and a
    directory there, so it reads 1 MB at a time and keeps the last few."""
    BLOCK, KEEP = 1 << 20, 128

    def __init__(self, source):
        self.source, self.pos, self.kept = source, 0, collections.OrderedDict()

    def seek(self, off, whence=0):
        self.pos = off + (0, self.pos, os.path.getsize(self.source.path) if whence == 2 else 0)[whence]
        return self.pos

    def tell(self):
        return self.pos

    def _block(self, i):
        b = self.kept.pop(i, None)
        if b is None:
            b = bytes(self.source.read(i * self.BLOCK, self.BLOCK))
            while len(self.kept) >= self.KEEP:
                self.kept.popitem(last=False)
        self.kept[i] = b
        return b

    def read(self, n):
        if n <= 0:
            return b""
        first, last = self.pos // self.BLOCK, (self.pos + n - 1) // self.BLOCK
        at = self.pos - first * self.BLOCK
        out = b"".join(self._block(i) for i in range(first, last + 1))[at:at + n]
        self.pos += len(out)
        return out


# --------------------------------------------------------------------------------------------- the plan
def segment(fs):
    """The :class:`Segment` of an open partition (the app's Ext4Reader, over its decrypting reader or not)."""
    r = fs.f
    if hasattr(r, "_phys_base"):
        return Segment(r._phys_base, r._sector, r._iv_step, r._mk, r._xts)
    return Segment(fs.base, 1, 0, None, None)


def pieces(fs, inode):
    """Where a file's bytes lie. What is in no piece reads as zeros: a hole, or blocks never written."""
    bs, size, out = fs.block_size, inode["size"], []
    for log, phys, count, unwritten in fs._runs_flagged(inode):
        off = log * bs
        n = min(count * bs, size - off)
        if unwritten or n <= 0:
            continue
        if out and out[-1][0] + out[-1][1] == phys * bs and out[-1][2] + out[-1][1] == off:
            out[-1] = (out[-1][0], out[-1][1] + n, out[-1][2])
        else:
            out.append((phys * bs, n, off))
    return out


def _span(f):
    return min(p[0] for p in f.pieces), max(p[0] + p[1] for p in f.pieces)


def batches(files):
    """The :class:`File` s of one partition as lists to copy in one go, in the order they lie on the card."""
    empty = [f for f in files if not f.pieces]
    out = [empty[i:i + 200] for i in range(0, len(empty), 200)]
    start = end = None
    for f in sorted((f for f in files if f.pieces), key=lambda f: f.pieces[0][0]):
        lo, hi = _span(f)
        if start is not None and 0 <= lo - end <= GAP and hi - start <= CHUNK:
            out[-1].append(f)
            end = max(end, hi)
        else:
            out.append([f])
            start, end = lo, hi
    return out


class Plan:
    """The files of a card's partitions, each inode once however many names it has."""

    def __init__(self):
        self.segments, self.files, self.total = [], [], 0

    def add(self, fs, entries):
        """Take in a partition: *entries* is its ``iter_tree()``. Returns its number, for :meth:`run`'s keys."""
        part, seen, files = len(self.segments), set(), []
        for _rel, kind, ino, inode in entries:
            if kind != "file" or ino in seen:
                continue
            seen.add(ino)
            files.append(File((part, ino), inode["size"], inode["mode"], inode["uid"], inode["gid"],
                              inode["atime"], inode["mtime"], pieces(fs, inode)))
            self.total += inode["size"]
        self.segments.append(segment(fs))
        self.files.append(files)
        return part

    def run(self, image, objects, tick=None, windows=True, workers=None):
        """Copy it all into the *objects* folder. Returns ``({(partition, inode): object name}, names no other
        card has)``. ``tick(n)`` hears of every *n* bytes read, about once a second."""
        todo = [(part, b) for part, files in enumerate(self.files) for b in batches(files)]
        if not todo:
            return {}, set()
        ctx = multiprocessing.get_context("fork")      # Linux: the plan and the key are simply there, on no pipe
        done, stop = ctx.Value("Q", 0), ctx.Event()
        workers = min(workers or min(WORKERS, len(os.sched_getaffinity(0))), len(todo))
        work = _Work(image, windows, self.segments, objects, ctx.Semaphore(READS), done, stop)
        keys, new, told = {}, set(), 0
        pool = ProcessPoolExecutor(workers, ctx, _start, (work, os.getpid()))
        try:
            left = {pool.submit(_copy, *t) for t in todo}
            while left:
                ready, left = wait(left, 1.0, FIRST_COMPLETED)
                for f in ready:
                    for ident, key, fresh in f.result():
                        keys[ident] = key
                        if fresh:
                            new.add(key)
                now = done.value
                if tick and now > told:
                    tick(now - told)
                    told = now
        except BrokenProcessPool:
            raise WorkerDied("a worker process was killed") from None
        finally:
            stop.set()                                 # nothing to a run that is through
            pool.shutdown(wait=True, cancel_futures=True)
        return keys, new


# ------------------------------------------------------------------------------------------- the workers
_Work = collections.namedtuple("_Work", "image windows segments objects reading done stop")
_work = _source = None


def _start(work, parent):
    global _work, _source
    signal.signal(signal.SIGTERM, signal.SIG_DFL)      # the build's own handlers came along in the fork
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)       # Ctrl-C reaches everyone; the build tells us
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)         # PR_SET_PDEATHSIG: a killed build leaves no worker behind
    if os.getppid() != parent:
        os._exit(1)
    _work, _source = work, Source(work.image, work.windows)


def _plain(seg, off, n):
    """*n* bytes at *off* of a partition, decrypted; zeros past the end of the image."""
    lo, hi = off // seg.unit * seg.unit, -(-(off + n) // seg.unit) * seg.unit
    with _work.reading:
        raw = _source.read(seg.base + lo, hi - lo)
    if len(raw) < hi - lo:
        raw = bytes(raw) + bytes(hi - lo - len(raw))
    if seg.key is not None:
        raw = seg.decrypt(seg.key, raw, lo // seg.unit * seg.step, seg.unit, seg.step)
    return memoryview(raw)[off - lo:off - lo + n]


def _copy(part, files):
    """Worker: the objects of one batch, ``[(ident, object name, whether it is new)]``."""
    seg, whole, lo = _work.segments[part], None, 0
    if len(files) > 1 and files[0].pieces:             # neighbours: one read holds them all
        spans = [_span(f) for f in files]
        lo = min(s[0] for s in spans)
        whole = _plain(seg, lo, max(s[1] for s in spans) - lo)
    return [_copy_file(f, seg, whole, lo) for f in files]


def _content(f, seg, whole, lo):
    """A file's bytes in order, ``(offset, bytes)``, or ``(offset, None, n)`` for *n* zeros read from nowhere."""
    pos = 0
    for phys, n, off in f.pieces:
        if off > pos:
            yield pos, None, off - pos
        for o in range(0, n, CHUNK):
            k = min(CHUNK, n - o)
            yield (off + o, whole[phys + o - lo:phys + o - lo + k] if whole is not None
                   else _plain(seg, phys + o, k), k)
        pos = off + n
    if f.size > pos:
        yield pos, None, f.size - pos


def _tell(n):
    if _work.stop.is_set():
        raise Stopped()
    with _work.done.get_lock():
        _work.done.value += n


def _copy_file(f, seg, whole, lo):
    h = hashlib.sha256()
    fd, tmp = tempfile.mkstemp(dir=os.path.join(_work.objects, "tmp"))
    try:
        os.ftruncate(fd, f.size)
        for off, data, n in _content(f, seg, whole, lo):
            for o in range(0, n, HOLE):
                k = min(HOLE, n - o)
                b = ZERO[:k] if data is None else data[o:o + k]
                h.update(b)
                if data is not None and b != ZERO[:k]:
                    at = off + o
                    while b:
                        w = os.pwrite(fd, b, at)
                        b, at = b[w:], at + w
                if data is None:
                    _tell(k)
            if data is not None:
                _tell(n)
        mode = stat.S_IMODE(f.mode)
        key = "%s-%o-%d-%d" % (h.hexdigest(), mode, f.uid, f.gid)
        dst = os.path.join(_work.objects, key[:2], key)
        os.fchown(fd, f.uid, f.gid)
        os.fchmod(fd, mode)
        os.utime(fd, (f.atime, f.mtime))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            os.link(tmp, dst)                          # not a rename: two workers may hold the same bytes
            return f.ident, key, True
        except FileExistsError:
            # no tree has it: another worker's just now, or left by a build that was cut short
            return f.ident, key, os.stat(dst).st_nlink == 1
    finally:
        os.close(fd)
        os.unlink(tmp)
