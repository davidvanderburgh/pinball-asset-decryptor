"""PAD-2793: a machine is switched off at the wall, so the newest lines of its logs are only in the filesystem's journal.

tests/fixtures/pad2793_power_cut.ext4.gz is a small ext4 (1 KB blocks, data=journal) copied while Linux had it mounted: a folder
made and removed, padselect.log renamed to padselect.log.1 and written again, and a file whose first bytes are the
journal's own mark."""
import gzip
import io
import os
import struct

import pytest

from pinball_decryptor.core import card_logs, ext4_journal
from pinball_decryptor.core.ext4_reader import Ext4Reader
from pinball_decryptor.core.partition_image import PartitionImage

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope="module")
def card():
    with gzip.open(os.path.join(HERE, "fixtures", "pad2793_power_cut.ext4.gz")) as f:
        return f.read()


def _files(reader):
    out = {}
    for name, ino, _kind in reader._iter_dir(reader.read_inode(2)):
        node = reader.read_inode(ino)
        if node["mode"] & 0xF000 == 0x8000:
            out[name] = reader.read_file_bytes(node)
    return out


@pytest.mark.parametrize("base", [0, 1536])
def test_the_journal_gives_the_newest_files(card, base):
    reader = Ext4Reader(io.BytesIO(b"\xee" * base + card), base, len(card))
    assert _files(reader).get("padselect.log") != b"start 2\n"
    assert ext4_journal.replay(reader) > 0
    assert _files(reader) == {"padselect.log": b"start 2\n", "padselect.log.1": b"start 1\n",
                              "escaped": b"\xc0\x3b\x39\x98 begins like a journal block"}


def test_a_transaction_the_power_cut_short_does_not_count(card):
    """With the last commit block gone, the files are as the one before left them."""
    reader = Ext4Reader(io.BytesIO(card), 0, len(card))
    whole = ext4_journal.read_journal(reader)
    at = [i for i in range(0, len(card), 1024) if card[i:i + 8] == struct.pack(">II", 0xC03B3998, 2)]
    last = max(at, key=lambda i: struct.unpack_from(">I", card, i + 8)[0])
    torn = bytearray(card)
    torn[last:last + 4] = bytes(4)
    got = ext4_journal.read_journal(Ext4Reader(io.BytesIO(bytes(torn)), 0, len(card)))
    assert got and got != whole


@pytest.mark.parametrize("damage", ["noise", "lists"])
def test_a_broken_journal_changes_nothing(card, damage):
    """Noise after its first block, or block lists that name blocks the partition does not have."""
    reader = Ext4Reader(io.BytesIO(card), 0, len(card))
    before, bad, hit = _files(reader), bytearray(card), 0
    for logical, physical, count in reader._runs(reader.read_inode(8)):
        for n in range(count):
            at = (physical + n) * 1024
            if damage == "noise" and logical + n:
                bad[at:at + 1024], hit = os.urandom(1024), hit + 1
            elif damage == "lists" and card[at:at + 8] == struct.pack(">II", 0xC03B3998, 1):
                bad[at + 12:at + 1024], hit = b"\x7f" * 1012, hit + 1
    assert hit
    reader = Ext4Reader(io.BytesIO(bytes(bad)), 0, len(card))
    assert ext4_journal.replay(reader) == 0 and _files(reader) == before


def test_save_machine_logs_reads_through_it(card, tmp_path, monkeypatch):
    """The saver replays every ext partition before it looks for logs."""
    path = tmp_path / "card.raw"
    path.write_bytes(card)
    seen = {}

    class Img(PartitionImage):
        def __init__(self):
            self._f = open(path, "rb")
            self._readers = {2: Ext4Reader(self._f, 0, len(card))}

        def __exit__(self, *_a):
            self._f.close()

        def __enter__(self):
            return self

    def collect(img, *_a):
        seen.update(_files(img._readers[2]))
        return [], [], False
    monkeypatch.setattr(card_logs, "_open", lambda *_a: (Img(), "Stern"))
    monkeypatch.setattr(card_logs, "collect", collect)
    card_logs.save("card", str(tmp_path / "l.zip"), maker="stern")
    assert seen["padselect.log"] == b"start 2\n"
    assert path.read_bytes() == card
