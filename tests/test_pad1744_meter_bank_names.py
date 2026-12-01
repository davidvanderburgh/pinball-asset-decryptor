"""PAD-1744 round 2: the Audio tab's memory meter counts the sound banks image.bin can name.

The owner kept inside the meter's memory figure and Write still refused "need 37 sound banks,
image.bin can name only 35 more" (PAD-1235 hit the same wall on his card): the meter showed one of
the two limits Write checks. It now reads how many banks the project's card can name and says how
many the sounds need, red past it, amber at it.

Fast: no card (a stand-in reader for the header).
"""
import struct

import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import memory_budget as MB
from pinball_decryptor.plugins.stern.spike2 import soundbank as SB
from tests.test_spike2_soundbank import _image_header

M = 1_000_000
STOCK = 1735 * M                      # the reporter's image.bin at the refused Write


def _rows(lines, key):
    return [r for r in lines if isinstance(r, list) and r[0] == key]


def _secs(lines):
    return [r["sec"] for r in lines if isinstance(r, dict) and "sec" in r]


def test_banks_grow_to_fit_the_names_as_the_write_does():
    # 40 songs of 25 MB: the 40 MB slice gives each a bank of its own, 40 banks; 25 + 25 = 50 MB
    # fits the ~55 MB share beside a 1735 MB image.bin, so the slice grows and pairs them
    songs = [("s%d" % i, 25 * M) for i in range(40)]
    est = MB.estimate(STOCK, songs, names=35)
    assert est["bank_n"] == 20 and est["names"] == 35
    assert MB.estimate(STOCK, songs)["bank_n"] == 40          # (no names: the slice stays)


def test_too_many_banks_is_amber_and_says_so():
    songs = [("s%d" % i, 30 * M) for i in range(40)]            # never two in a ~55 MB bank
    est = MB.estimate(STOCK, songs, names=35)
    assert est["bank_n"] == 40
    text, kind, _head, lines = MB.words(est)
    assert kind == "warn"                  # an upper bound: never a false red
    assert text == "Sound banks may not fit: 40 of 35"
    assert _rows(lines, "Sound banks") == [["Sound banks",
                                            "40 of the 35 this card can name (up to 5 too many)"]]
    assert "Sound banks may not fit" in _secs(lines)
    # memory over the cap stays red, the banks line beside it
    est = MB.estimate(4000 * M, songs, names=35)
    assert MB.words(est)[1] == "err"


def test_every_name_in_use_is_amber():
    songs = [("s%d" % i, 30 * M) for i in range(35)]
    est = MB.estimate(1000 * M, songs, names=35)               # memory well inside
    text, kind, _head, lines = MB.words(est)
    assert est["bank_n"] == 35 and kind == "warn"
    assert text.startswith("Machine memory")
    assert "Sound banks" in _secs(lines)


def test_room_to_spare_and_an_unread_card_change_nothing():
    songs = [("s%d" % i, 30 * M) for i in range(10)]
    for names in (35, None):
        est = MB.estimate(1000 * M, songs, names=names)
        text, kind, _head, lines = MB.words(est)
        assert kind == "" and text.startswith("Machine memory")
        assert "Sound banks may not fit" not in _secs(lines)
        assert bool(_rows(lines, "Sound banks")) == (names is not None)


class _Reader:
    def __init__(self, head, files):
        self.head, self.files = head, files

    def read_range(self, node, off, k):
        return self.head[off:off + k] if node == "img" else bytes(k)

    def iter_regular_files(self, min_size=0):
        for name, size in self.files:
            yield "/game/" + name, 0, {"size": size, "name": name}


@pytest.fixture
def card(monkeypatch, tmp_path):
    def make(cats=(), first_table=0xF8, files=(), pad=()):
        p = tmp_path / ("card%d.raw" % len(list(tmp_path.iterdir())))
        p.write_bytes(b"card")
        head = _image_header(cats=cats, first_table=first_table)
        rd = _Reader(head, list(files))
        monkeypatch.setattr(E, "_linux_partitions", lambda path: [])
        monkeypatch.setattr(E, "_locate", lambda f, parts: (rd, "fw", "img"))
        monkeypatch.setattr(SB, "is_pad_bank_at",
                            lambda read, size: size in pad)
        return str(p)
    MB._NAMES.clear()
    yield make
    MB._NAMES.clear()


def test_a_stock_card_names_what_its_header_has_room_for(card):
    assert MB.bank_names(card()) == (0xF8 - 0x6C) // 4                    # Godzilla: 35
    # Rush: 17 of its own banks named, room for 34 more; its banks are not the app's
    rush = card(cats=range(1, 18), first_table=0x138,
                files=[("image-sc%02d.bin" % c, 1000 + c) for c in range(1, 18)])
    assert MB.bank_names(rush) == 34


def test_an_earlier_writes_banks_count_as_names_a_rewrite_takes_again(card):
    # a card already written with music modes: 34 of the app's banks named, room for 1 more
    files = [("image-sc%02d.bin" % c, 5000 + c) for c in range(1, 35)]
    p = card(cats=range(1, 35), first_table=0xF8, files=files,
             pad={5000 + c for c in range(1, 35)})
    assert MB.bank_names(p) == 35
    # a bank file image.bin does not name is not a name the Write frees
    p2 = card(cats=range(1, 5), files=files, pad={5000 + c for c in range(1, 35)})
    assert MB.bank_names(p2) == 31 + 4


def test_an_unreadable_card_leaves_the_count_out(monkeypatch, tmp_path):
    MB._NAMES.clear()
    assert MB.bank_names(str(tmp_path / "gone.raw")) is None
    p = tmp_path / "bad.raw"
    p.write_bytes(b"x")

    def boom(path):
        raise OSError("not a card")
    monkeypatch.setattr(E, "_linux_partitions", boom)
    assert MB.bank_names(str(p)) is None
    MB._NAMES.clear()


def test_the_header_helper_matches_the_layout():
    h = _image_header(cats=(3, 4), first_table=0x100)
    assert struct.unpack_from("<I", h, 0x68)[0] == 2
    assert SB.category_slots(h)[2] == (0x100 - 0x6C) // 4 - 2
