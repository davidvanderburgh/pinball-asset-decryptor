"""PAD-2090: the Godot game of a Spike 3 card (Pokemon) as a project the Godot
editor opens - Extract recovers it with GDRE Tools, Write turns the changed
scripts, scenes, pictures and files back into pack entries.  Also the ETC2
textures Pokemon 0.88 switched to, which the PAD-1621 picture extract left out.

Synthetic packs and a stand-in for GDRE Tools only: no Stern files.
"""
import hashlib
import io
import json
import os
import struct
import sys

import pytest

PIL = pytest.importorskip("PIL")
np = pytest.importorskip("numpy")
from PIL import Image  # noqa: E402

from pinball_decryptor.plugins.stern import etc2  # noqa: E402
from pinball_decryptor.plugins.stern import godot_pck as G  # noqa: E402
from pinball_decryptor.plugins.stern import spike3_godot as SG  # noqa: E402
from pinball_decryptor.plugins.stern import spike3_godot_project as GP  # noqa: E402


def _pack(files):
    """A format-2 pack of ``[(path, bytes)]``, laid out as Godot 4.4 does."""
    raws = [G.raw_path(p) for p, _d in files]
    hdr = b"GDPC" + struct.pack("<5I", 2, 4, 4, 1, 0)
    base = len(hdr) + 8 + 64 + 4 + sum(4 + len(r) + 36 for r in raws)
    base += (-base) % 16
    body, offs = bytearray(), []
    for _p, d in files:
        offs.append(len(body))
        body += d + b"\0" * ((-len(d)) % 16)
    dirb = struct.pack("<I", len(files))
    for (p, d), raw, off in zip(files, raws, offs):
        dirb += struct.pack("<I", len(raw)) + raw + struct.pack("<QQ", off, len(d))
        dirb += hashlib.md5(d).digest() + struct.pack("<I", 0)
    head = hdr + struct.pack("<Q", base) + b"\0" * 64 + dirb
    return head + b"\0" * (base - len(head)) + bytes(body)


def _reader(data):
    return lambda off, n: data[off:off + n]


def _entry(data, path):
    p = G.parse(_reader(data))
    e = p.by_path[path]
    return data[e.offset:e.offset + e.size]


# --------------------------------------------------------------------------
# ETC2
# --------------------------------------------------------------------------

#: ETC1 individual mode: red 0xF/0xF, green and blue 0, table 0, every pixel
#: index 0 (+2): every pixel (255, 2, 2)
_RED_BLOCK = bytes([0xFF, 0x00, 0x00, 0x00, 0, 0, 0, 0])


def test_etc2_decodes_a_known_block():
    px = etc2.decode(_RED_BLOCK, 30, 4, 4)
    assert px.shape == (4, 4, 3)
    assert (px.reshape(-1, 3) == (255, 2, 2)).all()
    # RGBA8: an EAC alpha block of base 200, multiplier 0 (all 200) before it
    alpha = bytes([200, 0x0F, 0, 0, 0, 0, 0, 0])
    px = etc2.decode(alpha + _RED_BLOCK, 31, 3, 2)   # cropped to 3x2
    assert px.shape == (2, 3, 4)
    assert (px.reshape(-1, 4) == (255, 2, 2, 200)).all()
    assert etc2.level_size(31, 5, 5) == 4 * 16 and etc2.level_size(30, 4, 4) == 8


def test_etc2_matches_texture2ddecoder_on_every_mode():
    """Random blocks hit the individual, differential, T, H and planar modes
    and every EAC table; the result is pixel for pixel texture2ddecoder's."""
    t2d = pytest.importorskip("texture2ddecoder")
    rng = np.random.default_rng(2090)
    w, h = 64, 32
    for fmt, fn, n, ch in ((30, t2d.decode_etc2, 8, 3),
                           (31, t2d.decode_etc2a8, 16, 4)):
        data = rng.integers(0, 256, (w // 4) * (h // 4) * n, dtype=np.uint8).tobytes()
        ours = etc2.decode(data, fmt, w, h)
        bgra = np.frombuffer(fn(data, w, h), np.uint8).reshape(h, w, 4)
        theirs = bgra[..., [2, 1, 0, 3]][..., :ch]
        assert (ours == theirs).all()


def _etc2_ctex(fmt, w, h, draw=None, mips=0):
    """A 0.88-style texture: data format 0 (raw image), ETC2, padded size."""
    dw, dh = draw or (w, h)
    out = bytearray(b"GST2" + struct.pack("<5I", 1, dw, dh, 0x0D800000,
                                          0xFFFFFFFF) + b"\0" * 12)
    out += struct.pack("<IHHII", G.DF_IMAGE, w, h, mips, fmt)
    lw, lh = w, h
    for _ in range(mips + 1):
        nb = ((lw + 3) // 4) * ((lh + 3) // 4)
        blk = (b"\xc8\x0f" + b"\0" * 6 if fmt == 31 else b"") + _RED_BLOCK
        out += blk * nb
        lw, lh = max(1, lw >> 1), max(1, lh >> 1)
    return bytes(out)


def test_an_etc2_texture_is_a_picture_and_goes_back_as_webp():
    orig = _etc2_ctex(31, 8, 8, draw=(6, 5), mips=2)
    tex = G.Texture(orig)
    assert tex.is_etc2 and tex.picture_ok() and tex.picture_size() == (6, 5)
    im = G.decode_texture(orig)
    assert im.size == (6, 5) and im.mode == "RGBA"
    assert im.getpixel((0, 0)) == (255, 2, 2, 200)
    edited = Image.new("RGBA", (6, 5), (1, 2, 3, 4))
    new = G.encode_texture(edited, orig)
    t2 = G.Texture(new)
    assert not t2.is_etc2 and t2.data_format == G.DF_WEBP
    assert (t2.width, t2.height, t2.mipmaps, t2.image_format) == (6, 5, 2, 5)
    assert new[:36] == orig[:36]
    assert G.decode_texture(new).tobytes() == edited.tobytes()
    # RGB8 stays RGB
    rgb = _etc2_ctex(30, 4, 4)
    assert G.decode_texture(rgb).mode == "RGB"
    assert G.Texture(G.encode_texture(Image.new("RGB", (4, 4)), rgb)).image_format == 4


def test_a_new_texture_decodes_to_its_picture():
    im = Image.new("RGBA", (7, 3), (9, 8, 7, 6))
    data = G.new_texture(im)
    assert G.Texture(data).picture_size() == (7, 3)
    assert G.decode_texture(data).tobytes() == im.tobytes()
    assert G.Texture(G.new_texture(im.convert("RGB"))).image_format == 4


def test_a_rebuilt_pack_takes_new_files_after_the_old():
    files = [("a.txt", b"A" * 5), ("b.bin", b"B" * 40)]
    data = _pack(files)
    pack = G.parse(_reader(data))
    out = io.BytesIO()
    G.rewrite(pack, _reader(data), out, {"a.txt": b"AA"},
              adds={"z/new.txt": b"NEW", "c.gdc": b"GDSC"})
    b = out.getvalue()
    p2 = G.parse(_reader(b))
    assert [e.path for e in p2.entries] == ["a.txt", "b.bin", "c.gdc", "z/new.txt"]
    for e in p2.entries:
        assert hashlib.md5(b[e.offset:e.offset + e.size]).digest() == e.md5
    assert _entry(b, "z/new.txt") == b"NEW" and _entry(b, "a.txt") == b"AA"
    with pytest.raises(G.PckError):
        G.rewrite(pack, _reader(data), io.BytesIO(), {}, adds={"b.bin": b""})


# --------------------------------------------------------------------------
# scene repair, class cache, script check output
# --------------------------------------------------------------------------

PRISTINE = """[gd_scene load_steps=3 format=3 uid="uid://c2k"]

[ext_resource type="Script" path="res://x.gd" id="1"]

[sub_resource type="VideoStreamSpi" id="VideoStreamSpi_b1meo"]

[node name="root" type="Control"]

[node name="bkgnd" type="VideoPlayerSpi" parent="."]
layout_mode = 0
stream = SubResource("VideoStreamSpi_b1meo")
loop = true

[node name="label" type="Label" parent="."]
text = "Ready to"
"""

#: what the stock editor saves after the label is changed
EDITED = """[gd_scene load_steps=2 format=3 uid="uid://c2k"]

[ext_resource type="Script" path="res://x.gd" id="1_abc"]

[node name="root" type="Control"]

[node name="bkgnd" type="VideoPlayerSpi" parent="."]
_import_path = NodePath("")
unique_name_in_owner = false
process_mode = 0
editor_description = ""
layout_mode = 0
loop = true
script = null

[node name="label" type="Label" parent="."]
text = "PAD 2090"
"""


def test_a_scene_the_editor_saved_gets_its_stern_parts_back():
    text, fixes = GP.repair_scene(EDITED, PRISTINE)
    assert fixes == ["1 clip resource(s)", "1 clip propert(ies)"]
    assert '[sub_resource type="VideoStreamSpi" id="VideoStreamSpi_b1meo"]' in text
    assert text.index("VideoStreamSpi_b1meo") < text.index('[node name="root"')
    node = text.split('[node name="bkgnd"')[1].split("[node")[0]
    assert 'stream = SubResource("VideoStreamSpi_b1meo")' in node
    for junk in ("_import_path", "unique_name_in_owner", "process_mode",
                 "editor_description", "script = null"):
        assert junk not in node
    assert "layout_mode = 0" in node and 'text = "PAD 2090"' in text
    # a scene the editor left alone stays as it is
    assert GP.repair_scene(PRISTINE, PRISTINE) == (PRISTINE, [])
    # a Stern node the editor turned into a stock one gets its type back
    swapped = EDITED.replace('type="VideoPlayerSpi"', 'type="VideoStreamPlayer"')
    text, fixes = GP.repair_scene(swapped, PRISTINE)
    assert 'name="bkgnd" type="VideoPlayerSpi"' in text and "1 Stern-only type(s)" in fixes


CACHE = """list=[{
"base": &"Node",
"class": &"ICIconMaker",
"icon": "",
"is_abstract": false,
"is_tool": false,
"language": &"GDScript",
"path": "res://scripts/make_ic_icons.gd"
}, {
"base": &"Node",
"class": &"SpikeSoundIds",
"icon": "",
"is_abstract": false,
"is_tool": false,
"language": &"GDScript",
"path": "res://scripts/spike_game_sound_ids.gd"
}]
"""


def test_the_class_cache_takes_a_new_class_and_a_moved_one():
    text = GP.class_cache_set(CACHE, "PadProof", "RefCounted", "res://p.gd")
    blocks = GP._class_blocks(text)
    assert len(blocks) == 3 and '"class": &"PadProof"' in blocks[-1]
    text = GP.class_cache_set(text, "SpikeSoundIds", "Node", "res://moved.gd")
    blocks = GP._class_blocks(text)
    assert len(blocks) == 3
    assert sum('"path": "res://moved.gd"' in b for b in blocks) == 1
    assert GP._class_blocks("list=[]\n") == []


def test_script_check_refuses_typos_not_the_rest_of_the_game():
    out = ("PADCHECK-BEGIN /w/bad.gd\n"
           "SCRIPT ERROR: Parse Error: Expected parameter name.\n"
           "   at: GDScript::reload (/w/bad.gd:2)\n"
           "PADCHECK-END 43\n"
           "PADCHECK-BEGIN /w/uses_game.gd\n"
           'SCRIPT ERROR: Parse Error: Identifier "Globals" not declared in the current scope.\n'
           'SCRIPT ERROR: Parse Error: Preload file "res://a.png" does not exist.\n'
           "PADCHECK-END 43\n"
           "PADCHECK-BEGIN /w/good.gd\nPADCHECK-END 0\n")
    assert GP.script_errors(out) == {"/w/bad.gd": ["Expected parameter name."]}


@pytest.mark.parametrize("rel, skip", [
    ("scripts/a.gd", False), ("project.godot", False), ("gfx/a.png", False),
    (".godot/imported/a.ctex", True), (".pad/pack.json", True),
    ("addons/pad_editor_standins/video_player_spi.gd", True),
    ("scripts/a.gd.uid", True), ("gfx/a.png.import", True),
    ("scripts/a.gd.remap", True), ("gdre_export.log", True),
    ("export_presets.cfg", True)])
def test_what_a_write_never_takes(rel, skip):
    assert GP.skipped(rel) is skip


# --------------------------------------------------------------------------
# Extract
# --------------------------------------------------------------------------

class _FakeGdre:
    """PAD-Runtime with GDRE Tools: ``--recover`` lays out a small project,
    the rest records the command."""

    def __init__(self):
        self.cmds = []

    def to_exec_path(self, p):
        return p

    def run(self, cmd, timeout=120):
        self.cmds.append(cmd)
        if cmd.startswith("test -x"):
            return "yes\n"
        if "--recover=" in cmd:
            out = cmd.split("--output=")[1].split()[0].strip("'")
            for rel, text in (("project.godot", 'config/name="x"\n'),
                              ("scenes/a.tscn", PRISTINE),
                              ("scripts/x.gd", "extends Node\n"),
                              ("gdre_export.log", "log"),
                              (".godot/global_script_class_cache.cfg", CACHE)):
                p = os.path.join(out, *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", newline="\n") as f:
                    f.write(text)
            return "Successfully converted:                 3\nFailed conversions:                     0\n"
        return ""


def test_extract_makes_a_project_the_editor_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(GP, "gdre_missing", lambda ex, log=None: None)
    data = _pack([("project.binary", b"cfg"), ("x.gdc", b"GDSC")])
    ex = _FakeGdre()
    logs = []
    n = GP.extract_projects([("/pokemon_pro/assets/godot/main.pck", _reader(data))],
                            str(tmp_path), log=lambda m, *a: logs.append(m),
                            executor=ex)
    assert n == 1
    proj = tmp_path / "godot_project"
    assert json.loads((proj / ".pad" / "pack.json").read_text()) == {
        "pack": "/pokemon_pro/assets/godot/main.pck", "engine": "4.4.1"}
    assert (proj / ".pad" / "original" / "scenes" / "a.tscn").read_text() == PRISTINE
    assert (proj / ".pad" / "gdre_export.log").exists()
    assert not (proj / "gdre_export.log").exists()
    assert not (tmp_path / ".pad_godot_tmp").exists()
    for name in ("video_player_spi.gd", "video_stream_spi.gd", "mp4_loader.gd"):
        assert (proj / "addons" / "pad_editor_standins" / name).exists()
    cache = (proj / ".godot" / "global_script_class_cache.cfg").read_text()
    classes = [b for b in GP._class_blocks(cache)]
    assert len(classes) == 5 and any('&"VideoPlayerSpi"' in b for b in classes)
    assert "Open it with Godot 4.4.1" in logs[-1]
    assert GP.find_projects(str(tmp_path)) == [
        (str(proj), "/pokemon_pro/assets/godot/main.pck", "4.4.1")]


def test_extract_says_why_without_gdre(tmp_path, monkeypatch):
    monkeypatch.setattr(GP, "gdre_missing", lambda ex, log=None: "no GDRE here")
    logs = []
    assert GP.extract_projects([("/a/main.pck", _reader(b""))], str(tmp_path),
                               log=lambda m, lvl="info": logs.append((lvl, m)),
                               executor=object()) == 0
    assert logs == [("warning", "Godot project left out: no GDRE here.")]


def test_the_extract_tab_offers_the_godot_project():
    from pinball_decryptor.plugins.stern import spike3_extract
    from pinball_decryptor.webui.extract_helpers import EXTRACT_CATEGORY_TIPS
    assert ("godot", "Godot project") in spike3_extract.CATEGORIES
    assert EXTRACT_CATEGORY_TIPS["godot"].startswith("Saves the game's screens")
    assert spike3_extract.summary({"godot": 1}, "P") == "Extracted 1 Godot project to P"
    assert spike3_extract.summary({"images": 3, "godot": 1}, "P") == \
        "Extracted 3 image file(s) and 1 Godot project to P"


# --------------------------------------------------------------------------
# Write
# --------------------------------------------------------------------------

CTEX = ".godot/imported/a.png-0123.etc2.ctex"
FONT = ".godot/imported/f.ttf-01.fontdata"


def _game():
    return [
        ("project.binary", b"PROJ"),
        ("scripts/x.gd.remap", b'[remap]\n\npath="res://scripts/x.gdc"\n'),
        ("scripts/x.gdc", b"GDSC-old"),
        ("scenes/a.tscn.remap",
         b'[remap]\n\npath="res://.godot/exported/1332/export-aa-a.scn"\n'),
        (".godot/exported/1332/export-aa-a.scn", b"RSRC-old"),
        ("gfx/a.png.import",
         ('[remap]\n\nimporter="texture"\ntype="CompressedTexture2D"\n'
          'path.etc2="res://%s"\n' % CTEX).encode()),
        (CTEX, _etc2_ctex(31, 4, 4)),
        ("fonts/f.ttf.import",
         ('[remap]\n\nimporter="font_data_dynamic"\ntype="FontFile"\n'
          'path="res://%s"\n' % FONT).encode()),
        (FONT, b"FONT"),
        ("data/d.txt", b"old data"),
        (".godot/global_script_class_cache.cfg", CACHE.encode()),
    ]


class _NodeReader:
    def __init__(self, data):
        self.data = data

    def read_range(self, node, off, n):
        return self.data[off:off + n]


def _project(tmp_path):
    """An extracted project of :func:`_game`'s pack, with its baseline."""
    from pinball_decryptor.core.checksums import generate_checksums
    proj = tmp_path / "proj" / "godot_project"
    for rel, text in (("project.godot", "x"), ("scripts/x.gd", "extends Node\n"),
                      ("scenes/a.tscn", PRISTINE), ("data/d.txt", "old data"),
                      ("fonts/f.ttf", "ttf"), ("scripts/x.gd.uid", "uid://x")):
        p = proj.joinpath(*rel.split("/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, newline="\n")
    Image.new("RGBA", (4, 4), (255, 2, 2, 200)).save(proj / "gfx" / "a.png") \
        if (proj / "gfx").mkdir() is None else None
    GP.finish_project(str(proj), "/pokemon_pro/assets/godot/main.pck",
                      G.parse(_reader(_pack(_game()))))
    generate_checksums(str(tmp_path / "proj"))
    return proj


def _fake_gdre(monkeypatch, calls):
    monkeypatch.setattr(GP, "_executor", lambda: object())
    monkeypatch.setattr(GP, "gdre_missing", lambda ex, log=None: None)
    monkeypatch.setattr(GP, "check_scripts",
                        lambda ex, scripts, stage, log=None: calls.append(
                            ("check", [r for r, _p in scripts])))

    def compile_script(ex, path, stage, engine):
        calls.append(("compile", os.path.basename(path), engine))
        return b"GDSC:" + open(path, "rb").read()

    def txt_to_bin(ex, path, stage, want):
        calls.append(("bin", os.path.basename(path), want))
        return b"BIN:" + open(path, "rb").read()
    def build_font(ex, path, stage, original):
        calls.append(("font", os.path.basename(path), original))
        return b"FD:" + open(path, "rb").read()
    monkeypatch.setattr(GP, "compile_script", compile_script)
    monkeypatch.setattr(GP, "_txt_to_bin", txt_to_bin)
    monkeypatch.setattr(GP, "build_font", build_font)


def test_write_turns_project_changes_into_pack_entries(tmp_path, monkeypatch):
    from pinball_decryptor.core.checksums import read_checksums
    from pinball_decryptor.plugins.stern import spike3_extract
    data = _pack(_game())
    card = "/pokemon_pro/assets/godot/main.pck"
    monkeypatch.setattr(spike3_extract, "_node_at",
                        lambda r, p: {} if p == card else None)
    calls = []
    _fake_gdre(monkeypatch, calls)
    proj = _project(tmp_path)
    assets = str(tmp_path / "proj")
    baseline = read_checksums(assets)
    reader = _NodeReader(data)
    # nothing changed: nothing to write (the stand-ins and .pad never count)
    assert SG.plan_write(assets, reader, baseline, str(tmp_path / "w0"), print) is None

    (proj / "scripts" / "x.gd").write_text("extends Node\nconst A := 1\n", newline="\n")
    (proj / "scripts" / "new.gd").write_text(
        "class_name PadProof\nextends RefCounted\n", newline="\n")
    (proj / "scenes" / "a.tscn").write_text(EDITED, newline="\n")
    (proj / "scenes" / "b.tscn").write_text("[gd_scene format=3]\n", newline="\n")
    Image.new("RGBA", (4, 4), (0, 0, 255, 255)).save(proj / "gfx" / "a.png")
    Image.new("RGB", (5, 3), (0, 255, 0)).save(proj / "gfx" / "new.png")
    (proj / "data" / "d.txt").write_text("new data", newline="\n")
    (proj / "data" / "e.txt").write_text("added", newline="\n")
    (proj / "project.godot").write_text("y", newline="\n")
    (proj / "fonts" / "f.ttf").write_text("other ttf", newline="\n")
    (proj / "fonts" / "g.otf").write_text("new otf", newline="\n")
    (proj / "addons" / "pad_editor_standins" / "mp4_loader.gd").write_text("x")
    logs = []
    plan = SG.plan_write(assets, reader, baseline, str(tmp_path / "w"),
                         lambda m, lvl="info": logs.append((lvl, m)))
    [(rel, staged)] = plan.jobs
    assert rel == card.lstrip("/")
    assert plan.n_project == 11
    b = open(staged, "rb").read()
    e = lambda p: _entry(b, p)                       # noqa: E731
    assert ("check", ["scripts/new.gd", "scripts/x.gd"]) in calls
    assert e("scripts/x.gdc") == b"GDSC:extends Node\nconst A := 1\n"
    assert e("scripts/new.gdc").startswith(b"GDSC:class_name PadProof")
    assert e("scripts/new.gd.remap") == b'[remap]\n\npath="res://scripts/new.gdc"\n'
    cache = e(".godot/global_script_class_cache.cfg").decode()
    assert '"class": &"PadProof"' in cache and "VideoPlayerSpi" not in cache
    scn = e(".godot/exported/1332/export-aa-a.scn").decode()
    assert scn.startswith("BIN:") and "VideoStreamSpi_b1meo" in scn and "PAD 2090" in scn
    remap = e("scenes/b.tscn.remap").decode()
    target = remap.split('res://')[1].split('"')[0]
    assert target.startswith(".godot/exported/1332/export-") and target.endswith("-b.scn")
    assert e(target) == b"BIN:[gd_scene format=3]\n"
    assert G.decode_texture(e(CTEX)).getpixel((0, 0)) == (0, 0, 255, 255)
    imp = e("gfx/new.png.import").decode()
    ctex = imp.split('path="res://')[1].split('"')[0]
    assert G.decode_texture(e(ctex)).size == (5, 3)
    assert e("data/d.txt") == b"new data" and e("data/e.txt") == b"added"
    assert e("project.binary") == b"BIN:y"
    # a changed font is rebuilt from the card's own (keeping its settings);
    # a new one gets its own import
    assert e(FONT) == b"FD:other ttf"
    assert ("font", "f.ttf", b"FONT") in calls
    assert ("font", "g.otf", None) in calls
    imp = e("fonts/g.otf.import").decode()
    assert 'importer="font_data_dynamic"' in imp and 'type="FontFile"' in imp
    fd = imp.split('path="res://')[1].split('"')[0]
    assert fd.startswith(".godot/imported/g.otf-") and fd.endswith(".fontdata")
    assert e(fd) == b"FD:new otf"
    assert not any(lvl == "warning" for lvl, _m in logs)
    assert any("put back 1 clip resource(s)" in m for _l, m in logs)
    assert not any("pad_editor_standins" in p.path
                   for p in G.parse(_reader(b)).entries)


def test_a_picture_changed_in_both_places_takes_the_newer(tmp_path, monkeypatch):
    from pinball_decryptor.core.checksums import generate_checksums, read_checksums
    from pinball_decryptor.plugins.stern import spike3_extract
    data = _pack(_game())
    card = "/pokemon_pro/assets/godot/main.pck"
    monkeypatch.setattr(spike3_extract, "_node_at",
                        lambda r, p: {} if p == card else None)
    _fake_gdre(monkeypatch, [])
    proj = _project(tmp_path)
    assets = str(tmp_path / "proj")
    SG.extract_packs([(card, _reader(data))], assets, want_video=False)
    generate_checksums(assets)
    baseline = read_checksums(assets)
    [(rel, _pk, _en)] = SG.read_manifest(assets, SG.IMAGE_DIR)
    old = os.path.join(assets, "images", *rel.split("/"))
    Image.new("RGBA", (4, 4), (9, 9, 9, 255)).save(old)
    Image.new("RGBA", (4, 4), (7, 7, 7, 255)).save(proj / "gfx" / "a.png")
    os.utime(old, (1e9, 1e9))                        # the project's is newer
    logs = []
    plan = SG.plan_write(assets, _NodeReader(data), baseline, str(tmp_path / "w"),
                         lambda m, lvl="info": logs.append((lvl, m)))
    b = open(plan.jobs[0][1], "rb").read()
    assert G.decode_texture(_entry(b, CTEX)).getpixel((0, 0)) == (7, 7, 7, 255)
    assert any(lvl == "warning" and "the newer one (godot_project/gfx/a.png)" in m
               for lvl, m in logs)


# ---- GDRE Tools on a Mac (PAD-2090) ----------------------------------------

def _mac_zip(binary=b"\xcf\xfa\xed\xfeMACHO"):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo("Godot RE Tools.app/Contents/MacOS/Godot RE Tools")
        info.external_attr = (0o100755 << 16)
        z.writestr(info, binary)
        z.writestr("Godot RE Tools.app/Contents/Info.plist", b"<plist/>")
    return buf.getvalue()


def _fake_download(monkeypatch, blob):
    import hashlib
    from pinball_decryptor.core import gdre_mac
    monkeypatch.setattr(gdre_mac, "SHA256", hashlib.sha256(blob).hexdigest())
    got = []

    def download(url, dest):
        got.append(url)
        with open(dest, "wb") as f:
            f.write(blob)
    monkeypatch.setattr(gdre_mac, "_download", download)
    monkeypatch.setattr(gdre_mac.subprocess, "run", lambda *a, **k: None)
    return got


@pytest.mark.skipif(sys.platform == "win32", reason="file modes")
def test_the_mac_fetches_gdre_once_and_keeps_it_runnable(tmp_path, monkeypatch):
    from pinball_decryptor.core import gdre_mac
    got = _fake_download(monkeypatch, _mac_zip())
    logs = []
    where = str(tmp_path / "gdre")
    exe = gdre_mac.ensure(lambda m, lvl="info": logs.append(m), where=where)
    assert exe == gdre_mac.binary(where) and os.access(exe, os.X_OK)
    assert gdre_mac.installed(where)
    assert "71 MB" in logs[0] and "ready" in logs[-1]
    assert gdre_mac.ensure(None, where=where) == exe and len(got) == 1


def test_the_mac_gdre_download_must_match_its_checksum(tmp_path, monkeypatch):
    from pinball_decryptor.core import gdre_mac
    _fake_download(monkeypatch, _mac_zip())
    monkeypatch.setattr(gdre_mac, "SHA256", "0" * 64)
    with pytest.raises(gdre_mac.GdreMacError):
        gdre_mac.ensure(None, where=str(tmp_path / "gdre"))
    assert not gdre_mac.installed(str(tmp_path / "gdre"))


def test_the_mac_gdre_zip_cannot_write_outside(tmp_path):
    import io
    import zipfile
    from pinball_decryptor.core import gdre_mac
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil", b"x")
    p = tmp_path / "z.zip"
    p.write_bytes(buf.getvalue())
    with pytest.raises(gdre_mac.GdreMacError):
        gdre_mac._unzip(str(p), str(tmp_path / "out"))
    assert not (tmp_path / "evil").exists()


def test_a_mac_project_uses_the_fetched_gdre(monkeypatch):
    from pinball_decryptor.core import gdre_mac
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(gdre_mac, "ensure", lambda log=None, **k: "/x/gdre")
    assert GP.gdre_missing(object()) is None
    assert "--headless" in GP.gdre_prefix() and "Godot RE Tools" in GP.gdre_prefix()

    def fail(log=None, **k):
        raise gdre_mac.GdreMacError("no network")
    monkeypatch.setattr(gdre_mac, "ensure", fail)
    assert GP.gdre_missing(object()) == "no network"


# --------------------------------------------------------------------------
# Reopened (PokeyCat): pictures the editor can load, Stern scenes that run,
# GDRE Tools fetched on Windows and Linux too
# --------------------------------------------------------------------------

_MACHINE_IMPORT = '''[remap]

importer="texture"
type="CompressedTexture2D"
uid="uid://bv7gvumhutrm7"
path.etc2="res://.godot/imported/a.png-%s.etc2.ctex"
metadata={
"imported_formats": ["s3tc_bptc", "etc2_astc"],
"vram_texture": true
}

[deps]

source_file="res://gfx/a.png"
dest_files=["res://.godot/imported/a.png-%s.etc2.ctex"]

[params]

compress/mode=2
mipmaps/generate=true
'''


def test_machine_picture_imports_are_redone_by_the_editor(tmp_path):
    own = hashlib.md5(b"res://gfx/a.png").hexdigest()
    (tmp_path / "gfx").mkdir()
    (tmp_path / "gfx" / "a.png").write_bytes(b"png")
    (tmp_path / "gfx" / "a.png.import").write_text(_MACHINE_IMPORT % (own, own))
    (tmp_path / "gfx" / "f.ttf.import").write_text(
        '[remap]\n\nimporter="font_data_dynamic"\npath="res://.godot/imported/f.fontdata"\n')
    imp = tmp_path / ".godot" / "imported"
    imp.mkdir(parents=True)
    for n in ("a.png-%s.etc2.ctex" % own, "a.png-%s.md5" % own,
              "a.png-%s.s3tc.ctex" % own, "f.fontdata"):
        (imp / n).write_bytes(b"x")
    assert GP.fresh_texture_imports(str(tmp_path)) == 1
    text = (tmp_path / "gfx" / "a.png.import").read_text()
    assert 'uid="uid://bv7gvumhutrm7"' in text and "compress/mode=2" in text
    assert 'source_file="res://gfx/a.png"' in text
    for gone in ("path", "metadata", "vram_texture", "dest_files", "\n\n\n"):
        assert gone not in text
    assert sorted(os.listdir(imp)) == ["f.fontdata"]
    assert "path=" in (tmp_path / "gfx" / "f.ttf.import").read_text()


_STERN_SCENE = '''[gd_scene load_steps=3 format=3 uid="uid://x"]

[ext_resource type="Script" path="res://own_player.gd" id="1"]

[sub_resource type="VideoStreamSpi" id="VideoStreamSpi_b1"]

[node name="root" type="Control"]

[node name="bg_VideoPlayerSpi" type="VideoPlayerSpi" parent="."]
_import_path = NodePath("")
stream = SubResource("VideoStreamSpi_b1")
script = null

[node name="own" type="VideoPlayerSpi" parent="."]
loop = true
script = ExtResource("1")

[node name="bare" type="VideoPlayerSpi" parent="."]
expand = true
'''


def test_stern_clips_and_players_become_stock_types_and_come_back():
    e = GP.editor_clips(_STERN_SCENE)
    assert "VideoStreamSpi\"" not in e.replace('id="VideoStreamSpi_b1"', "")
    assert 'type="VideoPlayerSpi"' not in e
    assert e.count('path="res://addons/pad_editor_standins/video_stream_spi.gd"') == 1
    assert e.count('path="res://addons/pad_editor_standins/video_player_spi.gd"') == 1
    assert '[sub_resource type="VideoStream" id="VideoStreamSpi_b1"]\n' \
        'script = ExtResource("pad_video_stream_spi")' in e
    assert "script = null" not in e
    assert e.count('script = ExtResource("pad_video_player_spi")') == 2
    assert 'script = ExtResource("1")\nmetadata/_pad_stern_type = "VideoPlayerSpi"' in e
    # ext_resources stay ahead of the sub_resources
    assert e.index("[ext_resource") < e.index("video_player_spi.gd") < e.index("[sub_resource")
    assert GP.card_clips(e) == _STERN_SCENE
    assert GP.editor_clips("[gd_scene]\n\n[node name=\"a\" type=\"Node\"]\n") == \
        "[gd_scene]\n\n[node name=\"a\" type=\"Node\"]\n"


def test_a_scene_the_editor_saved_with_other_ids_comes_back():
    saved = GP.editor_clips(_STERN_SCENE).replace(
        'id="pad_video_player_spi"', 'uid="uid://q" id="3_abcd"').replace(
        'ExtResource("pad_video_player_spi")', 'ExtResource("3_abcd")')
    back = GP.card_clips(saved)
    assert "pad_editor_standins" not in back and "_pad_stern_type" not in back
    assert back.count('type="VideoPlayerSpi"') == 3
    assert '[sub_resource type="VideoStreamSpi" id="VideoStreamSpi_b1"]' in back


def test_extract_gives_the_editor_stock_types(tmp_path, monkeypatch):
    proj = tmp_path / "p"
    (proj / "scenes").mkdir(parents=True)
    (proj / "scenes" / "v.tscn").write_text(_STERN_SCENE, newline="\n")
    GP.finish_project(str(proj), "/x/main.pck", G.parse(_reader(_pack([("project.binary", b"c")]))))
    assert 'type="VideoPlayerSpi"' not in (proj / "scenes" / "v.tscn").read_text()
    assert (proj / ".pad" / "original" / "scenes" / "v.tscn").read_text() == _STERN_SCENE


def _linux_zip():
    buf = io.BytesIO()
    import zipfile
    with zipfile.ZipFile(buf, "w") as z:
        for n in ("gdre_tools.x86_64", "gdre_tools.pck"):
            z.writestr(n, b"bin")
    return buf.getvalue()


def _linux_download(monkeypatch, blob):
    from pinball_decryptor.core import gdre_linux
    monkeypatch.setattr(gdre_linux, "SHA256", hashlib.sha256(blob).hexdigest())
    got = []

    def download(url, dest):
        got.append(url)
        with open(dest, "wb") as f:
            f.write(blob)
    monkeypatch.setattr(gdre_linux.gdre_mac, "_download", download)
    return got


class _NoGdreRunner:
    """A runner whose Linux has no GDRE Tools until something copies them in."""

    def __init__(self, xvfb=False):
        self.cmds, self.xvfb, self.has = [], xvfb, False

    def run(self, cmd, timeout=120):
        self.cmds.append(cmd)
        if cmd.startswith("test -x"):
            return ("yes\n" if self.has else "no\n") + ("xvfb\n" if self.xvfb else "")
        if "mv " in cmd:
            self.has = True
            return "ok\n"
        return ""

    def to_exec_path(self, p):
        return "/mnt/host/" + os.path.basename(p)


def test_wsl_fetches_gdre_into_the_runner_once(tmp_path, monkeypatch):
    got = _linux_download(monkeypatch, _linux_zip())
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(GP, "_gdre_dir", "/elsewhere")
    ex, logs = _NoGdreRunner(), []
    assert GP.gdre_missing(ex, lambda m, *a: logs.append(m)) is None
    assert len(got) == 1 and got[0].endswith("GDRE_tools-v2.6.4-linux.zip")
    copy = [c for c in ex.cmds if "mv " in c][0]
    assert "$" not in copy            # wsl.exe's shell would empty a variable
    assert "/mnt/host/gdre/gdre_tools.x86_64" in copy and "/opt/gdre_tools" in copy
    assert "35 MB" in logs[0]
    assert GP._gdre_dir == "/opt/gdre_tools"
    pre = GP.gdre_prefix()
    assert "xvfb-run" not in pre and "$" not in pre
    assert "/opt/gdre_tools/gdre_tools.x86_64 --headless" in pre
    assert GP.gdre_missing(_NoGdreRunner(xvfb=True)) is None and len(got) == 2
    assert GP.gdre_prefix().count("xvfb-run -a") == 1
    ex2 = _NoGdreRunner()
    ex2.has = True
    assert GP.gdre_missing(ex2) is None and len(got) == 2


def test_gdre_download_must_match_its_checksum(tmp_path, monkeypatch):
    from pinball_decryptor.core import gdre_linux
    _linux_download(monkeypatch, _linux_zip())
    monkeypatch.setattr(gdre_linux, "SHA256", "0" * 64)
    monkeypatch.setattr(sys, "platform", "win32")
    ex = _NoGdreRunner()
    why = GP.gdre_missing(ex)
    assert why and "checksum" in why
    assert not any("mv " in c for c in ex.cmds)


@pytest.mark.skipif(sys.platform == "win32", reason="file modes")
def test_linux_fetches_gdre_into_the_users_folder(tmp_path, monkeypatch):
    from pinball_decryptor.core import gdre_linux
    monkeypatch.setattr(sys, "platform", "linux")          # a Mac takes the Mac download
    got = _linux_download(monkeypatch, _linux_zip())
    monkeypatch.setattr(gdre_linux, "home", lambda: str(tmp_path / "gdre"))
    ex = _NoGdreRunner()
    ex.to_exec_path = lambda p: p
    assert GP.gdre_missing(ex) is None
    assert GP._gdre_dir == str(tmp_path / "gdre")
    assert os.access(str(tmp_path / "gdre" / "gdre_tools.x86_64"), os.X_OK)
    assert gdre_linux.installed(str(tmp_path / "gdre"))
    assert GP.gdre_missing(ex) is None and len(got) == 1
    assert not any("mv " in c for c in ex.cmds)


def test_many_changed_scripts_are_checked_in_batches(tmp_path, monkeypatch):
    """PAD-2402: every script on one command line passed what Windows takes, and the build stopped."""
    seen = []

    class Here:
        def to_exec_path(self, p):
            return p
    monkeypatch.setattr(GP, "_gdre", lambda ex, args, timeout=0, stop=None: (
        seen.append(args), "PADCHECK-BEGIN a\nPADCHECK-END 0")[1])
    GP.check_scripts(Here(), [("s%d.gd" % i, "C:/%s/s%d.gd" % ("x" * 80, i)) for i in range(469)],
                     str(tmp_path))
    assert len(seen) == 5 and max(map(len, seen)) < 32000
    assert sum(a.count("s468.gd") for a in seen) == 1
