"""PAD-2551 Bring a picture to life: one picture becomes a moving clip of its slot's size and length."""
import json
import os
import shutil
import subprocess
import threading

import pytest
from PIL import Image

from pinball_decryptor.core import checksums, cutout, original_match, staged_changes, still_clip, video
from pinball_decryptor.webui import cutout as cut_window
from tests.test_pad2344_clip_cut import JS, _ff, _frame, _has_sound, _makers, _near, _real_project, _tab
from tests.test_webui_video import _rels, _scan, _wait
from tests.webui_harness import web_app

pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
SLOTS = [(720, 540), (1366, 768), (128, 32), (300, 900), (1280, 720), (0, 0)]
SIZES = [(1200, 675), (675, 1200), (800, 800), (2000, 200)]
TIMES = [i / 12 for i in range(13)]


def _specs():
    for move in still_clip.MOVES:
        for way in still_clip.WAYS.get(move, ("",)):
            for amount in ("gentle", "medium", "strong") + (("all",) if move == "pan" else ()):
                for back in (True, False):
                    yield {"move": move, "way": way, "amount": amount, "back": back, "focus": [0.8, 0.1]}


def _photo(path, w=960, h=540, alpha=None):
    """Red grows to the right and green grows downwards; blue is 60."""
    across = Image.linear_gradient("L").rotate(90).resize((w, h))
    down = Image.linear_gradient("L").resize((w, h))
    bands = [across, down, Image.new("L", (w, h), 60)]
    im = Image.merge("RGB", bands)
    if alpha is not None:
        im.putalpha(alpha)
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    im.save(path)
    return str(path)


def _info(path):
    got = json.loads(subprocess.run([os.path.join(os.path.dirname(video.find_ffmpeg()), "ffprobe"), "-v", "error", "-count_frames",
                                     "-select_streams", "v", "-show_entries",
                                     "stream=width,height,r_frame_rate,nb_read_frames,pix_fmt,codec_name,color_space",
                                     "-of", "json", path], stdout=subprocess.PIPE, check=True).stdout)["streams"][0]
    return got


def _save(tmp_path, spec, slot=(320, 240), fps=20, seconds=1, photo=None, pics=None, **more):
    photo = photo or _photo(tmp_path / "Me.png")
    return still_clip.save(photo, pics or [still_clip.read(photo)], spec, slot, fps, seconds, str(tmp_path), **more)


# --------------------------------------------------------------------- the move
def test_no_move_ever_leaves_the_picture_or_the_slots_shape():
    for size in SIZES:
        for slot in SLOTS:
            for spec in _specs():
                spec = still_clip.clean(spec, size, slot)
                for t in TIMES:
                    for x, y, w, h in still_clip.views(spec, t):
                        assert x > -1e-9 and y > -1e-9 and x + w < 1 + 1e-9 and y + h < 1 + 1e-9, (size, slot, spec, t)
                        if slot[0]:
                            assert (w * size[0]) / (h * size[1]) == pytest.approx(slot[0] / slot[1], rel=.02)


def test_a_move_moves_and_there_and_back_ends_where_it_began():
    for spec in _specs():
        spec = still_clip.clean(spec, (1200, 675), (720, 540))
        a, mid, z = (still_clip.views(spec, t)[-1] for t in (0, .5, 1))
        if spec["move"] == "still":
            assert a == mid == z
        elif spec["back"]:
            assert a == pytest.approx(z) and a != pytest.approx(mid, abs=.01)
        else:
            assert a != pytest.approx(z, abs=.02)
    near = still_clip.clean({"move": "depth", "way": "left"}, (1200, 675), (720, 540))
    (far0, near0), (far1, near1) = still_clip.views(near, 0), still_clip.views(near, .5)
    assert abs(near1[0] - near0[0]) > 2 * abs(far1[0] - far0[0]) > 0        # the background moves less


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_preview_moves_as_the_clip_does(tmp_path):
    shutil.copy(os.path.join(JS, "core", "stillmove.js"), tmp_path / "stillmove.mjs")
    asked = [still_clip.clean(s, size, slot) for size in SIZES[:3] for slot in SLOTS[:4] for s in _specs()]
    (tmp_path / "in.json").write_text(json.dumps(asked))
    (tmp_path / "t.mjs").write_text("""
import fs from "node:fs";
import { views } from "./stillmove.mjs";
const dir = process.argv[2];
const T = Array.from({ length: 13 }, (_x, i) => i / 12);
fs.writeFileSync(dir + "/out.json", JSON.stringify(JSON.parse(fs.readFileSync(dir + "/in.json")).map((s) => T.map((t) => views(s, t)))));
""")
    subprocess.run(["node", str(tmp_path / "t.mjs"), str(tmp_path)], check=True)
    for spec, got in zip(asked, json.loads((tmp_path / "out.json").read_text())):
        for t, layers in zip(TIMES, got):
            want = still_clip.views(spec, t)
            assert len(want) == len(layers)
            for a, b in zip(want, layers):
                assert b == pytest.approx(a, abs=1e-9), (spec, t)


@pytest.mark.parametrize("sent", [None, "x", {}, {"move": "fly", "way": 3, "amount": [], "box": "no", "focus": [1]},
                                  {"box": [0, 0, 1, 1], "focus": [9, -9]}, {"box": [.9, .9, float("nan"), 2]},
                                  {"move": "zoom_in", "amount": "all", "whole": True}, {"move": "depth", "way": "up"}])
def test_anything_the_page_sends_becomes_a_move_that_works(sent):
    spec = still_clip.clean(sent, (1200, 675), (720, 540))
    assert spec["box"] == pytest.approx([.125, 0, .75, 1]) and not spec["whole"]
    x, y, w, h = spec["box"]
    assert x <= spec["focus"][0] <= x + w and y <= spec["focus"][1] <= y + h
    assert spec["amount"] in still_clip.AMOUNTS and spec["way"] in still_clip.WAYS.get(spec["move"], ("",))
    assert still_clip.clean(spec, (1200, 675), (720, 540)) == spec


# --------------------------------------------------------------------- the file
@pytest.mark.parametrize("slot, fps, rate, frames", [((320, 240), 20, "20/1", 20), ((1366, 768), 29.97, "30000/1001", 30),
                                                     ((128, 32), 60, "60/1", 60), ((321, 241), 23.976, "24000/1001", 24),
                                                     ((0, 0), 0, "30/1", 30)])
def test_the_clip_is_as_large_as_long_and_as_fast_as_its_slot(tmp_path, slot, fps, rate, frames):
    path = _save(tmp_path, {"move": "zoom_in"}, slot, fps, 1)
    got = _info(path)
    want = {(0, 0): (960, 540), (321, 241): (642, 482)}.get(slot, slot)     # an odd size can't be yuv420p
    assert abs(got["width"] - want[0]) <= 1 and abs(got["height"] - want[1]) <= 1
    assert (got["r_frame_rate"], int(got["nb_read_frames"]), got["pix_fmt"]) == (rate, frames, "yuv420p")
    assert got["color_space"] == ("bt709" if got["height"] >= 720 else "smpte170m")
    assert os.listdir(tmp_path / "Moving pictures") and not [n for n in os.listdir(tmp_path / "Moving pictures") if ".part" in n]


def test_the_clip_shows_the_views_in_the_pictures_own_colours(tmp_path):
    spec = still_clip.clean({"move": "pan", "way": "right", "amount": "all", "back": False}, (960, 540), (320, 240))
    path = _save(tmp_path, spec)
    for at, t in ((0, 0), (.5, 10 / 19), (.95, 1)):
        x, y, w, h = still_clip.views(spec, t)[0]
        assert x == pytest.approx({0: 0, 1: 1 - w}.get(t, x))
        _w, _h, pixel = _frame(path, at)
        for fx, fy in ((.1, .1), (.5, .5), (.9, .8)):
            _near(pixel(fx, fy), (255 * (x + w * fx), 255 * (y + h * fy), 60))


def test_whole_picture_gets_bars_and_nothing_else_does(tmp_path):
    _w, _h, pixel = _frame(_save(tmp_path, {"move": "still", "whole": True}))
    _near(pixel(.5, .03), (0, 0, 0))
    _near(pixel(.5, .5), (127, 127, 60))
    _w, _h, pixel = _frame(_save(tmp_path, {"move": "still"}))
    _near(pixel(.5, .03), (127, 8, 60))


@pytest.mark.parametrize("slot_alpha", [True, False])
def test_see_through_only_where_the_slot_is(tmp_path, slot_alpha):
    alpha = Image.new("L", (960, 540), 0)
    alpha.paste(255, (480, 0, 960, 540))
    photo = _photo(tmp_path / "Cut.png", alpha=alpha)
    path = _save(tmp_path, {"move": "still"}, photo=photo, slot_alpha=slot_alpha)
    assert path.endswith(".mov" if slot_alpha else ".mp4")
    assert bool(video.detect_video_info(path).has_alpha) is slot_alpha
    if not slot_alpha:
        _near(_frame(path)[2](.1, .5), (0, 0, 0))


@pytest.mark.parametrize("stock", [.4, 3])
def test_the_originals_sound_stays_and_does_not_change_the_length(tmp_path, stock):
    _ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=20:d=%s" % stock, "-f", "lavfi", "-i", "sine=f=440:d=%s" % stock,
        "-c:v", "libx264", "-c:a", "aac", tmp_path / "stock.mp4")
    path = _save(tmp_path, {"move": "still"}, sound=str(tmp_path / "stock.mp4"))
    assert _has_sound(path) and int(_info(path)["nb_read_frames"]) == 20
    assert video.probe_video_duration(path) == pytest.approx(1, abs=.06)
    assert not _has_sound(_save(tmp_path, {"move": "still"}))


def test_stopping_and_failing_leave_nothing(tmp_path, monkeypatch):
    seen = []
    assert _save(tmp_path, {"move": "zoom_in"}, seconds=20, cancelled=lambda: len(seen) > 3, progress=seen.append) is None
    assert os.listdir(tmp_path / "Moving pictures") == []
    with pytest.raises(still_clip.StillError, match="could not be saved"):
        _save(tmp_path, {"move": "still"}, sound=str(tmp_path / "gone.mp4"))
    assert os.listdir(tmp_path / "Moving pictures") == []
    monkeypatch.setattr(video, "find_ffmpeg", lambda: None)
    with pytest.raises(still_clip.StillError, match="ffmpeg"):
        _save(tmp_path, {"move": "still"})


def test_every_clip_is_a_new_file_and_remembers_its_picture(tmp_path):
    photo = _photo(tmp_path / "Me.png")
    one = _save(tmp_path, {"move": "pan", "way": "up"}, photo=photo)
    two = _save(tmp_path, {"move": "still"}, photo=photo)
    assert [os.path.basename(p) for p in (one, two)] == ["Me (moving).mp4", "Me (moving) 2.mp4"]
    got = still_clip.find(str(tmp_path), one)
    assert got["source"] == photo and (got["still"]["move"], got["still"]["way"]) == ("pan", "up")
    assert still_clip.find(str(tmp_path), photo) is None
    os.remove(photo)
    assert still_clip.find(str(tmp_path), one) is None


def test_the_folder_is_the_users_and_not_the_games():
    assert checksums.STILL_CLIPS_DIR in checksums.NON_ASSET_DIRS & staged_changes.OWN_DIRS & original_match._EXTRACT_SKIP


# --------------------------------------------------------------------- the picture
def test_what_is_a_picture(tmp_path):
    a, b = Image.new("RGB", (8, 8)), Image.new("RGB", (8, 8), "red")
    for ext in still_clip.PICTURE_EXTS:
        a.save(tmp_path / ("one" + ext))
        assert still_clip.is_picture(str(tmp_path / ("one" + ext))), ext
    for ext in (".gif", ".webp", ".png"):
        a.save(tmp_path / ("two" + ext), save_all=True, append_images=[b])
        assert not still_clip.is_picture(str(tmp_path / ("two" + ext))), ext
        (tmp_path / ("bad" + ext)).write_bytes(b"no")
    assert still_clip.is_picture(str(tmp_path / "bad.png")) and not still_clip.is_picture(str(tmp_path / "bad.gif"))
    for name in ("a.mp4", "a.ogv", "", None):
        assert not still_clip.is_picture(name)


def test_a_photo_lies_the_way_it_was_taken(tmp_path):
    im = Image.new("RGB", (60, 40))
    exif = im.getexif()
    exif[274] = 6
    im.save(tmp_path / "p.jpg", exif=exif)
    assert still_clip.read(str(tmp_path / "p.jpg")).size == (40, 60)


def test_the_background_has_nothing_of_the_subject_left():
    import numpy as np
    im = Image.new("RGBA", (301, 200), (20, 80, 160, 255))
    im.paste((255, 0, 0, 255), (100, 60, 200, 150))
    mask = np.zeros((200, 301), np.float32)
    mask[60:150, 100:200] = 1
    behind, subject = still_clip.layers(im, mask)
    assert abs(np.asarray(behind, int) - (20, 80, 160, 255)).max() <= 2
    assert subject.getpixel((150, 100)) == (255, 0, 0, 255) and subject.getpixel((5, 5))[3] == 0
    for level in (0, 1):
        with pytest.raises(still_clip.StillError, match="no subject"):
            still_clip.layers(im, np.full((200, 301), level, np.float32))


# --------------------------------------------------------------------- the window
class Finder:
    """In place of the model: the middle of the picture is the subject."""
    seconds, empty, wait = .1, False, None

    def __init__(self, files, cancel=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def mask(self, im):
        import numpy as np
        if self.wait:
            assert self.wait.wait(20)
        out = np.zeros((im.size[1], im.size[0]), np.float32)
        if not self.empty:
            out[im.size[1] // 4: im.size[1] * 3 // 4, im.size[0] // 3: im.size[0] * 2 // 3] = 1
        return out


@pytest.fixture
def finder(monkeypatch):
    monkeypatch.setattr(cutout, "Running", Finder)
    monkeypatch.setattr(cutout, "problem", lambda: "")
    monkeypatch.setattr(cutout, "download_size", lambda: 0)
    monkeypatch.setattr(cutout, "ensure", lambda *a, **k: ("lib", "model"))
    monkeypatch.setitem(cut_window._at_work, "job", None)
    return Finder


def _still(w):
    return w.state("video").get("still_clip")


def _ready(w):
    return _wait(w, lambda st: st.get("still_clip") and not st["still_clip"]["busy"])["still_clip"]


def _pick(monkeypatch, tab, path):
    monkeypatch.setattr(tab.window, "ask_open", lambda *a, **k: path)


@pytest.mark.parametrize("mfr", _makers())
def test_a_picked_picture_becomes_the_slots_clip_on_every_maker(tmp_path, monkeypatch, mfr):
    where = {"pedretti": "update/pinball/assets/fh2/videos/%s.mp4", "bof": "video/%s.ogv"}.get(mfr, "video/%s.mp4")
    folder = _real_project(tmp_path, tuple(where % n for n in "ab"))
    photo = _photo(tmp_path / "mine" / "Me.png")
    with web_app(tmp_path, mfr=mfr, era="spike2" if mfr == "stern" else None) as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        assert w.call("video.row_menu", [rel])["still"] is True
        _pick(monkeypatch, tab, photo)
        assert w.call("video.choose", rel) is True                  # a dropped file comes this way too
        shown = _ready(w)
        assert (shown["rel"], shown["sw"], shown["sh"], shown["name"], shown["error"]) == (rel, 320, 240, "Me.png", "")
        assert shown["seconds"] == pytest.approx(2, abs=.05) and not shown["has_sound"] and not tab._assign.get(rel)
        assert os.path.isfile(shown["pic"]["path"]) and (shown["pic"]["w"], shown["pic"]["h"]) == (960, 540)
        kept = os.path.dirname(shown["pic"]["path"])
        assert w.call("video.still_use", dict(shown["spec"], move="pan", way="up")) is True
        _wait(w, lambda st: not st.get("still_clip") and tab._assign.get(rel))
        path = tab._assign[rel]
        assert path == os.path.join(str(folder), "Moving pictures", "Me (moving).mp4")
        got = _info(path)
        assert (got["width"], got["height"], got["r_frame_rate"], int(got["nb_read_frames"])) == (320, 240, "20/1", 40)
        assert _wait(w, lambda st: st["preview"].get("still_made"))
        for t in threading.enumerate():
            if t.name.startswith("pad-still-clip"):
                t.join(20)
        assert not os.path.exists(kept)

        assert w.call("video.still_open", rel) is True              # again: the picture and the move are back
        again = _ready(w)
        assert (again["name"], again["spec"]["move"], again["spec"]["way"]) == ("Me.png", "pan", "up")
        w.call("video.still_close")
        assert _still(w) is None
        w.call("video.undo")
        _wait(w, lambda st: not tab._assign.get(rel))


@pytest.mark.parametrize("name", ["video/a.mp4", "video/a.mov", "video/a.webm", "video/a.ogv"])
def test_the_build_takes_the_clip_in_every_kind_of_slot(tmp_path, name):
    from pinball_decryptor.core import video_slots
    folder = tmp_path / "p"
    os.makedirs(folder / "video")
    codec = {".webm": "libvpx-vp9", ".ogv": "libtheora"}.get(name[-5:] if name.endswith("webm") else name[-4:], "libx264")
    _ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=20:d=1", "-c:v", codec, "-pix_fmt", "yuv420p", folder / name)
    checksums.generate_checksums(str(folder))
    slots = video_slots.scan_video_slots(str(folder))
    slots = {s.rel_path: s for s in slots}
    made = _save(tmp_path, {"move": "zoom_in"})
    assert video_slots.stage_replacements(slots, {name: made}, trim_to_length=True, assets_dir=str(folder)) == (1, [])
    got = _info(str(folder / name))
    assert (got["width"], got["height"]) == (320, 240)
    assert video.probe_video_duration(str(folder / name)) == pytest.approx(1, abs=.1)
    _near(_frame(str(folder / name))[2](.5, .5), (127, 127, 60), 14)


def test_depth(tmp_path, monkeypatch, finder):
    folder = _real_project(tmp_path)
    photo = _photo(tmp_path / "mine" / "Me.png")
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        _pick(monkeypatch, tab, photo)
        w.call("video.still_open", rel)
        spec = dict(_ready(w)["spec"], move="depth", way="left")
        assert "subject" in w.call("video.still_use", spec)
        monkeypatch.setattr(cutout, "download_size", lambda: 224e6)
        assert w.call("video.still_depth") is False                 # it asks before it downloads
        assert (_still(w)["depth"]["state"], _still(w)["depth"]["mb"]) == ("ask", 224)
        monkeypatch.setitem(cut_window._at_work, "job", {"stop": threading.Event(), "source": "x/Other.png"})
        assert w.call("video.still_depth", True) is False and "Other.png" in _still(w)["depth"]["error"]
        cut_window._at_work["job"] = None
        monkeypatch.setattr(finder, "empty", True)
        assert w.call("video.still_depth", True) is True
        d = _wait(w, lambda st: st["still_clip"]["depth"]["state"] == "error")["still_clip"]["depth"]
        assert "no subject" in d["error"] and not d["retry"]
        monkeypatch.setattr(finder, "empty", False)
        assert w.call("video.still_depth", True) is True
        d = _wait(w, lambda st: st["still_clip"]["depth"]["state"] == "ready")["still_clip"]["depth"]
        assert all(os.path.isfile(p) for p in d["pics"]) and cut_window._at_work["job"] is None
        assert w.call("video.still_use", spec) is True
        _wait(w, lambda st: not st.get("still_clip") and tab._assign.get(rel))
        assert still_clip.find(str(folder), tab._assign[rel])["still"]["move"] == "depth"
        monkeypatch.setattr(cutout, "download_size", lambda: 0)
        w.call("video.still_open", rel)                             # and again: the subject is found by itself
        assert _wait(w, lambda st: st["still_clip"]["depth"]["state"] == "ready")


@pytest.mark.parametrize("when", ["read", "save", "depth"])
def test_closing_while_it_works(tmp_path, monkeypatch, finder, when):
    go, there = threading.Event(), threading.Event()
    folder = _real_project(tmp_path)
    photo = _photo(tmp_path / "mine" / "Me.png")

    def _slowly(real):
        def _slow(*a, **k):
            there.set()
            assert go.wait(20)
            return real(*a, **k)
        return _slow
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        _pick(monkeypatch, tab, photo)
        name = "layers" if when == "depth" else when
        monkeypatch.setattr(still_clip, name, _slowly(getattr(still_clip, name)))
        w.call("video.still_open", rel)
        kept = ""
        if when != "read":
            kept = os.path.dirname(_ready(w)["pic"]["path"])
            assert w.call("video.still_use" if when == "save" else "video.still_depth") is True
        assert there.wait(20)
        w.call("video.still_close")
        go.set()
        for t in threading.enumerate():
            if t.name.startswith("pad-still-clip"):
                t.join(20)
        w.drain()
        assert _still(w) is None and not tab._assign.get(rel) and not (kept and os.path.exists(kept))
        made = folder / "Moving pictures"
        assert not made.exists() or [n for n in os.listdir(made) if not n.startswith(".")] == []
        assert cut_window._at_work["job"] is None


def test_a_clip_is_picked_as_before_and_a_bad_picture_is_told(tmp_path, monkeypatch):
    folder = _real_project(tmp_path)
    clip = tmp_path / "mine" / "clip.mp4"
    os.makedirs(clip.parent)
    shutil.copy(folder / "video/a.mp4", clip)
    bad = clip.with_name("bad.png")
    bad.write_bytes(b"no picture")
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        _pick(monkeypatch, tab, str(clip))
        w.call("video.choose", rel)
        assert _still(w) is None and tab._assign[rel] == str(clip)
        _pick(monkeypatch, tab, str(bad))
        assert w.call("video.choose", rel) is True
        shown = _ready(w)
        assert shown["error"] and shown["pic"] is None and tab._assign[rel] == str(clip)
        assert w.call("video.still_use") is not True
        _pick(monkeypatch, tab, str(clip))
        assert w.call("video.still_pick") is False and "not a picture" in _still(w)["error"]
        _pick(monkeypatch, tab, "")
        assert w.call("video.still_pick") is False
        _pick(monkeypatch, tab, _photo(tmp_path / "mine" / "Me.png"))
        assert w.call("video.still_pick") is True
        assert _wait(w, lambda st: st["still_clip"]["pic"])["still_clip"]["error"] == ""


def test_with_another_theme_picked_the_clip_is_that_themes(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import scene_variants as SV
    folder = _real_project(tmp_path)
    put = {}
    monkeypatch.setattr(SV, "set_clip", lambda root, n, rel, path: put.update({(n, rel): path}))
    monkeypatch.setattr(SV, "set_clips", lambda root, n: {r: p for (m, r), p in put.items() if m == n})
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        monkeypatch.setattr(tab, "_video_theme", lambda: 2)
        _pick(monkeypatch, tab, _photo(tmp_path / "mine" / "Me.png"))
        assert w.call("video.choose", rel) is True
        _ready(w)
        assert w.call("video.still_use") is True
        _wait(w, lambda st: not st.get("still_clip"))
        assert os.path.basename(put[(2, rel)]) == "Me (moving).mp4" and not tab._assign.get(rel)
        assert w.call("video.still_open", rel) is True and _ready(w)["name"] == "Me.png"


def test_the_picture_types_are_the_images_tabs_own():
    from pinball_decryptor.core import image, still_clip
    assert still_clip.PICTURE_EXTS == tuple(e for e in image.REPLACEMENT_EXTS if e != ".ico")
