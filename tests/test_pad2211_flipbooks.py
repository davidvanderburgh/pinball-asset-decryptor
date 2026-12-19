"""PAD-2211: a picture that is one frame of a scene animation, and a kept picture that runs off the screen.

Franken Pinball replaced frame 13 of D&D Pro's 30-frame ``Owlbear_Hit`` with a 2400x1350 picture kept at its own
size; the game drew it about 3000x1690 from the middle of the 1360x768 screen, for 1/15 of a second.
"""
import os

import pytest
from PIL import Image

from pinball_decryptor.plugins.stern import flipbooks, picture_sizes, scene_edit

N = 30


def _man(n=N):
    """A scene shaped like Owlbear_Hit: a 60-frame Sprite with 30 layers, each showing one 356x384 Bitmap for
    two frames, placed at (680, 357) scale 1.25 with the frames offset (-178, -191)."""
    objects = {"1010": {"kind": "Sprite", "frames": 2 * n, "kids": []}}
    for i in range(n):
        oid = str(2000 + i)
        objects[oid] = {"kind": "Bitmap", "image": "scene_textures/radimg_356x384_%02d.png" % i, "w": 356, "h": 384}
        a = 1 + 2 * i
        kf = [[1, 1], [3, 0]] if i == 0 else ([[1, 0], [a, 1]] if i == n - 1 else [[1, 0], [a, 1], [a + 2, 0]])
        objects["1010"]["kids"].append({"name": "f%d" % i, "comps": [[1, int(oid)]], "kf": kf,
                                        "tr": [[1, [1, 0, 0, 1, -178, -191]]]})
    root = {"kids": [{"name": "Owlbear_Hit_Instance", "comps": [[1, 1010]], "kf": [[1, 1]],
                      "tr": [[1, [1.25, 0, 0, 1.25, 680, 357]]]}]}
    return {"objects": objects, "root": root, "stage": [1360, 768, 30, 0], "fonts": {}, "v": 1}


REL = "images/scene_textures/radimg_356x384_12.png"


@pytest.fixture
def scene(monkeypatch, tmp_path):
    man = _man()
    monkeypatch.setattr(scene_edit, "trees_of", lambda d: {"scenes/owlbear.scene": man})
    monkeypatch.setattr(picture_sizes, "edited_trees", lambda d: iter([("scenes/owlbear.scene", man)]))
    flipbooks._CACHE.clear()
    return str(tmp_path)


def test_frame_13_of_30_on_screen_for_a_fifteenth(scene):
    fr = flipbooks.frames_of(scene)[REL]
    assert (fr.index, fr.count, fr.shown, fr.length, fr.name) == (13, 30, 2, 60, "Owlbear_Hit")
    assert len(flipbooks.frames_of(scene)) == N
    assert flipbooks.seconds_words(fr.shown, fr.fps) == "1/15 of a second"
    assert flipbooks.frame_words(fr) == (
        "This is picture 13 of 30 in the animation Owlbear_Hit, on screen for 1/15 of a second. To change the "
        "animation, replace all 30 pictures: Replace animation does it in one go.")


def test_seconds_words():
    assert flipbooks.seconds_words(30, 30) == "1 second"
    assert flipbooks.seconds_words(60, 30) == "2 seconds"
    assert flipbooks.seconds_words(45, 30) == "1.5 seconds"
    assert flipbooks.seconds_words(1, 30) == "1/30 of a second"


def test_short_sprites_are_not_animations():
    assert flipbooks.man_frames(_man(2)) == {}
    assert len(flipbooks.man_frames(_man(3))) == 3


def test_big_kept_picture_is_mostly_off_screen(scene):
    box = flipbooks.drawn_box(scene, REL, (2400, 1350))
    assert box[4:] == (1360, 768)
    assert round(box[2] - box[0]) == 3000 and round(box[3] - box[1]) in (1687, 1688)
    assert flipbooks.on_screen_share(box) < 0.2
    words = flipbooks.off_screen_words(box)
    assert "most of it is off screen" in words and "(the screen is 1360×768)" in words
    assert words.endswith("Untick Imported size to fit it into the original's place.")


def test_original_size_fits(scene):
    assert flipbooks.off_screen_words(flipbooks.drawn_box(scene, REL, (356, 384))) == ""
    part = flipbooks.off_screen_words(flipbooks.drawn_box(scene, REL, (1000, 384)))
    assert "part of it is off screen" in part
    assert flipbooks.drawn_box(scene, "images/other.png", (10, 10)) is None
    assert flipbooks.off_screen_words(None) == ""


def test_natural_order():
    names = ["mouth10.png", "mouth2.png", "Mouth1.png"]
    assert sorted(names, key=flipbooks.natural_key) == ["Mouth1.png", "mouth2.png", "mouth10.png"]


def _pics(tmp_path, n, size=(2400, 1350)):
    d = tmp_path / "frames"
    d.mkdir()
    out = []
    for i in range(n):
        p = d / ("bunny %d.png" % (i + 1))
        Image.new("RGBA", size, (255, 0, 0, 255)).save(p)
        out.append(str(p))
    return out


def test_fit_keeps_shape_at_frame_size(tmp_path):
    fr = flipbooks.man_frames(_man())[REL]
    sizes = {r: (356, 384) for r in fr.rels}
    got = flipbooks.fit_frames(_pics(tmp_path, N), fr, sizes, str(tmp_path / "out"))
    assert list(got) == list(fr.rels)
    with Image.open(got[REL]) as im:
        assert im.size == (356, 384)
        alpha = im.getchannel("A")
        assert alpha.getpixel((178, 0)) == 0 and alpha.getpixel((178, 383)) == 0   # wide picture: clear top/bottom
        assert alpha.getpixel((178, 192)) == 255 and alpha.getpixel((0, 192)) == 255


def test_fewer_pictures_fill_the_first_frames(tmp_path):
    fr = flipbooks.man_frames(_man())[REL]
    got = flipbooks.fit_frames(_pics(tmp_path, 5), fr, {r: (356, 384) for r in fr.rels}, str(tmp_path / "out"))
    assert list(got) == list(fr.rels[:5])


def test_fit_uses_the_animation_area(tmp_path):
    """Frames in different places share one fitted picture, each cropped from it (no jumping)."""
    man = _man(3)
    for i, k in enumerate(man["objects"]["1010"]["kids"]):
        k["tr"] = [[1, [1, 0, 0, 1, 100 * i, 0]]]
        man["objects"][k["comps"][0][1].__str__()]["w"] = 100
        man["objects"][str(k["comps"][0][1])]["h"] = 100
    frs = flipbooks.man_frames(man)
    fr = next(iter(frs.values()))
    assert fr.boxes[fr.rels[2]] == (200.0, 0.0, 100, 100)
    pics = _pics(tmp_path, 3, size=(300, 50))
    got = flipbooks.fit_frames(pics, fr, {r: (100, 100) for r in fr.rels}, str(tmp_path / "out"))
    for rel in fr.rels:
        with Image.open(got[rel]) as im:
            a = im.getchannel("A")
            assert im.size == (100, 100)
            assert a.getpixel((50, 10)) == 0 and a.getpixel((50, 50)) == 255 and a.getpixel((0, 50)) == 255


PROJ = r"C:\Users\david\Documents\development\pad-triage\work\artifacts\PAD-2211\proj"


@pytest.mark.skipif(not os.path.isdir(PROJ), reason="the D&D Pro 1.11 mini project is only on David's machine")
def test_real_dnd_owlbear_frame():
    flipbooks._CACHE.clear()
    rel = "images/scene_textures/radimg_356x384_c78b5c24.png"
    fr = flipbooks.frames_of(PROJ)[rel]
    assert (fr.name, fr.index, fr.count, fr.shown, fr.fps) == ("Owlbear_Hit", 13, 30, 2, 30)
    assert "most of it is off screen" in flipbooks.off_screen_words(flipbooks.drawn_box(PROJ, rel, (2400, 1350)))
    assert flipbooks.off_screen_words(flipbooks.drawn_box(PROJ, rel, (356, 384))) == ""
