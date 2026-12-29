"""Browse the partitions inside a Clonezilla backup (PAD-2426).

JJP, Pinball Brothers and Spooky ship a game as a Clonezilla ISO or ZIP, and
Dutch Pinball's Alice stick carries one on its second partition.  Each saved
partition is a compressed file, often split into ``.aa``, ``.ab``, ... parts:

* ``sda3.ext4-ptcl-img.gz.aa``: partclone's format, used blocks only;
* ``sda1.dd-ptcl-img.gz``, ``mmcblk0p2.dd-img.aa``: the raw partition.

The names don't settle which is which, so the first bytes do.

Opening a backup reads names and a few headers, so the partition list is
there at once.  A partition is unpacked when it is first picked
(:meth:`BackupImage.prepare`, on the caller's worker thread) and read through
:class:`.partclone.PartcloneView`, which needs the used blocks only.  The
unpacked file is shared by every open :class:`BackupImage` of this process and
deleted when the last one closes; :func:`clear_leftovers` removes what a
crashed run left behind.

Nothing here writes to the backup.
"""

import io
import os
import re
import shutil
import struct
import threading
import zipfile

from . import iso9660, pad_temp
from .ext4_reader import Ext4Reader
from .longpath import ext as _lp
from .partclone import (IMAGE_MAGIC, JoinedStream, PartcloneError,
                        PartcloneImage, PartcloneView, ReadAhead, open_stream)
from .partition_image import (_EXT_MAGIC_OFF, SECTOR, Partition,
                              PartitionImage, sniff_label)

READ_ONLY = ("Files in a backup can't be replaced here. You can browse and "
             "extract them.")

#: why nothing on a disk image that carries a backup is replaced: it carries
#: the backup's checksums too (the Alice in Wonderland stick's B2SUMS)
HOLDS_BACKUP = ("This image holds a backup and its checksums, so its files "
                "can't be replaced here. You can browse and extract them.")

#: left free on the drive the unpacked partition goes to
KEEP_FREE = 512 << 20
_CHUNK = 4 << 20
_HEAD = 8192
#: how deep in a disk image's own partition a backup folder is looked for
_NESTED_DEPTH = 3
_MAX_BACKED_UP = 256

# <device>.<filesystem>-ptcl-img[.<compression>][.<split part>]
_NAME = re.compile(
    r"^(?P<dev>[a-z][a-z0-9]*\d)\.(?P<fs>[a-z0-9+_-]+?)-(?:ptcl-)?img"
    r"(?:\.(?P<comp>gz|zst|zstd|xz|bz2|lzma|lz4|lzo|lz|lrz|uncomp))?"
    r"(?:\.(?P<part>[a-z]{2,3}))?$")


class BackupCancelled(Exception):
    """The user cancelled while a partition was being unpacked."""


class BackupError(ValueError):
    """The backup can't be read; the text is for the user."""


# ---------------------------------------------------------------------------
# where the backup's files are
# ---------------------------------------------------------------------------
# A container lists names once; open() works on a handle of its own, so that
# unpacking on a worker never moves the file position under a browse.

class _IsoFiles:
    def __init__(self, path):
        self._path = path
        with open(_lp(path), "rb") as f:
            self._files = {e.path: e for e in iso9660.list_files(f)}

    def names(self):
        return [(e.path, e.size) for e in self._files.values()]

    def session(self):
        f = open(_lp(self._path), "rb")
        return f, lambda name: io.BufferedReader(
            iso9660.SegmentReader(f, self._files[name].segments), 1 << 20)


class _ZipFiles:
    def __init__(self, path):
        self._path = path
        with zipfile.ZipFile(_lp(path)) as z:
            self._names = [("/" + i.filename.replace("\\", "/").lstrip("/"),
                            i.file_size, i.filename)
                           for i in z.infolist() if not i.is_dir()]

    def names(self):
        return [(n, size) for n, size, _raw in self._names]

    def session(self):
        z = zipfile.ZipFile(_lp(self._path))
        raw = {n: r for n, _s, r in self._names}
        return z, lambda name: z.open(raw[name])


class _ExtFiles:
    """Backup files that sit in an ext partition of a disk image."""

    def __init__(self, path, reader, offset, size):
        self._path, self._offset, self._size = path, offset, size
        self._nodes = {
            rel if rel.startswith("/") else "/" + rel: node
            for rel, node in _walk(reader)}

    def names(self):
        return [(p, n["size"]) for p, n in self._nodes.items()]

    def session(self):
        f = open(_lp(self._path), "rb")
        reader = Ext4Reader(f, self._offset, self._size)
        return f, lambda name: _ExtStream(reader, self._nodes[name])


def _walk(reader):
    """``(path, inode)`` of the files that look like backed-up partitions, a
    few folders deep."""
    stack, out, seen = [("", getattr(reader, "root_ino", 2), 0)], [], set()
    while stack and len(out) < _MAX_BACKED_UP * 16:
        path, ino, depth = stack.pop()
        if ino in seen:
            continue
        seen.add(ino)
        try:
            for name, child, ftype in reader._iter_dir(reader.read_inode(ino)):
                if name in (".", "..", "lost+found"):
                    continue
                if ftype == 2 and depth + 1 < _NESTED_DEPTH:
                    stack.append((path + "/" + name, child, depth + 1))
                elif ftype == 1 and _NAME.match(name):
                    out.append((path + "/" + name, reader.read_inode(child)))
        except Exception:                            # noqa: BLE001
            continue
    return out


class _ExtStream(io.RawIOBase):
    def __init__(self, reader, node):
        super().__init__()
        self._r, self._node, self._pos = reader, node, 0

    def readable(self):
        return True

    def readinto(self, b):
        data = self._r.read_range(self._node, self._pos, len(b))
        b[:len(data)] = data
        self._pos += len(data)
        return len(data)


# ---------------------------------------------------------------------------
# the unpacked partitions, shared by this process
# ---------------------------------------------------------------------------

def cache_base():
    """Beside the app's other downloads: a partition is several GB, more than
    a Linux temp folder kept in memory can hold."""
    from .payloads import cache_root
    return os.path.join(os.path.dirname(cache_root()), "partitions")


def _own_dir():
    return os.path.join(cache_base(), "%d-%s" % (
        os.getpid(), pad_temp._started(os.getpid()) or 0))


def clear_leftovers():
    """Delete unpacked partitions whose app is no longer running."""
    base = cache_base()
    try:
        names = os.listdir(base)
    except OSError:
        return 0
    gone = 0
    for name in names:
        m = re.match(r"^(\d+)-(\d+)$", name)
        if not m:
            continue
        pid, started = int(m.group(1)), int(m.group(2))
        if pad_temp.pid_alive(pid, started or None):
            continue
        shutil.rmtree(os.path.join(base, name), ignore_errors=True)
        gone += 1
    return gone


class _Unpacked:
    def __init__(self):
        self.lock = threading.Lock()        # one unpacking at a time
        self.path = None
        self.refs = 0


_cache = {}
_cache_lock = threading.Lock()


def _release(key):
    with _cache_lock:
        item = _cache.get(key)
        if item is None:
            return
        item.refs -= 1
        if item.refs > 0:
            return
        del _cache[key]
    if item.path:
        try:
            os.remove(item.path)
        except OSError:
            pass
        try:
            os.rmdir(os.path.dirname(item.path))
        except OSError:
            pass


# ---------------------------------------------------------------------------
# the image
# ---------------------------------------------------------------------------

class _Saved:
    """One backed-up partition: its files, and what their first bytes say."""

    def __init__(self, container, device, names, in_size):
        self.container = container
        self.device = device
        self.names = names
        self.in_size = in_size
        self.kind, self.label, self.size, self.need = "other", "Unknown", 0, 0
        self.browsable = False

    def join(self):
        """``(owner, joined)``, its files as one stream: close both when done."""
        owner, opener = self.container.session()
        return owner, JoinedStream([lambda n=n: opener(n) for n in self.names])

    def probe(self):
        owner = joined = None
        try:
            owner, joined = self.join()
            stream = open_stream(joined)
            head = b""
            while len(head) < _HEAD:
                more = stream.read(_HEAD - len(head))
                if not more:
                    break
                head += more
        except Exception:                            # noqa: BLE001
            self.label = "Unreadable"
            return
        finally:
            for f in (joined, owner):
                if f is not None:
                    f.close()
        if head[:15] == IMAGE_MAGIC:
            try:
                img = PartcloneImage.parse_header(head)
            except PartcloneError:
                self.label = "Unreadable"
                return
            self.size = img.totalblock * img.block_size
            self.need = img.packed_size
            fs = img.fs.upper()
            if fs.startswith("EXT"):
                self.kind, self.label, self.browsable = "ext", "Linux (ext4)", True
            elif fs.startswith(("FAT", "VFAT")):
                self.kind, self.label = "fat", "FAT"
            else:
                self.label = img.fs or "Unknown"
        elif head[_EXT_MAGIC_OFF:_EXT_MAGIC_OFF + 2] == b"\x53\xef":
            blocks, = struct.unpack_from("<I", head, 1024 + 4)
            log_bs, = struct.unpack_from("<I", head, 1024 + 24)
            self.size = self.need = blocks << (10 + min(log_bs, 6))
            self.kind, self.label, self.browsable = "ext", "Linux (ext4)", True
        else:
            self.kind, self.label = sniff_label(io.BytesIO(head), 0)


def _device_order(dev):
    """sda2 before sda10, and every disk's partitions together."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", dev) if t]


def saved_partitions(container):
    """The backed-up partitions of *container*, grouped from its file names."""
    groups = {}
    for path, size in container.names():
        folder, _slash, name = path.rpartition("/")
        m = _NAME.match(name)
        if m:
            stem = name[:-len(m.group("part")) - 1] if m.group("part") else name
            groups.setdefault((folder, m.group("dev"), stem), []).append((path, size))
    folders = {k[0] for k in groups}
    out = []
    for key in sorted(groups, key=lambda k: (k[0], _device_order(k[1]), k[2])):
        files = sorted(groups[key])
        saved = _Saved(container, key[1], [p for p, _s in files],
                       sum(s for _p, s in files))
        saved.folder = key[0].rpartition("/")[2] if len(folders) > 1 else ""
        out.append(saved)
        if len(out) >= _MAX_BACKED_UP:
            break
    return out


class BackupImage(PartitionImage):
    """A game image that is, or holds, a Clonezilla backup.

    An ISO or a ZIP lists its backed-up partitions.  A plain disk image lists
    its own partitions first and then those backed up inside them.
    *read_only* is about the disk image's own partitions; the backed-up ones
    are always :data:`READ_ONLY`.  *fat* opens FAT partitions too."""

    def __init__(self, source, logical=True, read_only=READ_ONLY, fat=False):
        self._saved = {}            # partition index -> _Saved
        self._held = {}             # partition index -> cache key
        self._views = []
        super().__init__(source, logical=logical, read_only=read_only, fat=fat)

    def _reopen(self):
        return type(self)(self._source_path, logical=self._logical,
                          read_only=self._read_only, fat=self._fat)

    # ---- partitions ---------------------------------------------------------
    def _scan_partitions(self):
        self._f.seek(0)
        head = self._f.read(4)
        if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
            try:
                found = saved_partitions(_ZipFiles(self._source_path))
            except (zipfile.BadZipFile, OSError, NotImplementedError) as e:
                raise BackupError("This ZIP can't be read: %s" % e) from e
            return self._backed_up(found, 0, "")
        if iso9660.is_iso(self._f):
            try:
                found = saved_partitions(_IsoFiles(self._source_path))
            except iso9660.IsoError as e:
                raise BackupError("This ISO can't be read: %s" % e) from e
            return self._backed_up(found, 0, "")
        parts = super()._scan_partitions()
        nested = []
        for p in parts:
            reader = self._readers.get(p.index)
            # a backup inside is looked for on ext only, which is how it is read
            if reader is not None and self._source_path and p.kind == "ext":
                nested += saved_partitions(_ExtFiles(
                    self._source_path, reader, p.offset, p.size))
        if nested:
            for p in parts:
                p.device = "Image partition %d" % (p.index + 1)
                p.read_only = p.read_only or HOLDS_BACKUP
            parts += self._backed_up(
                nested, max(p.index for p in parts) + 1, ", backed up inside")
        return parts

    def _backed_up(self, found, first, note):
        parts = []
        for i, saved in enumerate(found, first):
            saved.probe()
            self._saved[i] = saved
            label = saved.label + note
            if saved.folder:
                label += ", in " + saved.folder
            parts.append(Partition(
                i, 0, 0, saved.size // SECTOR, 0, saved.size, saved.kind,
                saved.browsable, label, device=saved.device,
                read_only=READ_ONLY))
        return parts

    # ---- unpacking ------------------------------------------------------------
    def _key(self, index):
        st = os.stat(_lp(self._source_path))
        saved = self._saved[index]
        return (os.path.normcase(os.path.abspath(self._source_path)),
                st.st_size, st.st_mtime_ns, tuple(saved.names))

    def ready(self, part_index):
        if part_index not in self._saved or part_index in self._readers:
            return True
        with _cache_lock:
            item = _cache.get(self._key(part_index))
            return item is not None and item.path is not None

    def unpack_size(self, part_index):
        """The disk space unpacking this partition takes: its used blocks."""
        saved = self._saved.get(part_index)
        return saved.need if saved is not None else 0

    def prepare(self, part_index, progress=None, cancel=None):
        """Unpack a backed-up partition and open it.  *progress* is called
        with ``(done, total)`` bytes of the backup read; *cancel* returns True
        to stop, which raises :class:`BackupCancelled`."""
        saved = self._saved.get(part_index)
        if saved is None or part_index in self._readers:
            return
        if not saved.browsable:
            raise BackupError("partition %s can't be browsed (%s)"
                              % (saved.device, saved.label))
        key = self._key(part_index)
        with _cache_lock:
            item = _cache.setdefault(key, _Unpacked())
            item.refs += 1
        f = None
        try:
            with item.lock:
                if item.path is None:
                    item.path = _unpack(saved, progress, cancel)
            f = open(_lp(item.path), "rb")
            if f.read(15) == IMAGE_MAGIC:
                f = PartcloneView(f)
                size = f.size
            else:
                size = f.seek(0, io.SEEK_END)
            reader = Ext4Reader(f, 0, size)
        except BaseException:
            if f is not None:
                f.close()
            _release(key)
            raise
        with self._lock:
            if part_index in self._readers or self._f.closed:
                f.close()                   # another thread got here first
                _release(key)
                return
            self._views.append(f)
            self._held[part_index] = key
            self._readers[part_index] = reader

    def _reader(self, part_index):
        # Whoever asks without a worker of their own (Extract, a script) waits
        # here; the tab calls prepare() first, with a progress bar.
        if part_index in self._saved and part_index not in self._readers:
            self.prepare(part_index)
        return super()._reader(part_index)

    def close(self):
        super().close()
        for f in self._views:
            f.close()
        self._views = []
        held, self._held = self._held, {}
        self._readers = {}
        for key in held.values():
            _release(key)


def _gb(n):
    return "%.1f GB" % (n / 1e9)


def _unpack(saved, progress, cancel):
    """Decompress *saved* into this process's cache folder; its path."""
    folder = _own_dir()
    os.makedirs(folder, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if saved.need + KEEP_FREE > free:
        raise BackupError(
            "Unpacking %s needs %s, and the drive with %s has only %s free."
            % (saved.device, _gb(saved.need + KEEP_FREE), folder, _gb(free)))
    n = 0
    while True:                             # a name nothing else uses
        out_path = os.path.join(folder, "%s-%d.img" % (saved.device, n))
        try:
            out = open(_lp(out_path), "xb")
            break
        except FileExistsError:
            n += 1
    owner = joined = ahead = None
    ok = False
    try:
        with out:
            owner, joined = saved.join()
            ahead = ReadAhead(joined)
            stream = open_stream(ahead)
            written, checked = 0, 0
            while True:
                if cancel and cancel():
                    raise BackupCancelled()
                data = stream.read(_CHUNK)
                if not data:
                    break
                out.write(data)
                written += len(data)
                # The size a backup claims is only a claim: never fill the
                # drive on its word.
                if written - checked >= 256 << 20:
                    checked = written
                    if shutil.disk_usage(folder).free < KEEP_FREE:
                        raise BackupError(
                            "The drive with %s ran out of space while "
                            "unpacking %s." % (folder, saved.device))
                if progress:
                    progress(min(joined.consumed, saved.in_size), saved.in_size)
        if written < saved.need:
            raise BackupError("The backup of %s is cut short." % saved.device)
        ok = True
        return out_path
    except PartcloneError as e:
        raise BackupError("The backup of %s can't be unpacked: %s"
                          % (saved.device, e)) from e
    except OSError as e:
        raise BackupError("Couldn't unpack %s: %s" % (saved.device, e)) from e
    finally:
        for f in (ahead, joined, owner):
            if f is not None:
                f.close()
        if not ok:
            try:
                os.remove(out_path)
            except OSError:
                pass
