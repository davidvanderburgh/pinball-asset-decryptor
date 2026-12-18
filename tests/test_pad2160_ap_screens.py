"""PAD-2160: the Scenes tab's American Pinball page - the loading screen and
text styles in an AP card's asset lists (core/ap_screens.py)."""

import os
import struct
import zipfile

import pytest

from pinball_decryptor.core import ap_screens as A

MAIN = """\
UserInterface:
    splash_screen: 'logo.png'   # the splash
#  splash_screen: 'black.png'
    single_line: True
    progress_bar:
        x_center: 0.5
        y_center: 0.9
        width: 0.90
        height: 0.05
        border:
            - 0
            - 0
            - 255
        fill: [10, 20, 30, 200]

AssetListFiles:
    - config/asset_list_primary.yaml
    - config/missing.yaml
"""

PRIMARY = """\
Fonts:
  FontStyles:
  - key: red
    interior_color: [200,20,20]
    line_width: 4
    line_color: [0,0,0]

  - key: plain
    interior_color:
      - 255
      - 255
      - 255
  HDFonts:
  - key: 'big'
    file: Big.ttf
    size: 40
"""


def _card(tmp_path, sub="game", pinned=False):
    root = tmp_path / "assets"
    game = root / sub if sub else root
    (game / "config").mkdir(parents=True)
    (game / "config" / "asset_list.yaml").write_bytes(MAIN.replace("\n", "\r\n").encode())
    (game / "config" / "asset_list_primary.yaml").write_text(PRIMARY, encoding="utf-8")
    (game / "config" / "version.txt").write_text("1.2.3\n", encoding="utf-8")
    (game / "config.yaml").write_text("dmd_path: ./assets/dmd/\ndmd_dots_w: 800\ndmd_dots_h: 600\n",
                                      encoding="utf-8")
    (game / "assets" / "dmd" / "fonts").mkdir(parents=True)
    pc = root / "procgame"
    pc.mkdir()
    blob = b"\x03\xf3\r\n" + b"VERSION: "
    if pinned:
        blob += b"i" + struct.pack("<i", 666) + b"i" + struct.pack("<i", 1129)
    (pc / "assetmanager.pyc").write_bytes(blob)
    return str(root), str(game)


def test_finds_game_folder_and_reads_loading_screen(tmp_path):
    root, game = _card(tmp_path)
    p = A.ApProject(root)
    assert os.path.samefile(p.game, game)
    assert [p.rel(d.path) for d in p.docs] == ["game/config/asset_list.yaml",
                                               "game/config/asset_list_primary.yaml"]
    assert p.screen == (800, 600)
    ld = p.loading()
    assert ld["splash"] == "logo.png"
    assert ld["bar_border"] == [0, 0, 255] and ld["bar_fill"] == [10, 20, 30, 200]
    assert (ld["bar_width"], ld["bar_height"]) == (0.9, 0.05)
    # 720 x 30, centred on (400, 540)
    assert p.bar_rect() == (40, 525, 720, 30)
    assert p.version_line() == ("VERSION: 1.2.3", (255, 255, 255), None)


def test_top_level_game_folder(tmp_path):
    root, game = _card(tmp_path, sub="")
    assert os.path.samefile(A.ApProject(root).game, root)


def test_no_asset_list_is_an_error(tmp_path):
    with pytest.raises(A.ApError):
        A.ApProject(str(tmp_path))


def test_move_bar_rewrites_value_text_only(tmp_path):
    root, game = _card(tmp_path)
    path = os.path.join(game, "config", "asset_list.yaml")
    before = open(path, "rb").read()
    p = A.ApProject(root)
    p.set_loading(bar_y_center=0.5, bar_width=0.6)
    after = open(path, "rb").read()
    assert after == before.replace(b"y_center: 0.9", b"y_center: 0.5").replace(b"width: 0.90", b"width: 0.6")
    assert b"\r\n" in after and b"#  splash_screen: 'black.png'" in after
    assert A.ApProject(root).bar_rect() == (160, 285, 480, 30)
    assert p.changed() == ["game/config/asset_list.yaml"]


def test_recolour_keeps_list_form_and_alpha(tmp_path):
    root, game = _card(tmp_path)
    p = A.ApProject(root)
    p.set_loading(bar_border="#ff8000", bar_fill=[1, 2, 3])
    text = open(os.path.join(game, "config", "asset_list.yaml"), encoding="utf-8").read()
    assert "border:\r\n            - 255\r\n            - 128\r\n            - 0\r\n" in text.replace("\n", "\r\n").replace("\r\r", "\r")
    assert "fill: [1, 2, 3, 200]" in text
    ld = A.ApProject(root).loading()
    assert ld["bar_border"] == [255, 128, 0] and ld["bar_fill"] == [1, 2, 3, 200]


def test_missing_key_is_added_under_its_block(tmp_path):
    root, game = _card(tmp_path)
    path = os.path.join(game, "config", "asset_list.yaml")
    with open(path, "rb") as f:
        raw = f.read().replace(b"        x_center: 0.5\r\n", b"")
    with open(path, "wb") as f:
        f.write(raw)
    p = A.ApProject(root)
    assert p.loading()["bar_x_center"] == 0.5          # the framework's default
    p.set_loading(bar_x_center=0.25)
    q = A.ApProject(root)
    assert q.loading()["bar_x_center"] == 0.25
    assert q.loading()["bar_fill"] == [10, 20, 30, 200]
    assert q.docs[0].root.node("AssetListFiles") is not None


def test_bad_values_refused(tmp_path):
    root, _game = _card(tmp_path)
    p = A.ApProject(root)
    with pytest.raises(A.ApError):
        p.set_loading(bar_y_center=1.5)
    with pytest.raises(A.ApError):
        p.set_loading(bar_fill="nothex")
    with pytest.raises(A.ApError):
        p.set_loading(text_color="#ffffff")             # the loading text is not offered
    assert p.changed() == []


def test_text_styles_read_and_edit(tmp_path):
    root, game = _card(tmp_path)
    p = A.ApProject(root)
    st = {s["key"]: s for s in p.styles()}
    assert st["red"]["interior_color"] == [200, 20, 20] and st["red"]["line_width"] == 4
    assert st["plain"]["interior_color"] == [255, 255, 255] and st["plain"]["line_width"] == 0
    p.set_style("red", interior_color="#00ff00", line_width=2)
    p.set_style("plain", line_color="#102030", line_width=3)
    text = open(os.path.join(game, "config", "asset_list_primary.yaml"), encoding="utf-8").read()
    assert "interior_color: [0,255,0]" in text and "line_width: 2" in text
    assert "  - key: plain\n    interior_color:\n      - 255\n      - 255\n      - 255\n" \
           "    line_color: [16, 32, 48]\n    line_width: 3\n  HDFonts:" in text
    st = {s["key"]: s for s in A.ApProject(root).styles()}
    assert st["plain"]["line_color"] == [16, 32, 48] and st["plain"]["line_width"] == 3
    with pytest.raises(A.ApError):
        p.set_style("nope", line_width=1)


def test_revert_puts_back_the_untouched_files(tmp_path):
    root, game = _card(tmp_path)
    path = os.path.join(game, "config", "asset_list.yaml")
    before = open(path, "rb").read()
    p = A.ApProject(root)
    snap = p.snapshot()
    p.set_loading(bar_height=0.2)
    p.set_loading(bar_height=0.3)
    assert os.path.isfile(os.path.join(root, ".pad", "ap_original", "game", "config", "asset_list.yaml"))
    assert A.original_text(root, "game/config/asset_list.yaml").encode() == before
    p.restore(snap)
    assert open(path, "rb").read() == before
    p.set_loading(bar_height=0.3)
    assert p.revert() == 1
    assert open(path, "rb").read() == before and p.changed() == []


def test_pinned_bar_of_legends_of_valhalla(tmp_path):
    root, _game = _card(tmp_path, pinned=True)
    p = A.ApProject(root)
    assert p.pinned
    x, y, w, h = p.bar_rect()
    assert y == A.PINNED_BAR_Y
    assert p.version_line() == ("VERSION: 1.2.3", (207, 158, 0), (550, 575))


def test_render_loading_and_style(tmp_path):
    from PIL import Image
    root, game = _card(tmp_path)
    Image.new("RGB", (40, 30), (0, 128, 0)).save(os.path.join(game, "assets", "dmd", "logo.png"))
    p = A.ApProject(root)
    img = p.render_loading()
    assert img.size == (800, 600)
    assert img.getpixel((5, 5)) == (0, 128, 0)              # the splash, stretched
    assert img.getpixel((40, 530)) == (0, 0, 255)          # the bar's outline
    assert img.getpixel((50, 535)) == (10, 20, 30)         # its fill
    s = p.render_style("red", "Ab")
    colours = set(s.getdata())
    assert (200, 20, 20) in colours and (0, 0, 0) in colours



def test_style_shows_its_colour_without_any_font_file(tmp_path, monkeypatch):
    """A Mac has neither DejaVuSans.ttf nor arial.ttf: Pillow's own 10 px font left a 4 px outline and no colour."""
    from PIL import ImageFont
    real = ImageFont.truetype

    def no_named_font(font=None, *a, **kw):
        if isinstance(font, str):
            raise OSError("cannot open resource")
        return real(font, *a, **kw)
    monkeypatch.setattr(ImageFont, "truetype", no_named_font)
    monkeypatch.setattr(A, "_FONTS", {})
    root, _game = _card(tmp_path)
    s = A.ApProject(root).render_style("red", "Ab")
    assert (200, 20, 20) in set(s.getdata()) and s.size[1] > 60

def test_ap_write_zip_leaves_out_pad_folder(tmp_path):
    from pinball_decryptor.plugins.ap.formats import create_zip
    root, _game = _card(tmp_path)
    A.ApProject(root).set_loading(bar_height=0.2)
    out = str(tmp_path / "out.zip")
    create_zip(root, out)
    names = zipfile.ZipFile(out).namelist()
    assert "game/config/asset_list.yaml" in names
    assert not any(n.startswith(".pad") for n in names)


def _hd(game):
    with open(os.path.join(game, "config.yaml"), "w") as f:
        f.write("dmd_path: ./assets/dmd/\ndmd_dots_w: 1366\ndmd_dots_h: 768\n")


def test_bar_position_rounds_like_the_game(tmp_path):
    """The game halves its whole-number width rounding down: Legends of
    Valhalla's bar at width 0.5 starts at x 342 on the rig, not 341."""
    root, game = _card(tmp_path, pinned=True)
    _hd(game)
    p = A.ApProject(root)
    p.set_loading(bar_x_center=0.5, bar_width=0.5, bar_height=0.06)
    assert p.bar_rect() == (342, A.PINNED_BAR_Y, 683, 46)


@pytest.mark.parametrize("pinned", [False, True])
def test_typed_box_lands_on_its_pixel(tmp_path, pinned):
    from pinball_decryptor.webui.ap_screens import ApScreens
    root, game = _card(tmp_path, pinned=pinned)
    _hd(game)
    s = ApScreens.__new__(ApScreens)
    s.proj = A.ApProject(root)
    w0 = s.proj.bar_rect()[2]
    for x, y, w, h in [(333, 600, 700, 44), (101, 77, 913, 31), (0, 0, 1366, 9)]:
        s._set_rect(x, y, w, h)
        got = A.ApProject(root).bar_rect()
        if pinned:
            # The width stays the game's own and the whole 1129-pixel fill
            # stays on the screen; only X and the height follow.
            assert got == (min(x, 1366 - 2 - A.PINNED_BAR_FILL), A.PINNED_BAR_Y, w0, h)
        else:
            assert got == (x, y, w, h)
