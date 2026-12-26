"""PAD-2504: Build / flash for Spooky's pinHeck games, which run from an SD card.

The board reads a file as one run from its first cluster and never follows the
FAT, so the card has to be laid out that way, not only be a readable FAT32.
"""
import os
import struct
import zipfile
import zlib

import pytest

from pinball_decryptor.core import fat32_card, fat_fs
from pinball_decryptor.core.card_mark import is_mark
from pinball_decryptor.core.registry import Capabilities, Manufacturer
from pinball_decryptor.plugins.spooky import flash as FL
from pinball_decryptor.plugins.spooky.manufacturer import SpookyManufacturer

FILES = {
    "DMD/_D/A/AAA.VID": b"v" * 70000,
    "DMD/_D/B/BBB.VID": b"w" * 32768,
    "SFX/_F/A/AA0.WAV": b"RIFF" + b"s" * 40000,
    "SFX/EMPTY.WAV": b"",
    "JET_01.PRG": b"\x00PRG" * 9,
}


def _zip(path, files, top=""):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(top + name, data)
    return str(path)


def _build(tmp_path, files, **kw):
    out = str(tmp_path / "card.img")
    info = fat32_card.build_from_zip(_zip(tmp_path / "u.zip", files, **kw), out)
    return out, info


def _walk(path):
    """Every file of the card as the BOARD reads it: 32 KB clusters, no FAT."""
    data = open(path, "rb").read()
    base = struct.unpack_from("<I", data, 446 + 8)[0] * 512
    boot = data[base:base + 512]
    assert boot[13] == 64
    first = base + (struct.unpack_from("<H", boot, 14)[0] + boot[16] * struct.unpack_from("<I", boot, 36)[0]) * 512
    out = {}

    def folder(at, prefix):
        while data[at:at + 1] not in (b"\0", b""):
            e = data[at:at + 32]
            at += 32
            if e[11] == 0x0F or e[11] & 8 or e[0] in (0x2E, 0xE5):
                continue
            name = e[:8].decode().rstrip()
            ext = e[8:11].decode().rstrip()
            name += "." + ext if ext else ""
            start = struct.unpack_from("<H", e, 20)[0] << 16 | struct.unpack_from("<H", e, 26)[0]
            here = first + (start - 2) * 32768
            if e[11] & 0x10:
                folder(here, prefix + name + "/")
            else:
                size = struct.unpack_from("<I", e, 28)[0]
                out[prefix + name] = data[here:here + size] if size else b""
    folder(first, "")
    return out


def test_card_reads_back_without_the_fat(tmp_path):
    out, info = _build(tmp_path, FILES)
    assert _walk(out) == FILES
    assert info.files == len(FILES)


def test_the_same_update_makes_the_same_card(tmp_path):
    a, _ = _build(tmp_path, FILES)
    first = zlib.crc32(open(a, "rb").read())
    b, _ = _build(tmp_path, FILES)
    assert zlib.crc32(open(b, "rb").read()) == first


def test_wrapper_folder_and_os_leftovers_are_dropped(tmp_path):
    files = dict(FILES, **{"__MACOSX/DMD/._AAA.VID": b"x", "DMD/.DS_Store": b"y"})
    out = str(tmp_path / "card.img")
    src = tmp_path / "w.zip"
    with zipfile.ZipFile(src, "w") as zf:
        for name, data in files.items():
            zf.writestr(name if name.startswith("__") else "Jetsons/" + name, data)
    fat32_card.build_from_zip(str(src), out)
    assert _walk(out) == FILES


def test_the_project_file_pad_adds_goes_on_with_its_long_name(tmp_path):
    out, _ = _build(tmp_path, dict(FILES, **{"pad_project.zip": b"PK" * 50}))
    got = _walk(out)
    assert {k: got[k] for k in FILES} == FILES
    assert len(got) == len(FILES) + 1


@pytest.mark.parametrize("bad", ["../DMD/A.VID", "DMD/AAA.VID/x"])
def test_unusable_names_are_refused_before_the_card(tmp_path, bad):
    with pytest.raises(fat32_card.CardError):
        _build(tmp_path, {**FILES, "DMD/AAA.VID": b"1", bad: b"2"})


def test_only_card_games_offer_flash(tmp_path):
    mfr = SpookyManufacturer()
    game = _zip(tmp_path / "renamed.zip", FILES)
    other = _zip(tmp_path / "other.zip", {"game/readme.txt": b"hi"})
    assert mfr.flash_offered(game) is True
    assert mfr.flash_offered(other) is False
    assert mfr.flash_offered("") is False
    assert mfr.flash_needs_bytes(game) > os.path.getsize(game)


def test_other_makers_keep_offering_flash_by_capability():
    class M(Manufacturer):
        key, display = "m", "M"
        capabilities = Capabilities(flash_image=True)

        def detect(self, path):
            return None
    assert M().flash_offered("") is True and M().flash_needs_bytes("x") == 0


def _run(image, card, **kw):
    phases, results = [], []
    FL.FlashCardPipeline(
        str(image), str(card), log_cb=lambda *a, **k: None, phase_cb=phases.append,
        progress_cb=lambda *a, **k: None, done_cb=lambda ok, msg: results.append((ok, msg)), **kw).run()
    assert len(results) == 1
    return phases, results[0]


def _on_card(card, image):
    """What the card holds where the image is.  PAD's own mark sits in the unused sector before the partition."""
    want, mark = open(image, "rb").read(), 8191 * 512
    got = open(card, "rb").read(len(want))
    assert is_mark(got[mark:mark + 512]) and not any(want[mark:mark + 512])
    return got[:mark] + bytes(512) + got[mark + 512:] == want


def _card(path, size, fill=b"\xFF" * 65536):
    """A used card: every byte the image covers has to be overwritten."""
    with open(path, "wb") as f:
        f.write(fill * 20)
        f.truncate(size)
    return path


@pytest.mark.parametrize("full", [False, True])
def test_flash_lands_on_a_bigger_card(tmp_path, monkeypatch, full):
    monkeypatch.setattr(FL, "is_device_path", lambda _p: True)
    monkeypatch.setattr(FL, "device_size", lambda _p: 32 << 30)
    game = _zip(tmp_path / "Jetsons_Code.zip", FILES)
    want, _ = _build(tmp_path, FILES)
    card = _card(tmp_path / "card.dev", 64 << 20)
    phases, (ok, said) = _run(game, card, full_check=full)
    assert ok, said
    assert phases == [0, 1, 2, 3]
    assert _on_card(card, want)


def test_flash_refuses_a_small_card_and_other_games(tmp_path, monkeypatch):
    monkeypatch.setattr(FL, "is_device_path", lambda _p: True)
    card = _card(tmp_path / "card.dev", 4 << 20)
    before = open(card, "rb").read()
    _p, (ok, said) = _run(_zip(tmp_path / "Jetsons_Code.zip", FILES), card)
    assert not ok and "too small" in said
    _p, (ok, said) = _run(_zip(tmp_path / "x.zip", {"a/readme.txt": b"hi"}), card)
    assert not ok and "SD card" in said
    assert open(card, "rb").read() == before


def test_a_saved_card_goes_on_as_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(FL, "is_device_path", lambda _p: True)
    monkeypatch.setattr(FL, "device_size", lambda _p: 32 << 30)
    saved, _ = _build(tmp_path, FILES)
    if SpookyManufacturer().flash_offered(saved) is not True:
        pytest.fail("a card PAD made is not recognised as a saved card")
    card = _card(tmp_path / "card.dev", 64 << 20)
    _p, (ok, said) = _run(saved, card)
    assert ok, said
    assert _on_card(card, saved)


def test_the_fat_agrees_with_the_layout(tmp_path):
    out, _ = _build(tmp_path, FILES)
    with open(out, "rb") as f:
        start, size = [n * 512 for n in struct.unpack_from("<II", f.read(512), 446 + 8)]
        r = fat_fs.FatReader(f, start, size)
        got = {n.strip("/"): b"".join(r.read_file_chunks(r.read_inode(i)))
               for n, i, *_ in r.iter_regular_files(min_size=0)}
    assert got == FILES
    assert fat32_card.volume_end(out) == start + size
