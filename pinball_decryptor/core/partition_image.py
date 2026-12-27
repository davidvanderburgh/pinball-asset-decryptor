"""Browse the partitions of a disk image, whoever made the game (PAD-2426).

The maker-neutral half of the Partition Explorer.  :class:`PartitionImage`
opens a disk image (MBR with its logical partitions, GPT, or one bare ext
filesystem with no partition table), lists its partitions, walks the ext4
ones, previews and extracts files, and replaces one.  It can also open a disk
image kept as a file inside a partition (*images_inside*, PAD-2386) and list
that one's partitions beside its own, read in place.  With *fat* (PAD-2439) it
walks FAT partitions too; without it they are listed and stay closed.

What builds on it:

* ``plugins/stern/explorer.CardImage``: Spike 3's encrypted partitions, the
  ``.sidx`` validation records, and the game program's settings.
* :mod:`.clonezilla_image`: the Clonezilla backups JJP, Pinball Brothers, Spooky
  and Dutch Pinball ship.
* ``plugins/bof/explorer.py``: EROFS partitions in a BoF update.
* ``plugins/cgc/manufacturer.py``: the game's own disk image, a file on a
  Chicago Gaming installer card.
* ``plugins/spooky/manufacturer.py``: the FAT card a pinHeck game runs from
  (*fat*, PAD-2439).

A partition is read through a *reader*, kept by partition index.  Anything
with these members will do (:class:`.ext4_reader.Ext4Reader` is the model):
``read_inode(ino)`` -> a dict with ``mode``, ``size`` and ``i_block``;
``_iter_dir(node)`` -> ``(name, ino, type)``; ``read_file_bytes(node)``;
``extract_file(node, out, progress=)``; ``iter_regular_files(root_ino,
max_depth, min_size)``; and ``root_ino`` when the root is not inode 2.

The one write is :meth:`PartitionImage.replace_file`:

  * **same size**: rewritten in place through the ext4 extent map.  No
    filesystem metadata moves, so it needs nothing but the image file.
  * **any other size** (opt-in via ``allow_resize``): handed to the platform's
    own ext4 driver via :mod:`.ext4_grow`.  The kernel reallocates the file's
    blocks; we never hand-edit an extent tree or a bitmap.  Needs WSL2 on
    Windows / e2fsprogs on macOS.
"""

import bisect
import dataclasses
import functools
import io
import os
import re
import struct
import sys
import threading
from dataclasses import dataclass
from typing import Optional

from . import rawdevice
from .ext4_reader import S_IFDIR, S_IFLNK, S_IFMT, S_IFREG, Ext4Reader
from .fat_fs import FatReader, is_fat
from .longpath import ext as _lp


def _serialised(method):
    """Run *method* holding the card's read lock (see ``CardImage.__init__``).

    Applied to the short, interactive reads only — a decorator rather than an
    indented ``with`` block so the diff stays on the locking and not on
    re-indenting bodies that didn't otherwise change.
    """
    @functools.wraps(method)
    def wrapper(self, *a, **kw):
        with self._lock:
            return method(self, *a, **kw)
    return wrapper


# MBR partition-type buckets (the type byte at entry+4).
_EXT_TYPE = 0x83
_FAT_TYPES = frozenset({0x01, 0x04, 0x06, 0x0B, 0x0C, 0x0E})
_EXTENDED_TYPES = frozenset({0x05, 0x0F})
_GPT_TYPE = 0xEE

# Files larger than this aren't previewed inline (extract them instead): keeps
# a "preview" from pulling a 700 MB file fully into memory.
PREVIEW_CAP = 256 * 1024

SECTOR = 512
_EXT_MAGIC_OFF = 1024 + 56
_MAX_LOGICAL = 60


def _extent_writes(reader, node, file_off, buf):
    """``[(disk_offset, bytes), ...]`` placing *buf* at *file_off* within
    *node*'s file, split across whatever extents that range spans.

    PAD-1648: a file this app's own Build grew onto the card (debugfs) can
    have a HOLE, a block of zeros left unallocated: Iron Maiden LE's grown
    game program had one at 0x60b000, and the staged Defaults then failed
    with "file offset 0x60b000 not allocated".  Zeros over a hole need no
    write (the file already reads as them, :meth:`Ext4Reader.place`); only
    other bytes there raise :class:`HoleWriteError`, for the caller to write
    the file whole instead."""
    writes, held = reader.place(node, file_off, buf)
    if held:
        raise HoleWriteError(held[0][0])
    return writes


class HoleWriteError(Exception):
    """Bytes other than zeros land where a card file has no block (a hole),
    so they can't be written in place.  ``.file_off`` is the first one."""

    def __init__(self, file_off):
        self.file_off = file_off
        super().__init__("file offset 0x%x not allocated" % file_off)


@dataclass
class Partition:
    """One partition and how the explorer treats it."""
    index: int          # 0-based: MBR slot 0..3, logical ones from 4, GPT slot
    ptype: int          # MBR type byte (0 where there is none)
    lba_start: int
    sectors: int
    offset: int         # byte offset of the partition on the disk
    size: int           # byte size
    kind: str           # 'ext' | 'fat' | 'extended' | 'other'
    browsable: bool     # a filesystem the reader could open
    label: str          # human label for the tab
    # PAD-1586: a Spike 3 card's LUKS2 partition, browsed through its
    # decrypted view (read-only: nothing here writes through the encryption)
    encrypted: bool = False
    # PAD-2426: its name on the machine ("sda3", "mmcblk1p2")
    device: str = ""
    # why its files can't be replaced here, in one plain sentence; "" = they can
    read_only: str = ""
    # PAD-2386: the file on the image this partition is inside of ("/emmc.img"),
    # which *offset* and *lba_start* then count from; "" = on the disk itself
    inside: str = ""
    # the one the tab opens on, instead of the first it can browse
    main: bool = False
    # PAD-2556: index of the partition that file is on; -1 = on the disk itself
    host: int = -1

    def __post_init__(self):
        if not self.device:
            self.device = "sda%d" % (self.index + 1)


@dataclass
class Entry:
    """One directory child."""
    name: str
    path: str           # full POSIX path within the partition (leading '/')
    is_dir: bool
    is_symlink: bool
    size: int
    inode: int
    link_target: Optional[str] = None


# ---------------------------------------------------------------------------
# partition tables
# ---------------------------------------------------------------------------

def _table_entries(sector):
    """The four 16-byte slots of a partition table sector (an MBR or an EBR),
    as ``(slot, type, lba, sectors)``; empty slots left out."""
    if len(sector) < 512 or sector[510:512] != b"\x55\xaa":
        return []
    out = []
    for i in range(4):
        e = sector[446 + i * 16:462 + i * 16]
        lba, sectors = struct.unpack_from("<II", e, 8)
        if e[4] and sectors:
            out.append((i, e[4], lba, sectors))
    return out


def mbr_partitions(f, logical=True):
    """``[(index, type, lba, sectors), ...]`` of an open disk image: the
    primary slots, then (with *logical*) those inside an extended partition,
    numbered on from 4 as Linux numbers them from 5."""
    f.seek(0)
    parts = _table_entries(f.read(SECTOR))
    if not logical:
        return parts
    index = 4
    for _slot, ptype, base, _n in list(parts):
        if ptype not in _EXTENDED_TYPES:
            continue
        ebr, seen = base, set()
        while ebr not in seen and len(seen) < _MAX_LOGICAL:
            seen.add(ebr)
            f.seek(ebr * SECTOR)
            entries = _table_entries(f.read(SECTOR))
            nxt = None
            for _i, t, lba, sectors in entries:
                if t in _EXTENDED_TYPES:
                    nxt = base + lba
                else:
                    parts.append((index, t, ebr + lba, sectors))
                    index += 1
            if nxt is None:
                break
            ebr = nxt
    return parts


@dataclass
class GptEntry:
    index: int          # 0-based slot, as in "sda<index + 1>"
    lba_start: int
    sectors: int
    name: str
    type_guid: bytes    # as it is on the disk (mixed-endian)


def gpt_partitions(f):
    """The :class:`GptEntry` list of an open disk image, or ``None`` when it
    has no GPT."""
    f.seek(SECTOR)
    hdr = f.read(92)
    if len(hdr) < 92 or hdr[:8] != b"EFI PART":
        return None
    lba, count, size = struct.unpack_from("<QII", hdr, 72)
    if not (128 <= size <= 4096) or not (0 < count <= 1024):
        return None
    f.seek(lba * SECTOR)
    table = f.read(count * size)
    out = []
    for i in range(len(table) // size):
        e = table[i * size:(i + 1) * size]
        first, last = struct.unpack_from("<QQ", e, 32)
        if e[:16] == bytes(16) or last < first:
            continue
        name = e[56:128].decode("utf-16le", "replace").split("\0")[0]
        out.append(GptEntry(i, first, last - first + 1, name, e[:16]))
    return out


def has_ext_magic(f, offset):
    f.seek(offset + _EXT_MAGIC_OFF)
    return f.read(2) == b"\x53\xef"


def sniff_label(f, offset):
    """``(kind, label)`` of a partition that is not ext, from its first
    bytes: the words the Partition list shows."""
    f.seek(offset)
    head = f.read(4096)
    if head[:6] == b"LUKS\xba\xbe":
        return "other", "Encrypted (LUKS)"
    if head[:4] == b"hsqs":
        return "other", "SquashFS"
    if head[:8] == b"verity\0\0":
        return "other", "Verity check data"
    if head[1024:1028] == b"\xe2\xe1\xf5\xe0":
        return "other", "EROFS"
    if head[4086:4096] == b"SWAPSPACE2":
        return "other", "Linux swap"
    if head[3:11] == b"NTFS    ":
        return "other", "NTFS"
    if head[54:57] == b"FAT" or head[82:85] == b"FAT":
        return "fat", "FAT"
    return "other", "Unknown"


#: what Windows will not have in a file name (and what would leave the folder
#: being extracted into: a disk image is somebody else's file)
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def host_name(name):
    """*name*, a file or folder on the image, as one this computer can hold."""
    if sys.platform != "win32":
        return name
    name = _BAD_NAME.sub("_", name)
    if name[-1:] in (".", " "):
        name = name[:-1] + "_"
    return name


class FileInPartition(io.RawIOBase):
    """A regular file of a partition as a seekable, read-only file of its own,
    read in place (PAD-2386: a disk image that is a file on another one).

    Reads what a mounted filesystem would serve: a hole, and a block that was
    set aside but never written, are zeros.  It seeks the reader's own handle,
    so its reads need the same care as the reader's (one at a time)."""

    def __init__(self, reader, node):
        super().__init__()
        self._r = reader
        self._size = node["size"]
        self._pos = 0
        bs = reader.block_size
        self._runs = [(log * bs, phys * bs, cnt * bs) for log, phys, cnt, unwritten
                      in sorted(reader._runs_flagged(node)) if cnt and not unwritten]
        self._starts = [r[0] for r in self._runs]

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._pos

    def seek(self, off, whence=0):
        self._pos = max(0, off + (0, self._pos, self._size)[whence])
        return self._pos

    def read(self, n=-1):
        left = max(0, self._size - self._pos)
        n = left if n is None or n < 0 else min(n, left)
        out = []
        while n:
            i = bisect.bisect_right(self._starts, self._pos) - 1
            start, disk, length = self._runs[i] if i >= 0 else (0, 0, 0)
            within = self._pos - start
            if within < length:
                take = min(n, length - within)
                data = self._r._read(disk + within, take)
                if len(data) != take:
                    raise EOFError("the image ends inside a file on it")
            else:
                end = self._starts[i + 1] if i + 1 < len(self._starts) else self._size
                take = min(n, end - self._pos)
                data = bytes(take)
            out.append(data)
            self._pos += take
            n -= take
        return b"".join(out)

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


# ---------------------------------------------------------------------------
# the image
# ---------------------------------------------------------------------------

#: why a file on a FAT partition can't be replaced here
FAT_READ_ONLY = ("Files on a FAT card can't be replaced here. Change them on the "
                 "Replace tabs and use Write.")

#: why a file of an image inside the image can't be replaced here
INSIDE_READ_ONLY = ("These files are inside %s, so they can't be replaced here. "
                    "Change them on the Replace tabs and use Write.")


class PartitionImage:
    """Open a disk image for browsing.

    *source* is a path, a raw-device path (read sector-aligned through
    ``RawDeviceFile``), or an already-open, seekable binary object; an object
    is not closed by :meth:`close`.  Use as a context manager.

    *logical* also lists the partitions inside an extended one (PAD-749).

    *read_only* is why no file of this image may be replaced here, in one
    plain sentence; "" when they may.

    *images_inside* names files that may be a disk image themselves
    ("/emmc.img").  The partitions of each one found are listed after the
    image's own, read-only, and the largest one is the ``main`` one.

    *fat* also opens the FAT partitions, read-only (:mod:`.fat_fs`), and a card
    that is one FAT filesystem with no partition table.
    """

    #: the game keeps its own record of every file, which a replace refreshes
    #: (:meth:`_record_writes`)
    KEEPS_RECORD = False

    def __init__(self, source, logical=True, read_only="", images_inside=(),
                 fat=False):
        self._logical = logical
        self._fat = fat
        self._read_only = read_only
        self._images_inside = tuple(images_inside)
        self._readers = {}                 # partition index -> reader
        if hasattr(source, "read") and hasattr(source, "seek"):
            self._f = source
            self._owns = False
            self._source_path = None       # replace_file needs a real path
        else:
            self._f = self._open_source(source)
            self._owns = True
            # A device is browsed read-only: replace_file grows a file inside
            # an ext4 image, which is a file operation (and a card is patched
            # in place by the Direct-SD engine, not through here).
            self._source_path = (
                None if rawdevice.is_device_path(source) else source)

        # Every read seeks the ONE shared handle, so two at once interleave
        # their seeks and the loser gets nonsense — a bogus FileNotFoundError
        # or a short struct unpack for a file that is plainly there.  The GUI
        # renders image/font previews on a worker thread now, so arrowing down
        # a folder of PNGs overlaps a read with the next one (and with the Tk
        # thread's own directory fills).  This serialises the short,
        # interactive reads; the streaming extract paths are deliberately
        # outside it so a multi-GB dump can't freeze the browsing UI behind it.
        self._lock = threading.RLock()
        try:
            self._parts = self._scan_partitions()
            if self._images_inside:
                self._parts = self._parts + self._scan_inside(self._parts)
        except Exception:
            self.close()
            raise

    # ---- what a maker's own class changes -------------------------------------
    def _open_source(self, path):
        if rawdevice.is_device_path(path):
            return rawdevice.RawDeviceFile(path)
        return open(_lp(path), "rb")

    def _open_ext(self, offset, size):
        return Ext4Reader(self._f, offset, size)

    def _preview_cap(self):
        return PREVIEW_CAP

    def _reopen(self):
        """This image opened afresh (after its blocks moved)."""
        more = ({"images_inside": self._images_inside}
                if self._images_inside else {})
        if self._fat:
            more["fat"] = True
        return type(self)(self._source_path, logical=self._logical, **more)

    def _record_writes(self, reader, rel, data=None, src_path=None, size=None):
        """The extra ``[(disk_offset, bytes), ...]`` that keep the game's own
        record of file *rel* true after its bytes became *data* (or the file at
        *src_path*, now *size* bytes long), or ``None`` when it keeps none."""
        return None

    # ---- a partition that has to be unpacked first ----------------------------
    def ready(self, part_index):
        """False while :meth:`prepare` has work to do for this partition."""
        return True

    def unpack_size(self, part_index):
        """The disk space :meth:`prepare` takes, 0 when it only reads."""
        return 0

    def prepare(self, part_index, progress=None, cancel=None):
        """Get a partition ready to browse.  Nothing to do for a disk image;
        :class:`.clonezilla_image.BackupImage` unpacks the partition here."""

    # ---- partitions ---------------------------------------------------------
    def _scan_partitions(self):
        gpt = gpt_partitions(self._f)
        if gpt:
            return self._scan_gpt(gpt)
        # Before the partition table: a FAT boot sector carries a table's
        # signature too, and its boot code can read as partitions.
        if self._fat and is_fat(self._f, 0):
            return self._scan_bare_fat()
        if not mbr_partitions(self._f, logical=False) and has_ext_magic(self._f, 0):
            return self._scan_bare()
        return self._scan_mbr(mbr_partitions(self._f, self._logical))

    def _scan_bare(self):
        """One ext filesystem that starts at byte 0, with no partition table."""
        size = self._f.seek(0, 2)
        self._readers[0] = self._open_ext(0, size)
        return [Partition(0, 0, 0, size // SECTOR, 0, size, "ext", True,
                          "Linux (ext4)", device="Whole file",
                          read_only=self._read_only)]

    def _scan_bare_fat(self):
        """One FAT filesystem that starts at byte 0, with no partition table."""
        size = self._f.seek(0, 2)
        browsable, label = self._open_fat(0, 0, size)
        return [Partition(0, 0, 0, size // SECTOR, 0, size, "fat", browsable,
                          label, device="Whole file", read_only=FAT_READ_ONLY)]

    def _open_fat(self, index, offset, size):
        """``(browsable, label)`` of a FAT partition, its reader kept when it
        opens."""
        try:
            self._readers[index] = FatReader(self._f, offset, size)
            return True, "FAT"
        except Exception:                            # noqa: BLE001
            return False, "FAT (unreadable)"

    def _scan_gpt(self, entries):
        parts = []
        for e in entries:
            offset, size = e.lba_start * SECTOR, e.sectors * SECTOR
            kind, browsable, label = "ext", True, "Linux (ext4)"
            if has_ext_magic(self._f, offset):
                try:
                    self._readers[e.index] = self._open_ext(offset, size)
                except Exception:                    # noqa: BLE001
                    browsable, label = False, "Linux (unreadable)"
            else:
                browsable = False
                kind, label = sniff_label(self._f, offset)
                if self._fat and is_fat(self._f, offset):
                    kind = "fat"
                    browsable, label = self._open_fat(e.index, offset, size)
            if e.name:
                label = "%s, %s" % (e.name, label)
            parts.append(Partition(e.index, 0, e.lba_start, e.sectors, offset,
                                   size, kind, browsable, label,
                                   read_only=self._why_read_only(kind)))
        return parts

    def _scan_mbr(self, entries):
        parts = []
        for index, ptype, lba, sectors in entries:
            offset, size = lba * 512, sectors * 512
            if ptype == _EXT_TYPE:
                # Confirm it really is ext (and cache the reader) so the tab can
                # gray out anything that won't open.
                try:
                    self._readers[index] = self._open_ext(offset, size)
                    kind, browsable, label = "ext", True, "Linux (ext4)"
                except Exception:
                    kind, browsable, label = "ext", False, "Linux (unreadable)"
            elif ptype in _FAT_TYPES:
                kind, browsable, label = "fat", False, "FAT (boot)"
                if self._fat:
                    browsable, label = self._open_fat(index, offset, size)
            elif ptype in _EXTENDED_TYPES:
                kind, browsable, label = "extended", False, "Extended"
            else:
                kind, browsable, label = "other", False, "0x%02X" % ptype
            parts.append(Partition(index, ptype, lba, sectors, offset, size,
                                   kind, browsable, label,
                                   read_only=self._why_read_only(kind)))
        return parts

    def _why_read_only(self, kind):
        return FAT_READ_ONLY if self._fat and kind == "fat" else self._read_only

    def _scan_inside(self, outer):
        """The partitions of each disk image among *images_inside*, their
        readers registered under indexes after the image's own.  One that is
        missing or can't be read is left out: the image itself still opens."""
        found = []
        index = max((p.index for p in outer), default=-1) + 1
        for p in outer:
            reader = self._readers.get(p.index)
            if reader is None:
                continue
            for path in self._images_inside:
                try:
                    res = self._resolve(reader, path)
                    if res is None or (res[1]["mode"] & S_IFMT) != S_IFREG:
                        continue
                    name = os.path.basename(path)
                    image = PartitionImage(FileInPartition(reader, res[1]))
                    parts = image.partitions()
                except Exception:                    # noqa: BLE001
                    continue
                largest = max((q for q in parts if q.browsable),
                              key=lambda q: q.size, default=None)
                for q in parts:
                    if q.browsable:
                        self._readers[index] = image.reader(q.index)
                    found.append(dataclasses.replace(
                        q, index=index, inside=path, host=p.index,
                        device="%s p%d" % (name, q.index + 1),
                        read_only=INSIDE_READ_ONLY % name,
                        main=q is largest and not any(f.main for f in found)))
                    index += 1
        return found

    def partitions(self):
        """The partitions, the primary ones first and then, with ``logical``,
        the ones inside an extended partition; last, those of an image inside
        the image."""
        return list(self._parts)

    def _reader(self, part_index):
        r = self._readers.get(part_index)
        if r is None:
            raise ValueError("partition %r is not a browsable ext filesystem"
                             % part_index)
        return r

    def reader(self, part_index):
        """The read-only :class:`Ext4Reader` for a browsable partition.
        Raises ``ValueError`` for a partition that isn't browsable ext.
        Used by the Image Info probe to walk the data partition directly."""
        return self._reader(part_index)

    # ---- browsing -----------------------------------------------------------
    @staticmethod
    def _norm(path):
        return "/" + (path or "").strip("/")

    def _resolve(self, reader, path):
        """``(inode_number, inode)`` for *path* within *reader*, or ``None``."""
        ino = getattr(reader, "root_ino", 2)
        node = reader.read_inode(ino)
        for name in self._norm(path).strip("/").split("/"):
            if not name:
                continue
            if (node["mode"] & S_IFMT) != S_IFDIR:
                return None
            child = next((c for n, c, _t in reader._iter_dir(node) if n == name),
                         None)
            if child is None:
                return None
            ino, node = child, reader.read_inode(child)
        return ino, node

    @_serialised
    def list_dir(self, part_index, path="/"):
        """Directory children of *path*, directories first then case-folded by
        name.  Symlinks carry their (fast-symlink) target for display."""
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        _ino, node = res
        if (node["mode"] & S_IFMT) != S_IFDIR:
            raise NotADirectoryError(path)
        base = self._norm(path).rstrip("/")
        out = []
        for name, child, _ftype in reader._iter_dir(node):
            if name in (".", ".."):
                continue
            try:
                cn = reader.read_inode(child)
            except Exception:
                continue
            m = cn["mode"] & S_IFMT
            is_lnk = m == S_IFLNK
            target = None
            if is_lnk and 0 < cn["size"] < 60:
                target = cn["i_block"][:cn["size"]].decode("utf-8", "replace")
            out.append(Entry(name=name, path=base + "/" + name,
                             is_dir=(m == S_IFDIR), is_symlink=is_lnk,
                             size=cn["size"], inode=child, link_target=target))
        out.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        return out

    @_serialised
    def preview(self, part_index, path, cap=None):
        """The bytes of a regular file up to *cap*, or ``None`` when it's a
        directory or bigger than that (extract it instead).

        *cap* defaults to :data:`PREVIEW_CAP` (looked up at the call, not
        frozen at import), which is sized for the text preview; the tab
        raises it for the file types it can render (PNGs run past 256 KB).
        """
        if cap is None:
            cap = self._preview_cap()
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        _ino, node = res
        if (node["mode"] & S_IFMT) != S_IFREG:
            return None
        if node["size"] > cap:
            return None
        return reader.read_file_bytes(node)

    # ---- extraction ---------------------------------------------------------
    def extract_file(self, part_index, path, out_path, progress=None):
        """Stream one regular file to *out_path*; returns its byte size."""
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        _ino, node = res
        if (node["mode"] & S_IFMT) != S_IFREG:
            raise IsADirectoryError(path)
        parent = os.path.dirname(out_path)
        if parent:
            os.makedirs(_lp(parent), exist_ok=True)
        reader.extract_file(node, _lp(out_path), progress=progress)
        return node["size"]

    def extract_tree(self, part_index, path, out_dir, progress=None,
                     max_depth=64, chunk_progress=None, top_name=None,
                     wanted=None):
        """Extract *path* (a file or directory) under *out_dir*, mirroring the
        card's layout beneath a folder named after *path*'s basename —
        overridable via *top_name*, so a whole-partition extract can land in
        e.g. ``Partition 2`` instead of a generic ``root`` (two partitions
        extracted into the same folder used to mix together there).  ``"."``
        puts a folder's contents straight into *out_dir*.
        *wanted(file name)* False leaves a folder's file out.

        Returns ``(n_files, n_bytes)``.  Only regular files are written
        (symlinks/devices are skipped).  *progress* is called
        ``(n_files, n_bytes, current_rel_path)`` after each file;
        *chunk_progress* is forwarded to each file's streaming extract
        (``(written, size)`` per chunk) so a caller can cancel mid-file
        instead of waiting out a 700 MB image.bin."""
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        ino, node = res
        m = node["mode"] & S_IFMT
        base = self._norm(path).rstrip("/")

        if m == S_IFREG:
            out = os.path.join(out_dir, host_name(os.path.basename(base)) or "file")
            n = self.extract_file(part_index, base, out,
                                  progress=chunk_progress)
            if progress:
                progress(1, n, base)
            return 1, n
        if m != S_IFDIR:
            raise ValueError("not a file or directory: %s" % path)

        top = top_name or host_name(os.path.basename(base)) or "root"
        if top == ".":
            top = ""
        n_files = n_bytes = 0
        for rel_path, _fino, fnode in reader.iter_regular_files(
                root_ino=ino, max_depth=max_depth, min_size=0):
            parts = [host_name(p) for p in rel_path.strip("/").split("/") if p]
            if wanted is not None and not wanted(parts[-1]):
                continue
            out = os.path.join(out_dir, top, *parts)
            parent = os.path.dirname(out)
            if parent:
                os.makedirs(_lp(parent), exist_ok=True)
            reader.extract_file(fnode, _lp(out), progress=chunk_progress)
            n_files += 1
            n_bytes += fnode["size"]
            if progress:
                progress(n_files, n_bytes, rel_path)
        return n_files, n_bytes

    @_serialised
    def file_size(self, part_index, path):
        """Byte size of the regular file at *path*.

        The tree's Size column is a rounded human string ("162.1 KB"), and a
        replace has to compare against the file's real length — so callers
        that need the number ask here rather than parsing the display.
        """
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        _ino, node = res
        if (node["mode"] & S_IFMT) != S_IFREG:
            raise IsADirectoryError(path)
        return node["size"]

    @_serialised
    def dir_stats(self, part_index, path, max_depth=64):
        """``(n_files, n_bytes)`` of every regular file at/under directory
        *path* — recursive folder sizes for the Properties view."""
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        ino, node = res
        if (node["mode"] & S_IFMT) != S_IFDIR:
            return 1, node["size"]
        n = b = 0
        for _rel, _fino, fnode in reader.iter_regular_files(
                root_ino=ino, max_depth=max_depth, min_size=0):
            n += 1
            b += fnode["size"]
        return n, b

    def folder_sizes(self, part_index, cancel=None):
        """What every folder of a partition holds, from one walk:
        ``{folder path: {"size", "files", "kids"}}`` with "/" the root and
        *kids* ``(name, path, is_dir, size, files)``, largest first.  Counts
        as :meth:`dir_stats` does, so a folder without a file isn't there.
        None when *cancel* (called now and then) says stop."""
        dirs = {"/": [0, 0, []]}
        folders = {}                    # parent -> the folders in it

        def folder(path):
            if path not in dirs:
                dirs[path] = [0, 0, []]
                parent = path.rsplit("/", 1)[0] or "/"
                folder(parent)
                folders.setdefault(parent, []).append(path)
            return dirs[path]

        for i, (rel, _ino, node) in enumerate(
                self._reader(part_index).iter_regular_files(
                    max_depth=64, min_size=0)):
            if cancel is not None and not i % 200 and cancel():
                return None
            path = "/" + rel.strip("/")
            parent, name = path.rsplit("/", 1)
            size = node["size"]
            folder(parent or "/")[2].append((name, path, False, size, 1))
            while True:
                d = dirs[parent or "/"]
                d[0] += size
                d[1] += 1
                if not parent:
                    break
                parent = parent.rsplit("/", 1)[0]
        for parent, paths in folders.items():
            dirs[parent][2].extend(
                (p.rsplit("/", 1)[1], p, True, dirs[p][0], dirs[p][1])
                for p in paths)
        return {path: {"size": size, "files": files,
                       "kids": sorted(kids, key=lambda k: (-k[3], k[0]))}
                for path, (size, files, kids) in dirs.items()}

    # ---- in-place replace ----------------------------------------------------
    def replace_file(self, part_index, path, src_path, allow_resize=False,
                     log=None):
        """Replace the regular file *path* with the contents of *src_path* and
        refresh the game's own record of it, when it keeps one
        (:meth:`_record_writes`).

        A same-size replacement is rewritten into the file's own allocated
        blocks, touching no filesystem metadata at all (no inode, allocation
        or checksum changes) — the discipline the engine's size-neutral Write
        uses, and why it needs nothing but the image file.

        A different-size one is refused unless *allow_resize* is set, because
        it cannot be done that way: the file needs blocks allocated or freed,
        its extent tree rewritten and the group/superblock accounting kept
        consistent.  With *allow_resize* the copy is handed to the platform's
        own ext4 driver (:func:`...core.ext4_grow.grow_files`) so the kernel
        does all of that, which is the same route full-size video replacement
        takes; the record's stored size is then refreshed alongside its
        digests.  *log* is an optional ``(message, level)`` callable for that
        step's progress.

        Raises ``ValueError`` when the card was opened from a stream rather
        than an image file, when a resize is needed but not allowed, or when
        the platform can't mount ext4.

        Returns ``(n_bytes, record_refreshed)``."""
        self._refuse_read_only(part_index)
        new_size = os.path.getsize(src_path)
        if allow_resize and new_size != self.file_size(part_index, path):
            return self._resize_file(part_index, path, src_path, new_size, log)
        with open(src_path, "rb") as f:
            new = f.read()
        return self.replace_file_bytes(part_index, path, new)

    def _resize_file(self, part_index, path, src_path, new_size, log=None):
        """The different-size half of :meth:`replace_file`: let the platform's
        ext4 driver copy *src_path* over the file (growing or shrinking the
        inode), then refresh the game's record of it against the new bytes.

        The refresh runs over a FRESH reader: the copy moved the file's blocks,
        so every extent this instance cached is stale.  The record itself
        keeps its length, so it is patched at raw disk offsets the way a
        size-neutral write does it.
        """
        from . import ext4_grow
        if not self._source_path:
            raise ValueError(
                "replace requires a card image file (not a raw stream)")
        part = next((p for p in self._parts if p.index == part_index), None)
        if part is None:
            raise ValueError("no partition %r on this image" % part_index)
        cur_size = self.file_size(part_index, path)
        rel = self._norm(path).lstrip("/")

        # Checked before the copy, not after it fails inside the mount script,
        # so the user gets the fix (install/convert WSL) rather than a losetup
        # error — and gets it while the card is still untouched.
        ok, why = ext4_grow.available()
        if not ok:
            raise ValueError(
                "a replacement of a different size has to go through the "
                "platform's Linux filesystem driver, which isn't available "
                "here: %s. Until then, replace %s with a file of exactly %d "
                "bytes." % (why, rel, cur_size))
        try:
            grown = ext4_grow.grow_files(self._source_path, part.offset,
                                         [(rel, src_path)], log=log)
        except ext4_grow.Ext4GrowNoSpace as e:
            raise ValueError(
                "partition %s hasn't enough free space to hold %s at %d "
                "bytes (it is %d bytes now); nothing was changed on the card."
                % (part.device, rel, new_size, cur_size)) from e
        except ext4_grow.Ext4GrowUnavailable as e:
            # available() said yes and the mount still couldn't run — report it
            # as the platform problem it is rather than as a failed replace.
            raise ValueError(
                "the platform's Linux filesystem driver couldn't open the "
                "card image: %s" % e) from e
        if not grown:
            raise ValueError("%s was not written to the card" % rel)

        refreshed = False
        with self._reopen() as fresh:
            writes = fresh._record_writes(fresh._reader(part_index), rel,
                                          src_path=src_path, size=new_size)
            if writes is not None:
                self._write_at(writes)
                refreshed = True
        return new_size, refreshed

    def replace_file_bytes(self, part_index, path, new):
        """As :meth:`replace_file` but the replacement content is passed
        directly as *new* (bytes) — used by callers that generate the bytes in
        memory (e.g. the adjustment-default patcher).  Same exact-size rule and
        ``.sidx`` refresh.  Returns ``(n_bytes, record_refreshed)``."""
        self._refuse_read_only(part_index)
        if not self._source_path:
            raise ValueError(
                "replace requires a card image file (not a raw stream)")
        reader = self._reader(part_index)
        res = self._resolve(reader, path)
        if res is None:
            raise FileNotFoundError(path)
        _ino, node = res
        if (node["mode"] & S_IFMT) != S_IFREG:
            raise IsADirectoryError(path)
        if len(new) != node["size"]:
            raise ValueError(
                "size mismatch: the replacement is %d bytes but %s is %d "
                "bytes on the card — an in-place replace must be exact-size "
                "(pad or trim the file, or allow the file to be resized)"
                % (len(new), path, node["size"]))

        try:
            writes = _extent_writes(reader, node, 0, new) if new else []
        except HoleWriteError:
            # PAD-1648: the new bytes put something other than zeros in a
            # hole of the file on the card, which can't be filled in place:
            # the platform's filesystem driver writes the file whole (the
            # route a resize takes; it allocates the blocks and refreshes the
            # .sidx record the same way).
            return self._replace_through_driver(part_index, path, new)

        record = self._record_writes(reader, self._norm(path).lstrip("/"),
                                     data=new)
        if record is not None:
            writes.extend(record)
        refreshed = record is not None

        # All extents resolved before the first byte is written — a mapping
        # failure can't leave a half-replaced file.
        self._write_at(writes)
        return len(new), refreshed

    def _write_at(self, writes):
        with open(self._source_path, "r+b") as wf:
            for doff, chunk in writes:
                wf.seek(doff)
                wf.write(chunk)

    def _refuse_read_only(self, part_index):
        part = next((p for p in self._parts if p.index == part_index), None)
        if part is not None and part.read_only:
            raise ValueError(part.read_only)

    def _replace_through_driver(self, part_index, path, new):
        """*new* over the file at *path* written whole by the platform's ext4
        driver (:meth:`_resize_file`), for a same-size replace that can't go
        in place because the file has a hole the new bytes don't leave zero."""
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="pad_replace_", suffix=".bin")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(new)
            n, refreshed = self._resize_file(part_index, path, tmp, len(new))
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return n, refreshed

    # ---- lifecycle ----------------------------------------------------------
    def close(self):
        if getattr(self, "_owns", False):
            try:
                self._f.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
