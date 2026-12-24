"""Read-only browser over a Stern Spike 2 or Spike 3 card image (or raw device).

Backs the GUI's Partition Explorer: open a ``.raw``/``.img`` card, list its MBR
partitions, walk the ext4 filesystem(s), preview small text files, and extract
files or whole subtrees to disk.  A tester's use cases: pull radium files out
of an old modded card to transfer into a new stock version, read/copy the boot
``.sh`` scripts, and dump partitions/folders to diff a modded card vs stock.

Browsing composes the existing size-neutral machinery (:mod:`.formats` for the
MBR + :class:`.ext4.Ext4Reader` for read-only ext4).  The one write the
explorer offers is :meth:`CardImage.replace_file`, which takes one of two
routes depending on the replacement's size:

  * **same size** — rewritten in place through the ext4 extent map.  No
    filesystem metadata moves at all, so this needs nothing but the image
    file itself (feedback batch 14 wishlist: swap a radium/script file
    straight into a card without a full Write cycle).
  * **any other size** (opt-in via ``allow_resize``) — handed to the
    platform's own ext4 driver via :mod:`...core.ext4_grow`, the same
    loop-mount-and-``cp`` path full-size video replacement already uses.
    The kernel reallocates the file's blocks; we never hand-edit an extent
    tree or a bitmap.  Needs WSL2 on Windows / e2fsprogs on macOS.

Either way the file's Spike 2 ``.sidx`` validation record is refreshed
afterwards — including the two stored copies of its SIZE when the length
changed.  Renaming, creating and deleting files stay out of scope; that's
the engine's Write path.

``Ext4Reader``/``formats`` are referenced as module globals so tests can swap in
a lightweight fake filesystem.
"""

import functools
import os
import threading
from dataclasses import dataclass
from typing import Optional

from ...core import rawdevice
from . import formats, sidx
from .ext4 import S_IFDIR, S_IFMT, S_IFREG, Ext4Reader

# ext4 mode bits the reader doesn't export.
S_IFLNK = 0xA000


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

# Files larger than this aren't previewed inline (extract them instead) — keeps
# a "preview" from pulling a 700 MB image.bin fully into memory.
PREVIEW_CAP = 256 * 1024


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
    """One MBR primary partition and how the explorer treats it."""
    index: int          # MBR primary slot 0..3
    ptype: int          # MBR type byte
    lba_start: int
    sectors: int
    offset: int         # byte offset of the partition on the disk
    size: int           # byte size
    kind: str           # 'ext' | 'fat' | 'extended' | 'other'
    browsable: bool     # ext4 the reader could open
    label: str          # human label for the tab
    # PAD-1586: a Spike 3 card's LUKS2 partition, browsed through its
    # decrypted view (read-only: nothing here writes through the encryption)
    encrypted: bool = False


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


class CardImage:
    """Open a Spike 2 card image/device for read-only browsing.

    *source* is a path to a ``.raw``/``.img`` file, a raw-device path (the card
    itself in a reader — opened sector-aligned through ``RawDeviceFile``, see
    :func:`formats.open_card`), or an already-open, seekable binary object; an
    object is not closed by :meth:`close`.  Use as a context manager.

    *logical* (PAD-749) also lists the partitions inside an extended one,
    numbered on from 5 as Linux numbers them: a Spike 2 machine keeps its own
    logs (the game's ``/log``, the mode runtime's ``mode.log``) on sda6, its
    ``/dump``.  Off by default: the callers that scan every partition of a
    card (Compare, Image Info, the firmware finders) look at the game's files.
    """

    def __init__(self, source, logical=False):
        self._logical = logical
        if hasattr(source, "read") and hasattr(source, "seek"):
            self._f = source
            self._owns = False
            self._source_path = None       # replace_file needs a real path
        else:
            self._f = formats.open_card(source)
            self._owns = True
            # A device is browsed read-only: replace_file grows a file inside
            # an ext4 image, which is a file operation (and a card is patched
            # in place by the Direct-SD engine, not through here).
            self._source_path = (
                None if rawdevice.is_device_path(source) else source)
        self._readers = {}                 # partition index -> Ext4Reader
        # PAD-1586: a Spike 3 card (LUKS2 over ext4) unlocks with the card's
        # key; *spike3_locked* says why its partitions could not be opened.
        self.spike3 = False
        self.spike3_locked = ""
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
        except Exception:
            self.close()
            raise

    # ---- partitions ---------------------------------------------------------
    def _scan_partitions(self):
        spike3_parts = self._scan_spike3()
        if spike3_parts is not None:
            return spike3_parts
        self._f.seek(0)
        mbr = self._f.read(512)
        parts = []
        entries = list(formats.parse_mbr_partitions_bytes(mbr))
        if self._logical and any(t in _EXTENDED_TYPES for _i, t, _l, _s in entries):
            entries += [e for e in formats.parse_all_partitions_file(self._f) if e[0] >= 4]
        for index, ptype, lba, sectors in entries:
            offset, size = lba * 512, sectors * 512
            if ptype == _EXT_TYPE:
                # Confirm it really is ext (and cache the reader) so the tab can
                # gray out anything that won't open.
                try:
                    self._readers[index] = Ext4Reader(self._f, offset, size)
                    kind, browsable, label = "ext", True, "Linux (ext4)"
                except Exception:
                    kind, browsable, label = "ext", False, "Linux (unreadable)"
            elif ptype in _FAT_TYPES:
                kind, browsable, label = "fat", False, "FAT (boot)"
            elif ptype in _EXTENDED_TYPES:
                kind, browsable, label = "extended", False, "Extended"
            else:
                kind, browsable, label = "other", False, "0x%02X" % ptype
            parts.append(Partition(index, ptype, lba, sectors, offset, size,
                                   kind, browsable, label))
        return parts

    # Roles of a Spike 3 card's encrypted partitions, in the words the tab
    # shows (spike3._ROLE_BY_INDEX: disk order 2, 3, 5, 6).
    _SPIKE3_ROLE_WORDS = {"rootfs": "system", "data": "data",
                          "connectivity": "connectivity", "games": "games"}

    def _scan_spike3(self):
        """The partitions of a Stern Spike 3 card, or ``None`` for any other
        card.  Its p2/p3/p5/p6 are LUKS2 over ext4: each is unlocked with
        the card's key (``Spike3KeySource.discover``: the key beside the
        image or the user's own) and browsed through the decrypted view the
        Spike 3 extract reads.  Logical partitions are always listed (the
        games partition is p6).  Without a key they are listed locked,
        with the reason in :attr:`spike3_locked`."""
        from . import spike3
        from .spike3_keys import Spike3KeySource
        try:
            s3 = spike3.parse_partitions(self._f)
        except Exception:
            return None
        # parity: Spike 3 cards use a different partition layout
        if not spike3.is_spike3_card_parts(s3):
            return None
        self.spike3 = True
        ks = None
        try:
            ks = Spike3KeySource.discover(
                image_path=self._source_path,
                image_id=(os.path.basename(self._source_path).split(".", 1)[0]
                          if self._source_path else None))
        except Exception as e:                       # noqa: BLE001
            self.spike3_locked = "the key file could not be read (%s)" % e
        if ks is None or not ks.has_any():
            self.spike3_locked = self.spike3_locked or (
                "no Spike 3 key for this card (add it on the Extract tab)")
            ks = None
        parts = []
        for rec in s3:
            index = rec["index"] - 1             # this class's 0-based slots
            lba, sectors = rec["start_lba"], rec["sectors"]
            offset, size = lba * 512, sectors * 512
            ptype = rec["ptype"]
            if rec.get("luks"):
                role = spike3._ROLE_BY_INDEX.get(rec["index"], "")
                if role == "" and rec is spike3.partition_for_role(s3, "games"):
                    role = "games"
                words = self._SPIKE3_ROLE_WORDS.get(role, "encrypted")
                browsable = False
                label = "Encrypted %s (locked)" % words
                if ks is not None:
                    try:
                        self._readers[index] = spike3.open_partition_ext4(
                            self._f, rec, ks, role=role or None)
                        browsable = True
                        label = "Encrypted %s (ext4)" % words
                    except Exception as e:           # noqa: BLE001
                        label = "Encrypted %s (key did not open it)" % words
                        self.spike3_locked = self.spike3_locked or str(e)
                parts.append(Partition(index, ptype, lba, sectors, offset,
                                       size, "ext", browsable, label,
                                       encrypted=True))
                continue
            if ptype in _FAT_TYPES:
                kind, label = "fat", "FAT (signed boot)"
            elif ptype in _EXTENDED_TYPES:
                kind, label = "extended", "Extended"
            else:
                kind, label = "other", "0x%02X" % ptype
            parts.append(Partition(index, ptype, lba, sectors, offset, size,
                                   kind, False, label))
        return parts

    def partitions(self):
        """The card's primary partitions, and with ``logical`` the ones inside
        an extended partition after them (the Spike 2 rootfs and data
        partitions are both primary)."""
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
        ino, node = 2, reader.read_inode(2)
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

        *cap* defaults to :data:`PREVIEW_CAP`, which is sized for the text
        preview; the GUI raises it for the file types it can actually render
        (a card's PNGs run past 256 KB) and reads those off the Tk thread.
        Late-bound (``None`` -> the global) rather than a def-time default:
        ``cap=PREVIEW_CAP`` froze the value at import, which quietly ignored
        anything that changes the global afterwards - the test suite does,
        and its cap test failed on every platform the moment the parameter
        appeared.
        """
        if cap is None:
            cap = PREVIEW_CAP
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
            os.makedirs(parent, exist_ok=True)
        reader.extract_file(node, out_path, progress=progress)
        return node["size"]

    def extract_tree(self, part_index, path, out_dir, progress=None,
                     max_depth=64, chunk_progress=None, top_name=None):
        """Extract *path* (a file or directory) under *out_dir*, mirroring the
        card's layout beneath a folder named after *path*'s basename —
        overridable via *top_name*, so a whole-partition extract can land in
        e.g. ``Partition 2`` instead of a generic ``root`` (two partitions
        extracted into the same folder used to mix together there).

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
            out = os.path.join(out_dir, os.path.basename(base) or "file")
            n = self.extract_file(part_index, base, out,
                                  progress=chunk_progress)
            if progress:
                progress(1, n, base)
            return 1, n
        if m != S_IFDIR:
            raise ValueError("not a file or directory: %s" % path)

        top = top_name or os.path.basename(base) or "root"
        n_files = n_bytes = 0
        for rel_path, _fino, fnode in reader.iter_regular_files(
                root_ino=ino, max_depth=max_depth, min_size=0):
            parts = [p for p in rel_path.strip("/").split("/") if p]
            out = os.path.join(out_dir, top, *parts)
            parent = os.path.dirname(out)
            if parent:
                os.makedirs(parent, exist_ok=True)
            reader.extract_file(fnode, out, progress=chunk_progress)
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

    # ---- in-place replace ----------------------------------------------------
    def replace_file(self, part_index, path, src_path, allow_resize=False,
                     log=None):
        """Replace the regular file *path* with the contents of *src_path* and
        refresh its ``.sidx`` validation record when the manifest indexes it.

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

        Returns ``(n_bytes, sidx_refreshed)``."""
        self._refuse_encrypted(part_index)
        new_size = os.path.getsize(src_path)
        if allow_resize and new_size != self.file_size(part_index, path):
            return self._resize_file(part_index, path, src_path, new_size, log)
        with open(src_path, "rb") as f:
            new = f.read()
        return self.replace_file_bytes(part_index, path, new)

    def _resize_file(self, part_index, path, src_path, new_size, log=None):
        """The different-size half of :meth:`replace_file`: let the platform's
        ext4 driver copy *src_path* over the file (growing or shrinking the
        inode), then refresh the ``.sidx`` record against the new bytes.

        The refresh runs over a FRESH reader: the copy moved the file's blocks,
        so every extent this instance cached is stale.  ``.sidx`` itself keeps
        its length, so its own record fields are still patchable at raw disk
        offsets the way a size-neutral write does it.
        """
        from ...core import ext4_grow
        if not self._source_path:
            raise ValueError(
                "replace requires a card image file (not a raw stream)")
        part = next((p for p in self._parts if p.index == part_index), None)
        if part is None:
            raise ValueError("no partition %r on this card" % part_index)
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
                "partition sda%d hasn't enough free space to hold %s at %d "
                "bytes (it is %d bytes now); nothing was changed on the card."
                % (part_index + 1, rel, new_size, cur_size)) from e
        except ext4_grow.Ext4GrowUnavailable as e:
            # available() said yes and the mount still couldn't run — report it
            # as the platform problem it is rather than as a failed replace.
            raise ValueError(
                "the platform's Linux filesystem driver couldn't open the "
                "card image: %s" % e) from e
        if not grown:
            raise ValueError("%s was not written to the card" % rel)

        refreshed = False
        with CardImage(self._source_path, logical=self._logical) as fresh:
            reader = fresh._reader(part_index)
            try:
                _sidx_path, sidx_node = sidx.find_sidx(reader)
            except Exception:
                sidx_node = None
            if sidx_node is not None:
                sdata = reader.read_file_bytes(sidx_node)
                recs, _crc, fmt = sidx.parse_records(sdata)
                po = recs.get(rel)
                if po is not None:
                    hm, md = sidx.digests_file(src_path)
                    writes = []
                    for foff, b in sidx.record_field_writes(
                            po, hm, md, fmt, size=new_size):
                        writes.extend(_extent_writes(reader, sidx_node, foff, b))
                    with open(self._source_path, "r+b") as wf:
                        for doff, chunk in writes:
                            wf.seek(doff)
                            wf.write(chunk)
                    refreshed = True
        return new_size, refreshed

    def replace_file_bytes(self, part_index, path, new):
        """As :meth:`replace_file` but the replacement content is passed
        directly as *new* (bytes) — used by callers that generate the bytes in
        memory (e.g. the adjustment-default patcher).  Same exact-size rule and
        ``.sidx`` refresh.  Returns ``(n_bytes, sidx_refreshed)``."""
        self._refuse_encrypted(part_index)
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

        # Refresh the file's validation record (HMAC-SHA1 + MD5) so the card
        # still passes Stern's SD validation.  Files the manifest doesn't
        # index (or a card with no manifest at all) need nothing.
        refreshed = False
        try:
            sidx_path, sidx_node = sidx.find_sidx(reader)
        except Exception:
            sidx_path, sidx_node = None, None
        if sidx_node is not None:
            sdata = reader.read_file_bytes(sidx_node)
            recs, _crc, fmt = sidx.parse_records(sdata)
            rel = self._norm(path).lstrip("/")
            po = recs.get(rel)
            if po is not None:
                hm, md = sidx.digests(new)
                for foff, b in sidx.record_field_writes(po, hm, md, fmt):
                    writes.extend(_extent_writes(reader, sidx_node, foff, b))
                refreshed = True

        # All extents resolved before the first byte is written — a mapping
        # failure can't leave a half-replaced file.
        with open(self._source_path, "r+b") as wf:
            for doff, chunk in writes:
                wf.seek(doff)
                wf.write(chunk)
        return len(new), refreshed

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

    # ---- game firmware (adjustment defaults) ---------------------------------
    def find_firmwares(self):
        """Yield ``(part_index, path)`` for every browsable partition's game
        ELF.  A Spike 2 card carries several ARM ELFs — the small
        ``spike_menu`` ``game`` on the rootfs and the real ``game_real`` in the
        data partition's game directory — and only the latter holds the
        adjustment table, so the caller tries each until one decodes."""
        for p in self._parts:
            if not p.browsable:
                continue
            reader = self._readers.get(p.index)
            if reader is None:
                continue
            try:
                _img_ino, fw_ino = reader.find_spike_assets()
            except Exception:
                fw_ino = None
            if fw_ino is None:
                continue
            for path, ino, _node in reader.iter_regular_files(
                    min_size=1, max_depth=20):
                if ino == fw_ino:
                    yield p.index, "/" + path.strip("/")
                    break

    def find_firmware(self):
        """First ``(part_index, path)`` game ELF, or ``(None, None)``."""
        for part, path in self.find_firmwares():
            return part, path
        return None, None

    def read_firmware(self, part_index, path):
        """The ELF bytes of the firmware at *part_index*/*path*."""
        reader = self._reader(part_index)
        _ino, node = self._resolve(reader, path)
        return reader.read_file_bytes(node)

    def adjustment_table(self):
        """Decode the card's adjustment-default table.  Tries each partition's
        game ELF and returns ``(AdjustmentTable, part_index, path)`` for the
        first that decodes to a sane table (skips the ``spike_menu`` binary,
        which has no adjustments).  Raises ``ValueError`` if none decode (an
        unrecognised build)."""
        from .adjustments import AdjustmentTable
        last_err = None
        found_any = False
        for part, path in self.find_firmwares():
            found_any = True
            try:
                table = AdjustmentTable(self.read_firmware(part, path))
            except Exception as e:
                last_err = e
                continue
            if table.sane():
                return table, part, path
            last_err = ValueError("decoded table failed the sanity check")
        if not found_any:
            raise FileNotFoundError("game firmware not found on this card")
        raise ValueError("no game firmware on this card exposes an adjustment "
                         "table (%s)" % (last_err or "unrecognized build"))

    def write_adjustment_defaults(self, part_index, path, table, overrides,
                                  high_scores=None, name_overrides=None,
                                  menu_last_id=None, menu_plan=None,
                                  log=None, ranges=None, coin_door=False,
                                  final_wizard=False, topper=False):
        """Patch the game ELF's compiled defaults and write it back in place
        (exact-size, extent-mapped) with the ``.sidx`` record refreshed.

        *overrides* is ``{AD_name: value}`` for the numeric adjustment defaults.
        *name_overrides* is ``{slot label: {initials, name}}`` for the factory
        high-score board (see :mod:`.high_scores`); it needs the matching
        ``HighScoreDefaults`` in *high_scores*.  *menu_last_id* raises the
        operator menu's Feature Adjustments page to end at that adjustment id,
        which is what makes the settings above it reachable on the machine (see
        :mod:`.menu_visibility`); pass the caller's ``widen_plan`` as
        *menu_plan* to save re-scanning the firmware for it.  Every patch is
        composed into ONE buffer so the card is written — and its ``.sidx``
        refreshed — once.  *log* is an optional ``log(text, level)`` for the
        notes only this layer can write.

        *ranges* is ``{AD_name: (min, max)}``: the menu's lowest and highest
        value for those settings (PAD-750), patched beside their defaults.

        *coin_door* gives a Home Edition its coin door (PAD-755,
        :mod:`.coin_door`): the interlock switch linked to its handler.  A
        build that has one already, or can't be read, is left alone and said
        so through *log*.

        *final_wizard* stops the final wizard from ending the game (PAD-786,
        :mod:`.final_wizard`): the player's balls after it are played.  A build
        whose final wizard is not one the app knows is left alone and said so.

        *topper* unlocks the topper-only features without the topper (PAD-1010,
        :mod:`.topper`): the gate that waits for the topper accessory reports it
        present.  A build with no topper-gated feature the app can unlock is
        left alone and said so.

        Returns ``(n_settings, sidx_refreshed)``, where n_settings counts every
        adjustment and high-score slot changed (the menu page is one edit to
        the firmware's code, not a setting, and isn't counted).
        """
        new = table.patched_bytes(overrides, ranges=ranges)
        n = len(set(overrides) | set(ranges or {}))
        new = self._with_master_volume(table, new, overrides, log)
        if name_overrides and high_scores is not None:
            # Re-bind to the already-patched bytes: the adjustment patch only
            # touched 4-byte value fields, so every string offset still holds,
            # but the object must own the buffer it edits.
            from .high_scores import HighScoreDefaults
            hs = HighScoreDefaults(new, table)
            new = hs.patched_bytes(name_overrides)
            n += len(name_overrides)
        if menu_last_id is not None:
            # Last, and on the composed buffer: it rewrites one instruction in
            # .text, which no earlier patch touches, and it verifies itself by
            # re-reading the page out of the result.
            from .menu_visibility import widened_bytes
            new = widened_bytes(table, new, int(menu_last_id), plan=menu_plan)
        if coin_door:
            new = self._with_coin_door(table, new, log)
        if final_wizard:
            new = self._with_final_wizard(new, log)
        if topper:
            title = path.strip("/").split("/")[0]
            new = self._with_topper(new, title, log)
        new = self._with_validator_off(new, log)
        _n, refreshed = self.replace_file_bytes(part_index, path, new)
        return n, refreshed

    @staticmethod
    def _with_validator_off(elf, log=None):
        """*elf* with Stern's self/asset validator switched off (see
        :mod:`.valpatch`), so the program these defaults just changed does not
        put GAME VALIDATION ERROR on the machine (PAD-1887).  A build with
        nothing else to write (remote access alone) never reaches the build's
        own bypass, and the game checks its own program: a changed one with the
        validator still on raises #1, #3 and #6.  Idempotent: an image the
        build already patched comes back unchanged."""
        from . import valpatch
        try:
            overlay, status = valpatch.bypass_overlay(bytes(elf))
        except Exception as e:                          # noqa: BLE001
            if log:
                log("Couldn't switch off the game's SD-card check (%s): the "
                    "machine may show GAME VALIDATION ERROR." % e, "warning")
            return elf
        if not overlay:
            if log and status[0] == "unlocated":
                valpatch.log_status(log, status)
            return elf
        out = bytearray(elf)
        for off, b in overlay.items():
            out[off:off + len(b)] = b
        return bytes(out)

    @staticmethod
    def _with_coin_door(table, elf, log=None):
        """*elf* with its coin door's interlock linked (see :mod:`.coin_door`),
        or unchanged with a note when this build has nothing to fit."""
        from . import coin_door
        p = coin_door.plan(elf, table)
        if p and p["state"] == coin_door.MISSING:
            out = coin_door.patched_bytes(elf, p)
            if log:
                log("Coin door: the game now uses the coin door's interlock "
                    "switch. Opening the door puts up the game's 48V "
                    "DISABLED / CLOSE COIN DOOR message, as on a Pro.",
                    "info")
            return out
        if log:
            if p and p["state"] == coin_door.FITTED:
                log("Coin door: this game already uses its coin door; "
                    "nothing to change.", "info")
            else:
                log("Coin door: this build's switch tables couldn't be read "
                    "with certainty, so its coin door was left as it ships.",
                    "warning")
        return elf

    @staticmethod
    def _with_final_wizard(elf, log=None):
        """*elf* with its final wizard no longer ending the game (see
        :mod:`.final_wizard`), or unchanged with a note when this build's isn't
        one the app knows."""
        from . import final_wizard
        p = final_wizard.plan(elf)
        if p:
            out = final_wizard.patched_bytes(elf, p)
            if log:
                log("Final wizard: once a player has played the final wizard, "
                    "the game no longer ends their game; their remaining balls "
                    "are played.", "info")
            return out
        if log:
            log("Final wizard: this build's final wizard is not one this app "
                "can change, so it still ends the game as it ships.", "warning")
        return elf

    @staticmethod
    def _with_topper(elf, title, log=None):
        """*elf* with the topper-gated feature unlocked (see :mod:`.topper`), or
        unchanged with a note when *title* is not a game this app unlocks (so a
        mod pack carrying the choice onto another title leaves it alone)."""
        from . import topper
        p = topper.plan(elf, title)
        if p:
            out = topper.patched_bytes(elf, p)
            if log:
                log("Topper: %s is now available without the topper accessory "
                    "fitted." % p["feature"], "info")
            return out
        if log:
            log("Topper: this game has no topper feature this app can unlock, "
                "so it was left as it ships.", "warning")
        return elf

    @staticmethod
    def _with_master_volume(table, elf, overrides, log=None):
        """*elf* with the title's built-in master volume moved to match a
        staged Master Volume default.

        The compiled default alone does not decide what a machine comes up at:
        the firmware ignores anything over 63 (Stern ships 64) and a factory
        reset reads a separate byte outright, so the volume the operator sees
        is that byte.  See :mod:`.factory_volume` — including why it declines
        to patch a build it can't read with certainty.
        """
        from .factory_volume import (ADJUSTMENT, MAX_VOLUME, find,
                                     patched_bytes)
        if ADJUSTMENT not in (overrides or {}):
            return elf
        want = min(MAX_VOLUME, max(0, int(overrides[ADJUSTMENT])))
        try:
            spot = find(table)
        except Exception:
            spot = None
        if spot is None:
            if log:
                log("This build's built-in master volume couldn't be located, "
                    "so only the card's default was set — the machine may "
                    "still start at its own volume.", "warning")
            return elf
        if spot["value"] == want:
            return elf
        out = patched_bytes(elf, spot, want)
        if log:
            log("Master volume: the machine will now start at %d instead of "
                "this game's built-in %d (on a fresh card or after a factory "
                "reset)." % (want, spot["value"]), "info")
        return out

    def _refuse_encrypted(self, part_index):
        """A Spike 3 partition is browsed through its decryption only: the
        card is changed by Write (spike3_write), which re-encrypts what it
        touches, never by a byte patch here."""
        part = next((p for p in self._parts if p.index == part_index), None)
        if part is not None and part.encrypted:
            raise ValueError(
                "this partition is encrypted (a Spike 3 card): it can be "
                "browsed and its files extracted, but a file is changed on "
                "the card with the Replace tabs and Write")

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
