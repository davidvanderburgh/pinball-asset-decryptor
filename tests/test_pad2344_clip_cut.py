"""PAD-2344 Use part of a clip: a stretch of a clip, cropped to its slot, becomes the slot's replacement."""
import os
import shutil
import subprocess
import threading

import pytest

from pinball_decryptor.core import checksums, clip_cut, original_match, song_cut, staged_changes, video
from pinball_decryptor.core.registry import all_manufacturers, load_plugins
from tests.test_webui_video import _project, _rels, _scan, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
W, H, SECONDS = 320, 180, 5
pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
SLOTS = [(720, 540), (640, 480), (1366, 768), (1360, 768), (128, 32), (1280, 720)]


def _ff(*args):
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def _clip(path, w=W, h=H, seconds=SECONDS, sound=True, extra=(), pix="gbrp", more=""):
    """Red grows to the right, green grows downwards, and blue goes up by 50 every second."""
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    _ff("-f", "lavfi", "-i", "color=black:s=%dx%d:r=20:d=%s,format=%s,geq=r='255*X/W':g='255*Y/H':b='50*floor(T)'%s"
        % (w, h, seconds, pix, more),
        *(["-f", "lavfi", "-i", "sine=f=440:d=%s" % seconds] if sound else []), "-c:v", "ffv1", "-c:a", "pcm_s16le", *extra, path)
    return str(path)


def _frame(path, at=0.0):
    """``(w, h, pixel(fx, fy))`` of the frame at *at* seconds."""
    raw = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", path, "-ss", str(at), "-frames:v", "1", "-f", "image2pipe",
                          "-c:v", "ppm", "-"], stdout=subprocess.PIPE, check=True).stdout
    _magic, w, h, _top, data = raw.split(maxsplit=4) if raw[:2] == b"P6" else (0, 0, 0, 0, b"")
    w, h = int(w), int(h)
    data = raw[len(raw) - w * h * 3:]

    def pixel(fx, fy):
        n = 3 * (min(h - 1, int(fy * h)) * w + min(w - 1, int(fx * w)))
        return tuple(data[n:n + 3])
    return w, h, pixel


def _near(got, want, by=9):
    assert all(abs(a - b) <= by for a, b in zip(got, want)), (got, want)


def _has_sound(path):
    return subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", path, "-map", "0:a:0", "-f", "null", "-"],
                          stderr=subprocess.DEVNULL).returncode == 0


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    return _clip(tmp_path_factory.mktemp("clip") / "My clip.mkv")


# --------------------------------------------------------------------- the cut
@pytest.mark.parametrize("slot", SLOTS)
def test_the_part_is_the_box_and_the_stretch_and_fills_its_slot(tmp_path, clip, slot):
    before = open(clip, "rb").read()
    big = clip_cut.largest_box((W, H), slot)
    box = (0.0, 0.0, big[2] * .75, big[3] * .75)
    told = []
    path = clip_cut.save(clip, 1.5, 3.5, box, slot, str(tmp_path / "proj"), progress=told.append)
    assert path == str(tmp_path / "proj" / "Cut clips" / "My clip (part).mp4")
    assert video.probe_video_duration(path) == pytest.approx(2, abs=0.06) and _has_sound(path)
    assert told and told == sorted(told) and told[-1] <= 1
    w, h, at = _frame(path)
    assert w * slot[1] == h * slot[0]                               # the slot's shape, to the pixel
    for fx, fy in ((.1, .1), (.5, .5), (.9, .9)):
        _near(at(fx, fy), (255 * fx * box[2], 255 * fy * box[3], 50))
    _near(_frame(path, 1.0)[2](.5, .5)[2:], (100,))                 # 2.5 s into the clip
    info = video.detect_video_info(path)
    built = str(tmp_path / "built.mp4")
    info.width, info.height = slot
    assert video.transcode_video_to(path, built, info)[0]
    w, h, at = _frame(built, .5)
    assert (w, h) == slot                                           # and the build puts no bars round it
    _near(at(.97, .5), (255 * .97 * box[2], 255 * .5 * box[3], 100), 14)
    _near(at(.5, .97), (255 * .5 * box[2], 255 * .97 * box[3], 100), 14)
    assert open(clip, "rb").read() == before


def test_the_whole_picture_keeps_its_shape(tmp_path, clip):
    path = clip_cut.save(clip, 0, 1, None, (720, 540), str(tmp_path))
    w, h, at = _frame(path)
    assert (w, h) == (W, H)
    _near(at(.9, .9), (230, 230, 0))
    assert clip_cut.find(str(tmp_path), path)["box"] is None


def test_a_clip_filmed_upright_is_cut_as_it_is_shown(tmp_path):
    flat = _clip(tmp_path / "flat.mkv", seconds=1, sound=False)
    up = str(tmp_path / "up.mp4")
    _ff("-i", flat, "-c:v", "libx264", "-crf", "4", "-pix_fmt", "yuv420p", tmp_path / "flat.mp4")
    try:
        _ff("-display_rotation", "90", "-i", tmp_path / "flat.mp4", "-c", "copy", up)
    except subprocess.CalledProcessError:
        pytest.skip("this ffmpeg cannot mark a clip as turned")
    got = clip_cut.read(up)
    assert (got["w"], got["h"]) == (H, W)
    path = clip_cut.save(up, 0, 1, (0, 0, 1, 1), (H, W), str(tmp_path))
    w, h, at = _frame(path)
    assert (w, h) == (H, W)
    _near(at(.1, .1), _frame(up)[2](.1, .1), 12)
    _near(at(.9, .2), _frame(up)[2](.9, .2), 12)


def test_pixels_that_are_not_square(tmp_path):
    wide = _clip(tmp_path / "wide.mkv", w=160, h=120, seconds=1, more=",setsar=2")
    assert (clip_cut.read(wide)["w"], clip_cut.read(wide)["h"]) == (320, 120)
    path = clip_cut.save(wide, 0, 1, (.5, 0, .5, 1), (160, 120), str(tmp_path))
    w, h, at = _frame(path)
    assert (w, h) == (160, 120)
    _near(at(.5, .5), (191, 127, 0))


def test_a_silent_clip_stays_silent(tmp_path):
    path = clip_cut.save(_clip(tmp_path / "s.mkv", seconds=1, sound=False), 0, 1, None, (0, 0), str(tmp_path))
    assert video.probe_video_duration(path) and not _has_sound(path)


@pytest.mark.parametrize("slot_alpha", [True, False])
def test_see_through_only_where_the_slot_is(tmp_path, slot_alpha):
    src = str(tmp_path / "a.mov")
    _ff("-f", "lavfi", "-i", "color=red@0.5:s=160x90:r=20:d=1,format=yuva444p10le", "-c:v", "prores_ks", "-profile:v", "4444",
        "-pix_fmt", "yuva444p10le", src)
    path = clip_cut.save(src, 0, 1, (0, 0, .75, 1), (120, 90), str(tmp_path), slot_alpha=slot_alpha)
    assert os.path.splitext(path)[1] == (".mov" if slot_alpha else ".mp4")
    assert bool(video.detect_video_info(path).has_alpha) is slot_alpha


def test_no_file_is_ever_written_over(tmp_path, clip):
    proj = str(tmp_path)
    one, two = (clip_cut.save(clip, 0, .5, None, (320, 240), proj) for _ in range(2))
    again = clip_cut.save(two, 0, .3, None, (320, 240), proj)       # a part of a part keeps the clip's name
    assert [os.path.basename(p) for p in (one, two, again)] == [
        "My clip (part).mp4", "My clip (part) 2.mp4", "My clip (part) 3.mp4"]


def test_stopping_leaves_nothing(tmp_path, clip):
    asked = []
    assert clip_cut.save(clip, 0, 5, None, (1366, 768), str(tmp_path), cancelled=lambda: asked.append(1) or True) is None
    assert asked and os.listdir(tmp_path / "Cut clips") == []


def test_what_went_wrong_is_said(tmp_path, clip, monkeypatch):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a clip" * 100)
    with pytest.raises(clip_cut.CutError, match="no picture PAD can read"):
        clip_cut.read(str(junk))
    (tmp_path / "a.cdmd").write_bytes(b"x")
    with pytest.raises(clip_cut.CutError, match="cannot be cut here"):
        clip_cut.read(str(tmp_path / "a.cdmd"))
    with pytest.raises(clip_cut.CutError, match="nothing left between"):
        clip_cut.save(clip, 1, 1.01, None, (320, 240), str(tmp_path))
    with pytest.raises(clip_cut.CutError, match="nothing left in the box"):
        clip_cut.save(clip, 1, 2, (0, 0, 0, 0), (320, 240), str(tmp_path))
    monkeypatch.setattr(video, "find_ffmpeg", lambda: None)
    with pytest.raises(clip_cut.CutError, match="needs ffmpeg"):
        clip_cut.read(clip)


# --------------------------------------------------------------------- going back to a cut
def test_a_moved_project_finds_its_cuts(tmp_path, clip):
    old, new = tmp_path / "old", tmp_path / "new"
    box = clip_cut.largest_box((W, H), (4, 3))
    cut = clip_cut.save(clip, 1, 2, box, (640, 480), str(old))
    got = clip_cut.find(str(old), cut)
    assert got["source"] == os.path.normpath(clip) and (got["start"], got["end"]) == (1, 2) and got["box"] == pytest.approx(box)
    staged_changes.save(str(old), {"video": {"video/a.mp4": cut}})
    shutil.move(str(old), str(new))
    there = staged_changes.load(str(new))["video"]["video/a.mp4"]
    assert there == str(new / "Cut clips" / "My clip (part).mp4") and clip_cut.find(str(new), there)["box"] == got["box"]
    assert clip_cut.find(str(new), clip) is None
    (new / "Cut clips" / song_cut.INDEX).write_text("[]")
    assert clip_cut.find(str(new), there) is None


def test_the_cuts_are_not_game_files():
    assert checksums.CUT_CLIPS_DIR in checksums.NON_ASSET_DIRS and checksums.CUT_CLIPS_DIR in original_match._EXTRACT_SKIP


# --------------------------------------------------------------------- the window
def _tab(w):
    return w.window.service("video")


def _cut(w):
    return w.state("video").get("clip_cut")


def _ready(w):
    return _wait(w, lambda st: st.get("clip_cut") and not st["clip_cut"]["busy"])["clip_cut"]


def _real_project(tmp_path, names=("video/a.mp4", "video/b.mp4")):
    """A project whose first clip is a real one, 2 seconds of 320x240."""
    folder = _project(tmp_path, names)
    _ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=20:d=2", "-c:v",
        "libtheora" if names[0].endswith(".ogv") else "libx264", "-pix_fmt", "yuv420p", folder / names[0])
    checksums.generate_checksums(str(folder))
    return folder


def _makers():
    load_plugins()
    return [m.key for m in all_manufacturers() if m.capabilities.replace_video]


@pytest.mark.parametrize("mfr", _makers())
def test_a_part_goes_in_the_slot_on_every_maker(tmp_path, monkeypatch, clip, mfr):
    where = {"pedretti": "update/pinball/assets/fh2/videos/%s.mp4", "bof": "video/%s.ogv"}.get(mfr, "video/%s.mp4")
    names = [where % n for n in "ab"]
    folder = _real_project(tmp_path, names)
    with web_app(tmp_path, mfr=mfr, era="spike2" if mfr == "stern" else None) as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        monkeypatch.setattr(tab, "_cc_ask", lambda rel: clip)
        assert w.call("video.row_menu", [rel])["cut"] is True
        assert w.call("video.clipcut_open", rel) is True            # no replacement yet: it asks for a clip
        shown = _ready(w)
        assert (shown["rel"], shown["sw"], shown["sh"], shown["name"]) == (rel, 320, 240, "My clip.mkv")
        c = shown["clip"]
        assert (c["w"], c["h"], c["start"]) == (W, H, 0) and c["end"] == pytest.approx(2, abs=0.05)
        assert c["box"] == pytest.approx([.125, 0, .75, 1]) and not c["whole"]
        assert "handles" not in shown["error"]
        assert w.call("video.clipcut_use", 1.0, 3.0, [0.25, 0, .75, 1]) is True
        _wait(w, lambda st: not st.get("clip_cut") and tab._assign.get(rel))
        path = tab._assign[rel]
        assert path == os.path.join(str(folder), "Cut clips", "My clip (part).mp4")
        assert w.state("video")["preview"]["cut"] is True
        width, height, at = _frame(path)
        assert (width, height) == (320, 240)
        _near(at(.5, .5), (255 * .625, 127, 50))

        assert w.call("video.clipcut_open", rel) is True            # and again: the clip, the stretch and the box are back
        again = _ready(w)["clip"]
        assert again["path"] == os.path.normpath(clip) and (again["start"], again["end"]) == (1, 3)
        assert again["box"] == pytest.approx([0.25, 0, .75, 1])
        w.call("video.clipcut_close")
        assert _cut(w) is None
        w.call("video.undo")
        _wait(w, lambda st: not tab._assign.get(rel))


def test_a_clip_that_cannot_be_read_and_another(tmp_path, monkeypatch, clip):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"nothing" * 50)
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        monkeypatch.setattr(tab, "_cc_ask", lambda rel: str(junk))
        w.call("video.clipcut_open", rel)
        shown = _ready(w)
        assert "no picture" in shown["error"] and shown["clip"] is None
        assert w.call("video.clipcut_use", 0, 1, None) is not True
        monkeypatch.setattr(tab, "_cc_ask", lambda rel: "")
        assert w.call("video.clipcut_pick") is False                # nothing picked: the window stays as it is
        monkeypatch.setattr(tab, "_cc_ask", lambda rel: clip)
        assert w.call("video.clipcut_pick") is True
        assert _wait(w, lambda st: st["clip_cut"]["clip"])["clip_cut"]["error"] == ""


@pytest.mark.parametrize("when", ["read", "save"])
def test_closing_while_it_works(tmp_path, monkeypatch, clip, when):
    go, there = threading.Event(), threading.Event()
    real = getattr(clip_cut, when)

    def _slow(*a, **k):
        there.set()
        assert go.wait(20)
        return real(*a, **k)
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        monkeypatch.setattr(tab, "_cc_ask", lambda rel: clip)
        monkeypatch.setattr(clip_cut, when, _slow)
        w.call("video.clipcut_open", rel)
        if when == "save":
            _ready(w)
            assert w.call("video.clipcut_use", 0, 5, None) is True
        assert there.wait(20)
        w.call("video.clipcut_close")
        go.set()
        for t in threading.enumerate():
            if t.name in ("pad-clip-cut-read", "pad-clip-cut-save"):
                t.join(20)
        w.drain()
        assert _cut(w) is None and not tab._assign.get(rel)
        cuts = folder / "Cut clips"
        assert not cuts.exists() or os.listdir(cuts) == []


def test_not_with_another_theme_picked(tmp_path, monkeypatch):
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        monkeypatch.setattr(_tab(w), "_video_theme", lambda: 2)
        assert w.call("video.row_menu", [rel])["cut"] is False and w.call("video.clipcut_open", rel) is False


# --------------------------------------------------------------------- the box
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_box_stays_in_the_picture_and_in_shape(tmp_path):
    shutil.copy(os.path.join(JS, "core", "cropbox.js"), tmp_path / "cropbox.mjs")
    (tmp_path / "t.mjs").write_text("""
import assert from "node:assert";
import { kOf, largest, moved, pulled, whole } from "./cropbox.mjs";
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
for (const [w, h, sw, sh] of [[1280, 720, 720, 540], [640, 480, 1366, 768], [720, 1280, 128, 32], [1920, 1080, 1920, 1080], [500, 300, 0, 0]]) {
  const k = kOf(w, h, sw, sh); let b = largest(k);
  assert.ok(Math.abs(Math.max(b[2], b[3]) - 1) < 1e-9);
  for (let i = 0; i < 4000; i++) {
    const c = ["nw", "ne", "sw", "se", ""][Math.floor(rnd() * 5)], dx = (rnd() - 0.5) * 1.5, dy = (rnd() - 0.5) * 1.5, was = b;
    b = c ? pulled(b, c, dx, dy, k) : moved(b, dx, dy);
    assert.ok(b[0] > -1e-9 && b[1] > -1e-9 && b[0] + b[2] < 1 + 1e-9 && b[1] + b[3] < 1 + 1e-9, String(b));
    assert.ok(Math.abs(b[2] - b[3] * k) < 1e-9 && b[2] > 0.02 && b[3] > 0.02, String(b));
    if (c) {                                              // the corner across from the one pulled has not moved
      const x = (v) => (c[1] === "w" ? v[0] + v[2] : v[0]), y = (v) => (c[0] === "n" ? v[1] + v[3] : v[1]);
      assert.ok(Math.abs(x(b) - x(was)) < 1e-9 && Math.abs(y(b) - y(was)) < 1e-9);
    } else assert.deepEqual(b.slice(2), was.slice(2));
  }
}
assert.deepEqual(largest(kOf(1280, 720, 720, 540)), [0.125, 0, 0.75, 1]);
assert.deepEqual(whole(1280, 720, 720, 540), [0, 67.5, 720, 405]);
""")
    subprocess.run(["node", str(tmp_path / "t.mjs")], check=True)
