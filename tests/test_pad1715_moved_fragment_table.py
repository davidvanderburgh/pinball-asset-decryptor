"""PAD-1715: more sound banks than the words before image.bin's fragment table can name.

Godzilla Pro 1.16's header names its banks in 35 words between its fixed part and the fragment
table (``hdr[0x28]`` = 0xf8). David's Heisei card with six music modes and the four video modes'
own music needs 40: the table now moves to image.bin's end (the game reaches it only through
``hdr[0x28]``, and a slot is whitened by its index, not its offset), and the list runs over its
old place. A later Write of that card puts it back first, since a build appends records and
rewrites the directory at the file's end.

Fast, no card and no firmware.
"""
import struct

import pytest

from pinball_decryptor.plugins.stern import bank_build as BB
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB

TABLE, DATA = 0xF8, 0x19710          # Godzilla Pro 1.16's fragment table and data block


def _image(tmp_path, cats=(), size=0x40000):
    """A Godzilla-shaped image.bin: header, a patterned fragment table, the rest."""
    b = bytearray(size)
    struct.pack_into("<I", b, 0x00, 0xB0)
    struct.pack_into("<I", b, SB.HDR_FRAG_TABLE, TABLE)
    struct.pack_into("<I", b, SB.HDR_DATA, DATA)
    struct.pack_into("<I", b, SB.HDR_FRAGMENTS, 2599)
    for o in range(TABLE, DATA, 4):
        struct.pack_into("<I", b, o, (o * 2654435761) & 0xFFFFFFFF)
    for o in range(DATA, size, 4):
        struct.pack_into("<I", b, o, o)
    struct.pack_into("<I", b, SB.IMG_CAT_COUNT, len(cats))
    for i, c in enumerate(cats):
        struct.pack_into("<I", b, SB.IMG_CAT_IDS + 4 * i, c)
    p = tmp_path / "image.bin"
    p.write_bytes(bytes(b))
    return p


def _apply(path, writes):
    with open(path, "r+b") as f:
        for off, data in sorted(writes.items()):
            f.seek(off)
            f.write(data)


def test_the_list_has_35_words_before_the_table_and_up_to_99_once_it_moves(tmp_path):
    head = _image(tmp_path).read_bytes()[:0x200]
    assert SB.category_slots(head) == (0, [], 35)
    assert not SB.table_moved(head)
    assert SB.moved_table_room(head) == SB.MAX_CATEGORY


def test_banks_that_fit_leave_the_table_where_it_is(tmp_path):
    p = _image(tmp_path, cats=(1, 2))
    before = p.read_bytes()
    w = BB.image_header_writes(str(p), list(range(3, 36)))
    assert SB.HDR_FRAG_TABLE not in w
    _apply(p, w)
    after = p.read_bytes()
    assert len(after) == len(before)
    assert SB.category_slots(after[:0x200])[:2] == (35, list(range(1, 36)))
    assert after[TABLE:] == before[TABLE:]


def test_more_banks_move_the_table_to_the_end_byte_for_byte(tmp_path):
    p = _image(tmp_path, cats=(1, 2))
    before = p.read_bytes()
    w = BB.image_header_writes(str(p), list(range(3, 46)))
    _apply(p, w)
    after = p.read_bytes()
    head = after[:0x200]
    at = struct.unpack_from("<I", head, SB.HDR_FRAG_TABLE)[0]
    assert SB.table_moved(head)
    assert at >= len(before) and at % SB.MOVED_TABLE_ALIGN == 0
    assert after[at:at + DATA - TABLE] == before[TABLE:DATA]
    assert after[at + DATA - TABLE:at + DATA - TABLE + 4] == SB.MOVED_TABLE_MAGIC
    count, ids, room = SB.category_slots(head)
    assert (count, ids) == (45, list(range(1, 46)))
    assert room == SB.MAX_CATEGORY - 45
    # only the header's words and the list changed in the file's old part
    assert after[SB.IMG_CAT_IDS + 4 * 45:len(before)] == before[SB.IMG_CAT_IDS + 4 * 45:]


def test_a_later_write_puts_the_table_back_and_cuts_the_file(tmp_path):
    p = _image(tmp_path, cats=(1,))
    before = p.read_bytes()
    _apply(p, BB.image_header_writes(str(p), list(range(2, 41))))
    assert SB.fragment_table_unmove(str(p)) == list(range(36, 41))
    back = p.read_bytes()
    assert len(back) == len(before)
    assert back[TABLE:] == before[TABLE:]
    assert struct.unpack_from("<I", back, SB.HDR_FRAG_TABLE)[0] == TABLE
    assert SB.category_slots(back[:0x200])[:2] == (35, list(range(1, 36)))
    # and the next build can move it again
    _apply(p, BB.image_header_writes(str(p), list(range(36, 41))))
    assert SB.category_slots(p.read_bytes()[:0x200])[0] == 40


def test_unmove_leaves_a_stock_table_alone_and_refuses_a_table_it_did_not_move(tmp_path):
    p = _image(tmp_path)
    assert SB.fragment_table_unmove(str(p)) is None
    b = bytearray(p.read_bytes())
    struct.pack_into("<I", b, SB.HDR_FRAG_TABLE, 0x30000)    # past the data, no trailer
    p.write_bytes(bytes(b))
    with pytest.raises(SB.SoundBankError):
        SB.fragment_table_unmove(str(p))


def test_the_planner_takes_the_moved_room_rather_than_refusing(monkeypatch, tmp_path):
    from tests.test_pad1089_banks_past_header_room import _plan
    monkeypatch.setattr(SB, "moved_table_room", lambda head: 50)
    plan, logged = _plan(monkeypatch, tmp_path, 160 * 1_000_000, room=3)
    assert len(plan[0].banks) == 10
    assert [t for t in logged if "the table moves to image.bin's end" in t]


def test_past_even_the_moved_room_is_still_an_answer(monkeypatch, tmp_path):
    from tests.test_pad1089_banks_past_header_room import _plan
    monkeypatch.setattr(SB, "moved_table_room", lambda head: 4)
    with pytest.raises(E.SoundRoomError) as got:
        _plan(monkeypatch, tmp_path, 160 * 1_000_000, room=3)
    assert "image.bin can name only 4 more" in str(got.value)
