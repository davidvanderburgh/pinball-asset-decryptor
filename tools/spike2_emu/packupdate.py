#!/usr/bin/env python3
"""packupdate.py - what the multi-boot builders share to UPDATE a finished file fast (PAD-2524).

An update is a normal build that takes its unchanged packed pieces out of the old file: the new file is written beside
the old one and put in its place.  So it is what a fresh build of the same games would be, without packing the games
that are the same again.

  * quick_id / content_id   what a source was, so the next update knows whether it is another one
  * match / Row             which of the old file's games each source is
  * GzOut / pieces          gzip files made of pieces that carry a key.  Every gzip reader takes such a file (a gzip
                            file may have several members, and each may carry an extra field no reader minds)
  * print_rows / trees      the lines and the record the Multi-boot tab reads, as mkjjpmulti.py's
"""
import collections
import concurrent.futures
import hashlib
import os
import re
import shutil
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from mkmulticard import Refused, say                                # noqa: E402

EDGE = 64 * 1024
SAMPLES = 62                                    # blocks read between a file's two ends
CHUNK = 1 << 20
LOST = "-"                                      # the id of a game whose files an update took away and did not finish
UNFINISHED = "an update of this card was cut short: update it again to finish it"


# ---------------------------------------------------------------- what a source is
def quick_id(path, mtime=False):
    """What *path* is, by its size and a sample of its bytes: quick on a file of any size.  *mtime*: its time counts
    too, for a card image, where a change of a few bytes may touch no sample (a packed file's end tells)."""
    st = os.stat(path)
    h = hashlib.sha256(b"%d %d\n" % (st.st_size, int(st.st_mtime) if mtime else 0))
    with open(path, "rb") as f:
        last = max(0, st.st_size - EDGE)
        for i in range(SAMPLES + 2):
            f.seek(last * i // (SAMPLES + 1))
            h.update(f.read(EDGE))
    return h.hexdigest()


def content_id(rows):
    """One id for a set of files: *rows* of (name, size, digest ...)"""
    h = hashlib.sha256()
    for row in sorted("\0".join(str(x) for x in r) for r in rows):
        h.update(row.encode("utf-8", "surrogateescape") + b"\n")
    return h.hexdigest()


def same_path(a, b):
    return bool(a) and bool(b) and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


# ---------------------------------------------------------------- the old file's games and the new list's
def old_rows(build):
    """The games of a finished multi-boot, as its build.json has them"""
    return [r for r in (build or {}).get("images") or [] if isinstance(r, dict)]


def known(row):
    """Has *row* a game that is whole, with a record of what it is?"""
    return row.get("id") not in (None, "", LOST)


def match(rows, sources, ids):
    """For each source: the index of the old game it is, or None for another game.  The first game is only ever the
    first; the others may have moved.  *ids*: each source's content id, None for one that is not on this computer (it
    is known by its path)."""
    out, used = [], set()
    for i, (src, ident) in enumerate(zip(sources, ids)):
        where = [0] if i == 0 else [i] + [n for n in range(1, len(rows)) if n != i]
        got = None
        for n in where:
            if n >= len(rows) or n in used:
                continue
            r = rows[n]
            if (r.get("id") == ident) if ident else (known(r) and same_path(r.get("source"), src)):
                got = n
                break
        if got is not None:
            used.add(got)
        out.append(got)
    return out


Row = collections.namedtuple("Row", "source how files bytes")


def rows_of(sources, matched, count, files, sizes):
    """A Row for each source.  *count*: how many games the old file has"""
    out = []
    for i, (src, m) in enumerate(zip(sources, matched)):
        how = ("changed" if i < count else "added") if m is None else "unchanged" if os.path.isfile(src) else "missing"
        out.append(Row(src, how, files[i] if m is None else 0, sizes[i] if m is None else 0))
    return out


def print_rows(path, layout, rows, peak, notes=(), free=None, fits=None):
    """The dry run's lines, as mkjjpmulti.py's: the Multi-boot tab reads them all the same way"""
    size = sum(r.bytes for r in rows)
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free if free is None else free
    print("update-card %s layout %s" % (path, layout))
    for i, r in enumerate(rows):
        print("update-source %d img%d %s %s" % (i, i, r.how, re.split(r"[\\/]", r.source or "-")[-1]))
    for i, r in enumerate(rows):
        print("update-files %d img%d %d %d %s img%d" % (i, i, r.files, r.bytes, {"changed": "replace", "added": "new"}
                                                        .get(r.how, "keep"), i))
    print("update-inject yes")
    print("update-size %d" % size)
    print("update-peak %d" % peak)
    print("update-free %d" % free)
    print("update-grow none")
    print("update-fits %s" % ("YES" if (peak <= free if fits is None else fits) else "NO"))
    for n in notes:
        print("update-note %s" % n)


def check_expected(expect, rows):
    size = sum(r.bytes for r in rows)
    if expect is not None and int(expect) != size:
        raise Refused("the update writes %.2f GB now, not the %.2f GB worked out before: a game changed in between. "
                      "Work out the size again" % (size / 1e9, int(expect) / 1e9))


def check_room(path, need):
    """Refuse when *path*'s drive cannot take *need* bytes more: the new file is written beside the old one"""
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
    if need > free:
        raise Refused("the drive of %s has %.2f GB free and the update needs %.2f GB: the new file is written beside "
                      "the old one before it takes its place" % (os.path.basename(path), free / 1e9, need / 1e9))


def trees(build, dirty=(), mtime=False):
    """inspect's record of what each game was made from: with it the tab offers the quick update"""
    images = []
    for i, r in enumerate(old_rows(build)):
        src, was = r.get("source"), r.get("source_id")
        try:
            changed = quick_id(src, mtime) != was if was and src and os.path.isfile(src) else None
        except OSError:
            changed = None
        images.append({"index": i, "source_changed": changed})
    # a file made before PAD-2524 has no ids: its update writes every game again
    return collections.OrderedDict([("recorded", bool(images) or bool(dirty)), ("written", (build or {}).get("written")),
                                    ("free_bytes", None), ("synced", []), ("dirty", list(dirty)), ("images", images)])


def add_update_flags(s):
    s.add_argument("--dry-run", action="store_true", help="say what the update would write, and write nothing")
    s.add_argument("--expect-bytes", type=int, help="refuse when the bytes to write are not the ones the dry run said")


# ---------------------------------------------------------------- gzip files in pieces
MAGIC = b"\x1f\x8b\x08\x04"                     # gzip, deflate, with an extra field
FIELD = b"PD"
WINDOW = 32768


def _head(key, length):
    data = struct.pack("<Q", length) + key.encode("utf-8")
    field = FIELD + struct.pack("<H", len(data)) + data
    return MAGIC + b"\0\0\0\0\0\xff" + struct.pack("<H", len(field)) + field


def _block(data, before, level, last):
    c = zlib.compressobj(level, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, before) if before else \
        zlib.compressobj(level, zlib.DEFLATED, -15, 9)
    return c.compress(data) + c.flush(zlib.Z_FINISH if last else zlib.Z_SYNC_FLUSH)


class GzOut:
    """Writes gzip pieces one after another into the open, seekable file *f*.  Each is one gzip member that says how
    long it is and what is in it; its blocks are packed on several threads (as pigz does)."""

    def __init__(self, f, threads=None):
        self.f = f
        self.n = max(1, threads or min(32, os.cpu_count() or 1))
        self.pool = concurrent.futures.ThreadPoolExecutor(self.n)
        self.on = False

    def begin(self, key, level=6):
        self.end()
        self.on, self.key, self.level = True, key, level
        self.at = self.f.tell()
        self.f.write(_head(key, 0))
        self.buf, self.before, self.crc, self.size = bytearray(), b"", 0, 0
        self.jobs = collections.deque()

    def write(self, data):
        self.crc = zlib.crc32(data, self.crc)
        self.size += len(data)
        self.buf += data
        while len(self.buf) > CHUNK:            # the last block is kept back: it is packed another way
            self._give(bytes(self.buf[:CHUNK]), False)
            del self.buf[:CHUNK]
        return len(data)

    def _give(self, block, last):
        self.jobs.append(self.pool.submit(_block, block, self.before, self.level, last))
        self.before = block[-WINDOW:]
        while len(self.jobs) > (0 if last else 3 * self.n):
            self.f.write(self.jobs.popleft().result())

    def end(self):
        if not self.on:
            return
        self._give(bytes(self.buf), True)
        self.on = False
        self.f.write(struct.pack("<II", self.crc, self.size & 0xffffffff))
        stop = self.f.tell()
        self.f.seek(self.at)
        self.f.write(_head(self.key, stop - self.at))
        self.f.seek(stop)

    def copy(self, src, at, size, progress=None):
        """*size* bytes of the open file *src* from *at*, as they are"""
        self.end()
        copy_range(src, at, size, self.f, progress)

    def close(self):
        """Nothing is written any more (end() finished the last piece, or the build failed)"""
        self.pool.shutdown(wait=False, cancel_futures=True)


def copy_range(src, at, size, dst, progress=None):
    src.seek(at)
    while size:
        data = src.read(min(4 * CHUNK, size))
        if not data:
            raise Refused("%s ended early" % os.path.basename(getattr(src, "name", "") or "the update"))
        dst.write(data)
        size -= len(data)
        if progress:
            progress.add(len(data))


Piece = collections.namedtuple("Piece", "key at size")


def pieces(path):
    """The keyed pieces *path* starts with, in order; none for a file written before they had keys"""
    out, at, end = [], 0, os.path.getsize(path)
    with open(path, "rb") as f:
        while at < end:
            f.seek(at)
            head = f.read(12)
            if len(head) < 12 or head[:4] != MAGIC:
                break
            field = f.read(struct.unpack("<H", head[10:])[0])
            if field[:2] != FIELD or len(field) < 12:
                break
            n = struct.unpack("<H", field[2:4])[0]
            size = struct.unpack("<Q", field[4:12])[0]
            if n < 8 or len(field) < 4 + n or not 0 < size <= end - at:
                break
            out.append(Piece(field[12:4 + n].decode("utf-8", "replace"), at, size))
            at += size
    return out


def no_record(rows):
    """The dry run's word on a file made before PAD-2524"""
    return ["this multi-boot was made before PAD kept a record of its games, so every game is written again"] if any(
        not r.get("id") for r in rows) else []


def report_reuse(kept, packed):
    say("update: %d games' files taken over as they are, %d packed" % (kept, packed))
