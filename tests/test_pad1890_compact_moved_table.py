"""PAD-1890: image.bin compacted with its fragment table moved to the file's end.

A card with more sound banks than image.bin's header names beside its fragment table has the
table moved past the directory (PAD-1715).  The compaction (PAD-880) kept it there and wrote
its slots back at the old end, so the file came out its old length (Godzilla LE: 1,799 MB, not
the 1,750 MB logged) and the Write was refused as too big for the machine's memory.  Now the
table goes back on after the new end.  Synthetic and fast; the real Godzilla LE 1.16 image.bin
with its table moved was the ticket's proof (old 1,792.6 MB on disk, new 1,699.9 MB, every
sound id resolving to the same descriptor).
"""
import random
import struct

from pinball_decryptor.plugins.stern import image_compact as IC
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_pad880_image_compact import _card

TABLE, SLOTS = 0xF8, 40
DATA = TABLE + SLOTS * SB.FRAG_SLOT


def _moved_image(tmp_path):
    """Records after a header whose fragment table was moved to the file's end."""
    records, windows, desc_at, md_off, size = _card(n=6, size=50_000)
    rnd = random.Random(1890)
    b = bytearray(rnd.getrandbits(8) for _ in range(size))
    b[:4096] = bytes(4096)
    struct.pack_into("<I", b, SB.HDR_FRAG_TABLE, TABLE)
    struct.pack_into("<I", b, SB.HDR_DATA, DATA)
    for o in range(TABLE, DATA, 4):
        struct.pack_into("<I", b, o, (o * 2654435761) & 0xFFFFFFFF)
    writes, _h = SB.fragment_table_move(bytes(b[:0x100]), size, bytes(b[TABLE:DATA]))
    for off, data in sorted(writes.items()):
        b[off:off + len(data)] = data
    p = tmp_path / "image.bin"
    p.write_bytes(bytes(b))
    return p, bytes(b), records, windows, desc_at, md_off, size


def test_the_moved_table_goes_back_on_after_the_new_end(tmp_path):
    src, data, records, windows, desc_at, md_off, size = _moved_image(tmp_path)
    head = data[:0x100]
    moved = IC.moved_table(str(src), head)
    assert moved is not None and moved[2] == TABLE and len(moved[1]) == DATA - TABLE
    old_at = moved[0]
    assert old_at >= size                               # past the directory, as on the card

    dead = {1, 4}
    lay = IC.plan_layout(len(data), md_off, 40, records, dead,
                         {r: windows[r] for r in dead}, pinned=[desc_at], cut=old_at)
    vf2 = bytes(random.Random(1).getrandbits(8) for _ in range(SB.VF2_WINDOW + 0x100))
    slots = {0: desc_at, 3: desc_at, 7: desc_at + 64}
    sw = IC.slot_writes(head, slots, vf2, lay)
    assert all(old_at <= o < old_at + DATA - TABLE for o in sw)  # the slots of the moved copy
    writes, lay2 = IC.moved_table_writes(lay, moved, sw)
    dst = tmp_path / "out.bin"
    IC.write_layout(str(src), str(dst), lay2, {lay2.md_off: b"TAIL", **writes})
    out = dst.read_bytes()

    # the file is as short as the layout says: no slot written back at the old end
    assert len(out) == lay2.size < len(data)
    assert lay2.saved == len(data) - lay2.size
    new_at = struct.unpack_from("<I", out, SB.HDR_FRAG_TABLE)[0]
    assert lay.size <= new_at < lay.size + SB.MOVED_TABLE_ALIGN
    assert out[-12:-8] == SB.MOVED_TABLE_MAGIC
    assert struct.unpack("<II", out[-8:]) == (TABLE, lay.size)
    for slot in range(SLOTS):
        word = struct.unpack_from("<I", out, new_at + slot * SB.FRAG_SLOT)[0]
        if slot in slots:
            got = word ^ struct.unpack_from("<I", vf2, SB.slot_vf2_offset(slot))[0]
            assert got == IC.translate(lay, slots[slot])
        else:
            assert out[new_at + slot * 8:new_at + slot * 8 + 8] == \
                data[old_at + slot * 8:old_at + slot * 8 + 8]
    assert out[lay.md_off:lay.md_off + 4] == b"TAIL"

    # a later build still finds it by its trailer, puts it home and cuts the file back
    table = out[new_at:new_at + DATA - TABLE]
    assert SB.fragment_table_unmove(str(dst)) == []
    back = dst.read_bytes()
    assert len(back) == lay.size
    assert struct.unpack_from("<I", back, SB.HDR_FRAG_TABLE)[0] == TABLE
    assert back[TABLE:DATA] == table


def test_a_table_in_its_place_is_left_to_the_layout(tmp_path):
    p = tmp_path / "image.bin"
    head = bytearray(0x100)
    struct.pack_into("<I", head, SB.HDR_FRAG_TABLE, TABLE)
    struct.pack_into("<I", head, SB.HDR_DATA, DATA)
    p.write_bytes(bytes(head) + bytes(DATA))
    assert IC.moved_table(str(p), bytes(head)) is None
