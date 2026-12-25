"""PAD-2333: a Spike 3 Write from a card dump copies only the blocks the card's filesystems use.

The card is built by hand: a partition table, a boot partition and two encrypted partitions with the small
filesystem of test_copy_used_blocks inside. Its free blocks hold junk, as a card that has been used has.
"""
import os
import struct

import pytest

from pinball_decryptor.core import sparse_card as sc
from pinball_decryptor.plugins.stern import spike3 as S3
from pinball_decryptor.plugins.stern import spike3_card as C
from pinball_decryptor.plugins.stern import spike3_write as W
from tests.test_copy_used_blocks import BLOCKS, BS, DATA, make_fs
from tests.test_spike3_write import _Header

SEG = 4096
FS_SECTORS = BLOCKS * BS // 512
PART = SEG // 512 + FS_SECTORS
P2, P3 = 131073, 131073 + PART
TOTAL = (P3 + PART + 100) * 512         # and some bytes no partition holds


class Keys:
    """A key source that knows the partitions in *keys* (first sector -> key)."""

    _image_id = None

    def __init__(self, keys):
        self.keys = keys

    def has_any(self):
        return True

    def master_key(self, header, role=None, part=None):
        if part["start_lba"] not in self.keys:
            raise C.Spike3KeyError("no key")
        return self.keys[part["start_lba"]]


@pytest.fixture
def card(tmp_path, monkeypatch):
    monkeypatch.setattr("pinball_decryptor.core.rawdevice._COPY_MERGE_GAP", 0)
    monkeypatch.delenv("PAD_COPY_ALL_BLOCKS", raising=False)
    otp = S3._luks_otp()
    keys = {P2: b"\x11" * 32 + b"\x12" * 32, P3: b"\x21" * 32 + b"\x22" * 32}
    monkeypatch.setattr(S3, "read_luks_header", lambda f, lba: _lba_header(lba))
    monkeypatch.setattr(otp, "verify_master_key", lambda h, mk: mk == keys[h.lba])

    def build(**fs_kw):
        img = bytearray(os.urandom(1 << 16) * (TOTAL // (1 << 16) + 1))[:TOTAL]
        mbr = bytearray(512)
        for i, (typ, lba, n) in enumerate(((0x0C, 1, 131072), (0x83, P2, PART), (0x83, P3, PART))):
            mbr[446 + i * 16 + 4] = typ
            struct.pack_into("<II", mbr, 446 + i * 16 + 8, lba, n)
        mbr[510:512] = b"\x55\xaa"
        img[:512] = mbr
        must = set(range(TOTAL // 512))
        for lba, kw in ((P2, {}), (P3, fs_kw)):
            fs, used = make_fs(DATA, **kw)
            fs = bytearray(fs)
            for b in set(range(BLOCKS)) - used:
                fs[b * BS:(b + 1) * BS] = os.urandom(BS)
                must -= {lba + SEG // 512 + b * 2, lba + SEG // 512 + b * 2 + 1}
            img[lba * 512:lba * 512 + 6] = S3.LUKS2_MAGIC[0]
            at = lba * 512 + SEG
            img[at:at + len(fs)] = otp.aes_xts_encrypt(keys[lba], bytes(fs), 0, 512)
        path = tmp_path / "card.raw"
        path.write_bytes(img)
        return str(path), bytes(img), must

    build.keys = keys
    return build


def _lba_header(lba):
    h = _Header(PART, SEG)
    h.lba = lba
    return h


def _sectors(ranges):
    return {s for off, n in ranges for s in range(off // 512, (off + n) // 512)}


def test_only_the_free_blocks_are_left_out(card):
    path, _img, must = card()
    got = C.copy_ranges(path, Keys(card.keys))
    assert _sectors(got) == must
    assert len(must) < TOTAL // 512


def test_a_partition_no_key_opens_is_copied_whole(card):
    path, _img, must = card()
    got = _sectors(C.copy_ranges(path, Keys({P2: card.keys[P2]})))
    assert got == must | set(range(P3, P3 + PART))


def test_a_wrong_key_leaves_nothing_out(card):
    path, _img, _must = card()
    assert C.copy_ranges(path, Keys({P2: bytes(64), P3: bytes(64)})) is None


@pytest.mark.parametrize("kw", [{"state": 2}, {"incompat": 0x2 | 0x4}, {"free_lie": 1}])
def test_a_filesystem_not_shut_down_cleanly_is_copied_whole(card, kw):
    path, _img, must = card(**kw)
    got = _sectors(C.copy_ranges(path, Keys(card.keys)))
    assert must <= got and set(range(P3, P3 + PART)) <= got


def test_the_old_way_can_be_asked_for(card, monkeypatch):
    path, _img, _must = card()
    monkeypatch.setenv("PAD_COPY_ALL_BLOCKS", "1")
    assert C.copy_ranges(path, Keys(card.keys)) is None


def test_the_built_card_is_the_dump_wherever_the_card_is_used(card, tmp_path, monkeypatch):
    path, img, must = card()
    monkeypatch.setattr(sc, "BLOCK", 512)
    out = str(tmp_path / "built.raw")
    cop = W._Copier(path, out, Keys(card.keys))
    cop.wait(lambda *a: None, None, lambda: None)
    got = open(out, "rb").read()
    assert len(got) == len(img)
    for s in range(TOTAL // 512):
        want = img[s * 512:s * 512 + 512] if s in must else bytes(512)
        assert got[s * 512:s * 512 + 512] == want, s


def test_a_card_whose_blocks_cannot_be_read_is_still_copied(tmp_path, monkeypatch):
    src = tmp_path / "a.raw"
    src.write_bytes(os.urandom(300000))
    monkeypatch.setattr(C, "copy_ranges", lambda *a: 1 / 0)
    W._Copier(str(src), str(tmp_path / "b.raw")).wait(lambda *a: None, None, lambda: None)
    assert (tmp_path / "b.raw").read_bytes() == src.read_bytes()


def test_overlap():
    assert sc.overlap([(0, 10), (20, 10)], [(5, 20), (28, 9)]) == [(5, 5), (20, 5), (28, 2)]
    assert sc.overlap([], [(0, 5)]) == [] == sc.overlap([(0, 5)], [(5, 5)])
