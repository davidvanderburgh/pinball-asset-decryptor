"""PAD-2385: Partition Explorer, a card in a reader and Save card as image on Spike 1."""
import contextlib
import hashlib
import os

import pytest

from pinball_decryptor.core import ext4_grow, rawdevice
from pinball_decryptor.plugins.stern import sidx, spike1
from pinball_decryptor.plugins.stern.explorer import CardImage, _extent_writes
from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
from tests import synthetic


@pytest.fixture
def got(tmp_path):
    """A synthetic Game of Thrones LE card image."""
    path = str(tmp_path / "card.iso")
    _blob, lay, _frames = synthetic.add_spike1_pictures(
        synthetic.make_spike1_image_bin()[0])
    elf = synthetic.make_spike1_picture_elf({
        "hook_image_table_flash_offset": (lay["table"], 8),
        "hook_image_table_entry_count": (lay["count"], 4),
        "hook_font_table_flash_offset": (lay["fonts"], 8),
        "hook_font_table_entry_count": (lay["font_count"], 4),
        "hook_sound_script_table_flash_offset": (0xC0, 8),
    })
    synthetic.make_spike1_card(path, game_dir="GOT_LE", pictures=True,
                               game_elf=elf)
    return path


@pytest.fixture
def device(got, monkeypatch):
    """The same card as a raw device; a plain open() of it is refused, as a
    real device refuses the unaligned reads a file handle makes."""
    import builtins
    real_open, real_dev = builtins.open, rawdevice.RawDeviceFile
    allowed = []

    class Reader(real_dev):
        def __init__(self, *a, **k):
            allowed.append(1)
            try:
                super().__init__(*a, **k)
            finally:
                allowed.pop()

    def guarded(p, *a, **k):
        if isinstance(p, str) and p.endswith("card.iso") and not allowed:
            raise AssertionError("the card was opened as a plain file")
        return real_open(p, *a, **k)
    monkeypatch.setattr(rawdevice, "RawDeviceFile", Reader)
    monkeypatch.setattr(rawdevice, "is_device_path", lambda p: p == got)
    from pinball_decryptor.plugins.stern import pipeline
    monkeypatch.setattr(pipeline, "is_device_path", lambda p: p == got)
    monkeypatch.setattr(builtins, "open", guarded)
    return got


def _mfr(era="spike1"):
    m = SternManufacturer()
    m.set_era(era)
    return m


def _run(make):
    done, log = [], []
    make(lambda msg, level="info": log.append(msg), lambda *a: None,
         lambda *a: None, lambda ok, s="": done.append((ok, s))).run()
    return done[-1][0], done[-1][1], log


def _tree(root):
    out = {}
    for d, _s, files in os.walk(root):
        for f in files:
            if f == ".hashcache.json":      # file times
                continue
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.md5(fh.read()).hexdigest()
    return out


# ------------------------------------------------------------ the card in a reader
def test_a_spike1_card_in_the_reader_is_named_and_picks_its_era(device):
    m = _mfr("spike2")
    assert m.card_era(device) == "spike1"          # the Spike 2 reader finds its folder too
    assert m.identify_card(device) == "Game of Thrones LE (Spike 1) 0.1"


@pytest.mark.parametrize("folder,title", [
    ("GOT_PRO", "Game of Thrones Pro (Spike 1)"),
    ("KISS_LE", "KISS LE (Spike 1)"),
    ("SPIDERMAN", "Spider-Man Vault Edition (Spike 1)"),
    ("PRIMUS", "Primus (Spike 1)")])
def test_folder_titles(folder, title):
    from pinball_decryptor.plugins.stern.formats import spike1_folder_title
    assert spike1_folder_title(folder) == title


def test_a_card_with_no_game_on_it_has_no_name(tmp_path):
    p = str(tmp_path / "empty.iso")
    synthetic.make_spike1_mbr(p)
    assert spike1.card_name(p) == ""
    assert _mfr().identify_card(p) == "Stern Spike 1 card"


def test_extract_from_the_reader_matches_the_image(device, tmp_path):
    m = _mfr()
    dev, img = str(tmp_path / "dev"), str(tmp_path / "img")
    ok, summary, log = _run(lambda *c: m.make_direct_ssd_extract_pipeline(device, dev, *c))
    assert ok, summary
    assert any("Game of Thrones LE (Spike 1) 0.1" in line for line in log)
    copy = str(tmp_path / "copy.img")
    with rawdevice.RawDeviceFile(device) as src, open(copy, "wb") as f:
        f.write(src.read(os.path.getsize(device)))
    ok, summary, _log = _run(lambda *c: m.make_extract_pipeline(copy, img, *c))
    assert ok, summary
    a = _tree(dev)
    assert a == _tree(img) and any(r.startswith("audio") for r in a)


def test_revert_from_the_reader(device, tmp_path):
    m = _mfr()
    out = str(tmp_path / "out")
    assert _run(lambda *c: m.make_direct_ssd_extract_pipeline(device, out, *c))[0]
    before = _tree(out)
    rels = [r.replace(os.sep, "/") for r in before
            if r.endswith(".wav") or r.endswith(".png")]
    assert {r.split("/")[0] for r in rels} >= {"audio", "images"}
    for r in rels:
        with open(os.path.join(out, r), "wb") as f:
            f.write(b"edited")
    ok, summary, _log = _run(lambda *c: m.make_revert_pipeline(
        device, out, rels, *c, is_device=True))
    assert ok, summary
    assert _tree(out) == before


def test_a_drive_that_is_no_spike1_card_says_so(tmp_path, monkeypatch):
    p = str(tmp_path / "other.bin")
    with open(p, "wb") as f:
        f.write(bytes(4096))
    from pinball_decryptor.plugins.stern import pipeline
    monkeypatch.setattr(rawdevice, "is_device_path", lambda q: q == p)
    monkeypatch.setattr(pipeline, "is_device_path", lambda q: q == p)
    m = _mfr()
    ok, msg, _ = _run(lambda *c: m.make_direct_ssd_extract_pipeline(p, str(tmp_path / "o"), *c))
    assert not ok and "doesn't hold a Stern Spike 1 card" in msg
    ok, msg, _ = _run(lambda *c: m.make_revert_pipeline(p, str(tmp_path), ["audio/idx0001.wav"],
                                                       *c, is_device=True))
    assert not ok and "The card in the reader isn't a Spike 1 card" in msg


def test_the_card_is_never_written_in_place():
    from pinball_decryptor.webui.tabs.write import _direct_ok
    m = _mfr()
    assert m.capabilities.direct_ssd and not _direct_ok(m)
    with pytest.raises(ValueError, match="A Spike 1 card is not written in place"):
        m.make_direct_ssd_write_pipeline("dev", "assets", *[None] * 4)
    assert m.direct_ssd_extract_phases == m.extract_phases


# ------------------------------------------------------------ the explorer
@contextlib.contextmanager
def _reader(card):
    with CardImage(card, logical=True) as c:
        part = next(p.index for p in c.partitions() if p.browsable)
        yield c, part, c._reader(part)


def test_a_bigger_file_refreshes_the_validation_list(got, tmp_path, monkeypatch):
    """The games partition is a logical one: re-reading the card without them
    left the list with the old file's digests."""
    rel = "GOT_LE/game"
    new = tmp_path / "game"
    new.write_bytes(b"\x7fELF" + b"n" * 300)

    def grow(image, offset, jobs, log=None, **k):
        # the Linux driver's part, in the file's own block
        with _reader(image) as (c, _p, r):
            _path, node = c._resolve(r, "/" + rel)
            with open(jobs[0][1], "rb") as f:
                writes = _extent_writes(r, node, 0, f.read()[:node["size"]])
        with open(image, "r+b") as f:
            for off, chunk in writes:
                f.seek(off)
                f.write(chunk)
        return 1
    monkeypatch.setattr(ext4_grow, "available", lambda *a: (True, ""))
    monkeypatch.setattr(ext4_grow, "grow_files", grow)
    with _reader(got) as (c, part, r):
        size, refreshed = c.replace_file(part, "/" + rel, str(new), allow_resize=True)
    assert size == 304 and refreshed
    hm, md = sidx.digests_file(str(new))
    with _reader(got) as (c, part, r):
        raw = r.read_file_bytes(sidx.find_sidx(r)[1])
    assert hm in raw and md in raw
