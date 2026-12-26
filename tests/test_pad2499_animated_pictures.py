"""PAD-2499: the Images tab knows an animation's pictures on Barrels of Fun, Spooky (Looney Tunes) and American
Pinball, as it does on Stern: which picture of how many, Replace animation, and Play.  Synthetic files only."""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import time

import pytest

from pinball_decryptor.core import ap_flipbooks, flipbooks, godot_flipbooks, godot_res, registry
from tests.webui_harness import web_app

Image = pytest.importorskip("PIL.Image")
_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "pinball_decryptor", "webui", "static", "js")


# ------------------------------------------------------------ a Godot 4 binary resource
def _s(t):
    b = t.encode() + b"\0"
    return struct.pack("<I", len(b)) + b


def _v(v):
    """One variant.  ("ext", n) is an outside resource, ("name", s) a StringName."""
    if isinstance(v, bool):
        return struct.pack("<II", 2, v)
    if isinstance(v, float):
        return struct.pack("<If", 4, v)
    if isinstance(v, tuple) and v[0] == "ext":
        return struct.pack("<III", 24, 3, v[1])
    if isinstance(v, tuple) and v[0] == "name":
        return struct.pack("<I", 44) + _s(v[1])
    if isinstance(v, str):
        return struct.pack("<I", 5) + _s(v)
    if isinstance(v, list):
        return struct.pack("<II", 30, len(v)) + b"".join(_v(x) for x in v)
    if isinstance(v, dict):
        return struct.pack("<II", 26, len(v)) + b"".join(_v(k) + _v(x) for k, x in v.items())
    raise TypeError(v)


def _res(pictures, anims, major=4):
    """A SpriteFrames file: *anims* ``[(name, speed, loop, [(picture index, duration), ...])]``."""
    value = [{"frames": [{"duration": float(d), "texture": ("ext", i)} for i, d in fr],
              "loop": loop, "name": ("name", name), "speed": float(speed)} for name, speed, loop, fr in anims]
    head = (b"RSRC" + struct.pack("<IIIII", 0, 0, major, 5, 6) + _s("SpriteFrames")
            + struct.pack("<QIQ", 0, 0, 0) + bytes(44))
    head += struct.pack("<I", 1) + _s("animations")
    head += struct.pack("<I", len(pictures)) + b"".join(_s("Texture2D") + _s(p) for p in pictures)
    head += struct.pack("<I", 1) + _s("local://1")
    at = len(head) + 8
    return head + struct.pack("<Q", at) + _s("SpriteFrames") + struct.pack("<II", 1, 0) + _v(value)


PICS = ["res://art/stink/s_%d.png" % i for i in range(5)]
WALK = [("walk", 10, True, [(0, 1), (1, 1), (2, 3), (1, 1)]), ("blink", 5, False, [(3, 1), (4, 1)])]


def test_a_spriteframes_file_reads_back():
    a, b = godot_res.animations(_res(PICS, WALK))
    assert (a.name, a.speed, a.loop) == ("walk", 10.0, True)
    assert a.frames == [(PICS[0], 1.0), (PICS[1], 1.0), (PICS[2], 3.0), (PICS[1], 1.0)]
    assert (b.name, b.loop, len(b.frames)) == ("blink", False, 2)


def test_a_damaged_file_is_refused_never_followed():
    good = _res(PICS, WALK)
    for n in range(4, len(good), 7):                     # cut anywhere: an error or nothing, never a hang or a crash
        try:
            godot_res.animations(good[:n])
        except godot_res.ResError:
            pass
    with pytest.raises(godot_res.ResError):
        godot_res.animations(b"nope" + good[4:])
    with pytest.raises(godot_res.ResError):
        godot_res.animations(_res(PICS, WALK, major=3))
    # a list said to hold four thousand million items
    at = good.index(struct.pack("<II", 30, 2))
    with pytest.raises(godot_res.ResError):
        godot_res.animations(good[:at] + struct.pack("<II", 30, 0x7FFFFFFF) + good[at + 8:])
    # lists in lists in lists
    deep = good[:at] + struct.pack("<II", 30, 1) * 500 + good[at:]
    with pytest.raises(godot_res.ResError):
        godot_res.animations(deep)


# ------------------------------------------------------------ projects of the three makers
def _png(path, size=(20, 10), color=(9, 9, 9, 255)):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    Image.new("RGBA", size, color).save(str(path))


def _imported(res):
    return "%s-%s" % (res.rsplit("/", 1)[-1], hashlib.md5(res.encode()).hexdigest())


def _godot_project(root, pack, pictures, stem, sizes=None):
    data = _res(PICS, [("default", 10, True, [(0, 1), (1, 1), (2, 3), (3, 1), (4, 1)])])
    exported = root / pack / ".godot" / "exported" / "1"
    exported.mkdir(parents=True)
    (exported / "export-abc-stink.res").write_bytes(data)
    (root / pack / "art").mkdir()
    (root / pack / "art" / "stink.tres.remap").write_text(
        '[remap]\n\npath="res://.godot/exported/1/export-abc-stink.res"\n')
    rels = []
    for i, p in enumerate(PICS):
        rel = "%s/%s.png" % (pictures, stem(_imported(p)))
        _png(root / rel, (sizes or {}).get(i, (20, 10)), (10 * i, 0, 0, 255))
        rels.append(rel)
    return rels


def _looney(root, sizes=None):
    return _godot_project(root, "_pck_contents", "_extracted_assets/textures", lambda n: n, sizes)


def _bof(root):
    from pinball_decryptor.plugins.bof.source_converter import picture_stem
    return _godot_project(root, "pck", "pck/_EDITABLE ASSETS/images", picture_stem)


def _ap_yaml(root):
    (root / "okto" / "config").mkdir(parents=True)
    (root / "okto" / "config" / "asset_list.yaml").write_text(
        "Animations:\n"
        "    -   key: swim\n        file: swim/swim_%03d.png\n        frame_time: 3\n        repeatAnim: true\n"
        "    -   key: still\n        file: still/one.png\n")
    rels = ["okto/assets/dmd/swim/swim_%03d.png" % i for i in range(5)]
    for r in rels + ["okto/assets/dmd/swim/swim_007.png", "okto/assets/dmd/still/one.png"]:
        _png(root / r)
    return rels


def _ap_json(root):
    game = root / "hw"
    (game / "config").mkdir(parents=True)
    (game / "config" / "asset_list.yaml").write_text("Animations:\n")
    (game / "assets" / "defs").mkdir(parents=True)
    names = ["cars/c_%d.png" % i for i in range(5)]
    (game / "assets" / "defs" / "race.json").write_text(json.dumps([
        {"Image": {"id": ".cars", "pathnames": names, "framesPerImage": 2, "loop": True}},
        {"Image": {"id": "odd", "pathnames": ["a.png", "b.png", "c.png"]}}]))
    rels = ["hw/assets/screen/" + n for n in names]
    for r in rels + ["hw/assets/screen/%s.png" % n for n in "abc"]:
        _png(root / r)
    return rels


MAKERS = [("spooky", _looney, "stink"), ("bof", _bof, "stink"), ("ap", _ap_yaml, "swim"), ("ap", _ap_json, "race cars")]


@pytest.fixture(autouse=True)
def _fresh():
    godot_flipbooks._CACHE.clear()
    ap_flipbooks._CACHE.clear()


def _mfr(key):
    registry.load_plugins()
    return registry.get_manufacturer(key)


@pytest.mark.parametrize("key,make,name", MAKERS)
def test_the_maker_says_its_animations(tmp_path, key, make, name):
    rels = make(tmp_path)
    m = _mfr(key)
    assert m.capabilities.animated_pictures
    got = m.animation_frames(str(tmp_path))
    assert sorted(got) == sorted(rels)
    fr = got[rels[2]]
    assert (fr.name, fr.index, fr.count, list(fr.rels)) == (name, 3, 5, rels)
    assert fr.loop and [r for r, _s in fr.play] == rels


def test_speeds_are_the_games_own(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir(), (tmp_path / "c").mkdir()
    rels = _looney(tmp_path / "a")
    got = _mfr("spooky").animation_frames(str(tmp_path / "a"))
    assert [round(s, 3) for _r, s in got[rels[0]].play] == [0.1, 0.1, 0.3, 0.1, 0.1]      # 10 a second, one held for 3
    rels = _ap_yaml(tmp_path / "b")
    assert round(_mfr("ap").animation_frames(str(tmp_path / "b"))[rels[0]].play[0][1], 3) == 0.1      # 3 ticks of 30
    rels = _ap_json(tmp_path / "c")
    assert round(_mfr("ap").animation_frames(str(tmp_path / "c"))[rels[0]].play[0][1], 4) == 0.0667


def test_a_project_without_animations_says_none(tmp_path):
    for key in ("spooky", "bof", "ap", "stern", "jjp"):
        assert _mfr(key).animation_frames(str(tmp_path)) == {}
    assert not _mfr("jjp").capabilities.animated_pictures


def test_a_picture_two_animations_show_says_so(tmp_path):
    def anim(name, pics):
        return flipbooks.Anim("x", name, 10.0, True, [(r, 1) for r in pics])
    got = flipbooks.frames_from([anim("one", ["p0", "p1", "p2"]), anim("two", ["p0", "q1", "q2"])])
    assert "Another animation shows this picture too" in flipbooks.also_words(got["p0"])
    alone = flipbooks.frames_from([anim("one", ["p0", "p1", "p2"])])
    assert flipbooks.also_words(alone["p0"]) == ""


def test_two_animations_with_one_name_say_their_folder():
    def anim(scene, pics):
        return flipbooks.Anim(scene, "digit", 10.0, True, [(r, 1) for r in pics])
    got = flipbooks.frames_from([anim("a/lite/digit.tres", ["p0", "p1", "p2"]), anim("a/score/digit.tres", ["q0", "q1", "q2"])])
    assert (got["p0"].name, got["q0"].name) == ("digit (lite)", "digit (score)")
    assert flipbooks.frames_from([anim("a/lite/digit.tres", ["p0", "p1", "p2"])])["p0"].name == "digit"


def test_pictures_of_different_sizes_keep_their_middle(tmp_path):
    """Godot draws each picture on the middle of its node, so a replacement for a growing explosion lines up."""
    fr = flipbooks.frames_from([flipbooks.Anim("x", "boom", 10.0, False, [("a", 1), ("b", 1), ("c", 1)])])["a"]
    sizes = {"a": (20, 20), "b": (60, 60), "c": (100, 100)}
    src = []
    for i in range(3):
        p = tmp_path / ("n%d.png" % i)
        im = Image.new("RGBA", (100, 100), (0, 0, 255, 255))
        im.paste((255, 0, 0, 255), (40, 40, 60, 60))
        im.save(p)
        src.append(str(p))
    got = flipbooks.fit_frames(src, fr, sizes, str(tmp_path / "out"))
    with Image.open(got["a"]) as small, Image.open(got["c"]) as big:
        assert small.size == (20, 20) and big.size == (100, 100)
        assert small.convert("RGB").getpixel((10, 10)) == (255, 0, 0)       # the small one shows the middle of it
        assert small.convert("RGB").getpixel((2, 2))[0] > 200


# ------------------------------------------------------------ the tab
def _wait(w, ok, secs=30):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        w.drain()
        if ok():
            return
        time.sleep(0.05)
    raise AssertionError("timed out: %r" % (w.state("images").get("preview"),))


def _open(w, root):
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(str(root))
    w.run(w.window.write_assets_var.set, str(root))
    w.call("images.scan")
    tab = w.window.service("images")
    _wait(w, lambda: not w.state("images").get("scanning") and not tab._frames_busy)


@pytest.mark.parametrize("key,make,name", MAKERS)
def test_the_tab_says_and_plays_it(tmp_path, key, make, name):
    root = tmp_path / "proj"
    root.mkdir()
    rels = make(root)
    with web_app(tmp_path / "app", mfr=key) as w:
        _open(w, root)
        w.call("images.select", rels[2])
        _wait(w, lambda: (w.state("images")["preview"] or {}).get("anim"))
        a = w.state("images")["preview"]["anim"]
        assert a["plays"] and a["count"] == 5
        assert a["text"].startswith("This is picture 3 of 5 in the animation %s," % name)
        got = w.call("images.anim_play", rels[2])
        assert got["loop"] and got["area"] == [20, 10] and [s[0] for s in got["steps"]] == [0, 1, 2, 3, 4]
        assert all(p["orig"] and not p["rep"] and p["box"] == [0, 0, 20, 10] for p in got["pics"])


# ------------------------------------------------------------ Play in the page
def test_the_player_keeps_the_games_time(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on this PC")
    src = open(os.path.join(_JS, "core", "flipbook.js"), encoding="utf-8").read()
    head = src.index("import {")
    src = src[:head] + "const useEffect=0,useRef=0,useState=0,thumbUrl=0,html=0;\n" + src[src.index("\n", head):]
    src += """
const line = timeline([[0, 100], [1, 300], [0, 100]]);
const at = (ms, loop) => stepAt(line, ms, loop);
console.log(JSON.stringify([line.total, at(0, true), at(99, true), at(100, true), at(399, true), at(400, true),
  at(500, true), at(650, true), at(499, false), at(600, false), at(5000, false), stepAt(timeline([]), 0, true)]));
"""
    mod = tmp_path / "flipbook.mjs"
    mod.write_text(src, encoding="utf-8")
    got = subprocess.run([node, str(mod)], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    assert json.loads(got.stdout) == [500, 0, 0, 1, 1, 2, 0, 1, 2, 2, -1, -1]


# ------------------------------------------------------------ the Scenes tab's still picture
def test_an_animated_sprite_shows_its_animations_first_picture():
    from pinball_decryptor.core import godot_scenes
    text = ('animations = [{\n"frames": [{\n"duration": 1.0,\n"texture": ExtResource("1_a")\n}, {\n"duration": 1.0,\n'
            '"texture": ExtResource("2_b")\n}],\n"loop": true,\n"name": &"idle",\n"speed": 5.0\n}, {\n"frames": [{\n'
            '"duration": 1.0,\n"texture": ExtResource("3_c")\n}, {\n"duration": 1.0,\n"texture": ExtResource("4_d")\n'
            '}],\n"loop": true,\n"name": &"run",\n"speed": 5.0\n}]\n')
    assert godot_scenes._first_frame(text, "idle", lambda i: i) == "1_a"
    assert godot_scenes._first_frame(text, "run", lambda i: i) == "3_c"
    assert godot_scenes._first_frame(text, "gone", lambda i: i) == "1_a"


# ------------------------------------------------------------ Spooky's Write
def test_spooky_puts_pictures_in_before_it_builds_the_project(tmp_path, monkeypatch):
    """The project is built out of the program on disk: a picture changed in the textures folder has to be in it
    by then, or a build with both kinds of change lost the picture."""
    from pinball_decryptor.plugins.spooky import godot_project, pipeline
    (tmp_path / "godot_project").mkdir()
    (tmp_path / pipeline.META_FILE).write_text(json.dumps({"format": "plain_tar", "game": "Looney Tunes", "ext": ".pkg"}))
    order, said = [], []

    def build(assets, base, work, log, cancel=None):
        order.append("project")
        return {"game/main.x86_64": os.path.join(work, "x")}
    monkeypatch.setattr(godot_project, "build_programs", build)
    p = pipeline.WritePipeline("", str(tmp_path), str(tmp_path / "out.pkg"), lambda *a, **k: None, lambda *a: None,
                               lambda *a, **k: None, lambda ok, msg: said.append((ok, msg)))
    monkeypatch.setattr(p, "_scan_changes", lambda: (["_extracted_assets/textures/a.png"], [], []))
    monkeypatch.setattr(p, "_process_textures", lambda changed: order.append("pictures") or True)
    monkeypatch.setattr(p, "_build_output", lambda fmt: order.append("pack") or False)
    p._run_phases()
    assert order == ["pictures", "project", "pack"], said


def test_spooky_with_nothing_changed_still_says_so(tmp_path):
    from pinball_decryptor.plugins.spooky import pipeline
    (tmp_path / pipeline.META_FILE).write_text(json.dumps({"format": "plain_tar", "game": "Looney Tunes", "ext": ".pkg"}))
    said = []
    p = pipeline.WritePipeline("", str(tmp_path), str(tmp_path / "out.pkg"), lambda *a, **k: None, lambda *a: None,
                               lambda *a, **k: None, lambda ok, msg: said.append((ok, msg)))
    p._scan_changes = lambda: ([], [], [])
    p._run_phases()
    assert said and said[0][0] is False and said[0][1].startswith("No changes detected.")
