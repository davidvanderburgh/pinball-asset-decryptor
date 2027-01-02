"""Gzip packing on every core (PAD-2767).

Python's own ``gzip`` deflates on one core.  Here the data is cut into 1 MiB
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
