"""Gzip and ZIP packing on every core (PAD-2767).

Python's own ``gzip`` / ``zipfile`` deflate on one core.  Here the data is cut into 1 MiB
blocks that a thread pool deflates side by side (zlib lets go of the GIL), each primed with the
32 KiB before it, and the blocks are joined in order.  What comes out is ONE ordinary deflate
stream, the way pigz writes it: gunzip, tar, unzip and a machine's updater read it like any other.

Blocks that hardly shrink (video, music) are deflated like the rest: on Halloween, storing them
as they are made the update 4% bigger and saved under a second.
"""

import collections
import os
import struct
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor

BLOCK = 1 << 20
WINDOW = 32 << 10                # how far back deflate can refer
LEVEL = 6                        # zlib's normal setting


def workers():
    return max(1, os.cpu_count() or 1)


def _pool(n):
    return ThreadPoolExecutor(max_workers=n, thread_name_prefix="pad-deflate")


def _deflate(data, before, last):
    """*data* as raw deflate that follows on from *before* (the up to 32 KiB ahead of it).  It ends
    on a byte boundary, so the next block can be put straight after it; *last* ends the stream."""
    primed = (before,) if before else ()
    z = zlib.compressobj(LEVEL, zlib.DEFLATED, -zlib.MAX_WBITS, zlib.DEF_MEM_LEVEL,
                         zlib.Z_DEFAULT_STRATEGY, *primed)
    return z.compress(data) + z.flush(zlib.Z_FINISH if last else zlib.Z_SYNC_FLUSH)


class GzipWriter:
    """A file to write to that puts one gzip stream in *path*; for ``tarfile.open(fileobj=...,
    mode="w:")``.  A ``with`` block that fails leaves the stream unfinished."""

    def __init__(self, path, threads=None):
        n = threads or workers()
        self._ahead = 2 * n
        self._out = open(path, "wb")
        self._pool = _pool(n)
        self._buf = bytearray()
        self._before = b""
        self._jobs = collections.deque()
        self._crc = self._size = 0
        self._out.write(b"\x1f\x8b\x08\0" + struct.pack("<L", int(time.time()) & 0xFFFFFFFF) + b"\0\xff")

    def write(self, data):
        self._crc = zlib.crc32(data, self._crc)
        self._size += len(data)
        self._buf += data
        while len(self._buf) > BLOCK:       # the last block waits for close(), to be the one that ends it
            block = bytes(memoryview(self._buf)[:BLOCK])
            del self._buf[:BLOCK]
            self._submit(block, False)
        return len(data)

    def tell(self):
        return self._size

    def _submit(self, block, last):
        self._jobs.append(self._pool.submit(_deflate, block, self._before, last))
        self._before = block[-WINDOW:]
        while self._jobs and (len(self._jobs) > self._ahead or self._jobs[0].done()):
            self._out.write(self._jobs.popleft().result())

    def close(self):
        self._submit(bytes(self._buf), True)
        while self._jobs:
            self._out.write(self._jobs.popleft().result())
        self._out.write(struct.pack("<LL", self._crc, self._size & 0xFFFFFFFF))

    def __enter__(self):
        return self

    def __exit__(self, kind, *_rest):
        try:
            if kind is None:
                self.close()
        finally:
            self._pool.shutdown(cancel_futures=True)
            self._out.close()


def _read_deflate(src, at, size, last):
    """One block of a ZIP member: ``(its bytes, them deflated)``."""
    start = max(0, at - WINDOW)
    if isinstance(src, bytes):
        got = src[start:at + size]
    else:
        with open(src, "rb") as fh:
            fh.seek(start)
            got = fh.read(at + size - start)
        if len(got) != at + size - start:
            raise OSError("%s changed while it was being packed" % src)
    data = got[at - start:]
    return data, _deflate(data, got[:at - start], last)


class _Done:
    """Stands in for a ZIP member's compressor: hands over what the pool already deflated."""

    def __init__(self):
        self.ready = b""

    def compress(self, _data):
        return self.ready

    def flush(self):
        return b""


class ZipWriter:
    """A new ZIP at *path*.  Members are deflated on every core and land in the order they are added."""

    def __init__(self, path, threads=None):
        n = threads or workers()
        self._ahead = 2 * n
        self._zf = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
        self._pool = _pool(n)
        self._members = collections.deque()       # [ZipInfo, its blocks' jobs, every block submitted, on_done]
        self._waiting = 0                         # blocks submitted and not written yet
        self._open = None                         # (file in the ZIP, _Done) of the first member, once begun

    def add(self, info, src, on_done=None):
        """Add *src* (bytes, or a file's path) as *info* (a ``zipfile.ZipInfo``).  *on_done()* is
        called once it is in the ZIP."""
        info.compress_type = zipfile.ZIP_DEFLATED
        info.file_size = size = len(src) if isinstance(src, bytes) else os.path.getsize(src)
        member = [info, collections.deque(), False, on_done]
        self._members.append(member)
        for at in range(0, max(size, 1), BLOCK):
            while self._waiting >= self._ahead:
                self._write_one()
            last = at + BLOCK >= size
            member[1].append(self._pool.submit(_read_deflate, src, at, min(BLOCK, size - at), last))
            member[2] = last
            self._waiting += 1
        while self._members and self._members[0][1] and self._members[0][1][0].done():
            self._write_one()

    def add_file(self, full, arc, on_done=None):
        self.add(zipfile.ZipInfo.from_file(full, arc), full, on_done)

    def add_folder(self, info):
        """Add a folder's own entry (*info*'s name ends in ``/``)."""
        self._drain()
        self._zf.writestr(info, b"")

    def _write_one(self):
        """Put the oldest waiting block in the ZIP."""
        info, jobs, submitted, on_done = self._members[0]
        data, packed = jobs.popleft().result()
        self._waiting -= 1
        if self._open is None:
            fh, done = self._zf.open(info, "w"), _Done()
            fh._compressor = done            # without it zipfile would deflate here, on this one core
            self._open = fh, done
        fh, done = self._open
        done.ready = packed
        fh.write(data)
        if submitted and not jobs:
            fh.close()
            self._open = None
            self._members.popleft()
            if on_done:
                on_done()

    def _drain(self):
        while self._members:
            self._write_one()

    def __enter__(self):
        return self

    def __exit__(self, kind, *_rest):
        try:
            if kind is None:
                self._drain()
        finally:
            self._pool.shutdown(cancel_futures=True)
            if self._open is not None:       # a member cut short: zipfile won't close around it
                self._open[0].close()
            self._zf.close()
