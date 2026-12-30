"""Pure-Python reader for partclone **image format v2** (``"0002"``).

Clonezilla saves each partition with ``partclone`` in its native format —
a header describing the filesystem, a used-block bitmap, and then only the
*used* blocks' data (with a CRC32 interleaved every N blocks).  This module
reconstructs the original raw partition image from that stream, without
needing the ``partclone`` binary installed.

It reads from any binary stream (e.g. a ``zstandard`` decompressor's
``stream_reader``), so a Clonezilla ``*.ext4-ptcl-img.zst`` can be restored
on the fly with no intermediate full-size temp file on the input side.

On-disk layout (all integers little-endian), reverse-engineered against
partclone 0.3.36 / Clonezilla output and cross-checked with the upstream
``image_desc_v2`` struct:

    image_head_v2          (36 bytes)
      magic[16]            "partclone-image\0"
      ptc_version[14]      e.g. "0.3.36"
      version[4]           "0002"
      endianess  uint16    0xC0DE little-endian
    file_system_info_v2    (52 bytes)
      fs[16]               e.g. "EXTFS\0..."
      device_size  u64
      totalblock   u64
      superBlockUsedBlocks u64
      usedblocks   u64
      block_size   u32
    image_options_v2       (18 bytes)
      feature_size u32, image_version u16, cpu_bits u16,
      checksum_mode u16, checksum_size u16, blocks_per_checksum u32,
      reseed_checksum u8, bitmap_mode u8
    crc                    (4 bytes)   — CRC of the header

    bitmap                 (ceil(totalblock/8) bytes, 1 bit per block, LSB first)
    bitmap CRC             (4 bytes, also when checksum_size is 0)

    data                   for each set bit in block order: block_size bytes,
                           with a checksum_size CRC after every
                           blocks_per_checksum data blocks written.

The older v1 (``"0001"``, partclone 0.2: Spooky's 2018 Alice Cooper backup,
PAD-2426) is a 4160-byte header (magic[15], fs[15], version[4], padding[2],
block_size u32, device_size, totalblock and usedblocks u64, 4096 spare), one
BYTE per block for the bitmap, ``"BiTmAgIc"``, and a CRC after every block.
"""

import io
import queue
import re
import struct
import threading

IMAGE_MAGIC = b"partclone-image"
ENDIAN_MAGIC = 0xC0DE

_HEAD_SIZE = 36
_FSINFO_SIZE = 52
_OPTIONS_SIZE = 18
_DESC_CRC = 4
_HEADER_SIZE = _HEAD_SIZE + _FSINFO_SIZE + _OPTIONS_SIZE + _DESC_CRC  # 110
_V1_HEADER_SIZE = 4160
#: partclone writes the bitmap's CRC32 even with checksums off (``-a 0``)
_BITMAP_CRC = 4
_V1_BITMAP_END = b"BiTmAgIc"


#: a v1 bitmap byte as a binary digit
_V1_DIGITS = b"0" + b"1" * 255


class PartcloneError(Exception):
    pass


class PartcloneImage:
    """Parsed partclone v2 header plus a streaming restore."""

    def __init__(self, fs, device_size, totalblock, usedblocks, block_size,
                 checksum_size, blocks_per_checksum, v1=False):
        self.v1 = v1
        self.fs = fs
        self.device_size = device_size
        self.totalblock = totalblock
        self.usedblocks = usedblocks
        self.block_size = block_size
        self.checksum_size = checksum_size
        self.blocks_per_checksum = blocks_per_checksum

    @classmethod
    def parse_header(cls, header):
        """Build a :class:`PartcloneImage` from the first 110 header bytes."""
        if len(header) < _HEADER_SIZE:
            raise PartcloneError(
                f"partclone header too short: {len(header)} < {_HEADER_SIZE}")
        if header[:15] != IMAGE_MAGIC:
            raise PartcloneError("Not a partclone image (bad magic)")
        version = header[30:34]
        if version == b"0001":
            fs = header[15:30].split(b"\0")[0].decode("latin1")
            block_size, device_size, totalblock, usedblocks = \
                struct.unpack_from("<I3Q", header, 36)
            if block_size == 0 or totalblock == 0:
                raise PartcloneError(
                    "Invalid partclone geometry (zero block/total)")
            return cls(fs, device_size, totalblock, usedblocks, block_size,
                       4, 1, v1=True)
        if version != b"0002":
            raise PartcloneError(
                f"Unsupported partclone image version {version!r} "
                f"(only '0001' and '0002' are supported)")
        endian = struct.unpack_from("<H", header, 34)[0]
        if endian != ENDIAN_MAGIC:
            raise PartcloneError(
                f"Unsupported partclone endianness 0x{endian:04x} "
                f"(big-endian images are not supported)")
        fs = header[36:51].split(b"\0")[0].decode("latin1")
        device_size, totalblock, _sb_used, usedblocks = \
            struct.unpack_from("<4Q", header, 52)
        block_size = struct.unpack_from("<I", header, 84)[0]
        checksum_size = struct.unpack_from("<H", header, 98)[0]
        blocks_per_checksum = struct.unpack_from("<I", header, 100)[0]
        if block_size == 0 or totalblock == 0:
            raise PartcloneError("Invalid partclone geometry (zero block/total)")
        return cls(fs, device_size, totalblock, usedblocks, block_size,
                   checksum_size, blocks_per_checksum)

    @classmethod
    def from_stream(cls, stream):
        """Read and parse the header from *stream*, leaving it at the bitmap."""
        img = cls.parse_header(_read_exact(stream, _HEADER_SIZE))
        if img.v1:
            _read_exact(stream, _V1_HEADER_SIZE - _HEADER_SIZE)
        return img

    @property
    def bitmap_bytes(self):
        return (self.totalblock + 7) // 8

    @property
    def data_offset(self):
        """Where the first used block is, from the start of the image."""
        if self.v1:
            return _V1_HEADER_SIZE + self.totalblock + len(_V1_BITMAP_END)
        return _HEADER_SIZE + self.bitmap_bytes + _BITMAP_CRC

    @property
    def packed_size(self):
        """How long the whole (decompressed) partclone image is, give or take
        a last checksum."""
        bpc = self.blocks_per_checksum
        crcs = self.usedblocks // bpc if bpc else 0
        return (self.data_offset + self.usedblocks * self.block_size
                + crcs * self.checksum_size)

    def read_bitmap(self, stream):
        """The used-block bitmap (one bit per block, LSB first), leaving
        *stream* at the first data block."""
        if not self.v1:
            bitmap = _read_exact(stream, self.bitmap_bytes)
            _read_exact(stream, _BITMAP_CRC)  # not verified
            return bitmap
        out, left = [], self.totalblock
        while left:
            flags = _read_exact(stream, min(left, 8 * 4096))
            left -= len(flags)
            # one 0/1 byte per block -> one bit, the first block lowest
            out.append(int(flags[::-1].translate(_V1_DIGITS), 2)
                       .to_bytes((len(flags) + 7) // 8, "little"))
        if _read_exact(stream, len(_V1_BITMAP_END)) != _V1_BITMAP_END:
            raise PartcloneError("The partclone image is damaged (bitmap)")
        return b"".join(out)

    # ------------------------------------------------------------------
    # Restore
    # ------------------------------------------------------------------

    def restore(self, stream, out, progress_cb=None, cancel_cb=None):
        """Reconstruct the raw partition from *stream* into *out*.

        *stream* must be positioned immediately after the 110-byte header
        (i.e. use :meth:`from_stream`).  *out* is a seekable binary file;
        unused blocks are left as holes (seek-over), so on a sparse-aware
        filesystem the output only consumes ~``usedblocks`` of real space.

        Returns the number of data blocks written (== ``usedblocks``).
        """
        bitmap = self.read_bitmap(stream)

        bs = self.block_size
        bpc = self.blocks_per_checksum or 0
        csize = self.checksum_size
        total = self.totalblock

        written = 0
        since_crc = 0
        # Used blocks come in runs (a filesystem's data is mostly contiguous),
        # and the stream holds a run's blocks back to back, so a run is read,
        # positioned and written in one go rather than block by block: a
        # multi-GB partition was a million Python-level seek+write pairs
        # (PAD-796).  Only the interleaved CRC after every ``bpc`` data
        # blocks (counted across runs) and a memory cap cut a run into pieces.
        # Writing each run at its absolute offset keeps the output correctly
        # positioned and lets unused blocks stay holes.
        for block, count in iter_runs(bitmap, total):
            while count:
                take = min(count, _RUN_CHUNK_BLOCKS)
                if bpc:
                    take = min(take, bpc - since_crc)
                data = _read_exact(stream, take * bs)
                out.seek(block * bs)
                out.write(data)
                block += take
                count -= take
                written += take
                since_crc += take
                if bpc and since_crc == bpc:
                    _read_exact(stream, csize)  # interleaved CRC (reseeded)
                    since_crc = 0
                    if progress_cb:
                        progress_cb(written, self.usedblocks)
                if cancel_cb and cancel_cb():
                    raise PartcloneError("Restore canceled.")

        # Pad the image out to the full device size so the trailing unused
        # blocks read back as zeros (and the ext4 size is correct).
        out.truncate(total * bs)
        if progress_cb:
            progress_cb(written, self.usedblocks)
        return written


#: the most blocks a restore reads and writes in one piece (16 MiB of 4 KiB
#: blocks): bounds memory on a run that spans most of a partition
_RUN_CHUNK_BLOCKS = 4096

_NOT_ZERO = re.compile(rb"[^\x00]")
_NOT_FULL = re.compile(rb"[^\xff]")


def iter_runs(bitmap, total):
    """Yield ``(first_block, count)`` for every run of consecutive used blocks
    in a partclone bitmap (bit i, LSB first, of byte b is block ``b*8 + i``),
    in block order, clipped to *total* blocks (the bitmap's last byte is
    padded with bits past the end).

    Whole bytes of 0x00 and 0xFF are skipped in C (a regex search), so the
    cost is in the mixed bytes at a run's ends, not in the bitmap's size.
    """
    for start, count in _runs(bitmap):
        if start >= total:
            break
        yield start, min(count, total - start)


def _runs(bitmap):
    n = len(bitmap)
    pos = 0
    run_start = -1                     # block where the open run began
    run_end = 0                        # one past its last block
    while pos < n:
        byte = bitmap[pos]
        if byte == 0:
            if run_start >= 0:
                yield run_start, run_end - run_start
                run_start = -1
            m = _NOT_ZERO.search(bitmap, pos + 1)
            pos = m.start() if m else n
            continue
        if byte == 0xFF:
            m = _NOT_FULL.search(bitmap, pos + 1)
            end = m.start() if m else n
            if run_start < 0:
                run_start = pos * 8
            run_end = end * 8
            pos = end
            continue
        base = pos * 8
        for i in range(8):
            if (byte >> i) & 1:
                if run_start < 0:
                    run_start = base + i
                run_end = base + i + 1
            elif run_start >= 0:
                yield run_start, run_end - run_start
                run_start = -1
        pos += 1
    if run_start >= 0:
        yield run_start, run_end - run_start


def _read_exact(stream, n):
    """Read exactly *n* bytes from *stream* or raise PartcloneError."""
    chunks = []
    remaining = n
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            raise PartcloneError(
                f"Unexpected end of partclone stream "
                f"(wanted {n} bytes, got {n - remaining})")
        chunks.append(chunk)
        remaining -= len(chunk)
    return chunks[0] if len(chunks) == 1 else b"".join(chunks)


def restore_zst_fileobj(fileobj, out_path, progress_cb=None, cancel_cb=None,
                        log_cb=None):
    """Restore a zstd-compressed partclone image read from a binary stream.

    *fileobj* is any read()-able binary stream of the ``.zst`` bytes (e.g. a
    subprocess pipe), so the compressed image never has to be staged on
    disk.  Writes a sparse raw partition image to *out_path*; returns the
    :class:`PartcloneImage`.
    """
    import zstandard as zstd

    def log(t, level="info"):
        if log_cb:
            log_cb(t, level)

    dctx = zstd.ZstdDecompressor()
    reader = dctx.stream_reader(fileobj)
    img = PartcloneImage.from_stream(reader)
    log(f"  partclone {img.fs} image: {img.totalblock} blocks x "
        f"{img.block_size} B = {img.device_size / (1024**3):.2f} GiB "
        f"({img.usedblocks} used)", "info")
    with open(out_path, "wb") as out:
        img.restore(reader, out, progress_cb=progress_cb, cancel_cb=cancel_cb)
    return img


def restore_zst(zst_path, out_path, progress_cb=None, cancel_cb=None,
                log_cb=None):
    """Decompress a ``*-ptcl-img.zst`` file and restore it to a raw image.

    Streams the zstd input (no full-size decompressed temp file) and writes
    a sparse raw partition image to *out_path*.  Returns the
    :class:`PartcloneImage`.
    """
    with open(zst_path, "rb") as zf:
        return restore_zst_fileobj(zf, out_path, progress_cb=progress_cb,
                                   cancel_cb=cancel_cb, log_cb=log_cb)


# ---------------------------------------------------------------------------
# Reading a partition without restoring it (PAD-2426)
# ---------------------------------------------------------------------------

class JoinedStream(io.RawIOBase):
    """The parts of a split file (``.aa``, ``.ab``, ...) read as one stream.
    *openers* are called one at a time, as each part is reached."""

    def __init__(self, openers):
        super().__init__()
        self._openers = list(openers)
        self._cur = None
        self.consumed = 0           # bytes handed on, for a progress bar

    def readable(self):
        return True

    def readinto(self, b):
        while True:
            if self._cur is None:
                if not self._openers:
                    return 0
                self._cur = self._openers.pop(0)()
            data = self._cur.read(len(b))
            if data:
                b[:len(data)] = data
                self.consumed += len(data)
                return len(data)
            self._cur.close()
            self._cur = None

    def close(self):
        if self._cur is not None:
            self._cur.close()
            self._cur = None
        super().close()


class ReadAhead(io.RawIOBase):
    """*raw* read by a thread of its own, a few pieces ahead of whoever reads
    this, so a slow drive works while the last piece is being unpacked
    (PAD-2662).  Its errors come out of the read that reaches them.  Close it
    before *raw*, which it leaves open."""

    def __init__(self, raw, piece=4 << 20, ahead=8):
        super().__init__()
        self._raw, self._piece = raw, piece
        self._q = queue.Queue(ahead)
        self._stop = False
        self._cur, self._end = memoryview(b""), None
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="pad-read-ahead")
        self._thread.start()

    def _run(self):
        try:
            while not self._stop:
                data = self._raw.read(self._piece)
                self._q.put(data or None)
                if not data:
                    return
        except BaseException as e:                   # noqa: BLE001 - handed on
            self._q.put(e)

    def readable(self):
        return True

    def readinto(self, b):
        if not self._cur:
            if self._end is None:
                got = self._q.get()
                if got is None or isinstance(got, BaseException):
                    self._end = (got,)
                else:
                    self._cur = memoryview(got)
            if self._end is not None:
                if self._end[0] is not None:
                    raise self._end[0]
                return 0
        n = min(len(b), len(self._cur))
        b[:n] = self._cur[:n]
        self._cur = self._cur[n:]
        return n

    def close(self):
        if not self.closed:
            self._stop = True
            while self._thread.is_alive():
                try:                        # room for a put it may be stuck in
                    self._q.get_nowait()
                except queue.Empty:
                    pass
                self._thread.join(0.02)
        super().close()


def open_stream(raw):
    """*raw* (a binary stream at byte 0) decompressed: gzip, zstd, xz or bzip2
    by its first bytes, anything else as it is.  Reading damaged data raises
    :class:`PartcloneError`."""
    buf = io.BufferedReader(raw, 1 << 20)
    head = buf.peek(6)[:6]
    if head[:2] == b"\x1f\x8b":
        import gzip
        return _Guarded(gzip.GzipFile(fileobj=buf, mode="rb"))
    if head[:4] == b"\x28\xb5\x2f\xfd":
        import zstandard as zstd
        return _Guarded(zstd.ZstdDecompressor(max_window_size=1 << 31)
                        .stream_reader(buf, read_across_frames=True))
    if head[:6] == b"\xfd7zXZ\x00":
        import lzma
        return _Guarded(lzma.LZMAFile(buf))
    if head[:3] == b"BZh":
        import bz2
        return _Guarded(bz2.BZ2File(buf))
    return _Guarded(buf)


class _Guarded:
    """A decompressor whose own errors come out as :class:`PartcloneError`."""

    def __init__(self, f):
        self._f = f

    def read(self, n=-1):
        try:
            return self._f.read(n)
        except PartcloneError:
            raise
        except Exception as e:      # noqa: BLE001 - zlib, zstd, EOF, OSError
            raise PartcloneError("the backup is damaged or cut short (%s)" % e) from e


class PartcloneView(io.RawIOBase):
    """The partition inside a *decompressed* partclone image, readable at any
    offset without writing it out in full.

    Block -> place in the file: the block's rank among the used ones (a bit
    count over the bitmap, kept per 512 bytes of it) and the CRCs written
    between.  A block the bitmap leaves out reads as zeros, as it would after
    a restore.  Owns *f* and closes it."""

    _STEP = 512

    def __init__(self, f):
        super().__init__()
        self._f = f
        f.seek(0)
        self.image = img = PartcloneImage.from_stream(f)
        self._bitmap = img.read_bitmap(f)
        self._data = img.data_offset
        self._ranks = [0]
        for i in range(0, len(self._bitmap), self._STEP):
            self._ranks.append(self._ranks[-1] + int.from_bytes(
                self._bitmap[i:i + self._STEP], "little").bit_count())
        self.size = img.totalblock * img.block_size
        self._pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, off, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self.size}[whence]
        self._pos = max(0, base + off)
        return self._pos

    def tell(self):
        return self._pos

    def close(self):
        if not self.closed:
            self._f.close()
        super().close()

    def _used(self, block):
        return (self._bitmap[block >> 3] >> (block & 7)) & 1

    def _rank(self, block):
        """How many used blocks come before *block*."""
        byte = block >> 3
        step = byte // self._STEP
        part = self._bitmap[step * self._STEP:byte]
        n = self._ranks[step] + int.from_bytes(part, "little").bit_count()
        return n + (self._bitmap[byte] & ((1 << (block & 7)) - 1)).bit_count()

    def readinto(self, b):
        want = min(len(b), self.size - self._pos)
        if want <= 0:
            return 0
        img, bs = self.image, self.image.block_size
        bpc, csize = img.blocks_per_checksum, img.checksum_size
        out = memoryview(b).cast("B")
        done, rank = 0, None
        while done < want:
            block, within = divmod(self._pos + done, bs)
            last = (self._pos + want - 1) // bs
            used = self._used(block)
            if used and rank is None:
                rank = self._rank(block)
            # as many blocks of the same kind as lie together in the file
            count = 1
            limit = last - block + 1
            if used and bpc:
                limit = min(limit, bpc - rank % bpc)
            while count < limit and self._used(block + count) == used:
                count += 1
            n = min(count * bs - within, want - done)
            if used:
                gap = (rank // bpc) * csize if bpc else 0
                self._f.seek(self._data + rank * bs + gap + within)
                out[done:done + n] = _read_exact(self._f, n)
                rank += count
            else:
                out[done:done + n] = bytes(n)
            done += n
        self._pos += want
        return want
