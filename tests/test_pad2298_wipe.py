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
