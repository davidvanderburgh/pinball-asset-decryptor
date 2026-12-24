"""Read a FAT filesystem (FAT12, FAT16 or FAT32) in place (PAD-2439).

Read-only, standard library only.  Spooky's pinHeck games (Rob Zombie,
America's Most Haunted, Domino's, Jetsons) run from a FAT SD card, and a saved
copy of one is only worth having when the app can open it.

:class:`FatReader` has the members :class:`.partition_image.PartitionImage`
asks of a reader (:class:`.ext4_reader.Ext4Reader` is the model), so the
Partition Explorer browses a FAT partition as it does an ext one.  FAT has no
inodes: a file's "inode number" here is the place of its 32-byte directory
entry in the partition, which is unique and leads back to everything known
about it.

exFAT is another filesystem and is refused by name.
"""

import struct

from .ext4_reader import S_IFDIR, S_IFMT, S_IFREG

#: the "inode number" of the root folder, which has no directory entry
ROOT = 1

_ATTR_VOLUME = 0x08
_ATTR_DIR = 0x10
_ATTR_LONG = 0x0F
_ENTRY = 32
#: a folder this big is a damaged one (the format's own limit is 65,536 entries)
_MAX_DIR = 65536 * _ENTRY
_CHUNK = 1 << 20

#: what a computer leaves on a card it was plugged into, never a game's files
SYSTEM_NAMES = frozenset((
    "system volume information", "$recycle.bin", "recycler", ".trashes",
    ".spotlight-v100", ".fseventsd", ".temporaryitems", ".ds_store",
    "found.000"))


class FatError(Exception):
    """This is no FAT filesystem the reader can open, or it is damaged."""


def is_system_file(rel):
    """Whether the path *rel* is Windows' or macOS' own, not the card's."""
    return any(p.lower() in SYSTEM_NAMES or p.startswith("._")
               for p in rel.strip("/").split("/"))


def _geometry(boot):
    """The fields of a FAT boot sector as a dict, or ``None`` when *boot* is
    not one."""
    if len(boot) < 512 or boot[510:512] != b"\x55\xaa":
        return None
    if boot[0] not in (0xEB, 0xE9):
        return None
    sector, per, reserved, fats, roots, small = struct.unpack_from("<HBHBHH", boot, 11)
    fat16, = struct.unpack_from("<H", boot, 22)
    large, fat32 = struct.unpack_from("<II", boot, 32)
    if (sector not in (512, 1024, 2048, 4096) or not per or per & (per - 1)
            or not reserved or fats not in (1, 2)):
        return None
    fat_len, total = fat16 or fat32, small or large
    root_len = (roots * _ENTRY + sector - 1) // sector
    data = reserved + fats * fat_len + root_len
    if not fat_len or total <= data:
        return None
    clusters = (total - data) // per
    if not fat16:
        bits = 32               # only FAT32 leaves the 16-bit length empty
    else:
        bits = 12 if clusters < 4085 else 16
    if bits != 32 and not roots:
        return None
    return {"bits": bits, "sector": sector, "cluster": per * sector,
            "fat": reserved * sector, "fat_len": fat_len * sector,
            "root": (reserved + fats * fat_len) * sector,
            "root_len": roots * _ENTRY, "data": data * sector,
            "clusters": clusters, "total": total * sector,
            "root_cluster": struct.unpack_from("<I", boot, 44)[0]}


def is_fat(f, offset):
    """Whether a FAT filesystem starts at *offset* of the open file *f*."""
    f.seek(offset)
    return _geometry(f.read(512)) is not None


class FatReader:
    """A FAT filesystem at *offset* of the open, seekable file *fileobj*."""

    root_ino = ROOT

    def __init__(self, fileobj, offset, size):
        self.f = fileobj
        self.off = offset
        self.size = size
        boot = self._read(0, 512, short=True)
        if boot[3:11] == b"EXFAT   ":
            raise FatError("This card is formatted as exFAT, which the app can't read.")
        g = _geometry(boot)
        if g is None:
            raise FatError("This is not a FAT filesystem.")
        self.bits, self.block_size = g["bits"], g["cluster"]
        self._data, self._clusters = g["data"], g["clusters"]
        self._root = (g["root"], g["root_len"])
        self._root_cluster = g["root_cluster"]
        self._fat = self._read(g["fat"], min(g["fat_len"], self._fat_bytes()))

    def _fat_bytes(self):
        return ((self._clusters + 2) * self.bits + 7) // 8

    def _read(self, at, n, short=False):
        self.f.seek(self.off + at)
        data = self.f.read(n)
        if len(data) < n and not short:
            raise FatError("The card image is cut short: it ends before all of "
                           "its files. Save the card again.")
        return data

    # ---- clusters -------------------------------------------------------------
    def _next(self, c):
        """The cluster after *c*, or ``None`` at the end of the chain."""
        try:
            if self.bits == 32:
                n = struct.unpack_from("<I", self._fat, c * 4)[0] & 0x0FFFFFFF
            elif self.bits == 16:
                n = struct.unpack_from("<H", self._fat, c * 2)[0]
            else:
                n = struct.unpack_from("<H", self._fat, c * 3 // 2)[0]
                n = n >> 4 if c & 1 else n & 0xFFF
        except struct.error:
            raise FatError("The card's file table is damaged.") from None
        if n >= {32: 0x0FFFFFF8, 16: 0xFFF8, 12: 0xFF8}[self.bits]:
            return None
        return n

    def _chain(self, first, limit):
        """``[(position, cluster, count), ...]`` of the pieces a chain is in,
        at most *limit* clusters of it."""
        runs, seen, c, n = [], set(), first, 0
        while c is not None and n < limit:
            if not 2 <= c < self._clusters + 2 or c in seen:
                raise FatError("The card's file table is damaged.")
            seen.add(c)
            if runs and runs[-1][1] + runs[-1][2] == c:
                runs[-1][2] += 1
            else:
                runs.append([n, c, 1])
            n += 1
            c = self._next(c)
        return [tuple(r) for r in runs]

    def _pieces(self, node):
        """``[(file offset, partition offset, bytes), ...]`` of a file."""
        size, bs = node["size"], self.block_size
        if not size:
            return []
        want = (size + bs - 1) // bs
        runs = self._chain(node["cluster"], want)
        if sum(r[2] for r in runs) < want:
            raise FatError("The card's file table is damaged.")
        return [(log * bs, self._data + (c - 2) * bs, min(n * bs, size - log * bs))
                for log, c, n in runs]

    # ---- files and folders ----------------------------------------------------
    @staticmethod
    def _node(entry):
        hi, lo, size = (struct.unpack_from("<H", entry, 20)[0],
                        struct.unpack_from("<H", entry, 26)[0],
                        struct.unpack_from("<I", entry, 28)[0])
        folder = bool(entry[11] & _ATTR_DIR)
        return {"mode": S_IFDIR | 0o755 if folder else S_IFREG | 0o644,
                "size": 0 if folder else size, "cluster": hi << 16 | lo,
                "i_block": b""}

    def read_inode(self, ino):
        if ino == ROOT:
            return {"mode": S_IFDIR | 0o755, "size": 0, "i_block": b"",
                    "cluster": self._root_cluster if self.bits == 32 else 0,
                    "root": True}
        node = self._node(self._read(ino, _ENTRY))
        if self.bits != 32:
            node["cluster"] &= 0xFFFF
        return node

    def _dir_blocks(self, node):
        """``(partition offset, bytes)`` of each block of a folder."""
        if self.bits != 32 and (node.get("root") or not node["cluster"]):
            at, n = self._root
            yield at, self._read(at, n)
            return
        bs = self.block_size
        for _log, c, n in self._chain(node["cluster"], _MAX_DIR // bs + 1):
            for i in range(n):
                at = self._data + (c - 2 + i) * bs
                yield at, self._read(at, bs)

    def _iter_dir(self, node):
        """``(name, number, kind)`` of a folder's children, kind as ext's
        directory entries have it (1 a file, 2 a folder)."""
        parts, check = {}, None         # the pieces of a long name so far
        for at, block in self._dir_blocks(node):
            for p in range(0, len(block), _ENTRY):
                e = block[p:p + _ENTRY]
                if e[0] == 0:
                    return
                if e[0] == 0xE5:
                    parts = {}
                    continue
                if e[11] & 0x3F == _ATTR_LONG:
                    if e[0] & 0x40:
                        parts, check = {}, e[13]
                    if e[13] == check:
                        parts[e[0] & 0x3F] = e[1:11] + e[14:26] + e[28:32]
                    continue
                long_name, parts = self._long_name(parts, check, e), {}
                if e[11] & _ATTR_VOLUME:
                    continue
                name = long_name or self._short_name(e)
                if name in (".", ".."):
                    continue
                yield name, at + p, 2 if e[11] & _ATTR_DIR else 1

    @staticmethod
    def _long_name(parts, check, entry):
        if not parts or sorted(parts) != list(range(1, len(parts) + 1)):
            return ""
        total = 0
        for b in entry[:11]:
            total = ((total & 1) << 7) + (total >> 1) + b & 0xFF
        if total != check:
            return ""                   # left behind by another file
        raw = b"".join(parts[i] for i in sorted(parts))
        name = raw.decode("utf-16-le", "replace").split("\0")[0]
        return name.replace("/", "_")

    @staticmethod
    def _short_name(entry):
        raw = bytes(entry[:11])
        if raw[0] == 0x05:              # stands for 0xE5, "deleted"
            raw = b"\xe5" + raw[1:]
        stem = raw[:8].decode("cp437").rstrip()
        ext = raw[8:].decode("cp437").rstrip()
        # Windows keeps an all-lower-case 8.3 name as two flags
        if entry[12] & 0x08:
            stem = stem.lower()
        if entry[12] & 0x10:
            ext = ext.lower()
        return (stem + "." + ext if ext else stem).replace("/", "_")

    def iter_regular_files(self, root_ino=ROOT, max_depth=9, min_size=1):
        """``(path, number, node)`` of every file at or under a folder."""
        seen, stack = set(), [(root_ino, 0, "")]
        while stack:
            ino, depth, path = stack.pop()
            node = self.read_inode(ino)
            key = node["cluster"] or ROOT
            if key in seen or depth > max_depth or node["mode"] & S_IFMT != S_IFDIR:
                continue
            seen.add(key)
            for name, child, kind in self._iter_dir(node):
                if kind == 2:
                    stack.append((child, depth + 1, path + "/" + name))
                    continue
                cn = self.read_inode(child)
                if cn["size"] >= min_size:
                    yield path + "/" + name, child, cn

    # ---- file content -----------------------------------------------------------
    def _runs_flagged(self, node):
        """As ext's: ``(block, disk block, count, unwritten)``.  The disk block
        is a multiple of ``block_size`` only when the data area starts on one,
        so nothing here may use it for a card where it doesn't."""
        shift, rest = divmod(self._data, self.block_size)
        if rest:
            raise FatError("A disk image inside this card can't be opened.")
        size = node["size"]
        if not size:
            return []
        want = (size + self.block_size - 1) // self.block_size
        return [(log, c - 2 + shift, n, False)
                for log, c, n in self._chain(node["cluster"], want)]

    def read_file_chunks(self, node, chunk=_CHUNK):
        for _fo, at, n in self._pieces(node):
            for done in range(0, n, chunk):
                yield self._read(at + done, min(chunk, n - done))

    def read_file_bytes(self, node, chunk=_CHUNK):
        return b"".join(self.read_file_chunks(node, chunk))

    def extract_file(self, node, out_path, progress=None):
        """Stream a file to *out_path*."""
        written = 0
        with open(out_path, "wb") as out:
            for data in self.read_file_chunks(node):
                out.write(data)
                written += len(data)
                if progress:
                    progress(written, node["size"])
        return out_path
