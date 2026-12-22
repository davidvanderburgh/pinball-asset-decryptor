"""PAD-2298: the before / after wipe on the Scenes previews.

While the wipe is on, each backend draws the scene a second time with nothing the project
changed in it.  So with nothing edited both sides are the same picture, whatever is edited the
original side stays the unedited render, and nothing is written into the project for it.
"""

import json
import os

import pytest

from tests.test_gui_scene_editor import CARD, _open, _seed, _wait
from tests.webui_harness import web_app

pytest.importorskip("numpy")
pytest.importorskip("PIL")


def _px(path):
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGBA")
        return im.size, im.tobytes()


def _st(w):
    return w.state("text_scenes")


def _drawn(w):
    """The preview has caught up, and so has its original."""
    svc = w.window.service("text").scenes

    def ready():
        st = _st(w)
        return (st.get("frames") and st.get("orig_frames") and not st.get("tree_busy")
                and svc._tjob is None and not svc._trunning
                and os.path.isfile(st["frames"][0]) and os.path.isfile(st["orig_frames"][0]))
    assert _wait(w, ready), _st(w).get("canvas_msg")
    return _px(_st(w)["frames"][0]), _px(_st(w)["orig_frames"][0])


def _files(folder):
    out = {}
    for d, _dirs, names in os.walk(str(folder)):
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, str(folder))] = f.read()
    return out


def _hit(w, name):
    return next(h for h in _st(w)["tree_view"]["hits"] if h["name"] == name)["id"]


@pytest.fixture
def stern(tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    _seed(folder)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        yield w, folder


def test_original_is_the_unedited_scene(stern):
    w, folder = stern
    assert not _st(w).get("orig_frames")                  # nobody pays for it with the wipe off
    before = _files(folder)
    assert w.call("text_scenes.set_wipe", True)
    shown, stock = _drawn(w)
    assert shown == stock                                  # nothing edited: no difference
    assert _files(folder) == before                        # and nothing written for it

    art, title = _hit(w, "Art"), _hit(w, "Title")
    for edit in (("tree_move", art, 60, 20), ("tree_tint", art, "#00ff00", 100),
                 ("tree_visible", title, False), ("tree_order", art, "front"),
                 ("tree_add_text", "HELLO")):
        w.call("text_scenes." + edit[0], *edit[1:])
        shown, orig = _drawn(w)
        assert orig == stock, edit
    assert shown != stock

    w.call("text_scenes.set_wipe", False)
    assert not _st(w).get("orig_frames")


def test_an_edit_does_not_draw_the_original_again(stern, monkeypatch):
    from pinball_decryptor.plugins.stern import fontrender
    w, _folder = stern
    n = []
    real = fontrender.stock_fonts
    monkeypatch.setattr(fontrender, "stock_fonts", lambda a: n.append(1) or real(a))
    w.call("text_scenes.set_wipe", True)
    _drawn(w)
    first = _st(w)["orig_frames"]
    w.call("text_scenes.tree_move", _hit(w, "Art"), 30, 0)
    _drawn(w)
    assert _st(w)["orig_frames"] == first and n == [1]


def test_a_built_replacement_is_the_kept_picture_on_the_original_side(stern):
    """A build writes the replacement over the project's picture: the original is the kept one."""
    from PIL import Image
    from pinball_decryptor.core import staged_originals
    w, folder = stern
    w.call("text_scenes.set_wipe", True)
    _shown, stock = _drawn(w)
    with open(str(folder / "images" / "scene_textures" / "radium_images.txt"), encoding="utf-8") as f:
        rels = [ln.split("\t")[0] for ln in f if not ln.startswith("#")]
    for rel in rels:
        p = str(folder / "images" / rel)
        kept = staged_originals._orig_abs(str(folder), "images/" + rel)
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        with Image.open(p) as im:
            size = im.size
            im.save(kept)
        Image.new("RGBA", size, (20, 40, 220, 255)).save(p)
    w.call("text_scenes.set_wipe", False)
    w.call("text_scenes.set_wipe", True)
    w.call("text_scenes.tree_move", _hit(w, "Art"), 1, 0)
    shown, orig = _drawn(w)
    assert orig == stock and shown != stock


def test_play_draws_both(stern):
    w, _folder = stern
    w.call("text_scenes.set_wipe", True)
    _drawn(w)
    w.call("text_scenes.tree_tint", _hit(w, "Art"), "#00ff00", 100)
    _drawn(w)
    if not w.call("text_scenes.tree_play", True):
        pytest.skip("nothing to play in the synthetic scene")
    assert _wait(w, lambda: (_st(w).get("tree_play") or {}).get("done"))
    play = _st(w)["tree_play"]
    assert len(play["orig"]["map"]) == len(play["map"]) == play["frames"]
    assert not set(play["orig"]["srcs"]) & set(play["srcs"])
    assert _px(play["srcs"][0]) != _px(play["orig"]["srcs"][0])
    w.call("text_scenes.tree_play", False)


def test_letters_come_from_the_atlas(tmp_path):
    """An imported font is written over the letters' own pictures, never over the atlas."""
    from PIL import Image
    from pinball_decryptor.plugins.stern import fontrender as fr
    tex = tmp_path / "images" / "atlas"
    tex.mkdir(parents=True)
    Image.new("RGBA", (20, 10), (255, 255, 255, 255)).save(str(tex / "a.png"))
    p = str(tmp_path / "letter.png")
    Image.new("RGBA", (6, 5), (255, 0, 0, 255)).save(p)
    g = {"atlas_rel": "atlas/a.png", "abs": p, "x": 2, "y": 3, "w": 6, "h": 5, "rot": False}
    real = fr.load_fonts
    try:
        fr.load_fonts = lambda _a: [{"glyphs": {65: dict(g)}}]
        cut = fr.stock_fonts(str(tmp_path))[0]["glyphs"][65]
    finally:
        fr.load_fonts = real
    assert fr.load_slice(g).getpixel((1, 1))[:3] == (255, 0, 0)
    assert fr.load_slice(cut).getpixel((1, 1))[:3] == (255, 255, 255)


# -- Godot and American Pinball ----------------------------------------------------------

class _Tab:
    """The Scenes tab's namespace, for the two services that sit under it."""
    def __init__(self):
        self.state = {}

    def set(self, **kw):
        self.state.update(kw)

    def toast(self, *a, **k):
        pass


def _files(root):
    return {os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
            for d, _, fs in os.walk(root) for f in fs}


def _keep(assets, rel):
    """What a replacement on the Images tab does: the original goes to .orig first."""
    import shutil
    from PIL import Image
    kept = os.path.join(assets, ".orig", *rel.split("/"))
    live = os.path.join(assets, *rel.split("/"))
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    shutil.copyfile(live, kept)
    with Image.open(live) as im:
        size = im.size
    Image.new("RGB", (size[0] + 1, size[1]), (250, 0, 250)).save(live)


GD_PROJECT = '[display]\nwindow/size/viewport_width=320\nwindow/size/viewport_height=200\n'
GD_SCENE = """[gd_scene load_steps=2 format=3]

[ext_resource type="Texture2D" path="res://art/logo.png" id="1"]

[node name="Main" type="Control"]
offset_right = 320.0
offset_bottom = 200.0

[node name="Logo" type="TextureRect" parent="."]
offset_left = 20.0
offset_top = 20.0
offset_right = 60.0
offset_bottom = 50.0
texture = ExtResource("1")

[node name="Box" type="ColorRect" parent="."]
offset_left = 100.0
offset_top = 40.0
offset_right = 160.0
offset_bottom = 90.0
color = Color(1, 0, 0, 1)
"""


@pytest.fixture
def godot(tmp_path):
    from PIL import Image
    from pinball_decryptor.webui.godot_scenes import GodotScenes
    a = tmp_path / "assets"
    p = a / "godot_project"
    (p / "art").mkdir(parents=True)
    (p / ".pad" / "original").mkdir(parents=True)
    (p / "project.godot").write_text(GD_PROJECT, encoding="utf-8")
    for d in (p, p / ".pad" / "original"):
        (d / "main.tscn").write_text(GD_SCENE, encoding="utf-8", newline="")
    Image.new("RGB", (40, 30), (0, 200, 0)).save(str(p / "art" / "logo.png"))
    svc = GodotScenes(_Tab())
    # which folders are Godot projects is the extractor's business, not the wipe's
    svc.assets, svc.projects, svc.project = str(a), [str(p)], str(p)
    svc._refresh_list()
    svc.pick_scene("main.tscn")
    return svc, str(a)


def _gd(svc):
    st = svc.tab.state["godot"]
    return st, _px(st["img"]), _px(st["orig_img"])


def test_godot_draws_the_original_only_while_the_wipe_is_on(godot):
    svc, assets = godot
    assert svc.tab.state["godot"]["orig_img"] == ""
    had = _files(assets)
    svc.set_wipe(True)
    st, mine, orig = _gd(svc)
    assert mine == orig
    svc.set_wipe(False)
    assert svc.tab.state["godot"]["orig_img"] == ""
    assert _files(assets) == had


def test_godot_edits_leave_the_original_side_alone(godot):
    svc, assets = godot
    svc.set_wipe(True)
    _st0, stock, _ = _gd(svc)
    svc.move("Box", 40, 10)
    svc.set_colour("Box", "#0000ff")
    st, mine, orig = _gd(svc)
    assert orig == stock and mine != stock
    _keep(assets, "godot_project/art/logo.png")
    svc.pick_scene("main.tscn")              # the same path, another picture
    _st1, mine2, orig2 = _gd(svc)
    assert orig2 == stock and mine2 != mine


def test_godot_sides_share_one_frame_when_an_item_leaves_the_screen(godot):
    """The preview covers what is drawn: moved off the edge, both sides grow alike."""
    svc, _assets = godot
    svc.set_wipe(True)
    svc.move("Box", -200, 0)
    st, mine, orig = _gd(svc)
    assert mine[0] == orig[0] == tuple(st["size"]) and st["origin"][0] == -100


def test_godot_original_can_not_be_saved(godot):
    from pinball_decryptor.core import godot_scenes as G
    svc, assets = godot
    with pytest.raises(G.SceneError):
        G.OriginalScene(svc.project, "main.tscn", assets).save()


def _ap_open(assets):
    from pinball_decryptor.webui.ap_screens import ApScreens
    svc = ApScreens(_Tab())
    assert svc.open(assets)
    return svc


def _ap(svc):
    st = svc.tab.state["ap"]
    return _px(st["img"]), _px(st["orig_img"])


def test_ap_loading_screen_original(tmp_path):
    from PIL import Image
    from tests.test_pad2160_ap_screens import _card
    assets, game = _card(tmp_path)
    logo = os.path.join(game, "assets", "dmd", "logo.png")
    Image.new("RGB", (80, 60), (0, 90, 0)).save(logo)
    svc = _ap_open(assets)
    assert svc.tab.state["ap"]["orig_img"] == ""
    had = _files(assets)
    svc.set_wipe(True)
    stock, orig = _ap(svc)
    assert stock == orig and _files(assets) == had
    svc.set_colour("fill", "#ff00ff")
    mine, orig = _ap(svc)
    assert orig == stock and mine != stock
    _keep(assets, os.path.relpath(logo, assets).replace(os.sep, "/"))
    assert svc.open(assets)                  # back from the Images tab
    mine2, orig = _ap(svc)
    assert orig == stock and mine2 != mine


def test_ap_screen_files_original(tmp_path):
    from PIL import Image
    from tests.test_pad2160_ap_defs import _project
    a = tmp_path / "card"
    a.mkdir()
    p = _project(a)
    pic = os.path.join(p.media, "logo.png")
    Image.new("RGB", (80, 60), (0, 90, 0)).save(pic)
    cal = os.path.join(p.defs, "cal.json")
    with open(cal, encoding="utf-8") as f:
        text = f.read()
    with open(cal, "w", encoding="utf-8", newline="") as f:
        f.write(text.rstrip().rstrip("]") + '{"Image": {"id": "padcal.pic", "container": "padcal", "x": 700, '
                '"y": 300, "width": 80, "height": 60, "pathname": "logo.png"}}\n]\n')
    (tmp_path / "card" / "tank" / "config").mkdir()
    (tmp_path / "card" / "tank" / "config" / "asset_list.yaml").write_text("UserInterface:\n    single_line: True\n")
    svc = _ap_open(str(a))
    svc.pick_file("tank/assets/defs/cal.json")
    svc.pick_page("padcal")
    svc.set_wipe(True)
    stock, orig = _ap(svc)
    assert stock == orig
    node = next(n for n in svc.tab.state["ap"]["nodes"] if n["name"] == "r1")
    assert svc.move(node["path"], 50, 20)
    mine, orig = _ap(svc)
    assert orig == stock and mine != stock
    _keep(str(a), "tank/assets/screen/logo.png")
    assert svc.open(str(a))
    mine2, orig = _ap(svc)
    assert orig == stock and mine2 != mine
    svc.set_wipe(False)
    assert svc.tab.state["ap"]["orig_img"] == ""

def test_the_draggable_layer_covers_the_picture():
    """The Godot and American Pinball pages' cover once had no height, so the line couldn't be
    dragged: every page that lays a WipeCover over its picture has to stretch it."""
    import os
    import re
    css = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "pinball_decryptor", "webui", "static", "css", "tabs")
    for name, sel in (("godot_scenes.css", ".gsc-canvas .wipe-cover"),
                      ("text_scenes.css", ".wipe-cover.sc-cover")):
        with open(os.path.join(css, name), encoding="utf-8") as f:
            m = re.search(r"^" + re.escape(sel) + r"\s*\{([^}]*)\}", f.read(), re.M)
        assert m and "position: absolute" in m.group(1) and "inset: 0" in m.group(1), sel
