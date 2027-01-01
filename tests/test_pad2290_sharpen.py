"""PAD-2290: small replacements sharpened by a local AI upscaler.  The tool is
faked here (it needs a graphics card and a 45 MB download); what is tested is
everything around it: when it is used, what it is handed, what happens when it
fails, and the tick box on the Video and Images tabs."""

import io
import os
import stat
import sys
import time
import zipfile

import pytest

from pinball_decryptor.core import image_slots, sharpen, video_slots
from tests import test_webui_images as IT
from tests.test_video_slots import _make_testsrc
from tests.webui_harness import web_app

Image = pytest.importorskip("PIL.Image")

RED = (200, 30, 30)


@pytest.fixture(autouse=True)
def _library(tmp_path, monkeypatch):
    from pinball_decryptor.core import tag_library
    monkeypatch.setattr(tag_library, "LIBRARY_FILE",
                        str(tmp_path / "tag_library.json"))
    monkeypatch.setattr(sharpen.Want, "_refused", (0.0, ""))


@pytest.fixture
def tool(monkeypatch):
    """A tool that is there and makes every picture bigger in plain red."""
    calls = []

    def enlarge(images, work, model, scale, cancel, tick=None, show=None):
        calls.append((model, scale, [im.size for im in images]))
        out = os.path.join(work, "out")
        os.makedirs(out, exist_ok=True)
        paths = []
        for i, im in enumerate(images):
            p = os.path.join(out, "%05d.png" % i)
            big = im.resize((im.width * scale, im.height * scale))
            red = Image.new("RGB", big.size, RED)
            if big.mode == "RGBA":
                red.putalpha(big.getchannel("A"))
            red.save(p)
            paths.append(p)
            if show is not None:
                was = os.path.join(work, "was%05d.png" % i)
                im.save(was)
                show(i, was, p)
        if tick is not None:
            tick(len(images))
        return paths
    monkeypatch.setattr(sharpen, "_enlarge", enlarge)
    monkeypatch.setattr(sharpen, "installed", lambda: True)
    monkeypatch.setattr(sharpen, "ready", lambda: True)
    monkeypatch.setattr(sharpen, "supported", lambda: True)
    monkeypatch.setattr(sharpen, "prepare", lambda *a, **k: (True, ""))
    return calls


def _broken(monkeypatch, why="the graphics card ran out of memory"):
    def enlarge(*_a, **_k):
        raise sharpen.Failed(why)
    monkeypatch.setattr(sharpen, "_enlarge", enlarge)


def _reddish(rgb):
    return rgb[0] > 150 and rgb[1] < 90 and rgb[2] < 90


def _picture_project(tmp_path, slot=(200, 100), pick=(50, 25)):
    assets = tmp_path / "proj"
    (assets / "images").mkdir(parents=True)
    Image.new("RGB", slot, (0, 0, 0)).save(assets / "images" / "a.png")
    rep = tmp_path / "rep.png"
    Image.new("RGB", pick, (0, 0, 255)).save(rep)
    slots = {s.rel_path: s for s in image_slots.scan_image_slots(str(assets))}
    return str(assets), slots, str(rep)


# ------------------------------------------------------------- when it is used
def test_only_a_real_enlargement_is_worth_it():
    assert sharpen.worth_it((320, 180), (1360, 768))
    assert not sharpen.worth_it((1360, 768), (1360, 768))
    assert not sharpen.worth_it((1920, 1080), (1360, 768))
    assert not sharpen.worth_it((1280, 720), (1360, 768))   # hardly any
    # what counts is how far it can grow inside the slot
    assert not sharpen.worth_it((1360, 100), (1360, 768))
    assert not sharpen.worth_it(None, (10, 10))
    assert not sharpen.worth_it((0, 0), (10, 10))


def test_offered_to_every_maker_with_clips_or_pictures(manufacturers_by_key):
    for key, mfr in manufacturers_by_key.items():
        caps = mfr.capabilities
        assert sharpen.offered(mfr) == bool(
            caps.replace_video or caps.replace_image), key


def test_every_computer_has_a_pinned_download():
    from pinball_decryptor.core import payloads
    for name in ("sharpen-windows", "sharpen-linux", "sharpen-macos"):
        p = payloads.HOST_PAYLOADS[name]
        assert len(p.sha256) == 64 and p.size > 10_000_000, name


# ------------------------------------------------------------------ unpacking
def _zip(tmp_path, exe, extra=()):
    p = tmp_path / "tool.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("pkg/" + exe, b"program")
        z.writestr("pkg/models/realesr-animevideov3-x2.bin", b"m")
        z.writestr("pkg/models/realesrgan-x4plus.param", b"m")
        z.writestr("pkg/input.jpg", b"not needed")
        z.writestr("../../escape.txt", b"no")
        for name in extra:
            z.writestr(name, b"x")
    return str(p)


def test_unpack_takes_only_what_is_needed(tmp_path):
    folder = tmp_path / "cache" / "sharpen-1"
    exe = os.path.basename(sharpen._exe(""))
    sharpen._unpack(_zip(tmp_path, exe), str(folder))
    got = sorted(os.path.relpath(os.path.join(d, f), folder)
                 .replace(os.sep, "/")
                 for d, _s, fs in os.walk(folder) for f in fs)
    assert got == sorted([exe, "models/realesr-animevideov3-x2.bin",
                          "models/realesrgan-x4plus.param"])
    if sys.platform != "win32":
        assert os.stat(folder / exe).st_mode & stat.S_IXUSR
    assert os.listdir(tmp_path / "cache") == ["sharpen-1"]


def test_a_download_without_the_program_is_refused(tmp_path):
    with pytest.raises(sharpen.Failed):
        sharpen._unpack(_zip(tmp_path, "something-else"),
                        str(tmp_path / "cache" / "t"))
    assert os.listdir(tmp_path / "cache") == []


# ---------------------------------------------------------------- the program
FAKE = r'''
import os, sys, time
from PIL import Image
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
mode = os.environ.get("FAKE_MODE", "")
if mode == "nogpu":
    print("invalid gpu device"); sys.exit(0)
if mode == "hang":
    time.sleep(60)
s = int(a["-s"])
for n in sorted(os.listdir(a["-i"])):
    im = Image.open(os.path.join(a["-i"], n)).convert("RGB")
    im = im.resize((im.width * s, im.height * s))
    if mode == "black":
        im = Image.new("RGB", im.size)
    im.save(os.path.join(a["-o"], n))
'''


@pytest.fixture
def program(tmp_path, monkeypatch):
    """The real way the tool is run, with a Python script as the tool."""
    script = tmp_path / "fake_tool.py"
    script.write_text(FAKE, encoding="utf-8")
    real = sharpen.subprocess.Popen
    monkeypatch.setattr(sharpen, "tool_dir", lambda: str(tmp_path))
    monkeypatch.setattr(
        sharpen.subprocess, "Popen", lambda cmd, **k: real(
            [sys.executable, str(script)] + cmd[1:], **k))
    work = tmp_path / "work"
    work.mkdir()
    return str(work)


def test_run_the_program(program):
    im = Image.new("RGB", (20, 10), (250, 200, 10))
    ticks = []
    out = sharpen._enlarge([im, im, im], program, sharpen.CLIP_MODEL, 2, None,
                           ticks.append)
    assert [Image.open(p).size for p in out] == [(40, 20)] * 3


@pytest.mark.parametrize("mode, why", [
    ("nogpu", "no graphics card"), ("black", "wrong picture")])
def test_a_program_that_does_not_work_says_why(program, monkeypatch, mode,
                                               why):
    monkeypatch.setenv("FAKE_MODE", mode)
    with pytest.raises(sharpen.Failed, match=why):
        sharpen._enlarge([Image.new("RGB", (20, 10), (250, 200, 10))],
                         program, sharpen.CLIP_MODEL, 2, None)


def test_the_program_stops_when_asked(program, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    began = time.monotonic()
    with pytest.raises(sharpen.Cancelled):
        sharpen._enlarge([Image.new("RGB", (20, 10))], program,
                         sharpen.CLIP_MODEL, 2,
                         lambda: time.monotonic() - began > 0.5)
    assert time.monotonic() - began < 10
    assert sharpen._GPU.acquire(timeout=1)      # and lets the card go
    sharpen._GPU.release()


# ------------------------------------------------------------------- pictures
def test_a_ticked_picture_is_sharpened_and_an_unticked_one_is_not(tmp_path,
                                                                  tool):
    assets, slots, rep = _picture_project(tmp_path)
    said = []
    assert image_slots.stage_replacements(
        slots, {"images/a.png": rep}, assets_dir=assets,
        log_cb=lambda t, _l: said.append(t),
        sharpen=frozenset({"images/a.png"})) == (1, [])
    out = os.path.join(assets, "images", "a.png")
    with Image.open(out) as im:
        assert im.size == (200, 100)
        assert _reddish(im.convert("RGB").getpixel((100, 50)))
    assert tool == [(sharpen.PICTURE_MODEL, 4, tool[0][2])]
    assert any("AI sharpened" in t for t in said)
    # and back: the plain resize, not the kept sharpened one
    image_slots.stage_replacements(slots, {"images/a.png": rep},
                                   assets_dir=assets)
    with Image.open(out) as im:
        assert im.convert("RGB").getpixel((100, 50)) == (0, 0, 255)
    assert len(tool) == 1


def test_a_big_enough_picture_never_reaches_the_tool(tmp_path, tool):
    assets, slots, rep = _picture_project(tmp_path, pick=(400, 200))
    image_slots.stage_replacements(slots, {"images/a.png": rep},
                                   assets_dir=assets,
                                   sharpen=frozenset({"images/a.png"}))
    assert tool == []


def test_a_failure_means_the_plain_resize_and_says_so(tmp_path, tool,
                                                      monkeypatch):
    _broken(monkeypatch)
    assets, slots, rep = _picture_project(tmp_path)
    said = []
    assert image_slots.stage_replacements(
        slots, {"images/a.png": rep}, assets_dir=assets,
        log_cb=lambda t, _l: said.append(t),
        sharpen=frozenset({"images/a.png"})) == (1, [])
    with Image.open(os.path.join(assets, "images", "a.png")) as im:
        assert im.size == (200, 100)
        assert im.convert("RGB").getpixel((100, 50)) == (0, 0, 255)
    assert any("not sharpened: the graphics card ran out of memory" in t
               for t in said)


def test_a_kept_result_is_made_once(tmp_path, tool):
    from pinball_decryptor.core.image import detect_image_info
    assets, slots, rep = _picture_project(tmp_path)
    info = detect_image_info(slots["images/a.png"].abs_path)
    job = sharpen.picture_job(assets, rep, info)
    job.run()
    assert job.done() and len(tool) == 1
    sharpen.picture_job(assets, rep, info).run()
    assert len(tool) == 1
    Image.new("RGB", (60, 30), (0, 255, 0)).save(rep)       # another picture
    assert not sharpen.picture_job(assets, rep, info).done()


def test_a_see_through_picture_keeps_its_shape(tmp_path, tool):
    from pinball_decryptor.core.image import detect_image_info
    assets, slots, rep = _picture_project(tmp_path)
    im = Image.new("RGBA", (50, 25), (0, 0, 255, 0))
    im.paste((0, 0, 255, 255), (0, 0, 25, 25))
    im.save(rep)
    job = sharpen.picture_job(assets, rep, detect_image_info(
        slots["images/a.png"].abs_path))
    job.run()
    with Image.open(job.path) as out:
        a = out.convert("RGBA").getchannel("A")
        assert a.getpixel((20, 50)) == 255 and a.getpixel((180, 50)) == 0


# ---------------------------------------------------------------------- clips
@pytest.fixture
def clip(tmp_path):
    from pinball_decryptor.core.video import find_ffmpeg, find_ffprobe
    if not (find_ffmpeg() and find_ffprobe()):
        pytest.skip("ffmpeg/ffprobe not available")

    def make(ext, slot_ext=None):
        slot = tmp_path / "proj" / "clips" / ("intro." + (slot_ext or ext))
        rep = tmp_path / ("mine." + ext)
        if not (_make_testsrc(str(slot), 1.0, 320, 240, 10, slot_ext or ext)
                and _make_testsrc(str(rep), 1.0, 80, 60, 10, ext)):
            pytest.skip("ffmpeg can't make this kind of clip")
        slots = {s.rel_path: s for s in video_slots.scan_video_slots(
            str(tmp_path / "proj"), exts=slot.suffix and (slot.suffix,))}
        return str(tmp_path / "proj"), slots, str(rep), str(slot)
    return make


def _middle(path):
    from pinball_decryptor.core.video import find_ffmpeg
    import subprocess
    raw = subprocess.run(
        [find_ffmpeg(), "-v", "error", "-i", path, "-frames:v", "1", "-f",
         "image2pipe", "-c:v", "png", "-"], capture_output=True).stdout
    with Image.open(io.BytesIO(raw)) as im:
        return im.size, im.convert("RGB").getpixel((im.width // 2,
                                                    im.height // 2))


# the containers of every maker: Stern/JJP mp4, Spooky/PB webm, BoF ogv
@pytest.mark.parametrize("ext", ["mp4", "webm", "ogv", "mov"])
def test_a_ticked_clip_is_sharpened_into_every_kind_of_slot(clip, tool, ext):
    from pinball_decryptor.core.video import detect_video_info
    assets, slots, rep, slot = clip("mp4", ext)
    before = detect_video_info(slot)
    staged, failures = video_slots.stage_replacements(
        slots, {"clips/intro." + ext: rep}, assets_dir=assets,
        sharpen=frozenset({"clips/intro." + ext}))
    assert (staged, failures) == (1, [])
    after = detect_video_info(slot)
    assert (after.width, after.height) == (320, 240)
    assert after.vcodec == before.vcodec
    if ext != "ogv":    # ffmpeg 6's Theora leaves out frames that repeat, so a still clip reads short, sharpened or not
        assert abs(after.duration - before.duration) < 0.25
    size, colour = _middle(slot)
    assert size == (320, 240) and _reddish(colour)
    assert {m for m, _s, _i in tool} == {sharpen.CLIP_MODEL}
    assert sum(len(i) for _m, _s, i in tool) == 10          # every frame once


def test_a_clip_the_tool_fails_on_is_staged_plainly(clip, tool, monkeypatch):
    _broken(monkeypatch)
    assets, slots, rep, slot = clip("mp4")
    said = []
    assert video_slots.stage_replacements(
        slots, {"clips/intro.mp4": rep}, assets_dir=assets,
        log_cb=lambda t, _l: said.append(t),
        sharpen=frozenset({"clips/intro.mp4"})) == (1, [])
    assert _middle(slot)[0] == (320, 240)
    assert any("not sharpened" in t for t in said)


# ----------------------------------------------------------------- the tabs
def _until(w, ns, pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        st = w.state(ns)
        if pred(st):
            return st
        time.sleep(0.03)
    raise AssertionError("timed out: %r" % (w.state(ns).get("sharp"),))


@pytest.fixture
def images(tmp_path, tool):
    assets, reps = IT._project(tmp_path)
    small = os.path.join(reps, "small.png")
    Image.new("RGB", (16, 8), (1, 2, 200)).save(small)
    with web_app(tmp_path, mfr="stern") as w:
        IT._set_folder(w, assets)
        w.call("images.scan")
        IT._wait(w, IT._settled)
        w.answers = [small]
        w.call("images.choose", IT.PLAIN)
        w.call("images.select", IT.PLAIN)
        yield w, assets, small


def test_images_tick_makes_it_shows_it_and_keeps_it(images, tool):
    w, assets, small = images
    st = _until(w, "images", lambda s: s["sharp"])
    assert st["sharp"]["rel"] == IT.PLAIN and not st["sharp"]["on"]
    assert "64×32" in st["sharp"]["text"] and "16×8" in st["sharp"]["text"]
    assert w.call("images.set_sharpen", [IT.PLAIN], True)
    st = _until(w, "images", lambda s: s["sharp"]["phase"] == "done"
                and s["preview"]["rep"] != small)
    assert len(tool) == 1
    assert st["preview"]["rep"] != small
    with Image.open(st["preview"]["rep"]) as im:
        assert im.size == (64, 32)
    assert st["sharp"]["pick"] == small         # what the page lays over it (PAD-2766)
    # what the build is told, and what the project keeps
    from pinball_decryptor.core import staged_changes
    assert w.window.pending_image_assignments(assets)[3] == {IT.PLAIN}
    assert staged_changes.load(assets)["image_sharpen"] == [IT.PLAIN]
    # a cleared pick takes its tick with it
    w.call("images.clear_one", IT.PLAIN)
    assert "image_sharpen" not in staged_changes.load(assets)


def test_images_imported_size_and_sharpening_exclude_each_other(images):
    w, assets, small = images
    w.answers = [small]
    w.call("images.choose", IT.BANNER)
    w.call("images.select", IT.BANNER)
    w.call("images.set_keep", IT.BANNER, True)
    w.call("images.set_sharpen", [IT.BANNER], True)
    pend = w.window.pending_image_assignments(assets)
    assert pend[2] == frozenset() and pend[3] == {IT.BANNER}
    w.call("images.set_keep", IT.BANNER, True)
    pend = w.window.pending_image_assignments(assets)
    assert pend[2] == {IT.BANNER} and pend[3] == frozenset()


def test_images_as_big_as_the_slot_offers_nothing(images, tmp_path):
    w, _assets, _small = images
    big = str(tmp_path / "big.png")
    Image.new("RGB", (640, 320)).save(big)
    _until(w, "images", lambda s: s["sharp"])
    w.answers = [big]
    w.call("images.choose", IT.PLAIN)
    w.call("images.select", IT.PLAIN)
    _until(w, "images", lambda s: s["sharp"] is None)


def test_the_download_is_asked_about_first(images, monkeypatch, tool):
    w, _assets, _small = images
    _until(w, "images", lambda s: s["sharp"])
    monkeypatch.setattr(sharpen, "installed", lambda: False)
    w.answers = [False]
    assert not w.call("images.set_sharpen", [IT.PLAIN], True)
    assert not w.state("images")["sharp"]["on"] and tool == []


def test_a_failure_shows_in_the_row(images, monkeypatch):
    w, _assets, small = images
    _broken(monkeypatch)
    _until(w, "images", lambda s: s["sharp"])
    w.call("images.set_sharpen", [IT.PLAIN], True)
    st = _until(w, "images", lambda s: s["sharp"]["phase"] == "failed")
    assert "ran out of memory" in st["sharp"]["text"]
    assert st["preview"]["rep"] == small


def test_a_clip_picked_before_its_original_is_extracted(tmp_path, clip, tool):
    """PAD-2280 lets a pick be made for a clip the Extract has still to write:
    its size is not known then, and is looked at again once it lands."""
    import shutil
    from tests.test_pad2280_live_tabs import Run
    _assets, _slots, rep, slot = clip("mp4")
    rel = "clips/later.mp4"
    with web_app(tmp_path / "app", mfr="stern", era="spike2") as w:
        run = Run(w, str(tmp_path / "extracting"))
        w.call("ui.select_tab", "video")
        run.feed.expect("video", [(rel, 0, os.path.getsize(slot))])
        _until(w, "video", lambda s: s.get("rows"))
        w.answers = [rep]
        w.call("video.choose", rel)
        w.call("video.select", rel)
        time.sleep(0.5)
        w.drain()
        assert w.state("video")["sharp"] is None
        w.call("video.set_sharpen", [rel], True)
        path = os.path.join(run.folder, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(slot, path)
        run.feed.landed(rel, final=True)
        run.feed.settle()
        st = _until(w, "video", lambda s: s["sharp"]
                    and s["sharp"]["phase"] == "done")
        assert st["sharp"]["on"] and st["sharp"]["rel"] == rel
        run.end()
        _until(w, "video", lambda s: not s.get("scanning") and s["sharp"]
               and s["sharp"]["phase"] == "done")
        assert w.window.pending_video_assignments(run.folder)[6] == {rel}


def test_video_tick_and_undo(tmp_path, clip, tool):
    from pinball_decryptor.core import checksums, staged_changes
    assets, _slots, rep, _slot = clip("mp4")
    checksums.generate_checksums(assets)
    rel = "clips/intro.mp4"

    with web_app(tmp_path, mfr="stern") as w:
        w.run(lambda: w.window.write_assets_var.set(assets))
        w.call("video.scan")
        _until(w, "video", lambda s: not s.get("scanning") and s.get("rows"))
        w.answers = [rep]
        w.call("video.choose", rel)
        w.call("video.select", rel)
        _until(w, "video", lambda s: s["sharp"] and s["sharp"]["rel"] == rel)
        w.call("video.set_sharpen", [rel], True)
        st = _until(w, "video", lambda s: s["sharp"]["phase"] == "done")
        assert st["preview"]["rep"]["path"].endswith(".mkv")
        assert w.window.pending_video_assignments(assets)[6] == {rel}
        assert staged_changes.load(assets)["video_sharpen"] == [rel]
        w.call("video.undo")
        assert w.window.pending_video_assignments(assets)[6] == frozenset()
        w.call("video.undo", True)
        assert w.window.pending_video_assignments(assets)[6] == {rel}
