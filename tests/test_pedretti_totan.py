"""Pedretti Tales of the Arabian Nights Remake (PAD-2106): extract the
sounds and display pictures from an update zip, swap one of each, write a
full update zip with them rebuilt in."""

import os
import wave
import zipfile

import pytest

from pinball_decryptor.plugins.pedretti import formats
from tests import synthetic
from tests._runner import run_pipeline_sync

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

NOP = dict(log_cb=lambda *a, **k: None, phase_cb=lambda *a, **k: None,
           progress_cb=lambda *a, **k: None, done_cb=lambda *a, **k: None)
SOUND = "sounds/0000_TUNE_GENIE.wav"


def _extract(mfr, src, out):
    out.mkdir(exist_ok=True)
    return run_pipeline_sync(mfr.make_extract_pipeline(str(src), str(out),
                                                       **NOP))


def _write(mfr, src, assets, dest):
    return run_pipeline_sync(mfr.make_write_pipeline(str(src), str(assets),
                                                     str(dest), **NOP))


def _png(out, name):
    return np.array(Image.open(next((out / "pictures").glob(
        f"*_{name}.png"))).convert("RGBA"))


def test_detects_the_update_zip_only(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    z = synthetic.make_totan_zip(tmp_path / "totan.zip")
    assert ped.detect(str(z)).key == formats.TOTAN_KEY
    nested = synthetic.make_totan_zip(tmp_path / "n.zip", root="TOTAN/")
    assert formats.totan_root(str(nested)) == "TOTAN/"
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as o:
        o.writestr("update/pp", b"x")
    assert ped.detect(str(other)) is None
    fh2 = synthetic.make_fh2_code(tmp_path / "pinball-fh2-10.code")
    assert ped.detect(str(fh2)).key == formats.GAME_KEY


def test_extract_decodes_sounds_and_pictures(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    z = synthetic.make_totan_zip(tmp_path / "totan.zip")
    out = tmp_path / "x"
    r = _extract(ped, z, out)
    assert r.success, r.log_text()
    assert (out / "update/pp").is_file()
    assert (out / ".checksums.md5").is_file()
    with wave.open(str(out / SOUND)) as w:
        assert (w.getframerate(), w.getnframes()) == (48000, 4800)
    genie = _png(out, "genie")
    assert genie.shape == (2, 4, 4)
    # bit 0x20 set = see-through; 0x0000 = solid black
    assert genie[0, 3, 3] == 0 and genie[1, 2, 3] == 0
    assert genie[1, 1].tolist() == [0, 0, 0, 255]
    assert genie[0, 0].tolist() == [255, 0, 0, 255]
    # 32-bit pixels are stored B, G, R, A
    assert _png(out, "spark").tolist() == [[[255, 0, 0, 255],
                                            [0, 0, 255, 128]]]
    assert ped.audio_slot_dirs(str(out)) == [str(out / "sounds")]
    assert ped.image_slot_dirs(str(out)) == [str(out / "pictures")]


def test_swap_and_write_full_update(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    z = synthetic.make_totan_zip(tmp_path / "totan.zip", root="TOTAN/")
    out = tmp_path / "x"
    assert _extract(ped, z, out).success
    new_pcm = bytes(range(256)) * 75              # 9600 frames, longer
    with wave.open(str(out / SOUND), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(new_pcm)
    genie = _png(out, "genie")
    genie[0, 3] = [0, 0, 255, 255]                # was see-through
    genie[0, 0] = [0, 0, 0, 0]                    # was red
    Image.fromarray(genie).save(next((out / "pictures").glob("*_genie.png")))

    dest = tmp_path / ped.write_name_for(str(z), "custom")
    assert dest.name == "custom.zip"
    r = _write(ped, z, out, dest)
    assert r.success, r.log_text()
    with zipfile.ZipFile(z) as a, zipfile.ZipFile(dest) as b:
        assert b.namelist() == [n[len("TOTAN/"):] for n in a.namelist()]
        same = [n for n in b.namelist() if b.read(n) == a.read("TOTAN/" + n)]
    assert sorted(set(b.namelist()) - set(same)) == [
        "update/andata/dtt.so", "update/andata/usb.so"]

    back = tmp_path / "y"
    assert _extract(ped, dest, back).success
    with wave.open(str(back / SOUND)) as w:
        assert w.readframes(w.getnframes()) == new_pcm
    got = _png(back, "genie")
    assert got[0, 3].tolist() == [0, 0, 255, 255]
    assert got[0, 0, 3] == 0
    assert (got[1] == genie[1]).all()
    assert (back / "sounds/0001_SD_LAMP.wav").read_bytes() == (
        out / "sounds/0001_SD_LAMP.wav").read_bytes()


def test_write_with_nothing_changed(manufacturers_by_key, tmp_path):
    ped = manufacturers_by_key["pedretti"]
    z = synthetic.make_totan_zip(tmp_path / "totan.zip")
    out = tmp_path / "x"
    assert _extract(ped, z, out).success
    r = _write(ped, z, out, tmp_path / "o.zip")
    assert not r.success
    assert "Nothing has been changed" in r.log_text() + (r.summary or "")
    assert not (tmp_path / "o.zip").exists()


def test_totan_pixels_round_trip():
    from pinball_decryptor.plugins.cgc import cc_art
    words = np.arange(0x10000, dtype=np.uint16)
    solid = words[(words & 0x20) == 0]
    rgba = cc_art._z5pi_words_to_rgba(solid, solid.size, 1)
    assert (cc_art._rgba_to_z5pi_words(rgba) == solid).all()
    clear = cc_art._z5pi_words_to_rgba(np.array([0x0020, 0xFFFF],
                                                dtype=np.uint16), 2, 1)
    assert clear[0, :, 3].tolist() == [0, 0]
    assert cc_art._rgba_to_z5pi_words(clear).tolist() == [0x20, 0x20]


def test_cactus_canyon_pixels_keep_their_value():
    # PAD-2106: a picture read out and written back keeps every pixel
    from pinball_decryptor.plugins.cgc import cc_art
    words = np.arange(1, 0x10000, dtype=np.uint16)
    rgba = cc_art._rgb565_to_rgba(words, words.size, 1)
    assert (cc_art._rgba_to_rgb565(rgba) == words).all()
