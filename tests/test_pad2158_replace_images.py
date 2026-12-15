"""PAD-2158: the Images tab on Pinball Brothers, Barrels of Fun and Spooky.

* Pinball Brothers: the pictures are loose PNGs in the update's tar, which
  Write's member-by-member repack already swaps in.
* Barrels of Fun: a picture is a Godot .ctex inside the PCK.  Extract
  writes each out to the editable folder; Write re-encodes an edited one
  into its .ctex, rebuilding every mipmap level the texture carries
  (Godot refuses a texture whose level list runs short).
* Spooky (Unity titles): textures live inside .assets files.  Extract
  writes each to _extracted_assets/textures/<name>.png and records which
  object it came from, so Write can put an edited one back.
"""
import io
import json
import os
import struct
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import registry
from pinball_decryptor.plugins.bof import inverse_converter as ic

PIL = pytest.importorskip("PIL.Image")


def _gates(mfr):
    from pinball_decryptor.webui.window import WebWindow
    me = SimpleNamespace(modes_preview_on=lambda mfr=None: False,
                         vpx_preview_on=lambda: False)
    return WebWindow._gate(me, mfr)


def _mfr(key):
    registry.load_plugins()
    m = registry.get_manufacturer(key)
    if m is None:
        pytest.skip("no %s plugin" % key)
    return m


# ------------------------------------------------------------- the tabs
@pytest.mark.parametrize("key", ["pb", "bof", "spooky"])
def test_maker_shows_the_images_tab(key):
    m = _mfr(key)
    assert m.capabilities.replace_image
    assert _gates(m)["Replace Images"]


# ------------------------------------------------------- Barrels of Fun
def _gst2(w, h, mipmaps, data_format=1, fmt=5, color=(255, 0, 0, 255)):
    """A GST2 texture of solid *color*, one PNG / WebP per level."""
    im = PIL.new("RGBA", (w, h), color)
    levels = []
    for i in range(mipmaps + 1):
        lvl = im.resize((max(w >> i, 1), max(h >> i, 1)))
        if fmt == 4:
            lvl = lvl.convert("RGB")
        buf = io.BytesIO()
        if data_format == 1:
            lvl.save(buf, "PNG")
        else:
            lvl.save(buf, "WEBP", lossless=True)
        levels.append(buf.getvalue())
    head = b"GST2" + bytes(32)
    head += struct.pack("<IHHII", data_format, w, h, mipmaps, fmt)
    body = b"".join(struct.pack("<I", len(d)) + d for d in levels)
    return head + body


def _levels(ctex):
    data_format, w, h, mipmaps, fmt = struct.unpack_from("<IHHII", ctex, 36)
    off, out = 52, []
    for _ in range(mipmaps + 1):
        (n,) = struct.unpack_from("<I", ctex, off)
        out.append(ctex[off + 4:off + 4 + n])
        off += 4 + n
    assert off == len(ctex)            # nothing left over
    return (data_format, w, h, mipmaps, fmt), out


def _pic(path, size, color=(0, 0, 255, 255), fmt="PNG"):
    PIL.new("RGBA", size, color).save(path, fmt)
    return str(path)


@pytest.mark.parametrize("data_format", [1, 2])
def test_ctex_rebuilds_every_mipmap_level(tmp_path, data_format):
    orig = tmp_path / "t.ctex"
    orig.write_bytes(_gst2(64, 32, 6, data_format))
    new = _pic(tmp_path / "new.png", (100, 40))
    rebuilt = ic.encode_image_to_ctex(new, str(orig))
    head, levels = _levels(rebuilt)
    assert head == (data_format, 64, 32, 6, 5)
    assert rebuilt[:52] == orig.read_bytes()[:52]
    assert len(levels) == 7
    for i, lvl in enumerate(levels):
        with PIL.open(io.BytesIO(lvl)) as im:
            assert im.format == ("PNG" if data_format == 1 else "WEBP")
            assert im.size == (max(64 >> i, 1), max(32 >> i, 1))
            assert im.convert("RGBA").getpixel((0, 0)) == (0, 0, 255, 255)


def test_ctex_without_mipmaps_takes_a_matching_file_as_is(tmp_path):
    orig = tmp_path / "t.ctex"
    orig.write_bytes(_gst2(16, 16, 0, 2))
    new = _pic(tmp_path / "new.webp", (16, 16), fmt="WEBP")
    rebuilt = ic.encode_image_to_ctex(new, str(orig))
    _, levels = _levels(rebuilt)
    assert levels == [open(new, "rb").read()]


def test_ctex_keeps_an_rgb_texture_rgb(tmp_path):
    orig = tmp_path / "t.ctex"
    orig.write_bytes(_gst2(8, 8, 3, 1, fmt=4))
    new = _pic(tmp_path / "new.png", (8, 8))
    _, levels = _levels(ic.encode_image_to_ctex(new, str(orig)))
    for lvl in levels:
        with PIL.open(io.BytesIO(lvl)) as im:
            assert im.mode == "RGB"


def test_bof_lists_only_the_editable_folder(tmp_path):
    from pinball_decryptor.plugins.bof.source_converter import (
        EDITABLE_DIR_NAME)
    bof = _mfr("bof")
    roots = bof.image_slot_dirs(str(tmp_path))
    # no editable folder: a folder that isn't there, so nothing is listed
    # (never None, which would scan the whole tree)
    assert roots and not any(os.path.isdir(r) for r in roots)
    assert set(bof.image_slot_exts(str(tmp_path))) == {".png", ".webp"}
    ed = tmp_path / "pck" / EDITABLE_DIR_NAME
    (ed / "images").mkdir(parents=True)
    roots = bof.image_slot_dirs(str(tmp_path))
    assert any(os.path.samefile(r, ed) for r in roots if os.path.isdir(r))


# --------------------------------------------------------------- Spooky
def test_spooky_texture_names_keep_duplicates_apart():
    from pinball_decryptor.plugins.spooky.unity import _texture_file_name
    taken = set()
    assert _texture_file_name("Logo", 11, taken) == "Logo.png"
    assert _texture_file_name("logo", 12, taken) == "logo~12.png"
    assert _texture_file_name("a/b:c", 13, taken) == "a_b_c.png"
    assert _texture_file_name("", 14, taken) == "texture.png"


def test_spooky_texture_record_is_read_back(tmp_path):
    from pinball_decryptor.plugins.spooky import unity
    rec = {"Logo.png": {"assets": "sharedassets0.assets", "path_id": 42}}
    unity._save_texture_record(str(tmp_path), rec)
    assert json.load(open(tmp_path / unity.TEXTURE_RECORD))["version"] == 1
    assert unity.texture_record(str(tmp_path), str(tmp_path / "nope")) == rec


def test_spooky_slots_are_the_shipped_tree_and_the_textures(tmp_path):
    spooky = _mfr("spooky")
    (tmp_path / "assets").mkdir()
    (tmp_path / "_pck_contents").mkdir()
    tex = tmp_path / "_extracted_assets" / "textures"
    tex.mkdir(parents=True)
    (tmp_path / "_extracted_assets" / "audio").mkdir()
    roots = {os.path.relpath(r, tmp_path)
             for r in spooky.image_slot_dirs(str(tmp_path))}
    assert roots == {"assets", os.path.join("_extracted_assets", "textures")}


def test_spooky_never_scans_everything_when_only_scratch_is_there(tmp_path):
    spooky = _mfr("spooky")
    (tmp_path / "_pck_contents").mkdir()
    roots = spooky.image_slot_dirs(str(tmp_path))
    assert roots and not any(os.path.isdir(r) for r in roots)
