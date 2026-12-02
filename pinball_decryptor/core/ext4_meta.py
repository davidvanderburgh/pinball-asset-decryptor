"""The metadata blocks of an ext4 filesystem in an image file, read natively.

PAD-1798: the pinned card copy (:func:`ext4_grow.grow_files_pinned`) runs its
debugfs sessions and e2fsck in the executor's Linux, and on Windows the card
image sits on a Windows drive that Linux reads over 9p, one small request at a
time (about 0.4 ms each): 40 s of a Godzilla build's copy, against 2 s on a
Linux-local copy.  ``e2image -r`` would make that copy, but it too reads block
by block over 9p (13 s).  So the Windows side finds every block e2fsprogs can
read - group metadata, every superblock and descriptor backup, the used part
of each inode table, the blocks of every directory, slow symlink, xattr block,
extent/indirect tree and reserved inode (the journal among them) - reads them
straight from the image, and hands them to Linux as one stream (a *pack*).

The set is a superset of what ``e2image -r`` copies (the tests hold it to
that on real cards).  A filesystem with a feature this module does not know,
or one whose journal needs recovery, raises :class:`Ext4MetaUnsupported` and
the copy goes the old way.

Pack format (little-endian)::

    b"PADMETA1" u32 block_size u64 part_size u64 n_runs
    n_runs x (u64 first_block, u64 n_blocks)
    the runs' bytes, in that order
"""

import struct

MAGIC = b"PADMETA1"

# feature bits this walker understands; anything else -> unsupported
_COMPAT_OK = 0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x20   # dir_prealloc imagic has_journal ext_attr resize_inode dir_index
_INCOMPAT_OK = (0x2 | 0x40 | 0x80 | 0x200 | 0x2000 | 0x4000 | 0x8000)
#               filetype extents 64bit flex_bg csum_seed largedir inline_data
_RO_OK = 0x1 | 0x2 | 0x8 | 0x10 | 0x20 | 0x40 | 0x400 | 0x1000
#        sparse_super large_file huge_file gdt_csum dir_nlink extra_isize metadata_csum readonly
_INCOMPAT_RECOVER = 0x4
_RO_GDT_CSUM = 0x10
_RO_METADATA_CSUM = 0x400
_RO_SPARSE = 0x1

_EXTENTS_FL = 0x80000
_INLINE_DATA_FL = 0x10000000
_EXT_MAGIC = 0xF30A


class Ext4MetaUnsupported(Exception):
    """This filesystem's metadata can't be listed here; use the old way."""


class _Runs:
    def __init__(self, nblocks):
        self.n = nblocks
        self.blocks = set()

    def add(self, start, count=1):
        if start <= 0 and count <= 0:
            return
        lo, hi = max(0, start), min(self.n, start + count)
        if lo < hi:
            self.blocks.update(range(lo, hi))

    def runs(self):
        out = []
        for b in sorted(self.blocks):
            if out and out[-1][0] + out[-1][1] == b:
                out[-1][1] += 1
            else:
                out.append([b, 1])
        return [tuple(r) for r in out]


def _backup_group(g, sparse):
    if not sparse or g in (0, 1):
        return True
    for p in (3, 5, 7):
        n = p
        while n < g:
            n *= p
        if n == g:
            return True
    return False


def metadata_runs(f, part_offset):
    """``(block_size, part_size, [(first_block, n_blocks), ...])`` for the ext4
    filesystem at *part_offset* of the open image *f*: every block e2fsprogs
    reads as metadata, sorted and merged.  Raises :class:`Ext4MetaUnsupported`."""
    def rd(off, n):
        f.seek(part_offset + off)
        b = f.read(n)
        if len(b) != n:
            raise Ext4MetaUnsupported("the image ends inside the filesystem")
        return b

    sb = rd(1024, 1024)
    if struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
        raise Ext4MetaUnsupported("no ext4 superblock")
    (inodes_count, blocks_lo, _r, _f, _fi, first_data, log_bs) = struct.unpack_from("<7I", sb, 0)
    bpg = struct.unpack_from("<I", sb, 0x20)[0]
    ipg = struct.unpack_from("<I", sb, 0x28)[0]
    rev = struct.unpack_from("<I", sb, 0x4C)[0]
    first_ino, isz = (11, 128) if rev == 0 else struct.unpack_from("<IH", sb, 0x54)
    compat, incompat, ro = struct.unpack_from("<III", sb, 0x5C)
    if incompat & _INCOMPAT_RECOVER:
        raise Ext4MetaUnsupported("the journal needs recovery")
    if compat & ~_COMPAT_OK or incompat & ~_INCOMPAT_OK or ro & ~_RO_OK:
        raise Ext4MetaUnsupported("features compat=%#x incompat=%#x ro=%#x"
                                  % (compat, incompat, ro))
    bs = 1024 << log_bs
    blocks = blocks_lo
    desc = 32
    if incompat & 0x80:
        blocks |= struct.unpack_from("<I", sb, 0x150)[0] << 32
        desc = struct.unpack_from("<H", sb, 0xFE)[0] or 32
    reserved_gdt = struct.unpack_from("<H", sb, 0xCE)[0] if compat & 0x10 else 0
    if not bpg or not ipg or bpg > 8 * bs or isz < 128:
        raise Ext4MetaUnsupported("odd geometry")
    ngroups = -(-(blocks - first_data) // bpg)
    gdt_blocks = -(-(ngroups * desc) // bs)
    unused_ok = bool(ro & (_RO_GDT_CSUM | _RO_METADATA_CSUM))
    R = _Runs(blocks)

    def blk(n):
        return rd(n * bs, bs)

    # every superblock/descriptor copy, with the reserved descriptor blocks
    R.add(0)
    for g in range(ngroups):
        if _backup_group(g, ro & _RO_SPARSE):
            R.add(first_data + g * bpg, 1 + gdt_blocks + reserved_gdt)
    gdt = rd((first_data + 1) * bs, gdt_blocks * bs)
    itb = -(-(ipg * isz) // bs)
    groups = []
    for g in range(ngroups):
        d = gdt[g * desc:(g + 1) * desc]
        bb, ib, it = struct.unpack_from("<III", d, 0)
        flags = struct.unpack_from("<H", d, 0x12)[0]
        unused = struct.unpack_from("<H", d, 0x1C)[0]
        if desc >= 64:
            bbh, ibh, ith = struct.unpack_from("<III", d, 0x20)
            bb, ib, it = bb | bbh << 32, ib | ibh << 32, it | ith << 32
            unused |= struct.unpack_from("<H", d, 0x32)[0] << 16
        R.add(bb)
        R.add(ib)
        if unused_ok and flags & 1:            # INODE_UNINIT: nothing in use
            groups.append((it, 0, None))
            continue
        used = ipg - unused if unused_ok else ipg
        used = max(0, min(ipg, used))
        R.add(it, -(-(used * isz) // bs) if used < ipg else itb)
        groups.append((it, used, ib))

    def add_tree(i_block, all_data):
        """An extent tree from its root (60 bytes): index/leaf blocks, and the
        data blocks too when *all_data*."""
        stack = [(i_block, 0)]
        while stack:
            node, level = stack.pop()
            magic, entries, _mx, depth = struct.unpack_from("<HHHH", node, 0)
            if magic != _EXT_MAGIC or level > 8:
                continue
            entries = min(entries, (len(node) - 12) // 12)
            for e in range(entries):
                o = 12 + 12 * e
                if depth:
                    lo, hi = struct.unpack_from("<IH", node, o + 4)
                    child = lo | hi << 32
                    if 0 < child < blocks:
                        R.add(child)
                        stack.append((blk(child), level + 1))
                elif all_data:
                    ln, hi, lo = struct.unpack_from("<HHI", node, o + 4)
                    R.add(lo | hi << 32, ln - 32768 if ln > 32768 else ln)

    def add_indirect(ptrs, all_data):
        def walk(b, level):
            if not 0 < b < blocks:
                return
            R.add(b)
            entries = struct.unpack("<%dI" % (bs // 4), blk(b))
            for e in entries:
                if level > 1:
                    walk(e, level - 1)
                elif all_data and 0 < e < blocks:
                    R.add(e)
        if all_data:
            for b in ptrs[:12]:
                if 0 < b < blocks:
                    R.add(b)
        for lvl, b in ((1, ptrs[12]), (2, ptrs[13]), (3, ptrs[14])):
            walk(b, lvl)

    for g, (it, used, ib) in enumerate(groups):
        if not used:
            continue
        bitmap = blk(ib)
        table = rd(it * bs, -(-(used * isz) // bs) * bs)
        for i in range(used):
            ino = g * ipg + i + 1
            raw = table[i * isz:(i + 1) * isz]
            mode, = struct.unpack_from("<H", raw, 0)
            links, = struct.unpack_from("<H", raw, 0x1A)
            in_use = bitmap[i >> 3] >> (i & 7) & 1
            reserved = ino < first_ino
            if not (in_use or links or reserved):
                continue
            acl = struct.unpack_from("<I", raw, 0x68)[0] | struct.unpack_from("<H", raw, 0x76)[0] << 32
            if 0 < acl < blocks:
                R.add(acl)
            iflags, = struct.unpack_from("<I", raw, 0x20)
            if iflags & _INLINE_DATA_FL:
                continue
            kind = mode & 0xF000
            size = struct.unpack_from("<I", raw, 0x4) [0]
            i_blocks, = struct.unpack_from("<I", raw, 0x1C)
            if kind == 0xA000 and not (iflags & _EXTENTS_FL) and (size < 60 or not i_blocks):
                continue                       # fast symlink: the text is i_block
            all_data = reserved or kind in (0x4000, 0xA000)
            if not (reserved or kind in (0x4000, 0xA000, 0x8000)):
                continue                       # devices, fifos, sockets: no blocks
            i_block = raw[0x28:0x28 + 60]
            if iflags & _EXTENTS_FL:
                add_tree(i_block, all_data)
            else:
                add_indirect(struct.unpack("<15I", i_block), all_data)
    return bs, blocks * bs, R.runs()


def write_pack(image_path, part_offset, out_path):
    """Write the pack of the filesystem at *part_offset* of *image_path* to
    *out_path*; returns ``(block_size, n_blocks_packed)``.  Blocks of zeros
    are left out (a sparse copy reads them as zeros anyway): most of an idle
    journal is."""
    with open(image_path, "rb") as f:
        bs, size, listed = metadata_runs(f, part_offset)
        zero = bytes(bs)
        runs = []
        for a, n in listed:
            f.seek(part_offset + a * bs)
            data = f.read(n * bs)
            if len(data) != n * bs:
                raise Ext4MetaUnsupported("the image ends inside the filesystem")
            for i in range(n):
                if data[i * bs:(i + 1) * bs] == zero:
                    continue
                if runs and runs[-1][0] + runs[-1][1] == a + i:
                    runs[-1][1] += 1
                else:
                    runs.append([a + i, 1])
        with open(out_path, "wb") as out:
            out.write(MAGIC + struct.pack("<IQQ", bs, size, len(runs)))
            out.write(b"".join(struct.pack("<QQ", a, n) for a, n in runs))
            for a, n in runs:
                f.seek(part_offset + a * bs)
                left = n * bs
                while left:
                    chunk = f.read(min(left, 8 << 20))
                    if not chunk:
                        raise Ext4MetaUnsupported("the image ends inside the filesystem")
                    out.write(chunk)
                    left -= len(chunk)
    return bs, sum(n for _a, n in runs)


def read_back(path):
    """``(block_size, [(first_block, bytes), ...])`` from a pack Linux wrote
    back (same format, the blocks the tools wrote)."""
    with open(path, "rb") as f:
        head = f.read(28)
        if head[:8] != MAGIC:
            raise ValueError("not a PAD metadata pack")
        bs, _size, n = struct.unpack_from("<IQQ", head, 8)
        runs = [struct.unpack("<QQ", f.read(16)) for _ in range(n)]
        out = []
        for a, c in runs:
            data = f.read(c * bs)
            if len(data) != c * bs:
                raise ValueError("the pack is cut short")
            out.append((a, data))
    return bs, out
