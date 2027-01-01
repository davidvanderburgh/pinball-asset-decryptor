"""Card images stored COMPACT: sparse files, same path, same bytes (PAD-1507).

A Spike 3 card image is the whole 64 GB card - 61.9 GB - and measured on
Pokemon LE 0.82 only 3.35 GB of it is data; the other 58.6 GB is zeros
(the LUKS partitions are mostly never-written space).  Eight titles took
462 GB of D:.  Compressing them (zip, xz) would make them unusable to
develop against: the rig opens the card read-only in place, the app seeks
around it, the writer copies it.  A SPARSE file is the compact form that
still IS the card: NTFS (and ext4) keep only the clusters that hold data,
the zero runs become holes that cost nothing, and every reader - the app,
WSL's /mnt/d, losetup -r, cryptsetup - reads the very same bytes back,
holes as zeros.  Reads get faster too: a hole is answered without the disk.

What is here:

* :func:`compact_file` - make an existing image sparse IN PLACE: every
  all-zero run of at least ``min_hole`` becomes a hole.  Only ranges that
  were just read back as zeros are touched, so the bytes cannot change.
  Only the file's ALLOCATED ranges are read, so a second run over an
  already-compact card is seconds, not a 62 GB read.
* :func:`sparse_copy` - copy an image to a new sparse file (the build's
  card copy; a plain CopyFileEx writes every zero back out).
* :func:`move_card` - move an image to another folder or drive and keep it
  compact (Explorer's move to another drive writes the holes back out).
* :func:`copy_card` - copy an image to another folder (or beside itself)
  and keep the copy compact (Explorer's copy writes the holes back out).
* :func:`zip_card` and :func:`zip_reason` - a folder that cannot hold a
  compact card (Google Drive, a cloud folder, an exFAT stick) gets it as a
  .zip the size of its data instead.
* :func:`import_card` - bring a new image into a library folder compact,
  from a .raw/.img or straight out of a .zip/.xz/.gz/.bz2 download.
* :func:`compact_folder` and :func:`main` - the library tool:
  ``python -m pinball_decryptor.core.sparse_card D:\\Pinball\\images\\Stern\\spike3``.

A filesystem without sparse files (FAT32, exFAT, some network shares)
refuses the holes; then nothing is lost, the file just stays full size.
"""

from __future__ import annotations

import bz2
import ctypes
import errno
import gzip
import lzma
import os
import struct
import sys
import time
import zipfile
from dataclasses import dataclass, field

from . import rawdevice as rd

#: the granule the scan looks at: NTFS frees a sparse file's clusters in
#: 16-cluster compression units, 64 KiB on a 4 KiB-cluster volume
BLOCK = 64 * 1024
#: the read size
CHUNK = 16 * 1024 * 1024
#: the smallest zero run worth a hole: smaller ones save little and split
#: the data into more fragments
MIN_HOLE = 1024 * 1024

#: what the library tool treats as a card image
IMAGE_SUFFIXES = (".raw", ".img")
#: compressed downloads :func:`import_card` unpacks
ARCHIVE_SUFFIXES = (".zip", ".xz", ".gz", ".bz2")

#: a copy hands the drive at most this much before it waits for it.  PLAN-progress-bar.md
#: PR 5 (Simon, 2026-12-08: "it isn't really possible ... Something must be wrong"): a
#: Godzilla Write's background card copy left up to 6 GB in Windows' cache, unwritten,
#: against Windows' own limit of about 1 GB; while that drained every other write in the
#: app waited (the build's 1 KB sound plan for 3-28 s), so the same Write took 1 min 14 s
#: one time and 2 min the next.  Flushed every 256 MB the copy goes at the drive's speed
#: and the rest of the app's writes go straight through.
FLUSH_EVERY = 256 * 1024 * 1024

_ZERO_CHUNK = bytes(CHUNK)
_ZERO_BLOCK = bytes(BLOCK)

_FSCTL_QUERY_ALLOCATED_RANGES = 0x000940CF
_ERROR_MORE_DATA = 234
_FALLOC_FL_KEEP_SIZE = 0x01
_FALLOC_FL_PUNCH_HOLE = 0x02


# ---------------------------------------------------------------- filesystem


def on_disk_size(path):
    """Bytes *path* really takes on its drive (holes cost nothing)."""
    if sys.platform == "win32":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = k32.GetCompressedFileSizeW
        fn.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
        fn.restype = ctypes.c_ulong
        high = ctypes.c_ulong(0)
        low = fn(os.path.abspath(path), ctypes.byref(high))
        if low == 0xFFFFFFFF and ctypes.get_last_error():
            return os.path.getsize(path)
        return (high.value << 32) | low
    st = os.stat(path)
    blocks = getattr(st, "st_blocks", None)
    return st.st_size if blocks is None else blocks * 512


def allocated_ranges(f, size):
    """The ``(offset, length)`` ranges of open file *f* that hold clusters,
    in order.  Everything else is a hole and reads as zeros.  The whole file
    when the filesystem cannot say."""
    if size <= 0:
        return []
    if sys.platform == "win32":
        got = _win_allocated_ranges(f, size)
    else:
        got = _posix_allocated_ranges(f, size)
    return [(0, size)] if got is None else got


def _win_allocated_ranges(f, size):
    try:
        import msvcrt
        from ctypes import wintypes
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(f.fileno()))
    except (OSError, ValueError, AttributeError, ImportError):
        return None
    out = []
    start = 0
    n = 512
    while start < size:
        inbuf = ctypes.create_string_buffer(struct.pack("<qq", start,
                                                        size - start))
        outbuf = ctypes.create_string_buffer(16 * n)
        ret = ctypes.c_ulong(0)
        ok = rd._DeviceIoControl(handle, _FSCTL_QUERY_ALLOCATED_RANGES,
                                 inbuf, 16, outbuf, 16 * n,
                                 ctypes.byref(ret), None)
        more = (not ok) and ctypes.get_last_error() == _ERROR_MORE_DATA
        if not ok and not more:
            return None
        cnt = ret.value // 16
        for i in range(cnt):
            off, ln = struct.unpack_from("<qq", outbuf.raw, 16 * i)
            out.append((off, ln))
        if not more or cnt == 0:
            break
        start = out[-1][0] + out[-1][1]
    return out


def _posix_allocated_ranges(f, size):
    """None when the drive cannot say, which is not the same as "no data".
    PAD-2817: macOS hands SEEK_DATA to the drive's own filesystem, and Mac OS
    Extended answers ENOTTY, a network share ENOTSUP, others what they like.
    Any error was read as "nothing but hole from here", so a card on such a
    drive was copied as 7.9 GB of zeros.  Only ENXIO means that."""
    seek_data = getattr(os, "SEEK_DATA", None)
    seek_hole = getattr(os, "SEEK_HOLE", None)
    if seek_data is None:
        return None
    fd = f.fileno()
    out = []
    pos = 0
    try:
        while pos < size:
            try:
                d = os.lseek(fd, pos, seek_data)
            except OSError as e:
                if e.errno != errno.ENXIO:
                    return None
                break                # no data past pos
            h = min(os.lseek(fd, d, seek_hole), size)
            out.append((d, h - d))
            pos = h
        # "All hole" of a file that takes room is a wrong answer, and a Mac's
        # file with no blocks can be one its cloud drive has yet to fetch.
        # Reading it all costs time; believing it costs the card.
        if not out and (sys.platform == "darwin" or os.fstat(fd).st_blocks):
            return None
    except OSError:
        return None
    return out


def _set_sparse(f):
    """Mark *f* sparse (Windows); True when the filesystem allows holes."""
    if sys.platform != "win32":
        return True
    return rd._win_fsctl(f, rd._FSCTL_SET_SPARSE)


_libc = None


def _punch(f, off, n):
    """Turn ``[off, off+n)`` of *f* into a hole.  True when it became one."""
    if sys.platform == "win32":
        return rd._win_fsctl(f, rd._FSCTL_SET_ZERO_DATA,
                             rd._ZeroDataInformation(off, off + n))
    global _libc
    try:
        if _libc is None:
            _libc = ctypes.CDLL(None, use_errno=True)
            _libc.fallocate.argtypes = [ctypes.c_int, ctypes.c_int,
                                        ctypes.c_longlong, ctypes.c_longlong]
        return _libc.fallocate(f.fileno(),
                               _FALLOC_FL_PUNCH_HOLE | _FALLOC_FL_KEEP_SIZE,
                               off, n) == 0
    except (OSError, AttributeError):
        return False


def _flush(f):
    """NTFS counts a write's clusters once the cache has written them."""
    try:
        os.fsync(f.fileno())
    except OSError:
        pass


class _Paced:
    """Flushes *f* once every :data:`FLUSH_EVERY` bytes handed to :meth:`wrote`,
    so a whole-card write never runs far ahead of its drive (PR #78's limit,
    kept for the full-size copy, the import unpack and the in-place expand)."""

    def __init__(self, f):
        self.f = f
        self.n = 0

    def wrote(self, n):
        self.n += n
        if self.n >= FLUSH_EVERY:
            _flush(self.f)
            self.n = 0


def _times(path):
    st = os.stat(path)
    return (st.st_atime_ns, st.st_mtime_ns)


def _put_times(path, times):
    """Give *path* back the (atime, mtime) of :func:`_times` (PAD-1510).
    Compacting or expanding changes no byte, so the card keeps its date: the
    Spike 2 library matches a D: original to its library copy by name, size
    AND modified time, and a library tool sorting by date should not see
    every card as new.  Called after the file is closed: Windows can stamp
    the time again when a written handle closes."""
    try:
        os.utime(path, ns=times)
    except OSError:
        pass


# ---------------------------------------------------------------- the scan


def _zero_runs(f, ranges, *, min_hole, progress=None, total=0, done0=0):
    """Yield the ``(offset, length)`` all-zero runs of at least *min_hole*
    inside the allocated *ranges* of *f*, 64 KiB aligned."""
    done = done0
    for start, length in ranges:
        end = start + length
        # whole blocks only: a partial unit at the range's edge stays data
        pos = -(-start // BLOCK) * BLOCK
        run = None
        f.seek(pos)
        while pos < end:
            want = min(CHUNK, end - pos)
            b = f.read(want)
            if not b:
                break
            if len(b) == CHUNK and b == _ZERO_CHUNK:
                zero_all = True
            else:
                zero_all = False
            nblk = len(b) // BLOCK
            if zero_all:
                if run is None:
                    run = pos
            else:
                for i in range(nblk):
                    if b[i * BLOCK:(i + 1) * BLOCK] == _ZERO_BLOCK:
                        if run is None:
                            run = pos + i * BLOCK
                    elif run is not None:
                        s = pos + i * BLOCK
                        if s - run >= min_hole:
                            yield run, s - run
                        run = None
                if len(b) % BLOCK and run is not None:
                    s = pos + nblk * BLOCK     # the tail is not a whole block
                    if s - run >= min_hole:
                        yield run, s - run
                    run = None
            pos += len(b)
            done += len(b)
            if progress:
                progress(done, total)
        if run is not None:
            s = min(pos, end) // BLOCK * BLOCK
            if s - run >= min_hole:
                yield run, s - run


@dataclass
class CompactResult:
    path: str
    size: int
    before: int                 # bytes on disk before
    after: int                  # bytes on disk after
    holes: int = 0
    sparse_ok: bool = True      # False: the filesystem refused holes
    seconds: float = 0.0
    notes: list = field(default_factory=list)

    @property
    def saved(self):
        return max(0, self.before - self.after)


def takes_less(path, min_hole=MIN_HOLE):
    """True when the card at *path* is stored compact as Explorer can tell
    without opening it: it is marked sparse and at least *min_hole* of it
    has no disk space behind it.  This is the rule the card's icon goes by
    (tools/padicon/padicon.c says the same in C, PAD-1522); False on any
    error and for a file that is not there."""
    try:
        st = os.stat(path)
        if sys.platform == "win32":
            # FILE_ATTRIBUTE_SPARSE_FILE
            if not getattr(st, "st_file_attributes", 0) & 0x200:
                return False
        return on_disk_size(path) + min_hole <= st.st_size
    except OSError:
        return False


def shell_refresh(path):
    """Tell Explorer the file changed, so its icon is asked for again (a
    card just made compact, or full size, shows it at once).  Never raises."""
    if sys.platform != "win32":
        return
    try:
        fn = ctypes.windll.shell32.SHChangeNotify
        fn.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p,
                       ctypes.c_void_p]
        fn.restype = None
        # SHCNE_UPDATEITEM, SHCNF_PATHW
        fn(0x00002000, 0x0005, os.path.abspath(path), None)
    except Exception:                                   # noqa: BLE001
        pass


def compact_file(path, *, min_hole=MIN_HOLE, progress=None, log=None):
    """Make the image at *path* sparse in place; the bytes do not change,
    nor does its modified time.  Returns a :class:`CompactResult`."""
    times = _times(path)
    try:
        res = _compact_open(path, min_hole=min_hole, progress=progress)
    finally:
        _put_times(path, times)
        shell_refresh(path)
    if log:
        log(describe(res))
    return res


def _compact_open(path, *, min_hole, progress):
    t0 = time.monotonic()
    size = os.path.getsize(path)
    with open(path, "r+b", buffering=0) as f:
        _flush(f)               # what is on disk, not what the cache holds
        before = on_disk_size(path)
        res = CompactResult(path, size, before, before)
        if not _set_sparse(f):
            res.sparse_ok = False
            res.notes.append("this drive does not keep sparse files")
            return res
        ranges = allocated_ranges(f, size)
        total = sum(n for _o, n in ranges)
        # collected first: punching while the scan reads the same range
        # would change what the allocated-range walk sees
        runs = list(_zero_runs(f, ranges, min_hole=min_hole,
                               progress=progress, total=total))
        for off, n in runs:
            if _punch(f, off, n):
                res.holes += 1
            else:
                res.sparse_ok = False
                res.notes.append("hole refused at 0x%x" % off)
                break
        _flush(f)
    res.after = on_disk_size(path)
    res.seconds = time.monotonic() - t0
    return res


# ---------------------------------------------------------------- copies


class _SparseWriter:
    """A new file at full *size*, holes everywhere; :meth:`write_at` lays
    data down, zero blocks are skipped so they stay holes."""

    def __init__(self, path, size):
        self.f = open(path, "w+b", buffering=0)
        self.size = size
        self.sparse = rd.sparse_truncate(self.f, size)

    def write_at(self, off, b):
        n = len(b)
        if not n:
            return
        if b == (_ZERO_CHUNK[:n] if n <= CHUNK else bytes(n)):
            return
        if not self.sparse:
            self.f.seek(off)
            self.f.write(b)
            return
        # block by block: only the blocks with data allocate
        i = 0
        while i < n:
            j = min(n, (off + i) // BLOCK * BLOCK + BLOCK - off)
            piece = b[i:j]
            if piece != _ZERO_BLOCK[:len(piece)]:
                self.f.seek(off + i)
                self.f.write(piece)
            i = j

    def close(self):
        # flushed before the size is asked: NTFS reports a fresh write's
        # clusters only once the cache wrote them
        try:
            os.fsync(self.f.fileno())
        except OSError:
            pass
        self.f.close()


# PAD-2327: a big copy on Windows goes around the file cache.  Written 64 KB
# at a time through the cache, a 17 GB card took 60 to 80 s of a build and
# slowed everything else the build was reading and working out meanwhile; the
# same card in big uncached pieces takes about 40, and leaves nothing unwritten
# behind it for other writes to wait on (what FLUSH_EVERY is for below).

#: Copies with less data than this go through the cache, which is quicker.
DIRECT_MIN = 256 << 20
#: How many pieces are on their way at once, and how big each is.
DIRECT_THREADS = 3
DIRECT_CHUNK = 8 << 20
#: Uncached reads and writes start and end on a multiple of this.
DIRECT_ALIGN = 4096
#: Windows errors that mean "not this way", not "the drive is broken": invalid
#: function, not supported, invalid parameter
_NOT_DIRECT = (1, 50, 87)


class _NoDirect(Exception):
    """This copy can't go around the cache; copy it the ordinary way."""


class _DirectFile:
    """A file on Windows opened around the file cache (``FILE_FLAG_NO_BUFFERING``);
    offsets, lengths and buffers must be aligned."""

    def __init__(self, path, writable=False):
        from ctypes import wintypes as w

        class Overlapped(ctypes.Structure):
            _fields_ = [("a", ctypes.c_void_p), ("b", ctypes.c_void_p),
                        ("lo", w.DWORD), ("hi", w.DWORD), ("ev", w.HANDLE)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = w.HANDLE
        k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID,
                                  w.DWORD, w.DWORD, w.HANDLE]
        k.CloseHandle.argtypes = [w.HANDLE]
        for fn in (k.ReadFile, k.WriteFile):
            fn.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD,
                           ctypes.POINTER(w.DWORD), ctypes.POINTER(Overlapped)]
        self._k, self._ov, self._dword = k, Overlapped, w.DWORD
        self.path = path
        # share everything; open what is there; no buffering
        self.h = k.CreateFileW(os.path.abspath(path),
                               0xC0000000 if writable else 0x80000000,
                               7, None, 3, 0x20000000, None)
        if self.h in (None, w.HANDLE(-1).value):
            self.h = None
            raise _NoDirect("error %d" % ctypes.get_last_error())

    def _io(self, fn, addr, n, off):
        ov = self._ov(lo=off & 0xFFFFFFFF, hi=off >> 32)
        got = self._dword(0)
        if not fn(self.h, addr, n, ctypes.byref(got), ctypes.byref(ov)):
            code = ctypes.get_last_error()
            if code in _NOT_DIRECT:
                raise _NoDirect("error %d" % code)
            e = ctypes.WinError(code)
            e.filename = self.path
            raise e
        if got.value != n:
            raise OSError("%s: %d of %d bytes at %d" % (self.path, got.value,
                                                        n, off))

    def read(self, addr, n, off):
        self._io(self._k.ReadFile, addr, n, off)

    def write(self, addr, n, off):
        self._io(self._k.WriteFile, addr, n, off)

    def close(self):
        if self.h is not None:
            self._k.CloseHandle(self.h)
            self.h = None


def _direct_pieces(ranges, end):
    """*ranges* below *end* as ``[(offset, length)]`` pieces of at most
    DIRECT_CHUNK, each starting and ending on a multiple of BLOCK (or at
    *end*), none overlapping: two writers never share a block."""
    pieces = []
    at = 0
    for off, n in ranges:
        a = max(at, off // BLOCK * BLOCK)
        b = min(end, -(-(off + n) // BLOCK) * BLOCK)
        while a < b:
            c = min(b, (a // DIRECT_CHUNK + 1) * DIRECT_CHUNK)
            pieces.append((a, c - a))
            a = c
        at = max(at, b)
    return pieces


def _direct_copy(src, dst, ranges, end, tell, cancel):
    """Copy *ranges* of *src* (up to *end*, a multiple of DIRECT_ALIGN) into
    the existing sparse file *dst* around the cache, leaving its zero blocks
    holes.  ``tell(bytes)`` and *cancel* are called on the caller's thread.
    Raises :class:`_NoDirect` when the drive won't have it."""
    import mmap
    import threading
    pieces = _direct_pieces(ranges, end)
    lock = threading.Condition()
    state = {"next": 0, "done": 0, "live": 0, "err": None, "stop": False}

    def work(rd_f, wr_f, buf):
        addr = ctypes.addressof(ctypes.c_char.from_buffer(buf))
        try:
            while True:
                with lock:
                    if state["stop"] or state["next"] >= len(pieces):
                        return
                    off, n = pieces[state["next"]]
                    state["next"] += 1
                rd_f.read(addr, n, off)
                first = None                # where the data being joined began
                for i in range(0, n + BLOCK, BLOCK):
                    j = min(i + BLOCK, n)
                    data = i < n and (any(buf[i:i + 16])
                                      or buf[i:j] != _ZERO_BLOCK[:j - i])
                    if data and first is None:
                        first = i
                    elif not data and first is not None:
                        last = min(i, n)
                        wr_f.write(addr + first, last - first, off + first)
                        first = None
                with lock:
                    state["done"] += n
                    lock.notify_all()
        except BaseException as e:          # noqa: BLE001 - raised by the caller
            with lock:
                state["err"] = state["err"] or e
                state["stop"] = True
        finally:
            with lock:
                state["live"] -= 1
                lock.notify_all()

    files, threads = [], []
    try:
        for _ in range(max(1, min(DIRECT_THREADS, len(pieces)))):
            a = _DirectFile(src)
            files.append(a)
            b = _DirectFile(dst, writable=True)
            files.append(b)
            # an anonymous map starts on a page, which uncached I/O needs
            threads.append(threading.Thread(
                target=work, args=(a, b, mmap.mmap(-1, DIRECT_CHUNK)),
                name="card-copy", daemon=True))
        state["live"] = len(threads)
        started = 0
        try:
            for t in threads:
                t.start()
                started += 1
            while True:
                with lock:
                    if state["live"]:
                        lock.wait(0.25)
                    live, done = state["live"], state["done"]
                if cancel:
                    cancel()
                tell(done)
                if not live:
                    break
        finally:
            with lock:
                state["stop"] = True
            for t in threads[:started]:
                t.join()
    finally:
        for f in files:
            f.close()
    if state["err"] is not None:
        raise state["err"]


def direct_put(dst, puts):
    """Write whole files into places in the existing file *dst* around the cache: *puts* is ``[(source, offset in
    it, offset in dst, length)]``, places that never overlap; past a source's end the bytes are zeros. False when
    that can't be done here (nothing says how much was written: write it all the ordinary way)."""
    from . import side_by_side
    if (sys.platform != "win32" or os.environ.get("PAD_COPY_DIRECT") == "0"
            or sum(p[3] for p in puts) < DIRECT_MIN
            or any(v % DIRECT_ALIGN for p in puts for v in p[2:])):
        return False
    pieces = [(src, a + i, b + i, min(DIRECT_CHUNK, n - i))
              for src, a, b, n in puts for i in range(0, n, DIRECT_CHUNK)]

    def lane(mine):
        import mmap
        buf = mmap.mmap(-1, DIRECT_CHUNK)       # starts on a page, which uncached I/O needs
        addr = ctypes.addressof(ctypes.c_char.from_buffer(buf))
        out = _DirectFile(dst, writable=True)
        try:
            for src, a, b, n in mine:
                with open(src, "rb") as f:
                    f.seek(a)
                    data = f.read(n)
                buf[:n] = data + bytes(n - len(data))
                out.write(addr, n, b)
        finally:
            out.close()

    try:
        side_by_side.each(lane, [pieces[i::DIRECT_THREADS] for i in range(DIRECT_THREADS)],
                          DIRECT_THREADS, "card-put")
    except _NoDirect:
        return False
    return True


def _direct_wanted(ranges, sparse):
    """Copy around the cache?  On Windows, a copy worth it, onto a drive with
    holes; ``PAD_COPY_DIRECT=0`` says no."""
    return (sys.platform == "win32" and sparse
            and os.environ.get("PAD_COPY_DIRECT") != "0"
            and sum(n for _o, n in ranges) >= DIRECT_MIN)


def overlap(a, b):
    """The parts of the sorted, disjoint ``[(offset, length)]`` lists *a* and
    *b* that are in both."""
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        lo = max(a[i][0], b[j][0])
        end_a, end_b = a[i][0] + a[i][1], b[j][0] + b[j][1]
        if min(end_a, end_b) > lo:
            out.append((lo, min(end_a, end_b) - lo))
        if end_a <= end_b:
            i += 1
        else:
            j += 1
    return out


def sparse_copy(src, dst, *, progress=None, cancel=None, wanted=None):
    """Copy image *src* to a new sparse file *dst*: only *src*'s allocated
    ranges are read, and only blocks with data are written.  *progress* is
    ``progress(done, total)`` in bytes of *src* covered; *cancel* a callable
    that raises to stop.  *wanted* (sorted, disjoint ``[(offset, length)]``)
    limits the copy to those parts of the card; the rest of *dst* reads as
    zeros (PAD-2333: what the card's filesystems call free).  Returns the
    bytes written."""
    size = os.path.getsize(src)
    written = 0
    unflushed = 0
    w = _SparseWriter(dst, size)
    try:
        with open(src, "rb", buffering=0) as fi:
            ranges = allocated_ranges(fi, size)
            if wanted is not None:
                ranges = overlap(ranges, wanted)
            covered = 0
            hole_bytes = size - sum(n for _o, n in ranges)

            def tell(done):
                if progress:
                    progress(min(size, done + hole_bytes
                                 * done // max(size - hole_bytes, 1)), size)

            if _direct_wanted(ranges, w.sparse):
                end = size // DIRECT_ALIGN * DIRECT_ALIGN
                try:
                    _direct_copy(src, dst, ranges, end, tell, cancel)
                except _NoDirect:
                    pass                    # all of it again, the ordinary way
                else:
                    written = sum(max(0, min(o + n, end) - o)
                                  for o, n in ranges)
                    covered = written
                    ranges = [(end, size - end)] if end < size else []
            for off, n in ranges:
                fi.seek(off)
                pos = off
                end = off + n
                while pos < end:
                    if cancel:
                        cancel()
                    b = fi.read(min(CHUNK, end - pos))
                    if not b:
                        break
                    w.write_at(pos, b)
                    written += len(b)
                    unflushed += len(b)
                    if unflushed >= FLUSH_EVERY:
                        _flush(w.f)
                        unflushed = 0
                    pos += len(b)
                    covered += len(b)
                    tell(covered)
        if not w.sparse:
            # a drive without holes: the gaps have to be real zeros
            w.f.truncate(size)
    finally:
        w.close()
    if progress:
        progress(size, size)
    return written


@dataclass
class MoveResult:
    src: str
    dst: str
    size: int
    before: int                 # bytes on disk where it was
    after: int                  # bytes on disk where it is now
    renamed: bool = False       # the same drive: a rename, nothing copied
    sparse_ok: bool = True      # False: the new drive refused holes
    kept: bool = False          # the original is still there (always, a copy)
    seconds: float = 0.0
    zipped: str = ""            # why it arrived as a .zip ("" = it did not)


class SameFolder(ValueError):
    """The card is already in the folder it is to be moved to."""


def _same_volume(a, b):
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


_FILE_SUPPORTS_SPARSE_FILES = 0x40


def volume_facts(folder):
    """``(label, filesystem, holds sparse files)`` of the drive *folder* is
    on; ``("", "", True)`` where that cannot be asked (not Windows)."""
    if sys.platform != "win32":
        return "", "", True
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    root = ctypes.create_unicode_buffer(300)
    if not k32.GetVolumePathNameW(ctypes.c_wchar_p(os.path.abspath(folder)),
                                  root, 300):
        return "", "", True
    label = ctypes.create_unicode_buffer(128)
    fs = ctypes.create_unicode_buffer(64)
    flags = wintypes.DWORD(0)
    if not k32.GetVolumeInformationW(root, label, 128, None, None,
                                     ctypes.byref(flags), fs, 64):
        return "", "", True
    return label.value, fs.value, bool(flags.value
                                       & _FILE_SUPPORTS_SPARSE_FILES)


def _under(folder, root):
    folder = os.path.normcase(os.path.abspath(folder)).rstrip("\\/")
    root = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
    return bool(root) and (folder == root
                           or folder.startswith(root + os.sep))


def cloud_roots():
    """``[(folder, service name)]``: the folders on this PC's own drives
    that a cloud service uploads (OneDrive, Dropbox, a mirrored Google
    Drive).  A compact card in one is compact on the PC, yet uploaded and
    counted at its whole size.  Best effort: what cannot be read is left
    out."""
    roots = []
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        p = os.environ.get(var)
        if p:
            roots.append((p, "OneDrive"))
    try:
        import json
        for var in ("APPDATA", "LOCALAPPDATA"):
            info = os.path.join(os.environ.get(var, ""), "Dropbox",
                                "info.json")
            if os.path.isfile(info):
                with open(info, encoding="utf-8") as f:
                    for acct in json.load(f).values():
                        if isinstance(acct, dict) and acct.get("path"):
                            roots.append((acct["path"], "Dropbox"))
    except (OSError, ValueError):
        pass
    try:
        import sqlite3
        db = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google",
                          "DriveFS", "root_preference_sqlite.db")
        if os.path.isfile(db):
            con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"),
                                  uri=True, timeout=1)
            try:
                for path, last in con.execute(
                        "select root_path, last_seen_absolute_path "
                        "from roots"):
                    p = last or path
                    if p and os.path.isabs(p):
                        roots.append((p, "Google Drive"))
            finally:
                con.close()
    except Exception:                                   # noqa: BLE001
        pass
    return roots


def zip_reason(dest_dir):
    """Why a card put in *dest_dir* has to be a ``.zip`` to stay small
    (PAD-1539), as the words the window says ("Google Drive", "this exFAT
    drive"), or "" when the folder holds a compact card as it is.

    Compact is NTFS's sparse file: the holes take no disk space.  A drive
    without them (Google Drive's G:, which answers as FAT32; an exFAT or
    FAT32 USB stick) stores the card's whole size, and a cloud folder on
    C: uploads the whole size whatever the PC stores."""
    label, fs, sparse = volume_facts(dest_dir)
    if not sparse:
        if "google drive" in label.lower():
            return "Google Drive"
        return "this %s drive" % fs if fs else "this drive"
    for root, name in cloud_roots():
        if _under(dest_dir, root):
            return name
    return ""


def zip_card(src, dst, *, progress=None, cancel=None):
    """Write card image *src* as the one member of a new ``.zip`` *dst*
    (PAD-1539): the card's holes are zeros that deflate to next to nothing,
    so the zip is about the size of the card's data, on any drive and in any
    cloud.  Only *src*'s allocated ranges are read.  :func:`import_card`
    (and any unzip) gives the same card back, byte for byte.  *progress* and
    *cancel* are :func:`sparse_copy`'s.  Returns the bytes of data read."""
    size = os.path.getsize(src)
    read = 0
    info = zipfile.ZipInfo(os.path.basename(src),
                           time.localtime(os.path.getmtime(src))[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    with open(src, "rb", buffering=0) as fi, \
            zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, allowZip64=True,
                            compresslevel=1) as z, \
            z.open(info, "w", force_zip64=True) as out:
        pos = 0
        for off, n in list(allocated_ranges(fi, size)) + [(size, 0)]:
            while pos < off:                    # a hole: zeros, unread
                if cancel:
                    cancel()
                k = min(CHUNK, off - pos)
                out.write(_ZERO_CHUNK[:k] if k < CHUNK else _ZERO_CHUNK)
                pos += k
            fi.seek(off)
            end = off + n
            while pos < end:
                if cancel:
                    cancel()
                b = fi.read(min(CHUNK, end - pos))
                if not b:
                    raise OSError("%s ended early at %d" % (src, pos))
                out.write(b)
                pos += len(b)
                read += len(b)
                if progress:
                    progress(pos, size)
    if progress:
        progress(size, size)
    return read


def copy_name(src, dest_dir, suffix=""):
    """The path a copy of *src* gets in *dest_dir*: its own name (plus
    *suffix*, ``.zip``), or, a plain copy beside the original, Explorer's
    ``name - Copy.raw`` (then ``- Copy (2)``...)."""
    name = os.path.basename(src)
    if suffix or os.path.normcase(os.path.dirname(os.path.abspath(src))) \
            != os.path.normcase(os.path.abspath(dest_dir)):
        return os.path.join(dest_dir, name + suffix)
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        dst = os.path.join(dest_dir, "%s - Copy%s%s" % (
            stem, "" if n == 1 else " (%d)" % n, ext))
        if not os.path.exists(dst):
            return dst
        n += 1


def _transfer(src, dest_dir, *, remove, progress, cancel, copy, zipped):
    t0 = time.monotonic()
    src = os.path.abspath(src)
    dest_dir = os.path.abspath(dest_dir)
    if not os.path.isfile(src):
        raise FileNotFoundError(src)
    if not os.path.isdir(dest_dir):
        raise FileNotFoundError(dest_dir)
    same = os.path.normcase(os.path.dirname(src)) \
        == os.path.normcase(dest_dir)
    if same and remove:
        raise SameFolder(dest_dir)
    why = zip_reason(dest_dir) if zipped is None else (zipped or "")
    dst = copy_name(src, dest_dir, ".zip" if why else "")
    if os.path.exists(dst):
        raise FileExistsError(dst)
    size = os.path.getsize(src)
    before = on_disk_size(src)
    if remove and not why and _same_volume(os.path.dirname(src), dest_dir):
        os.rename(src, dst)
        shell_refresh(dst)
        return MoveResult(src, dst, size, before, on_disk_size(dst),
                          renamed=True, seconds=time.monotonic() - t0)
    with open(src, "rb", buffering=0) as f:
        data = sum(n for _o, n in allocated_ranges(f, size))
    _need_room(dest_dir, data + (size // 512 if why else 0),
               "the card's data needs %.1f GB")
    times = _times(src)
    part = dst + ".part"
    try:
        if why:
            zip_card(src, part, progress=progress, cancel=cancel)
        else:
            (copy or sparse_copy)(src, part, progress=progress,
                                  cancel=cancel)
        if os.path.exists(dst):
            raise FileExistsError(dst)
        os.replace(part, dst)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    _put_times(dst, times)
    after = os.path.getsize(dst) if why else on_disk_size(dst)
    kept = True
    if remove:
        try:
            os.remove(src)
            kept = False
        except OSError:
            pass                    # in use: both stay, nothing is lost
    shell_refresh(dst)
    return MoveResult(src, dst, size, before, after,
                      sparse_ok=bool(why) or not (
                          after >= size and data + MIN_HOLE <= size),
                      kept=kept, seconds=time.monotonic() - t0, zipped=why)


def move_card(src, dest_dir, *, progress=None, cancel=None, copy=None,
              zipped=None):
    """Move card image *src* into folder *dest_dir* and keep it compact
    (PAD-1535).  Explorer's own move to another drive is a copy
    (CopyFileEx), which writes every hole back out as zeros: a 3 GB compact
    card took its whole 62 GB on the new drive, and as long to write.  Here
    a move on the same drive is a rename (instant, the file untouched); to
    another drive only the card's data is copied (:func:`sparse_copy`),
    written as ``.part``, given the card's dates and renamed when whole, and
    only then is the original removed.  A full-size card arrives compact.

    A folder that cannot keep a card compact (:func:`zip_reason`: Google
    Drive, a cloud folder, an exFAT stick) gets it as ``<name>.zip``
    (:func:`zip_card`, PAD-1539); *zipped* forces that ("" never, a reason
    always).

    *progress* is ``progress(done, total)``, *cancel* a callable that raises
    to stop (the ``.part`` is removed, the original left as it was).
    Raises :class:`SameFolder`, ``FileExistsError`` (a file of that name is
    there already) or :class:`NoRoom`."""
    return _transfer(src, dest_dir, remove=True, progress=progress,
                     cancel=cancel, copy=copy, zipped=zipped)


def copy_card(src, dest_dir, *, progress=None, cancel=None, copy=None,
              zipped=None):
    """Copy card image *src* into folder *dest_dir* and keep the copy
    compact (PAD-1539).  Explorer's copy (CopyFileEx) writes every hole back
    out as zeros, on the same drive as much as on another: a 4 GB compact
    card holding 180 MB made a 4 GB copy.  Here only the card's data is
    copied, as :func:`move_card` does it, and the original is not touched.
    A copy into the card's own folder is named as Explorer names one
    (:func:`copy_name`); a folder that cannot keep a card compact gets
    ``<name>.zip``.  Returns a :class:`MoveResult` (``kept`` always True)."""
    return _transfer(src, dest_dir, remove=False, progress=progress,
                     cancel=cancel, copy=copy, zipped=zipped)


def _open_archive(src):
    """``(stream, size or None, member name)`` for a compressed download."""
    low = src.lower()
    if low.endswith(".zip"):
        z = zipfile.ZipFile(src)
        members = [i for i in z.infolist()
                   if i.filename.lower().endswith(IMAGE_SUFFIXES + (".iso",))
                   and not i.is_dir()]
        if len(members) != 1:
            z.close()
            raise ValueError("%s holds %d card images; expected one"
                             % (src, len(members)))
        m = members[0]
        return z.open(m), m.file_size, os.path.basename(m.filename)
    base = os.path.basename(src)[: src.rfind(".") - len(src)]
    if low.endswith(".xz"):
        return lzma.open(src, "rb"), None, base
    if low.endswith(".gz"):
        return gzip.open(src, "rb"), None, base
    if low.endswith(".bz2"):
        return bz2.open(src, "rb"), None, base
    raise ValueError("not a compressed card download: %s" % src)


def import_card(src, dest_dir, *, progress=None, log=None, replace=False):
    """Bring a new card image into *dest_dir* compact.  *src* is a .raw/.img
    (copied sparse) or a .zip/.xz/.gz/.bz2 holding one (unpacked straight
    into a sparse file, never full size on disk).  Written as ``.part`` and
    renamed when whole.  Returns the new path."""
    low = src.lower()
    if low.endswith(ARCHIVE_SUFFIXES):
        stream, size, name = _open_archive(src)
    else:
        stream, size, name = None, os.path.getsize(src), os.path.basename(src)
    dst = os.path.join(dest_dir, name)
    if os.path.exists(dst) and not replace:
        if stream is not None:
            stream.close()
        raise FileExistsError(dst)
    part = dst + ".part"
    try:
        if stream is None:
            sparse_copy(src, part, progress=progress)
            _put_times(part, _times(src))
        else:
            _unpack_sparse(stream, part, size, progress)
        os.replace(part, dst)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    finally:
        if stream is not None:
            stream.close()
    if log:
        log("%s: %.2f GB card, %.2f GB on disk"
            % (name, os.path.getsize(dst) / 1e9, on_disk_size(dst) / 1e9))
    return dst


def _unpack_sparse(stream, part, size, progress):
    if size is None:
        # an .xz/.gz stream does not say how big it unpacks: grow as it goes
        with open(part, "w+b", buffering=0) as f:
            sparse = _set_sparse(f)
            paced = _Paced(f)
            pos = 0
            while True:
                b = stream.read(CHUNK)
                if not b:
                    break
                _write_blocks(f, pos, b, sparse)
                paced.wrote(len(b))
                pos += len(b)
                if progress:
                    progress(pos, 0)
            f.truncate(pos)
            if sparse and sys.platform == "win32":
                # truncate past the last write allocates on NTFS: free the
                # tail again (it is zeros the stream ended on)
                last = _last_data_end(f, pos)
                if last < pos:
                    _punch(f, last, pos - last)
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        return
    w = _SparseWriter(part, size)
    try:
        paced = _Paced(w.f)
        pos = 0
        while True:
            b = stream.read(CHUNK)
            if not b:
                break
            w.write_at(pos, b)
            paced.wrote(len(b))
            pos += len(b)
            if progress:
                progress(pos, size)
        if not w.sparse:
            w.f.truncate(size)
    finally:
        w.close()
    if pos != size:
        raise OSError("%s unpacked to %d bytes, expected %d" % (part, pos, size))


def _write_blocks(f, pos, b, sparse):
    i = 0
    n = len(b)
    while i < n:
        j = min(n, i + BLOCK)
        piece = b[i:j]
        if not sparse or piece != _ZERO_BLOCK[:len(piece)]:
            f.seek(pos + i)
            f.write(piece)
        i = j


def _last_data_end(f, size):
    r = allocated_ranges(f, size)
    return r[-1][0] + r[-1][1] if r else 0


# ---------------------------------------------------------------- expand


class NoRoom(OSError):
    """The drive has not got the room a full-size card needs."""


def _need_room(folder, need, what="the full-size card needs %.1f GB more"):
    import shutil
    free = shutil.disk_usage(folder).free
    if free < need:
        raise NoRoom(("%s has %.1f GB free; " + what)
                     % (folder, free / 1e9, need / 1e9))


def hole_ranges(f, size):
    """The ``(offset, length)`` holes of open file *f* (the complement of
    :func:`allocated_ranges`)."""
    out = []
    pos = 0
    for off, n in allocated_ranges(f, size):
        if off > pos:
            out.append((pos, off - pos))
        pos = max(pos, off + n)
    if pos < size:
        out.append((pos, size - pos))
    return out


def is_compact(path):
    """True when *path* has holes (it is stored compact)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        return bool(hole_ranges(f, size))


def expand_copy(src, dst, *, progress=None, cancel=None):
    """Write a FULL-SIZE copy of card *src* at *dst*: every byte on disk, the
    form a drive without sparse files (exFAT, FAT32) or another program's
    plain copy wants.  Written as ``.part`` and renamed when whole."""
    size = os.path.getsize(src)
    _need_room(os.path.dirname(os.path.abspath(dst)) or ".", size)
    part = dst + ".part"
    done = 0
    try:
        with open(src, "rb", buffering=0) as fi, \
                open(part, "wb", buffering=0) as fo:
            paced = _Paced(fo)
            while True:
                if cancel:
                    cancel()
                b = fi.read(CHUNK)
                if not b:
                    break
                fo.write(b)
                paced.wrote(len(b))
                done += len(b)
                if progress:
                    progress(done, size)
            _flush(fo)
        _put_times(part, _times(src))
        os.replace(part, dst)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    return dst


def expand_file(path, *, progress=None, cancel=None):
    """Make the compact card at *path* full size again where it is: its
    holes are written out as zeros and (Windows) the sparse mark cleared.
    The bytes do not change, nor does its modified time.  Returns the bytes
    filled in."""
    times = _times(path)
    try:
        return _expand_open(path, progress=progress, cancel=cancel)
    finally:
        _put_times(path, times)
        shell_refresh(path)


def _expand_open(path, *, progress, cancel):
    size = os.path.getsize(path)
    with open(path, "r+b", buffering=0) as f:
        holes = hole_ranges(f, size)
        need = sum(n for _o, n in holes)
        if need:
            _need_room(os.path.dirname(os.path.abspath(path)) or ".", need)
        done = 0
        paced = _Paced(f)
        for off, n in holes:
            f.seek(off)
            left = n
            while left:
                if cancel:
                    cancel()
                k = min(CHUNK, left)
                f.write(_ZERO_CHUNK[:k])
                paced.wrote(k)
                left -= k
                done += k
                if progress:
                    progress(done, need)
        _flush(f)
        if sys.platform == "win32":
            # FILE_SET_SPARSE_BUFFER.SetSparse = FALSE: allowed once no hole
            # is left
            rd._win_fsctl(f, rd._FSCTL_SET_SPARSE, ctypes.c_ubyte(0))
    return need


# ---------------------------------------------------------------- the library


def is_image(name):
    low = name.lower()
    return low.endswith(IMAGE_SUFFIXES) and not low.endswith(".part")


def compact_folder(folder, *, recursive=False, min_hole=MIN_HOLE,
                   log=print, progress=None):
    """:func:`compact_file` over every card image in *folder*.  Returns the
    list of results."""
    out = []
    for root, dirs, files in os.walk(folder):
        for name in sorted(files):
            if not is_image(name):
                continue
            p = os.path.join(root, name)
            try:
                r = compact_file(p, min_hole=min_hole,
                                 progress=(lambda d, t, _n=name:
                                           progress(_n, d, t))
                                 if progress else None)
            except OSError as e:
                if log:
                    log("%s: skipped (%s)" % (name, e))
                continue
            out.append(r)
            if log:
                log(describe(r))
        if not recursive:
            break
    return out


def describe(r):
    name = os.path.basename(r.path)
    if not r.sparse_ok and r.after >= r.size:
        return "%s: left as it was (%s)" % (name, "; ".join(r.notes))
    return ("%s: %.2f GB card, %.2f GB on disk (was %.2f GB, %.2f GB freed)"
            " in %.0f s" % (name, r.size / 1e9, r.after / 1e9, r.before / 1e9,
                            r.saved / 1e9, r.seconds))


def _meter():
    last = [0.0]

    def show(name, done, total):
        now = time.monotonic()
        if now - last[0] < 2 and done < total:
            return
        last[0] = now
        pct = done * 100 // total if total else 0
        sys.stderr.write("\r  %s: %d%% of %.1f GB read   "
                         % (name, pct, total / 1e9))
        sys.stderr.flush()
        if done >= total:
            sys.stderr.write("\n")
    return show


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(
        prog="python -m pinball_decryptor.core.sparse_card",
        description="Store card images compact (sparse): the same .raw files, "
                    "the same bytes, only the data on disk.  Give folders or "
                    "images to compact them in place; --into DIR to import "
                    "new images (or .zip/.xz/.gz downloads) compact; "
                    "--expand / --expand-to DIR for full size again.")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--into", metavar="DIR",
                    help="import PATHS into DIR compact instead")
    ap.add_argument("--recursive", action="store_true",
                    help="also the folders inside (not by default: a "
                         "library's 'older versions' stays as it is)")
    ap.add_argument("--replace", action="store_true",
                    help="with --into: replace an image already there")
    ap.add_argument("--expand", action="store_true",
                    help="make PATHS full size again where they are")
    ap.add_argument("--expand-to", metavar="DIR",
                    help="write a full-size copy of PATHS into DIR")
    a = ap.parse_args(argv)
    meter = _meter()
    if a.expand or a.expand_to:
        for p in a.paths:
            prog = (lambda d, t, _n=os.path.basename(p): meter(_n, d, t))
            if a.expand_to:
                dst = expand_copy(p, os.path.join(a.expand_to,
                                                  os.path.basename(p)),
                                  progress=prog)
                print("full-size copy: %s" % dst)
            else:
                n = expand_file(p, progress=prog)
                print("%s: full size (%.2f GB filled in)"
                      % (os.path.basename(p), n / 1e9))
        return 0
    freed = 0
    for p in a.paths:
        if a.into:
            dst = import_card(p, a.into, replace=a.replace, log=print,
                              progress=lambda d, t, _n=os.path.basename(p):
                              meter(_n, d, t or d + 1))
            print("imported %s" % dst)
            continue
        if os.path.isdir(p):
            rs = compact_folder(p, recursive=a.recursive, progress=meter)
        else:
            rs = [compact_file(p, progress=lambda d, t, _n=os.path.basename(p):
                               meter(_n, d, t))]
            print(describe(rs[0]))
        freed += sum(r.saved for r in rs)
    if not a.into:
        print("%.2f GB freed" % (freed / 1e9))
    return 0


if __name__ == "__main__":                      # pragma: no cover
    sys.exit(main())
