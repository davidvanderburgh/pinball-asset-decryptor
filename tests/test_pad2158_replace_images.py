"""PAD-2158: the Images tab on Pinball Brothers, Barrels of Fun and Spooky.

* Pinball Brothers: the pictures are loose PNGs in the update's tar, which
  Write's member-by-member repack already swaps in.
* Barrels of Fun: a picture is a Godot .ctex inside the PCK.  Extract
  writes each out to the editable folder; Write re-encodes an edited one
  into its .ctex, rebuilding every mipmap level the texture carries
  (Godot refuses a texture whose level list runs short).
* Spooky (Unity titles): textures live inside .assets files.  Extract
  writes each to _extracted_assets/textures/<name>.png and records which
  object it came from, so Write can put an edited one back.  Godot titles
  (Looney Tunes): the .ctex goes back into the PCK inside main.x86_64.
* Dutch Pinball: AAIW's loose PNGs, and The Big Lebowski's single-frame
  .cdmd stills through core.image's picture-codec hook.
* American Pinball: loose pictures the whole-tree re-zip puts back, minus
  the app's own files (.orig/ copies, caches, project folders).
* CGC: display_art/ (cc_art re-encodes it into cgc.so), never the
  folders Extract decodes for viewing.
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
                         vpx_preview_on=lambda: False,
                         video_modes_on=lambda mfr=None: False)
    return WebWindow._gate(me, mfr)


def _mfr(key):
    registry.load_plugins()
    m = registry.get_manufacturer(key)
    if m is None:
        pytest.skip("no %s plugin" % key)
    return m


# ------------------------------------------------------------- the tabs
@pytest.mark.parametrize("key", ["pb", "bof", "spooky", "dp", "cgc", "ap"])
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


# ------------------------------------------------- core picture codecs
class _Codec:
    def __init__(self):
        self.saved = []

    def is_slot(self, path):
        return not path.endswith("clip.fake")

    def open(self, path):
        from PIL import Image
        return Image.new("RGBA", (6, 4), (1, 2, 3, 255))

    def save(self, im, dst, ref):
        self.saved.append((im.size, im.mode, ref))
        open(dst, "wb").write(b"FAKE")


def test_a_codec_makes_its_format_a_picture_slot(tmp_path, monkeypatch):
    from pinball_decryptor.core import image as I
    from pinball_decryptor.core.image_slots import scan_image_slots
    codec = _Codec()
    monkeypatch.setitem(I._CODECS, ".fake", codec)
    (tmp_path / "g").mkdir()
    (tmp_path / "g" / "still.fake").write_bytes(b"x")
    (tmp_path / "g" / "clip.fake").write_bytes(b"x")
    slots = scan_image_slots(str(tmp_path), [str(tmp_path / "g")],
                             I.IMAGE_EXTS + (".fake",))
    assert [s.rel_path for s in slots] == ["g/still.fake"]
    info = slots[0].info
    assert (info.fmt, info.width, info.height) == ("FAKE", 6, 4)
    assert I.thumbnail_png(slots[0].abs_path, 20, 20)
    pic = tmp_path / "new.png"
    PIL.new("RGB", (12, 8), (9, 9, 9)).save(pic)
    ok, _ = I.transcode_image_to(str(pic), str(tmp_path / "out.fake"), info)
    assert ok and codec.saved == [((6, 4), "RGBA", slots[0].abs_path)]


# ------------------------------------------------------- Dutch Pinball
def _cdmd(path, canvas, rect, color, nframes=1):
    from pinball_decryptor.plugins.dp import cdmd
    x, y, w, h = rect
    a, r, g, b = color
    with open(path, "wb") as f:
        f.write(cdmd.CDMD_MAGIC + struct.pack("<3I", nframes, *canvas))
        for _ in range(nframes):
            f.write(struct.pack("<4I", x, y, w, h) + bytes((a, r, g, b)) * (w * h))


def test_cdmd_still_reads_and_writes_in_place(tmp_path):
    from pinball_decryptor.core.image import codec_for
    _mfr("dp")
    codec = codec_for("x.cdmd")
    ref = tmp_path / "ref.cdmd"
    _cdmd(ref, (40, 30), (3, 5, 10, 6), (255, 10, 20, 30))
    assert codec.is_slot(str(ref))
    im = codec.open(str(ref))
    assert im.size == (10, 6) and im.getpixel((0, 0)) == (10, 20, 30, 255)
    out = tmp_path / "out.cdmd"
    codec.save(PIL.new("RGBA", (10, 6), (200, 100, 50, 128)), str(out), str(ref))
    data = out.read_bytes()
    assert data[:32] == ref.read_bytes()[:32]       # same canvas and place
    assert data[32:36] == bytes((128, 200, 100, 50))  # ARGB
    assert len(data) == 32 + 10 * 6 * 4


def test_cdmd_clips_and_fonts_are_not_pictures(tmp_path):
    from pinball_decryptor.core.image import codec_for
    _mfr("dp")
    codec = codec_for("x.cdmd")
    clip = tmp_path / "clip.cdmd"
    _cdmd(clip, (8, 8), (0, 0, 8, 8), (255, 1, 1, 1), nframes=3)
    font = tmp_path / "font.cdmd"
    font.write_bytes(b"\x01\x02\x15\x20" + struct.pack("<3I", 1, 220, 220)
                     + struct.pack("<4I", *([0xFFFFFF00] * 4)) + b"\0" * 64)
    assert not codec.is_slot(str(clip))
    assert not codec.is_slot(str(font))


def test_dp_lists_the_card_not_the_decoded_videos(tmp_path):
    m = _mfr("dp")
    for d in ("1.15/assets", "_DECODED VIDEOS"):
        (tmp_path / d).mkdir(parents=True)
    roots = m.image_slot_dirs(str(tmp_path))
    assert [os.path.basename(r) for r in roots] == ["1.15"]
    assert ".cdmd" in m.image_slot_exts(str(tmp_path))
    empty = tmp_path / "empty"
    empty.mkdir()
    assert all(not os.path.isdir(r) for r in m.image_slot_dirs(str(empty)))


def test_tbl_write_never_packs_the_app_folders(tmp_path):
    from pinball_decryptor.plugins.dp.pipeline import TblWritePipeline
    for rel in ("1.15/a.cdmd", "1.15/new.png", ".orig/1.15/a.cdmd",
                "build/x.zip", "_DECODED VIDEOS/a.png"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    me = SimpleNamespace(assets_dir=str(tmp_path))
    extras = TblWritePipeline._find_extra_files(me, {"1.15/a.cdmd"})
    assert [r for r, _ in extras] == ["1.15/new.png"]


# ----------------------------------------------------------------- CGC
def test_cgc_lists_the_card_and_display_art_only(tmp_path):
    m = _mfr("cgc")
    for d in ("cgc", "display_art", "dmd", "dcs_audio", "videos", ".orig", "build"):
        (tmp_path / d).mkdir()
    names = sorted(os.path.basename(r) for r in m.image_slot_dirs(str(tmp_path)))
    assert names == ["cgc", "display_art"]


# -------------------------------------------------- Spooky Godot (PCK)
def _pck_binary(path, files):
    import hashlib
    from pinball_decryptor.plugins.spooky import godot as G
    elf = b"\x7fELF" + b"x" * 60

    def ent(p, off, size, md5):
        pb = p.encode()
        return (struct.pack("<I", len(pb)) + pb + b"\0" * ((4 - len(pb) % 4) % 4)
                + struct.pack("<QQ", off, size) + md5 + struct.pack("<I", 0))
    hdr = (G.PCK_MAGIC + struct.pack("<IIIIIQ", 2, 4, 1, 3, 0, 0) + b"\0" * 64
           + struct.pack("<I", len(files)))
    tsize = sum(len(ent(p, 0, 0, b"\0" * 16)) for p, _ in files)
    off, blob, table = len(hdr) + tsize, b"", b""
    for p, d in files:
        table += ent(p, off + len(blob), len(d), hashlib.md5(d).digest())
        blob += d
    pck = hdr + table + blob
    with open(path, "wb") as f:
        f.write(elf + pck + struct.pack("<Q", len(pck)) + G.PCK_MAGIC)


def _pck_read(path):
    from pinball_decryptor.plugins.spooky import godot as G
    with open(path, "rb") as f:
        hdr = G._parse_pck_header(f, G._find_pck_offset(f))
        out = {}
        for e in G._parse_file_table(f, hdr):
            f.seek(e["offset"])
            out[e["path"]] = f.read(e["size"])
    return out


def test_pck_patch_swaps_one_file_and_keeps_the_rest(tmp_path):
    from pinball_decryptor.plugins.spooky import godot as G
    b = tmp_path / "main.x86_64"
    _pck_binary(b, [("res://a.ctex", b"A" * 20), ("res://d/b.ctex", b"BBB")])
    G.patch_pck_files(str(b), {"res://a.ctex": b"NEW" * 7})
    assert _pck_read(b) == {"res://a.ctex": b"NEW" * 7, "res://d/b.ctex": b"BBB"}
    with pytest.raises(ValueError):
        G.patch_pck_files(str(b), {"res://nope.ctex": b"x"})


def test_looney_picture_goes_back_into_the_pck(tmp_path):
    from pinball_decryptor.core import staged_originals
    from pinball_decryptor.plugins.spooky import godot as G
    old = _gst2(8, 8, 0, data_format=2)
    raw = tmp_path / "_pck_contents" / ".godot" / "imported"
    raw.mkdir(parents=True)
    (raw / "logo.png-abc.ctex").write_bytes(old)
    game = tmp_path / "game"
    game.mkdir()
    b = game / "main.x86_64"
    _pck_binary(b, [("res://.godot/imported/logo.png-abc.ctex", old)])
    tex = tmp_path / "_extracted_assets" / "textures"
    tex.mkdir(parents=True)
    _pic(tex / "logo.png-abc.png", (8, 8), (0, 255, 0, 255))
    assert G.texture_sources(str(tmp_path)) == {
        "logo.png-abc": ".godot/imported/logo.png-abc.ctex"}
    assert G.apply_pck_texture_edits(str(tmp_path), str(b),
                                     ["logo.png-abc.png"]) == 1
    new = _pck_read(b)["res://.godot/imported/logo.png-abc.ctex"]
    assert new != old and new.startswith(b"GST2")
    assert staged_originals.snapshot_path(str(tmp_path), "game/main.x86_64")
    # nothing edited any more: the binary goes back to the game's own
    G.apply_pck_texture_edits(str(tmp_path), str(b), [])
    assert _pck_read(b)["res://.godot/imported/logo.png-abc.ctex"] == old


# ----------------------------------------------------- American Pinball
def test_ap_package_leaves_out_the_apps_own_files(tmp_path):
    import zipfile
    from pinball_decryptor.plugins.ap.formats import create_zip
    src = tmp_path / "proj"
    (src / "assets" / "dmd").mkdir(parents=True)
    (src / "assets" / "dmd" / "ACK.png").write_bytes(b"new")
    (src / ".orig" / "assets" / "dmd").mkdir(parents=True)
    (src / ".orig" / "assets" / "dmd" / "ACK.png").write_bytes(b"old")
    (src / ".hashcache.json").write_text("{}")
    (src / ".checksums.md5").write_text("")
    (src / "build").mkdir()
    (src / "build" / "out.pkg").write_bytes(b"x")
    # a folder called build deeper down is the game's own
    (src / "assets" / "build").mkdir()
    (src / "assets" / "build" / "b.png").write_bytes(b"b")
    out = tmp_path / "out.zip"
    create_zip(str(src), str(out))
    with zipfile.ZipFile(out) as zf:
        assert sorted(zf.namelist()) == ["assets/build/b.png",
                                         "assets/dmd/ACK.png"]
        assert zf.read("assets/dmd/ACK.png") == b"new"


@pytest.mark.parametrize("key", ["williams"])
def test_rom_drawn_makers_have_no_images_tab(key):
    assert not _mfr(key).capabilities.replace_image


def test_cgc_decoded_pictures_are_not_strays(tmp_path, monkeypatch):
    # display_art/ is decoded from cgc.so and kept out of the baseline, so the
    # Images tab called all 2044 Cactus Canyon pictures "changed" and "not
    # part of this extract".  Only a replacement's .orig/ copy marks one.
    import threading
    from pinball_decryptor.core import checksums, staged_originals
    from tests.test_gui_batch34 import _ImageScan, _Loop, _Slot, _SyncThread
    monkeypatch.setattr(threading, "Thread", _SyncThread)
    monkeypatch.setattr(checksums, "HASH_THREADS", 1)
    out = tmp_path / "cc"
    (out / "ccdata").mkdir(parents=True)
    (out / "ccdata" / "logo.bmp").write_bytes(b"stock logo")
    checksums.generate_checksums(str(out))
    art = out / "display_art"
    art.mkdir()
    for n in ("0000_a.png", "0001_b.png"):
        (art / n).write_bytes(b"decoded " + n.encode())
    staged = art / "0001_b.png"
    orig = out / staged_originals.ORIG_DIR / "display_art"
    orig.mkdir(parents=True)
    (orig / "0001_b.png").write_bytes(staged.read_bytes())
    staged.write_bytes(b"my picture")
    loop, logs = _Loop(), []
    tab = _ImageScan(str(out), loop, logs, [], slots=[
        _Slot("ccdata/logo.bmp"), _Slot("display_art/0000_a.png"),
        _Slot("display_art/0001_b.png")])
    registry.load_plugins()
    tab.mfr = registry.get_manufacturer("cgc")
    tab._start_change_scan()
    loop.drain()
    assert tab._changed_on_disk == {"display_art/0001_b.png"}
    assert tab._foreign_rels == set()
    assert not [t for lvl, t in logs if lvl == "warning"]
