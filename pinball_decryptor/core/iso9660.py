"""Read the file list of an ISO 9660 image, and any file in it, in plain
Python (PAD-2426).

Just enough for the Clonezilla backups pinball makers ship: the primary
volume, Rock Ridge names (``NM``, with ``CE`` continuations) and files split
over several extents, which is how an ISO holds a part over 4 GB.  No mount,
no 7-Zip, no WSL.

A file is described by *where it is* (``[(offset, length), ...]`` in the
image), so the listing costs a few small reads however large the ISO, and
any later reader opens its own handle.

An ISO is somebody else's file: depth, entry count, folder size and folder
loops are all bounded.
"""

import io
import struct
from dataclasses import dataclass

SECTOR = 2048
MAX_DEPTH = 16
MAX_ENTRIES = 200000
MAX_DIR_BYTES = 16 << 20
_MAX_CONTINUATIONS = 32


class IsoError(Exception):
    pass


@dataclass
class IsoFile:
    path: str           # "/home/partimag/img/sda3.ext4-ptcl-img.gz.aa"
    size: int
    segments: list      # [(byte offset in the image, byte length), ...]


def is_iso(f):
    f.seek(16 * SECTOR)
    return f.read(6) == b"\x01CD001"


def _system_use(f, data, budget):
    """Yield ``(signature, payload)`` of a record's system-use entries,
    following ``CE`` to where they continue."""
    while True:
        nxt, pos = None, 0
        while pos + 4 <= len(data):
            sig, n = data[pos:pos + 2], data[pos + 2]
            if n < 4 or pos + n > len(data) or sig == b"ST":
                break
            body = data[pos + 4:pos + n]
            if sig == b"CE" and len(body) >= 24:
                block, off, length = (struct.unpack_from("<I", body, i)[0]
                                      for i in (0, 8, 16))
                nxt = (block * SECTOR + off, min(length, SECTOR))
            else:
                yield sig, body
            pos += n
        if nxt is None or budget <= 0:
            return
        budget -= 1
        f.seek(nxt[0])
        data = f.read(nxt[1])


def _record_name(f, rec):
    """The name of a directory record: Rock Ridge's when it has one."""
    n = rec[32]
    plain = rec[33:33 + n]
    use = rec[33 + n + (1 - n % 2):]
    out, found = b"", False
    for skip in (0, 7):             # 7: the SUSP "SP" skip some writers use
        for sig, body in _system_use(f, use[skip:], _MAX_CONTINUATIONS):
            if sig == b"NM" and body:
                out += body[1:]
                found = True
        if found:
            return out.decode("utf-8", "replace")
    name = plain.decode("latin1")
    return name.split(";")[0].rstrip(".")


def list_files(f):
    """Every regular file of the open ISO *f*, as :class:`IsoFile`.

    Raises :class:`IsoError` for something that is not an ISO, or whose root
    folder can't be read; a damaged folder further down is skipped."""
    if not is_iso(f):
        raise IsoError("not an ISO 9660 image")
    f.seek(16 * SECTOR)
    pvd = f.read(SECTOR)
    if len(pvd) < 190:
        raise IsoError("the ISO is cut short")
    end = f.seek(0, io.SEEK_END)
    root = (struct.unpack_from("<I", pvd, 156 + 2)[0],
            struct.unpack_from("<I", pvd, 156 + 10)[0])
    out, seen, count = [], set(), 0
    stack = [("", root[0], root[1], 0)]
    while stack:
        path, lba, size, depth = stack.pop()
        if lba in seen or depth > MAX_DEPTH or size > MAX_DIR_BYTES:
            continue
        seen.add(lba)
        f.seek(lba * SECTOR)
        data = f.read(size)
        if not data and depth == 0:
            raise IsoError("the ISO is cut short")
        pos, pending = 0, None
        while pos < len(data):
            n = data[pos]
            if n == 0:              # records never cross a sector
                pos = (pos // SECTOR + 1) * SECTOR
                continue
            rec = data[pos:pos + n]
            pos += n
            if n < 34 or len(rec) < n or 33 + rec[32] > n:
                continue
            if rec[32] == 1 and rec[33] in (0, 1):      # "." and ".."
                continue
            count += 1
            if count > MAX_ENTRIES:
                raise IsoError("the ISO lists too many files")
            elba, esize = (struct.unpack_from("<I", rec, 2)[0],
                           struct.unpack_from("<I", rec, 10)[0])
            flags = rec[25]
            name = _record_name(f, rec).replace("/", "_")
            if not name:
                continue
            if flags & 2:
                stack.append((path + "/" + name, elba, esize, depth + 1))
                continue
            off = elba * SECTOR
            if off + esize > end:
                pending = None      # points past the end: a cut-off download
                continue
            if pending is not None and pending.path == path + "/" + name:
                pending.segments.append((off, esize))
                pending.size += esize
            else:
                pending = IsoFile(path + "/" + name, esize, [(off, esize)])
                out.append(pending)
            if not flags & 0x80:    # the last extent of this file
                pending = None
    out.sort(key=lambda e: e.path)
    return out


class SegmentReader(io.RawIOBase):
    """A read-only stream over ``[(offset, length), ...]`` of an open file.
    Forward reading only, which is all a decompressor asks for."""

    def __init__(self, f, segments):
        super().__init__()
        self._f = f
        self._left = [s for s in segments if s[1] > 0]

    def readable(self):
        return True

    def readinto(self, b):
        if not self._left:
            return 0
        off, n = self._left[0]
        self._f.seek(off)
        data = self._f.read(min(n, len(b)))
        if not data:
            raise IsoError("the image is cut short")
        b[:len(data)] = data
        self._left[0] = (off + len(data), n - len(data))
        if self._left[0][1] <= 0:
            self._left.pop(0)
        return len(data)
