"""Read an ext4 filesystem as it stands after its journal is replayed, without writing to it (PAD-2793).

A pinball machine is switched off at the wall, so its filesystems are never unmounted.  The newest sizes, names and
folders are then only in the journal: a log written in the last minute before the power went reads as an empty file.
The machine replays the journal at its next start.  :func:`replay` does the same in memory, for one
:class:`.ext4_reader.Ext4Reader`: blocks the journal holds are read from there, everything else from the card.

Only whole transactions count, as in the kernel: one with no commit block is where the power went.
"""
import struct

_MAGIC = 0xC03B3998
_DESCRIPTOR, _COMMIT, _SB1, _SB2, _REVOKE = 1, 2, 3, 4, 5
_ESCAPED, _SAME_UUID, _LAST = 1, 2, 8
_64BIT, _CSUM_V2, _CSUM_V3, _FAST_COMMIT = 0x2, 0x8, 0x10, 0x20
_KNOWN = 0x1 | _64BIT | 0x4 | _CSUM_V2 | _CSUM_V3 | _FAST_COMMIT
_NEEDS_RECOVERY = 0x4                       # the filesystem's own "the journal holds something"
#: no more of a journal than this is held in memory
BYTES_MAX = 256 << 20


class _Replayed:
    """*f*, with the blocks of *blocks* (number: bytes) laid over it from *base* on."""

    def __init__(self, f, base, block_size, blocks):
        self._f, self._base, self._bs, self._blocks = f, base, block_size, blocks
        self._pos = 0

    def seek(self, off, whence=0):
        self._pos = off if whence == 0 else self._pos + off if whence == 1 else self._f.seek(off, whence)
        return self._pos

    def tell(self):
        return self._pos

    def read(self, n=-1):
        self._f.seek(self._pos)
        data = self._f.read(n)
        start, self._pos = self._pos - self._base, self._pos + len(data)
        end, bs = start + len(data), self._bs
        if end <= 0 or not data:
            return data
        out = None
        first, last = max(0, start) // bs, (end - 1) // bs
        hits = (range(first, last + 1) if last - first < len(self._blocks) else
                [b for b in self._blocks if first <= b <= last])
        for b in hits:
            new = self._blocks.get(b)
            if new is None:
                continue
            out = bytearray(data) if out is None else out
            lo, hi = max(start, b * bs), min(end, (b + 1) * bs)
            out[lo - start:hi - start] = new[lo - b * bs:hi - b * bs]
        return data if out is None else bytes(out)


def _journal_blocks(reader):
    """A function giving block *n* of the journal, and the journal's superblock; None when there is none to replay."""
    sb = reader._sb
    inode = struct.unpack_from("<I", sb, 0xE0)[0]
    if not struct.unpack_from("<I", sb, 0x60)[0] & _NEEDS_RECOVERY or not inode:
        return None
    where = sorted((run[0], run[1], run[2]) for run in reader._runs(reader.read_inode(inode)))
    bs = reader.block_size

    def block(n):
        for logical, physical, count in where:
            if logical <= n < logical + count:
                return reader._read((physical + n - logical) * bs, bs)
        raise ValueError("the journal has no block %d" % n)
    return block, block(0)


def _tags(data, incompat):
    """(block, flags) for each block a descriptor names."""
    wide = incompat & _64BIT
    size = 16 if incompat & _CSUM_V3 else 12 + (2 if incompat & _CSUM_V2 else 0) - (0 if wide else 4)
    at, end = 12, len(data) - (4 if incompat & (_CSUM_V2 | _CSUM_V3) else 0)
    while at + size <= end:
        if incompat & _CSUM_V3:
            number, flags, high = struct.unpack_from(">III", data, at)
        else:
            number, _sum, flags = struct.unpack_from(">IHH", data, at)
            high = struct.unpack_from(">I", data, at + 8)[0] if wide else 0
        yield number | (high << 32 if wide else 0), flags
        if flags & _LAST:
            return
        at += size + (0 if flags & _SAME_UUID else 16)


def read_journal(reader):
    """{block: bytes} of everything the journal's whole transactions say."""
    got = _journal_blocks(reader)
    if got is None:
        return {}
    block, jsb = got
    magic, kind = struct.unpack_from(">II", jsb, 0)
    size, length, first, seq, at = struct.unpack_from(">IIIII", jsb, 12)
    incompat = struct.unpack_from(">I", jsb, 0x28)[0] if kind == _SB2 else 0
    if magic != _MAGIC or kind not in (_SB1, _SB2) or size != reader.block_size or not at or incompat & ~_KNOWN:
        return {}
    if incompat & _FAST_COMMIT:
        length -= struct.unpack_from(">I", jsb, 0x54)[0] or 256

    def after(n, step=1):
        n += step
        return n - (length - first) if n >= length else n

    done, revoked, held = {}, {}, 0             # block: (sequence, where its copy is, escaped)
    pending, gone, seen = [], [], 0
    while seen < length:
        head = block(at)
        magic, kind, number = struct.unpack_from(">III", head, 0)
        if magic != _MAGIC or number != seq:
            break
        here, at, seen = at, after(at), seen + 1
        if kind == _DESCRIPTOR:
            for target, flags in _tags(head, incompat):
                pending.append((target, at, flags & _ESCAPED))
                at, seen = after(at), seen + 1
        elif kind == _REVOKE:
            used = min(struct.unpack_from(">I", head, 12)[0], size)
            width = 8 if incompat & _64BIT else 4
            gone += [int.from_bytes(head[i:i + width], "big") for i in range(16, used - width + 1, width)]
        elif kind == _COMMIT:
            # a block taken back in this transaction: older copies of it don't count
            revoked.update((b, seq) for b in gone)
            done.update((target, (seq, copy, escaped)) for target, copy, escaped in pending)
            pending, gone, seq = [], [], (seq + 1) & 0xFFFFFFFF
        else:
            raise ValueError("the journal's block %d is of no known kind (%d)" % (here, kind))
    out = {}
    for target, (when, copy, escaped) in done.items():
        if target in revoked and revoked[target] >= when:
            continue
        held += size
        if held > BYTES_MAX:
            raise ValueError("the journal holds too much")
        data = block(copy)
        out[target] = struct.pack(">I", _MAGIC) + data[4:] if escaped else data
    return out


def replay(reader):
    """Make *reader* read the filesystem as the journal leaves it; how many blocks came from there.  A journal that
    can't be read changes nothing."""
    try:
        blocks = read_journal(reader)
    except Exception:                           # noqa: BLE001 - the card then reads as it did without this
        return 0
    if not blocks:
        return 0
    plain = reader.f
    reader.f = _Replayed(plain, reader.base, reader.block_size, blocks)
    reader._inode_tables = {}
    try:
        reader._read_super()
        reader._read_group_desc_layout()
        reader.read_inode(2)
    except Exception:                           # noqa: BLE001
        reader.f = plain
        reader._inode_tables = {}
        reader._read_super()
        reader._read_group_desc_layout()
        return 0
    return len(blocks)
