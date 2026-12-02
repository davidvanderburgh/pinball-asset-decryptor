"""PAD-1831: an ext3 (classic block map) file with a hole a whole indirect block wide.

The card's system partition is ext3.  A sparse file there (a video mode's picture set: long transparent stretches
written as holes) can have a zero pointer where an indirect block would be.  The reader skipped such a pointer
without moving on by the blocks it stands for, so every block after it came out at the wrong place: the Send read
the image's new picture set as other bytes, took it for the machine's old one and never sent it (Blood Moon drew
garbled on David's Godzilla).
"""
import struct

from pinball_decryptor.plugins.stern import ext4

BS = 1024
PPB = BS // 4


def _reader(blocks):
    """An Ext4Reader over *blocks* ({block number: [pointers]}), every other block zeros."""
    r = ext4.Ext4Reader.__new__(ext4.Ext4Reader)
    r.block_size = BS

    def read(off, n):
        assert n == BS and off % BS == 0
        ptrs = blocks.get(off // BS, [])
        return struct.pack("<%dI" % PPB, *(list(ptrs) + [0] * (PPB - len(ptrs))))
    r._read = read
    return r


def _i_block(direct, ind=0, dind=0, tind=0):
    return struct.pack("<15I", *(list(direct) + [0] * (12 - len(direct)) + [ind, dind, tind]))


def test_a_zero_indirect_pointer_is_a_hole_its_whole_span_wide():
    # blocks 0-11 direct; 12-267 (the single indirect) a hole; in the double indirect, its first indirect block
    # a hole (268-523) and its second mapping 524-779
    blocks = {500: [0, 600], 600: list(range(1000, 1000 + PPB))}
    r = _reader(blocks)
    size = (12 + 3 * PPB) * BS
    runs = r._classic_runs(_i_block(range(100, 112), ind=0, dind=500), size)
    assert runs[:12] == [(i, 100 + i, 1) for i in range(12)]
    assert runs[12:] == [(12 + 2 * PPB + i, 1000 + i, 1) for i in range(PPB)]


def test_holes_inside_an_indirect_block_keep_their_place():
    blocks = {300: [0, 0, 700, 0, 701]}
    r = _reader(blocks)
    runs = r._classic_runs(_i_block([], ind=300), (12 + 5) * BS)
    assert runs == [(14, 700, 1), (16, 701, 1)]


def test_the_file_reads_its_bytes_at_their_offsets_past_the_hole():
    blocks = {500: [0, 600], 600: [900], 900: [0xDEADBEEF] * PPB}
    r = _reader(blocks)
    size = (12 + 2 * PPB + 1) * BS
    inode = {"flags": 0, "size": size, "i_block": _i_block([], dind=500)}
    chunks = list(r.read_file_chunks(inode, chunk=1 << 20))
    data = b"".join(c for _o, c in chunks)
    assert len(data) == size
    last = data[-BS:]
    assert last == r._read(900 * BS, BS)            # block 900's bytes at the file's last block, not earlier
    assert data[:-BS] == bytes(size - BS)
