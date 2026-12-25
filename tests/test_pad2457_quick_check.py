"""PAD-2457: a card rewrite checks only what it wrote.

A card this app wrote and read back carries a mark, and its record says what
each partition's own bookkeeping looked like.  The next write leaves alone,
without reading, what neither has seen change.  So the thing to prove is not
the speed but that NOTHING gets by: whatever happened to the card in between,
it must end up equal to the image."""

import json
import os
import shutil
import struct
import subprocess

import pytest

from pinball_decryptor.core import card_mark
from pinball_decryptor.core import rawdevice as rd
from tests.test_stern_flash import _pattern

_SEC = 512
_CH = 32 * _SEC
_P1, _P2, _P3 = 64, 512, 2048           # first sectors
_ENDS = {_P1: 512, _P2: 2048, _P3: 4096}
_SIZE = 4096 * _SEC


@pytest.fixture(autouse=True)
def _small(monkeypatch):
    monkeypatch.setattr(rd, "_FLASH_CHUNK", _CH)
    monkeypatch.setattr(card_mark, "HEAD", 32 * _SEC)


def _entry(ptype, lba, count):
    return struct.pack("<B3sB3sII", 0, b"\0" * 3, ptype, b"\0" * 3, lba, count)


def _sb(blocks, mtime=0, mounts=1, wtime=7, free=100, incompat=0x2):
    sb = bytearray(1024)
    struct.pack_into("<I", sb, 0x04, blocks)
    struct.pack_into("<II", sb, 0x0C, free, 50)
    struct.pack_into("<II", sb, 0x14, 1, 0)             # 1 KiB blocks
    struct.pack_into("<I", sb, 0x20, 8192)
    struct.pack_into("<III", sb, 0x2C, mtime, wtime, mounts)
    struct.pack_into("<H", sb, 0x38, 0xEF53)
    struct.pack_into("<I", sb, 0x60, incompat)
    sb[0x68:0x78] = b"0123456789abcdef"
    return bytes(sb)


def _super(path, lba, **k):
    _poke(path, lba * _SEC + 1024, _sb((_ENDS[lba] - lba) // 2, **k))


def _poke(path, at, data):
    with open(path, "r+b") as f:
        f.seek(at)
        f.write(data)


def _image(path, first=_P1):
    raw = bytearray(_pattern(_SIZE))
    raw[:_P1 * _SEC] = bytes(_P1 * _SEC)
    for i, (t, lba) in enumerate([(0x0C, first), (0x83, _P2), (0x83, _P3)]):
        end = _ENDS[lba if lba != first else _P1]
        raw[446 + i * 16:462 + i * 16] = _entry(t, lba, end - lba)
    raw[510:512] = b"\x55\xaa"
    path.write_bytes(bytes(raw))
    for lba in (_P2, _P3):
        _super(path, lba)
    return str(path)


@pytest.fixture
def case(tmp_path):
    img = _image(tmp_path / "img.raw")
    card = tmp_path / "card.raw"
    card.write_bytes(b"\xA5" * (_SIZE + 8192))
    return img, str(card)


def _flash(img, card, **k):
    log = []
    k.setdefault("skip_free", False)
    rd.flash_image_to_device(img, card, eject=False,
                             log=lambda m, _l="": log.append(m), **k)
    return log


def _raw(path):
    with open(path, "rb") as f:
        return f.read(_SIZE)


def _marks(path):
    raw = _raw(path)
    return card_mark.find(lambda p, n: raw[p:p + n])


def _same(img, card):
    return card_mark.blank(_raw(card), 0, _marks(card)) == _raw(img)


class _Spy:
    """What is read off and written onto the card from here on, in chunks."""

    def __init__(self, monkeypatch, card):
        self.read, self.wrote = [], []
        read, write = rd._FdIO.read, rd._FdIO.write
        seek, me = rd._FdIO.seek, self
        at = {}

        def _seek(io, pos, *a):
            at[id(io)] = pos
            return seek(io, pos, *a)

        def _read(io, n):
            out = read(io, n)
            me._note(me.read, at.get(id(io), 0), len(out))
            at[id(io)] = at.get(id(io), 0) + len(out)
            return out

        def _write(io, data):
            n = write(io, data)
            me._note(me.wrote, at.get(id(io), 0), n)
            at[id(io)] = at.get(id(io), 0) + n
            return n
        monkeypatch.setattr(rd._FdIO, "seek", _seek)
        monkeypatch.setattr(rd._FdIO, "read", _read)
        monkeypatch.setattr(rd._FdIO, "write", _write)

    @staticmethod
    def _note(where, pos, n):
        where.append((pos, n))

    def chunks(self, what):
        return {p // _CH for p, n in what if n >= _CH}


def test_a_small_change_reads_back_only_itself(case, monkeypatch):
    img, card = case
    first = _flash(img, card)
    assert len(_marks(card)) == 1 and _same(img, card)
    assert any("Card verified" in m for m in first)
    at = (_P3 + 640) * _SEC
    _poke(img, at + 9, b"NEW CLIP")
    spy = _Spy(monkeypatch, card)
    log = _flash(img, card)
    assert spy.chunks(spy.wrote) == {at // _CH}
    heads = {_P2 * _SEC // _CH, _P3 * _SEC // _CH}
    fat = set(range(0, _P2 * _SEC // _CH))
    assert spy.chunks(spy.read) == {at // _CH} | heads | fat
    assert _same(img, card)
    assert any("was not read again" in m for m in log)
    # it never says that all of it was read
    assert not any("Card verified" in m for m in log)


def test_the_full_check_finds_what_nothing_shows(case):
    """A changed byte with no sign of a write (a failing card)."""
    img, card = case
    _flash(img, card)
    _poke(card, (_P3 + 900) * _SEC, b"ROT")
    log = _flash(img, card, full_check=True)
    assert _same(img, card)
    assert any("Card verified" in m for m in log)


def test_the_full_check_reads_every_chunk_back(case, monkeypatch):
    img, card = case
    _flash(img, card)
    spy = _Spy(monkeypatch, card)
    _flash(img, card, full_check=True)
    assert spy.chunks(spy.read) == set(range(_SIZE // _CH))
    assert spy.chunks(spy.wrote) == set()


# ---- what can happen to a card in between --------------------------------

def _mounted(card):                     # the machine wrote on its partition
    _super(card, _P3, mtime=5, mounts=2)
    _poke(card, (_P3 + 700) * _SEC, b"MACHINE")


def _debugfs(card):                     # an offline edit: only the counts move
    _super(card, _P3, free=99)
    _poke(card, (_P3 + 700) * _SEC, b"EDIT")


def _groups(card):
    _poke(card, _P3 * _SEC + 2048 + 3, b"\x99")
    _poke(card, (_P3 + 700) * _SEC, b"EDIT")


def _pulled(card):                      # pulled out while mounted
    _super(card, _P3, incompat=0x6)
    _poke(card, (_P3 + 700) * _SEC, b"EDIT")


def _bootloader(card):
    _poke(card, 2 * _SEC, b"LOADER")


def _fat(card):
    _poke(card, (_P1 + 100) * _SEC, b"FAT FILE")


def _table(card):
    _poke(card, 446 + 16, _entry(0x83, _P2, 1000))
    _poke(card, (_P2 + 700) * _SEC, b"EDIT")


def _swapped(card):
    """Another tool wrote another build with the very same superblocks."""
    raw = bytearray(_raw(card))
    raw = bytearray(card_mark.blank(bytes(raw), 0, _marks(card)))
    raw[(_P3 + 800) * _SEC:(_P3 + 800) * _SEC + 5] = b"OTHER"
    _poke(card, 0, bytes(raw))


def _killed(card):
    """The app was killed halfway through a write of something else."""
    real = rd.RawDeviceFile.copy_image_onto

    class Killed(BaseException):
        pass

    def half(self, *a, **k):
        self._io.seek((_P3 + 800) * _SEC)
        self._io.write(b"\x11" * 4096)
        raise Killed
    remember = rd.CardRecord.forget
    rd.RawDeviceFile.copy_image_onto = half
    rd.CardRecord.forget = lambda self: None        # nothing tidied up
    try:
        with pytest.raises(Killed):
            _flash(card + ".other", card)
    finally:
        rd.RawDeviceFile.copy_image_onto = real
        rd.CardRecord.forget = remember


@pytest.mark.parametrize("happened", [
    _mounted, _debugfs, _groups, _pulled, _bootloader, _fat, _table, _swapped,
    _killed], ids=lambda f: f.__name__.strip("_"))
@pytest.mark.parametrize("edit", [False, True], ids=["same", "edited"])
def test_whatever_happened_the_card_ends_up_as_the_image(case, happened,
                                                         edit):
    img, card = case
    _flash(img, card)
    shutil.copyfile(img, card + ".other")
    happened(card)
    if edit:
        _poke(img, (_P2 + 900) * _SEC, b"MY EDIT")
    _flash(img, card)
    assert _same(img, card)


def test_a_boot_check_alone_costs_nothing(case, monkeypatch):
    """The machine checks its card at each start, which moves the write time
    and nothing else (measured: e2fsck -p)."""
    img, card = case
    _flash(img, card)
    _super(card, _P3, wtime=999)
    spy = _Spy(monkeypatch, card)
    _flash(img, card)
    assert (_P3 + 700) * _SEC // _CH not in spy.chunks(spy.read)
    assert _same(img, card)


@pytest.mark.parametrize("happened", [None, {"mounts": 2, "mtime": 5},
                                      {"incompat": 0x2}],
                         ids=["nothing", "mounted", "replayed"])
def test_an_image_with_a_waiting_journal(case, monkeypatch, happened):
    """Chicago Gaming's own images are shipped that way.  It is trusted like
    any other, and a mount or a replay is still seen (measured on ext4)."""
    img, card = case
    _super(img, _P3, incompat=0x6)
    _flash(img, card)
    if happened is not None:
        _super(card, _P3, **{"incompat": 0x6, **happened})
        _poke(card, (_P3 + 700) * _SEC, b"MACHINE")
    spy = _Spy(monkeypatch, card)
    _flash(img, card)
    read = (_P3 + 700) * _SEC // _CH in spy.chunks(spy.read)
    assert read == (happened is not None)
    assert _same(img, card)


def test_a_card_not_read_back_is_not_trusted(case):
    """Skip verify: a chunk that landed wrong is found by the next write."""
    img, card = case
    _flash(img, card)
    at = (_P3 + 640) * _SEC
    _poke(img, at, b"NEW CLIP")
    _flash(img, card, verify=False)
    _poke(card, at + 100, b"BAD WRITE")
    _flash(img, card)
    assert _same(img, card)


def test_another_route_onto_the_card_is_noticed(case, monkeypatch):
    """Direct SD and the Spike 3 network files write through the same class:
    the chunks they touch are compared next time, the rest still trusted."""
    img, card = case
    _flash(img, card)
    monkeypatch.setattr(rd, "_is_card", lambda path: path == card)
    at = (_P3 + 640) * _SEC
    with rd.RawDeviceFile(card, writable=True) as dev:
        dev.seek(at)
        dev.write(b"DIRECT SD")
    assert len(_marks(card)) == 1
    spy = _Spy(monkeypatch, card)
    _flash(img, card)
    assert _same(img, card)
    assert spy.chunks(spy.wrote) == {at // _CH}
    assert (_P2 + 900) * _SEC // _CH not in spy.chunks(spy.read)


def test_another_route_that_dies_leaves_no_mark(case, monkeypatch):
    img, card = case
    _flash(img, card)
    monkeypatch.setattr(rd, "_is_card", lambda path: path == card)
    dev = rd.RawDeviceFile(card, writable=True)
    try:
        dev.seek((_P3 + 640) * _SEC)
        dev.write(b"X" * 512)
        dev.flush()
        assert _marks(card) == []
    finally:
        dev.close()


def test_a_saved_card_has_no_mark_in_it(case, tmp_path):
    img, card = case
    _flash(img, card)
    out = str(tmp_path / "saved.img")
    rd.read_device_to_image(card, out)
    assert _marks(out) == [] and _raw(out) == _raw(img)


def test_an_image_that_holds_a_mark_gives_a_clean_card(case, tmp_path):
    """A card copied by another tool: its mark is not this card's."""
    img, card = case
    _flash(img, card)
    copy = str(tmp_path / "copy.img")
    shutil.copyfile(card, copy)
    old = _marks(card)
    other = tmp_path / "other.raw"
    other.write_bytes(b"\xA5" * (_SIZE + 8192))
    _flash(copy, str(other))
    assert len(_marks(str(other))) == 1 and _marks(str(other)) != old
    assert _same(img, str(other))


def test_a_card_with_no_room_for_a_mark_is_compared(tmp_path):
    img = _image(tmp_path / "img.raw")
    _poke(img, 0, b"\xEB" * 440)
    _poke(img, _SEC, b"\xEB" * ((_P1 - 1) * _SEC))
    card = str(tmp_path / "card.raw")
    with open(card, "wb") as f:
        f.write(b"\xA5" * _SIZE)
    _flash(img, card)
    assert _marks(card) == [] and _raw(card) == _raw(img)
    _poke(card, (_P3 + 700) * _SEC, b"SILENT")
    _flash(img, card)
    assert _raw(card) == _raw(img)


def test_a_card_with_no_gap_is_marked_in_the_boot_area(tmp_path,
                                                       monkeypatch):
    img = _image(tmp_path / "img.raw", first=1)         # Spike 3's layout
    card = str(tmp_path / "card.raw")
    with open(card, "wb") as f:
        f.write(b"\xA5" * _SIZE)
    _flash(img, card)
    assert [p for p, _m in _marks(card)] == [card_mark.BOOT_AT]
    spy = _Spy(monkeypatch, card)
    _flash(img, card)
    assert (_P3 + 700) * _SEC // _CH not in spy.chunks(spy.read)
    assert _same(img, card)


def test_an_older_record_is_read_and_its_card_compared(case):
    img, card = case
    _flash(img, card)
    path = rd._card_record_path()
    with open(path, encoding="utf-8") as f:
        recs = json.load(f)
    for r in recs:                      # as v2.72 wrote them
        for k in set(r) - {"size", "chunks"}:
            del r[k]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(recs, f)
    _poke(card, (_P3 + 700) * _SEC, b"SILENT")
    _flash(img, card)
    assert _same(img, card)


def test_a_lost_record_is_a_first_write(case):
    img, card = case
    _flash(img, card)
    os.remove(rd._card_record_path())
    _poke(card, (_P3 + 700) * _SEC, b"SILENT")
    _flash(img, card)
    assert _same(img, card)


def test_chunks_keep_their_place_when_free_space_moves():
    """Free space decides where a span starts; the chunks after its first are
    cut at the same places whatever that is, so they are still known."""
    one = card_mark.split([(3 * _SEC, 10 * _CH)], _CH, ())
    two = card_mark.split([(9 * _SEC, 10 * _CH - 6 * _SEC)], _CH, ())
    assert list(one)[1:] == list(two)[1:] and len(list(one)) > 5
    assert sum(n for _p, n in one) == 10 * _CH


def test_a_menu_write_reads_back_only_the_menu_it_wrote(case, monkeypatch):
    img, card = case
    _flash(img, card)
    at = (_P2 + 640) * _SEC
    _poke(img, at, b"NEW MENU")
    spy = _Spy(monkeypatch, card)
    log = []
    rd.flash_menu_to_device(img, card, log=lambda m, _l="": log.append(m))
    assert spy.chunks(spy.wrote) == {at // _CH}
    # (and the gap at the front, where the mark goes)
    assert spy.chunks(spy.read) <= {0, at // _CH, _P2 * _SEC // _CH}
    assert _same(img, card) and len(_marks(card)) == 1
    # and the whole flash after it finds nothing to do
    spy = _Spy(monkeypatch, card)
    _flash(img, card)
    assert spy.chunks(spy.wrote) == set()
    assert (_P3 + 700) * _SEC // _CH not in spy.chunks(spy.read)


# ---- real filesystems ----------------------------------------------------

@pytest.mark.skipif(not (shutil.which("mke2fs") and shutil.which("debugfs")
                         and shutil.which("e2fsck")),
                    reason="needs e2fsprogs")
def test_real_ext4_edits_are_seen_and_a_boot_check_is_not(tmp_path,
                                                          monkeypatch):
    img = _image(tmp_path / "img.raw")
    fs = tmp_path / "fs.img"
    src = tmp_path / "src"
    src.mkdir()
    (src / "game").write_bytes(_pattern(300000))
    kib = (_ENDS[_P3] - _P3) // 2
    subprocess.run(["mke2fs", "-q", "-t", "ext4", "-b", "1024", "-O",
                    "^has_journal", "-d", str(src), str(fs), "%dk" % kib],
                   check=True, capture_output=True)
    _poke(img, _P3 * _SEC, fs.read_bytes())
    card = str(tmp_path / "card.raw")
    with open(card, "wb") as f:
        f.write(b"\xA5" * _SIZE)
    _flash(img, card)

    def on_card(*cmd):
        with open(card, "rb") as f:
            f.seek(_P3 * _SEC)
            fs.write_bytes(f.read(kib * 1024))
        subprocess.run([*cmd, str(fs)], check=True, capture_output=True,
                       input=b"")
        _poke(card, _P3 * _SEC, fs.read_bytes())

    on_card("e2fsck", "-p")
    with monkeypatch.context() as m:
        spy = _Spy(m, card)
        _flash(img, card)
        assert (_P3 + 1600) * _SEC // _CH not in spy.chunks(spy.read)
    assert _same(img, card)
    (tmp_path / "new").write_bytes(b"hello" * 900)
    on_card("debugfs", "-w", "-R", "write %s new" % (tmp_path / "new"))
    assert not _same(img, card)
    _flash(img, card)
    assert _same(img, card)
