"""The Partition Explorer's reader for Barrels of Fun files (PAD-2426).

Bon Jovi's ``.fun`` is a GPT disk image (:mod:`.ddi_container`): one EROFS
partition that holds the boot file and a second EROFS, the game's whole
system.  That inner one is listed as a partition of its own, first, since the
game lives in it.  The older games' ``.fun`` is one encrypted file with no
partitions to show.
"""

import os
import threading

from ...core.ext4_reader import S_IFDIR, S_IFLNK, S_IFMT, S_IFREG
from ...core.longpath import ext as _lp
from ...core.partition_image import SECTOR, Partition, PartitionImage
from .ddi_container import Erofs

ENCRYPTED = ("This update is one encrypted file, so it has no partitions to "
             "browse.")
READ_ONLY = ("This update is signed by the maker, so its files can't be "
             "replaced here. You can browse and extract them.")

_CHUNK = 4 << 20
#: decompressed clusters kept while browsing the inner system
_KEEP = 16

#: the inner system's compression map, which takes seconds to work out:
#: {(path, size, mtime, inode): extents}.  One file's at a time.
_maps = {}
_maps_lock = threading.Lock()


class ErofsReader:
    """An :class:`Erofs` seen as the ``Ext4Reader`` the browser walks."""

    def __init__(self, read):
        self.fs = Erofs(read)
        self.root_ino = self.fs.root_nid

    def read_inode(self, nid):
        node = self.fs.inode(nid)
        if (node["mode"] & S_IFMT) == S_IFLNK:
            node["i_block"] = self.fs.file_reader(node)(0, node["size"])
        return node

    def _iter_dir(self, node):
        for name, nid in self.fs.listdir(node):
            # the reader hands names over byte for byte (latin-1)
            yield name.encode("latin1").decode("utf-8", "replace"), nid, 0

    def read_file_bytes(self, node):
        size = node["size"]
        return self.fs.file_reader(node)(0, size) if size else b""

    def extract_file(self, node, out_path, progress=None):
        size, done = node["size"], 0
        read = self.fs.file_reader(node)
        with open(out_path, "wb") as out:
            while done < size:
                n = min(_CHUNK, size - done)
                data = read(done, n)
                if len(data) != n:
                    raise EOFError("the update ends in the middle of this file")
                out.write(data)
                done += n
                if progress:
                    progress(done, size)

    def iter_regular_files(self, root_ino=None, max_depth=64, min_size=1):
        seen = set()
        stack = [(self.root_ino if root_ino is None else root_ino, 0, "")]
        while stack:
            nid, depth, path = stack.pop()
            if nid in seen or depth > max_depth:
                continue
            seen.add(nid)
            for name, child, _t in self._iter_dir(self.read_inode(nid)):
                if name in (".", ".."):
                    continue
                node = self.read_inode(child)
                kind = node["mode"] & S_IFMT
                if kind == S_IFDIR:
                    stack.append((child, depth + 1, path + "/" + name))
                elif kind == S_IFREG and node["size"] >= min_size:
                    yield path + "/" + name, child, node


class FunImage(PartitionImage):
    """A Barrels of Fun update, or a disk image of one of their machines."""

    def __init__(self, source, logical=True, read_only=""):
        self._inner = {}            # partition index -> (outer Erofs, inode)
        super().__init__(source, logical=logical, read_only=read_only)

    def _scan_partitions(self):
        parts = super()._scan_partitions()
        if not parts and str(self._source_path or "").lower().endswith(".fun"):
            raise ValueError(ENCRYPTED)
        return parts

    def _scan_gpt(self, entries):
        parts = super()._scan_gpt(entries)
        inner = []
        for p in parts:
            if p.browsable or not p.label.endswith("EROFS"):
                continue
            reader = ErofsReader(self._reader_at(p.offset))
            self._readers[p.index] = reader
            p.browsable = True
            for name, nid, _t in reader._iter_dir(
                    reader.read_inode(reader.root_ino)):
                if not name.endswith("root-x86-64"):
                    continue
                node = reader.read_inode(nid)
                index = max(q.index for q in parts + inner) + 1
                self._inner[index] = (reader.fs, node)
                inner.append(Partition(
                    index, 0, 0, node["size"] // SECTOR, 0, node["size"],
                    "other", True, "Game files, inside %s" % p.device,
                    device="System", read_only=READ_ONLY, host=p.index))
        if inner:
            for p in parts:
                p.read_only = READ_ONLY
        return inner + parts

    def _reader_at(self, base):
        def read(off, n):
            self._f.seek(base + off)
            return self._f.read(n)
        return read

    def ready(self, part_index):
        return part_index not in self._inner or part_index in self._readers

    def prepare(self, part_index, progress=None, cancel=None):
        if self.ready(part_index):
            return
        fs, node = self._inner[part_index]
        key = None
        if self._source_path:
            st = os.stat(_lp(self._source_path))
            key = (os.path.normcase(os.path.abspath(self._source_path)),
                   st.st_size, st.st_mtime_ns, node["nid"])
        with _maps_lock:
            extents = _maps.get(key)
            if extents is None:
                extents = fs.extents(node)
                _maps.clear()
                if key is not None:
                    _maps[key] = extents
        self._readers[part_index] = ErofsReader(
            fs.file_reader(node, extents=extents, keep=_KEEP))

    def _reader(self, part_index):
        self.prepare(part_index)
        return super()._reader(part_index)
