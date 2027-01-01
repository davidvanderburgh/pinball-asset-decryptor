"""PAD-2462 Cut out a subject: everything but the person or thing in a picture or clip becomes see-through."""
import base64
import io
import json
import os
import subprocess
import sys
import threading

import numpy as np
import pytest

from pinball_decryptor.core import checksums, cutout, image, video
from pinball_decryptor.core.registry import all_manufacturers, load_plugins
from tests import test_webui_video as tv
from tests.test_pad1547_pixel_edit import _settled, _wait
from tests.webui_harness import web_app

Image = pytest.importorskip("PIL.Image")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
needs_ffmpeg = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")
PNG, JPG = "images/logo.png", "images/backdrop.jpg"
RED, GREEN = (210, 30, 30), (20, 200, 40)
load_plugins()


def _photo(size=(320, 240)):
    """A red subject in the middle of a green background."""
    im = Image.new("RGB", size, GREEN)
    w, h = size
    im.paste(RED, (w // 4, h // 4, w * 3 // 4, h * 3 // 4))
    return im


class Finder:
    """In the cutter's place: the subject is what is more red than green."""
    seconds = 0.01
    card = None
    hold = None                     # an Event the work waits for
    there = threading.Event()

    def __init__(self, files, cancel=None, log=None):
        self.cancel = cancel

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def mask(self, im):
        Finder.there.set()
        if Finder.hold is not None:
            assert Finder.hold.wait(20)
        if self.cancel and self.cancel():
            raise cutout.Cancelled()
        a = np.asarray(im.convert("RGB")).astype(int)
        return (a[..., 0] > a[..., 1]).astype(np.float32)

    def small(self, im):
        return self.mask(im.convert("RGB").resize((cutout.SIDE, cutout.SIDE), Image.BILINEAR))


@pytest.fixture(autouse=True)
def _finder(monkeypatch):
    Finder.hold = None
    Finder.there.clear()
    monkeypatch.setattr(cutout, "Running", Finder)
    monkeypatch.setattr(cutout, "problem", lambda: "")
    monkeypatch.setattr(cutout, "download_size", lambda: 0)
    monkeypatch.setattr(cutout, "ensure", lambda *a, **k: ("lib", "model"))


# ------------------------------------------------------------ the engine
def test_offered_to_every_maker_with_replace_images():
    for m in all_manufacturers():
        assert cutout.offered(m) == bool(m.capabilities.replace_image), m.key


def test_the_background_is_gone_from_the_file_not_only_hidden():
    im = _photo()
    mask = Finder(None).mask(im)
    mask[60, 100:200] = 0.5                                        # a soft edge
    out = np.asarray(cutout.matte(im, mask))
    assert tuple(out[0, 0]) == (0, 0, 0, 0)
    assert tuple(out[120, 160]) == RED + (255,)
    assert 120 < out[60, 150, 3] < 135
    solid = np.asarray(cutout.matte(im, mask, (255, 255, 255)))
    assert solid.shape[2] == 3 and tuple(solid[0, 0]) == (255, 255, 255) and tuple(solid[120, 160]) == RED


def test_the_soft_edge_loses_the_background_colour():
    rgb = np.zeros((80, 80, 3), np.uint8)
    share = np.clip((np.arange(80) - 30) / 20, 0, 1)                # green to red over 20 pixels
    rgb[:] = np.rint(np.array(RED) * share[:, None] + np.array(GREEN) * (1 - share[:, None]))
    mask = np.broadcast_to(share, (80, 80)).astype(np.float32)
    out = np.asarray(cutout.matte(Image.fromarray(rgb), mask)).astype(int)
    assert abs(out[40, 40, :3] - RED).max() < 60 < abs(rgb[40, 40].astype(int) - RED).max()


def test_what_was_see_through_stays_so():
    im = _photo().convert("RGBA")
    im.paste((0, 0, 0, 0), (150, 110, 170, 130))
    assert np.asarray(cutout.matte(im, np.ones((240, 320), np.float32)))[120, 160, 3] == 0


def test_a_haze_of_a_percent_goes():
    assert list(cutout.settled(np.array([0.02, 0.5, 0.98]))) == pytest.approx([0, 0.5, 1])


def test_no_file_is_written_over_and_the_folder_is_not_game_files(tmp_path):
    im = Image.new("RGBA", (4, 4))
    names = [os.path.basename(cutout.save(im, str(tmp_path), "C:/x/Me.jpg")) for _ in range(2)]
    assert names == ["Me (cut out).png", "Me (cut out) 2.png"]
    again = cutout.save(im, str(tmp_path), str(tmp_path / names[0]))
    assert os.path.basename(again) == "Me (cut out) 3.png"
    assert checksums.CUTOUTS_DIR in checksums.NON_ASSET_DIRS


@pytest.mark.parametrize("ext", [".jpg", ".bmp", ".png"])
def test_a_built_slot_never_shows_the_old_background(tmp_path, ext):
    """Any see-through picture, also one that still has colours under its see-through part."""
    src, slot, dst = tmp_path / "s.png", tmp_path / ("slot" + ext), tmp_path / ("out" + ext)
    im = _photo().convert("RGBA")
    im.putalpha(Image.fromarray((Finder(None).mask(im) * 255).astype(np.uint8)))
    im.save(src)
    Image.new("RGBA" if ext == ".png" else "RGB", (160, 120), (9, 9, 9)).save(slot)
    ok, why = image.transcode_image_to(str(src), str(dst), image.detect_image_info(str(slot)))
    assert ok, why
    with Image.open(dst) as out:
        out = out.convert("RGBA")
        assert out.size == (160, 120)
        r, g, b, a = out.getpixel((4, 4))
        assert a == 0 if ext == ".png" else max(r, g, b) < 12
        assert out.getpixel((80, 60))[0] > 190


# ------------------------------------------------------------ clips
def _ff(*args):
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def _film(path, seconds=1):
    """The red subject on green, with sound."""
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    _ff("-f", "lavfi", "-i", "color=0x14C828:s=320x240:r=20:d=%s,drawbox=x=80:y=60:w=160:h=120:color=0xD21E1E:t=fill" % seconds,
        "-f", "lavfi", "-i", "sine=f=440:d=%s" % seconds, "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p",
        "-c:a", "aac", path)


SEE_THROUGH = {
    "prores.mov": ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"],
    "vp8.webm": ["-c:v", "libvpx", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0"],
    "vp9.webm": ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p"],
}


def _slot(path, kind):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    _ff("-f", "lavfi", "-i", "color=blue@0.5:s=320x240:r=20:d=1,format=rgba", *SEE_THROUGH[kind], path)


def _rgba(path):
    info = video.detect_video_info(str(path))
    raw = subprocess.run([video.find_ffmpeg(), "-v", "error", *video.alpha_reader_args(info), "-ss", "0.4", "-i", str(path),
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(info.height, info.width, 4)


@needs_ffmpeg
@pytest.mark.parametrize("best", [False, True])
@pytest.mark.parametrize("kind", sorted(SEE_THROUGH))
def test_a_cut_clip_is_still_see_through_once_built(tmp_path, kind, best):
    film, slot = tmp_path / "film.mp4", tmp_path / kind
    _film(film)
    _slot(slot, kind)
    info = video.detect_video_info(str(slot))
    assert info.has_alpha
    plan = cutout.plan_clip(str(film), (info.width, info.height), info.fps)
    seen = []
    cut = cutout.cut_clip(str(film), str(tmp_path), plan, None, lambda n, each: seen.append(n))
    assert seen[-1] == plan["frames"] == 20
    got = _rgba(cut)
    assert got[10, 10, 3] == 0 and got[120, 160, 3] == 255 and abs(got[120, 160, :3].astype(int) - RED).max() < 12
    built = tmp_path / ("built_" + kind)
    ok, why = video.transcode_video_to(cut, str(built), info, best_quality=best)
    assert ok, why
    after = video.detect_video_info(str(built))
    assert after.has_alpha and after.vcodec == info.vcodec
    got = _rgba(built)
    assert got[10, 10, 3] < 6 and got[120, 160, 3] > 249


@needs_ffmpeg
def test_a_clip_is_made_no_bigger_or_faster_than_its_slot(tmp_path):
    _film(tmp_path / "f.mp4")
    plan = cutout.plan_clip(str(tmp_path / "f.mp4"), (160, 120), 10)
    assert (plan["w"], plan["h"], plan["fps"], plan["frames"]) == (160, 120, 10, 10)
    plan = cutout.plan_clip(str(tmp_path / "f.mp4"), (1920, 1080), 60)
    assert (plan["w"], plan["h"], plan["fps"]) == (320, 240, 20)


@needs_ffmpeg
def test_stopping_a_clip_leaves_nothing(tmp_path):
    _film(tmp_path / "f.mp4")
    seen = []
    with pytest.raises(cutout.Cancelled):
        cutout.cut_clip(str(tmp_path / "f.mp4"), str(tmp_path), cutout.plan_clip(str(tmp_path / "f.mp4")), None,
                        lambda n, each: seen.append(n), lambda: len(seen) >= 3)
    assert os.listdir(tmp_path / "Cut outs") == []


# ------------------------------------------------------------ the Images tab
def _pictures(tmp_path):
    root = tmp_path / "proj"
    (root / "images").mkdir(parents=True)
    Image.new("RGBA", (64, 64), (0, 0, 255, 100)).save(root / PNG)
    Image.new("RGB", (64, 64), (0, 0, 255)).save(root / JPG)
    checksums.generate_checksums(str(root))
    _photo().save(tmp_path / "Me.png")
    return str(root)


def _open_images(w, root):
    w.run(lambda: w.window.write_assets_var.set(root))
    w.call("images.scan")
    _wait(w, _settled)
    return w.window.service("images")


@pytest.fixture
def images(tmp_path):
    root = _pictures(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        yield w, root, _open_images(w, root), str(tmp_path / "Me.png")


def _state(w, state, tab="images"):
    wait = _wait if tab == "images" else tv._wait
    return wait(w, lambda st: (st.get("cutout") or {}).get("state") == state)["cutout"]


def _gone(w, tab="images"):
    wait = _wait if tab == "images" else tv._wait
    wait(w, lambda st: not (st.get("cutout") or {}).get("open"))


def _page_mask(c, more=()):
    """What the page sends back: the mask it was given, with the boxes *more* painted in."""
    with Image.open(c["pic"]["mask"]) as im:
        a = im.convert("RGBA").getchannel("A")
    for box in more:
        a.paste(255, box)
    out = Image.new("RGBA", a.size, (255, 255, 255, 0))
    out.putalpha(a)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_a_photo_is_cut_brushed_and_becomes_the_replacement(images):
    w, root, tab, photo = images
    tab._assignments[PNG] = photo
    assert any("Cut out the subject" in (it.get("label") or "") for it in w.call("images.menu", PNG, [PNG]))
    assert w.call("images.cutout_open", PNG) is True
    c = _state(w, "edit")
    assert (c["name"], c["clear"], c["pic"]["w"], c["pic"]["empty"]) == ("Me.png", True, 320, False)
    folder = os.path.dirname(c["pic"]["mask"])
    assert w.call("images.cutout_use", _page_mask(c, [(0, 0, 20, 20)])) is True
    _gone(w)
    path = tab._assignments[PNG]
    assert path == os.path.join(root, "Cut outs", "Me (cut out).png")
    with Image.open(path) as im:
        assert im.getpixel((5, 5)) == GREEN + (255,)                # brushed back in
        assert im.getpixel((300, 5)) == (0, 0, 0, 0) and im.getpixel((160, 120)) == RED + (255,)
    assert not os.path.exists(folder)
    assert os.path.normpath(staged_picks(root)["image"][PNG]).endswith(os.path.join("Cut outs", "Me (cut out).png"))
    w.call("images.scan")                                           # its folder is not game pictures
    assert _wait(w, _settled)["total"] == 2


def staged_picks(root):
    with open(os.path.join(root, ".staged_changes.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize("behind, corner", [("", (0, 0, 0)), ("white", (255, 255, 255)), ("#1e6fd9", (30, 111, 217))])
def test_a_jpeg_slot_gets_a_colour_behind(images, behind, corner):
    w, root, tab, photo = images
    tab._assignments[JPG] = photo
    w.call("images.cutout_open", JPG)
    c = _state(w, "edit")
    assert c["clear"] is False
    w.call("images.cutout_use", _page_mask(c), behind)
    _gone(w)
    with Image.open(tab._assignments[JPG]) as im:
        assert im.mode == "RGB" and im.getpixel((2, 2)) == corner


def test_the_games_own_picture_can_be_cut_too(images):
    w, root, tab, _photo_path = images
    assert w.call("images.cutout_open", PNG) is True
    assert _state(w, "edit")["name"] == "logo.png"
    w.call("images.cutout_close")
    assert not w.state("images")["cutout"]["open"] and PNG not in tab._assignments


def test_a_mask_that_does_not_fit_is_said_and_the_window_stays(images):
    w, _root, tab, photo = images
    tab._assignments[PNG] = photo
    w.call("images.cutout_open", PNG)
    _state(w, "edit")
    buf = io.BytesIO()
    Image.new("RGBA", (5, 5)).save(buf, "PNG")
    w.call("images.cutout_use", base64.b64encode(buf.getvalue()).decode())
    st = _wait(w, lambda s: s["cutout"].get("error"))["cutout"]
    assert st["state"] == "edit" and st["open"] and tab._assignments[PNG] == photo


@pytest.mark.parametrize("how", ["close", "stop"])
def test_leaving_while_it_works_changes_nothing(images, how):
    w, root, tab, photo = images
    tab._assignments[PNG] = photo
    Finder.hold = threading.Event()
    w.call("images.cutout_open", PNG)
    assert Finder.there.wait(20)
    w.call("images.cutout_close" if how == "close" else "images.cutout_cancel")
    Finder.hold.set()
    for t in threading.enumerate():
        if t.name == "pad-cutout":
            t.join(20)
    _gone(w)
    assert tab._assignments[PNG] == photo and not os.path.exists(os.path.join(root, "Cut outs"))
    Finder.hold = None
    assert w.call("images.cutout_open", PNG) is True                # and it can be done again
    _state(w, "edit")


def test_asks_before_it_downloads_and_says_what_went_wrong(images, monkeypatch):
    w, _root, tab, photo = images
    monkeypatch.setattr(cutout, "download_size", lambda: 224e6)

    def _no(*a, **k):
        raise cutout.CutoutError("No connection.")
    monkeypatch.setattr(cutout, "ensure", _no)
    w.call("images.cutout_open", PNG)
    assert _state(w, "ask")["size"] == 224
    w.call("images.cutout_start")
    c = _state(w, "error")
    assert c["error"] == "No connection." and c["retry"] is True
    monkeypatch.setattr(cutout, "ensure", lambda *a, **k: ("lib", "model"))
    w.call("images.cutout_start")
    _state(w, "edit")


def test_a_pc_that_cannot_run_it_is_told(images, monkeypatch):
    w = images[0]
    monkeypatch.setattr(cutout, "problem", lambda: "This PC cannot.")
    w.call("images.cutout_open", PNG)
    c = _state(w, "error")
    assert c["error"] == "This PC cannot." and not c["retry"]


# ------------------------------------------------------------ the Video tab
@needs_ffmpeg
def test_a_clip_slot_that_plays_see_through_video(tmp_path, monkeypatch):
    folder = tv._project(tmp_path, ("video/fly.mov", "video/plain.mp4"))
    _slot(folder / "video/fly.mov", "prores.mov")
    _film(folder / "video/plain.mp4")
    checksums.generate_checksums(str(folder))
    film = tmp_path / "mine" / "My film.mp4"
    _film(film)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rels = tv._rels(tv._scan(w, folder))
        fly, plain = (next(r for r in rels if n in r) for n in ("fly", "plain"))
        tab = w.window.service("video")
        assert not w.call("video.row_menu", [fly])["cutout"]        # nothing of the user's in it yet
        tab._assign[fly] = tab._assign[plain] = str(film)
        assert w.call("video.row_menu", [fly])["cutout"] is True
        assert not w.call("video.row_menu", [plain])["cutout"]
        assert w.call("video.cutout_open", plain) is False
        assert w.call("video.cutout_open", fly) is True
        c = _state(w, "try", "video")
        assert c["clip"]["frames"] == 20 and c["clip"]["minutes"] == 1 and (c["pic"]["w"], c["pic"]["h"]) == (320, 240)
        Finder.hold = threading.Event()
        Finder.there.clear()
        assert w.call("video.cutout_clip") is True
        assert Finder.there.wait(20)
        w.call("video.cutout_close")                                # it carries on without its window
        assert w.state("video")["cutout"]["open"] is False
        assert w.chips() == {"cutout": "work"}
        assert w.call("dock.open", "cutout") is True
        assert _state(w, "clip", "video")["open"] is True
        w.call("video.cutout_close")
        Finder.hold.set()
        tv._wait(w, lambda st: tab._assign.get(fly) != str(film))
        assert tab._assign[fly] == os.path.join(str(folder), "Cut outs", "My film (cut out).mov")
        assert _rgba(tab._assign[fly])[5, 5, 3] == 0
        assert w.chips() == {"cutout": "done"}
        w.window.select_tab("images")
        assert w.call("dock.open", "cutout") is True and w.chips() == {}        # it leads to the slot
        assert w.state("shell")["tab"] == "video"
        w.call("video.undo")
        assert tab._assign[fly] == str(film)

        closed = threading.Event()

        def broken(*_a, **_k):
            closed.wait(20)
            raise RuntimeError("no such model")
        monkeypatch.setattr(cutout, "cut_clip", broken)
        assert w.call("video.cutout_open", fly) is True
        _state(w, "try", "video")
        assert w.call("video.cutout_clip") is True
        w.call("video.cutout_close")
        closed.set()
        tv._wait(w, lambda st: w.chips() == {"cutout": "failed"})
        assert w.call("dock.open", "cutout") is True                # its window says why
        c = w.state("video")["cutout"]
        assert c["open"] and "no such model" in c["error"]


@needs_ffmpeg
def test_one_cutter_at_a_time(tmp_path):
    from pinball_decryptor.webui import cutout as window
    root = _pictures(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        _open_images(w, root)
        window._at_work["job"] = {"source": "C:/x/Long film.mp4", "stop": threading.Event()}
        try:
            w.call("images.cutout_open", PNG)
            c = _state(w, "error")
            assert "Long film.mp4" in c["error"] and c["retry"]
        finally:
            window._at_work["job"] = None
        w.call("images.cutout_start")
        _state(w, "edit")


# ------------------------------------------------------------ packaging
def test_the_worker_is_reached_from_the_packaged_app():
    with open(os.path.join(ROOT, "installer", "pyinstaller_entry.py"), encoding="utf-8") as f:
        assert "--cutout-worker" in f.read()


def test_the_worker_says_why_it_cannot_start(tmp_path):
    """The real helper process, with files that are not a library or a model."""
    for name in ("lib.dll", "model.onnx"):
        (tmp_path / name).write_bytes(b"no")
    p = subprocess.run([sys.executable, "-m", "pinball_decryptor.core.cutout", str(tmp_path / "lib.dll"),
                        str(tmp_path / "model.onnx")], input=b"{}\n" + bytes(cutout.SIDE ** 2 * 3), capture_output=True, timeout=60, cwd=ROOT)
    assert "failed" in json.loads(p.stdout)["error"]


def test_the_window_is_on_both_tabs():
    for name in ("images", "video"):
        with open(os.path.join(JS, "tabs", name + ".js"), encoding="utf-8") as f:
            assert 'ns="%s"' % name in f.read().split("<${CutoutModal}")[1][:60]
