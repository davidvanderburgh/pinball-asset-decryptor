"""PAD-2719: "Make a clip" makes a moving clip for a Video slot from words, or from a picture and words, on this PC.  The
program is swapped for a tiny stand-in; nothing is downloaded."""

import dataclasses
import json
import os
import sys
import threading

import pytest

from pinball_decryptor.core import checksums, clip_maker as maker, payloads, picture_maker, video
from tests.test_pad2344_clip_cut import _ff, _has_sound, _makers, _real_project, _tab
from tests.test_pad2551_still_clip import _info, _photo
from tests.test_webui_video import _rels, _scan, _wait
from tests.webui_harness import web_app

needs_ffmpeg = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")

#: A stand-in for the program.  The painter's file name says how it behaves.
PROGRAM = """
import os, sys, time
from PIL import Image
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
how = os.path.basename(a["--diffusion-model"])
if how == "die":
    os._exit(9)
if how == "refuse":
    print("[E] no such model --- main.cpp:1")
    sys.exit(1)
w, h, n = int(a["-W"]), int(a["-H"]), int(a["--video-frames"])
print("[INFO ] sampling started", flush=True)
for i in (1, 2, 3):
    print("  |=====>     | %d/3 - 0.1s/it" % i, end="\\r", flush=True)
    if how == "slow":
        time.sleep(60)
print("\\n[INFO ] sample completed, taking 0.3s", flush=True)
first = Image.open(a["-i"]).convert("RGB") if "-i" in a else None
for i in range(n if how != "short" else n - 9):
    im = first.copy() if first else Image.new("RGB", (w, h), (20, 40, 200))
    assert im.size == (w, h)
    if how == "blank":
        im = Image.new("RGB", (w, h))
    else:
        im.paste((250, 200, 10), (i, 0, i + w // 3, h // 3))
    im.save(a["-o"] % i)
"""


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(maker, "_memory", lambda: (32 * 1024 ** 3, 20 * 1024 ** 3))
    monkeypatch.setattr(maker, "problem", lambda: "")


@pytest.fixture
def files(tmp_path, monkeypatch):
    """``f(how)`` gives the files of a program that behaves like that."""
    script = tmp_path / "program.py"
    script.write_text(PROGRAM, encoding="utf-8")
    real = maker._command

    def command(files, *a):
        got = [c for c in real(files, *a)[1:] if c not in ("-v", "--vae-tiling")]
        return [sys.executable, str(script)] + got
    monkeypatch.setattr(maker, "_command", command)
    os.makedirs(picture_maker._folder(), exist_ok=True)
    return lambda how="ok": maker.Files("p", "w", how, "d")


def _out(tmp_path, name="out"):
    (tmp_path / name).mkdir()
    return str(tmp_path / name)


# ------------------------------------------------------------------ the rules
def test_only_the_processor_is_asked_for(monkeypatch):
    monkeypatch.setattr(maker.stem_split, "_threads", lambda: 6)
    cmd = maker._command(maker.Files("cli", "w", "p", "d"), 'a car "--backend vulkan"', (704, 384), 97, 5)
    assert cmd[cmd.index("--backend") + 1] == "cpu" and cmd[cmd.index("-t") + 1] == "6"
    assert not any("vulkan" in c for c in cmd if c != cmd[cmd.index("-p") + 1]) and "-i" not in cmd
    # tiles in time leave a jump every half second; tiles of the picture do not
    assert "--vae-tiling" in cmd and "--temporal-tiling" not in cmd


@pytest.mark.parametrize("slot", [(1360, 768), (1280, 720), (800, 600), (480, 800), (320, 240), (1920, 360), (0, 0)])
def test_the_size_it_is_made_at_fits_the_model_and_the_slots_shape(slot):
    w, h = maker.plan_size(*slot)
    assert w % 32 == h % 32 == 0 and 0.75 * maker.PIXELS <= w * h <= 1.1 * maker.PIXELS
    if slot[1]:
        assert w / h == pytest.approx(slot[0] / slot[1], rel=.09)


def test_the_length_is_what_the_model_can_do():
    assert [maker.frames(n) for n in (1, 3, 4, 5, 60)] == [73, 73, 97, 121, 121]


@pytest.mark.parametrize("text,still", [("sexy dance", False), ("an ORGASM", True), ("she undresses", True), ("remove her clothes", True)])
def test_what_is_refused(text, still):
    assert "Describe something else" in maker.refusal(text, still)


@pytest.mark.parametrize("text", ["a knight draws a sword", "a cockpit at night, lightning", "a dragon breathes fire on a castle"])
def test_what_is_not(text):
    assert maker.refusal(text, True) == ""


def test_a_computer_that_is_too_small_is_told(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(picture_maker, "problem", lambda: "")
    monkeypatch.setattr(maker, "_memory", lambda: (8 * 1024 ** 3, 4 * 1024 ** 3))
    assert "12 GB" in maker.problem() and maker.free_short() == 4.3
    monkeypatch.setattr(maker, "_memory", lambda: (16 * 1024 ** 3, 12 * 1024 ** 3))
    assert maker.problem() == "" and maker.free_short() == 0


def test_the_estimate_learns_from_the_clips_made_here(monkeypatch, tmp_path):
    os.makedirs(picture_maker._folder(), exist_ok=True)
    monkeypatch.setattr(maker, "_sum", lambda: maker.SUM)
    monkeypatch.setattr(maker.stem_split, "_threads", lambda: 8)
    first = maker.estimate((1280, 720), 4)
    assert maker.estimate((1280, 720), 3) < first < maker.estimate((1280, 720), 5)
    maker._learn(3.0)
    assert maker._pace() == (3.0, True) and maker.estimate((1280, 720), 4) > first
    maker._learn(7.0)                       # one slow clip: the PC was busy
    assert maker._pace()[0] == 4.0
    maker._learn(1.0)
    assert maker._pace()[0] == 1.0


# ------------------------------------------------------------------ the making
@needs_ffmpeg
@pytest.mark.parametrize("slot,fps,rate,count", [((320, 240), 20, "20/1", 60), ((1360, 768), 30, "30/1", 90), ((480, 800), 24, "24/1", 72)])
def test_the_clip_has_the_slots_size_and_speed(tmp_path, files, slot, fps, rate, count):
    seen = []
    out = _out(tmp_path, "100% mine")
    got = maker.make("a car", slot, fps, 3, out, files(), 7, progress=lambda *a: seen.append(a))
    info = _info(got)
    assert (info["width"], info["height"], info["r_frame_rate"], int(info["nb_read_frames"])) == (*slot, rate, count)
    assert os.listdir(out) == ["clip.mp4"]
    shares = [s for s, _left, _what in seen]
    assert shares == sorted(shares) and all(0 <= s < 1 for s in shares)
    with open(maker._pace_path(), encoding="utf-8") as f:
        assert "pace" in json.load(f)                       # what this PC took, for the next estimate


@needs_ffmpeg
def test_a_picture_is_the_first_frame_in_the_slots_shape(tmp_path, files):
    photo = _photo(tmp_path / "Me & you.png", 500, 900)
    got = maker.make("it moves", (320, 240), 20, 3, _out(tmp_path), files(), 7, still=photo)
    assert (_info(got)["width"], _info(got)["height"]) == (320, 240)


@needs_ffmpeg
@pytest.mark.parametrize("how,says", [("die", "short of memory"), ("refuse", "no such model"), ("short", "could not be made"),
                                      ("blank", "came out empty")])
def test_a_failure_is_said(tmp_path, files, how, says):
    with pytest.raises(maker.MakeError, match=says):
        maker.make("x", (320, 240), 20, 3, _out(tmp_path), files(how), 1)


@needs_ffmpeg
def test_stopping_ends_the_program(tmp_path, files):
    stop = threading.Event()
    threading.Timer(1.5, stop.set).start()
    with pytest.raises(maker.Cancelled):
        maker.make("x", (320, 240), 20, 3, _out(tmp_path), files("slow"), 1, cancel=stop.is_set)
    assert not os.path.exists(maker._pace_path())


@needs_ffmpeg
def test_a_clip_is_kept_as_a_new_file_with_the_old_ones_sound(tmp_path):
    clip, own = tmp_path / "clip.mp4", tmp_path / "own.mp4"
    _ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=20:d=3", "-pix_fmt", "yuv420p", clip)
    _ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=20:d=1", "-f", "lavfi", "-i", "sine=d=1", "-pix_fmt", "yuv420p", own)
    a = maker.keep(str(clip), str(tmp_path), "a red car!", str(own))
    b = maker.keep(str(clip), str(tmp_path), "a red car!")
    assert a != b and os.path.dirname(a) == str(tmp_path / checksums.STILL_CLIPS_DIR) and "red car" in os.path.basename(a)
    assert _has_sound(a) and not _has_sound(b)
    assert video.probe_video_duration(a) == pytest.approx(3, abs=.06)
    assert sorted(os.listdir(tmp_path)) == [checksums.STILL_CLIPS_DIR, "clip.mp4", "own.mp4"]


# ---------------------------------------------------------------- the download
def test_the_files_are_pinned_and_come_from_their_makers():
    for p in maker._rows():
        assert len(p.sha256) == 64 and p.size > 1e7 and p.url.startswith("https://")


def test_what_is_missing_is_fetched_once(tmp_path, monkeypatch):
    got, folder = [], tmp_path / "cache"
    monkeypatch.delenv("PAD_NO_TOOL_DOWNLOAD", raising=False)
    folder.mkdir()
    for k in ("words", "painter", "decoder"):
        k = "clip-maker-" + k
        monkeypatch.setitem(payloads.HOST_PAYLOADS, k, dataclasses.replace(payloads.HOST_PAYLOADS[k], size=100))
    program = folder / "sd"
    program.write_bytes(b"x")
    monkeypatch.setattr(maker, "_system", lambda: "win-x64")
    monkeypatch.setattr(picture_maker, "_program", lambda: str(program))
    monkeypatch.setattr(picture_maker.Fetch, "program", lambda self: str(program))

    def get(self, p):
        path = payloads.cache_path(p)
        if not os.path.isfile(path):
            got.append(p.key)
            with open(path, "wb") as f:
                f.write(b"m" * p.size)
        return path
    monkeypatch.setattr(picture_maker.Fetch, "get", get)
    assert maker.download_size() == 300
    files = maker.ensure()
    assert got == ["clip-maker-words", "clip-maker-painter", "clip-maker-decoder"]
    assert all(os.path.isabs(p) and os.path.isfile(p) for p in files)
    assert maker.download_size() == 0


# ------------------------------------------------------------------ the window
@pytest.fixture
def ready(monkeypatch, files):
    """The window with everything downloaded; ``ready[0]`` is how the program behaves."""
    how = ["ok"]
    monkeypatch.setattr(maker, "ensure", lambda *a, **k: files(how[0]))
    monkeypatch.setattr(maker, "download_size", lambda: 0)
    monkeypatch.setattr(maker, "_sum", lambda: maker.SUM)
    return how


def _made(w, n=1):
    return _wait(w, lambda st: st["mkclip"]["state"] == "ask" and len(st["mkclip"]["clips"]) == n)["mkclip"]


@needs_ffmpeg
@pytest.mark.parametrize("mfr", _makers())
def test_a_made_clip_goes_in_the_slot_on_every_maker(tmp_path, monkeypatch, ready, mfr):
    where = {"pedretti": "update/pinball/assets/fh2/videos/%s.mp4", "bof": "video/%s.ogv"}.get(mfr, "video/%s.mp4")
    folder = _real_project(tmp_path, tuple(where % n for n in "ab"))
    with web_app(tmp_path, mfr=mfr, era="spike2" if mfr == "stern" else None) as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        assert w.call("video.row_menu", [rel])["make"] is True
        assert w.call("video.mc_open", rel) is True
        shown = _wait(w, lambda st: st["mkclip"].get("times"))["mkclip"]
        assert (shown["w"], shown["h"], shown["state"], shown["lengths"], shown["seconds"]) == (320, 240, "ask", [3, 4, 5], 3)
        assert len(shown["times"]) == 3 and not shown["has_sound"] and not shown["size"]
        assert w.call("video.mc_start", "  ", 3) is False
        assert w.state("video")["mkclip"]["error"] == "Describe the clip first."
        assert w.call("video.mc_start", "a red car", 3) is True
        assert w.call("video.mc_start", "a red car", 3) is False           # one at a time
        clip = _made(w)["clips"][0]
        assert w.call("video.mc_use", 0, True) is True
        _wait(w, lambda st: not st["mkclip"]["open"] and tab._assign.get(rel))
        path = tab._assign[rel]
        assert os.path.dirname(path) == os.path.join(str(folder), "Moving pictures") and path.endswith(".mp4")
        got = _info(path)
        assert (got["width"], got["height"], got["r_frame_rate"], int(got["nb_read_frames"])) == (320, 240, "20/1", 60)
        assert w.call("video.mc_open", rel) is True                        # again: what was made is still there
        assert w.state("video")["mkclip"]["clips"][0]["path"] == clip["path"] and os.path.isfile(clip["path"])
        w.call("video.undo")
        _wait(w, lambda st: not tab._assign.get(rel))


@needs_ffmpeg
def test_a_picture_stopping_and_closing(tmp_path, monkeypatch, ready):
    folder = _real_project(tmp_path)
    photo = _photo(tmp_path / "mine" / "Me.png")
    with web_app(tmp_path, mfr="jjp") as w:
        a, b = _rels(_scan(w, folder))[:2]
        tab = _tab(w)
        w.call("video.mc_open", a)
        monkeypatch.setattr(tab.window, "ask_open", lambda *x, **k: str(tmp_path / "notes.txt"))
        assert w.call("video.mc_pick") is False and "not a picture" in w.state("video")["mkclip"]["error"]
        monkeypatch.setattr(tab.window, "ask_open", lambda *x, **k: str(photo))
        assert w.call("video.mc_pick") is True and w.state("video")["mkclip"]["still"]["name"] == "Me.png"
        assert w.call("video.mc_start", "she undresses", 3) is False

        ready[0] = "slow"
        w.call("video.mc_start", "it moves", 3)
        job = tab._mc_job["thread"]
        w.call("video.mc_close")
        assert w.chips() == {"mkclip": "work"}
        assert w.call("dock.open", "mkclip") is True and w.state("video")["mkclip"]["open"]
        w.call("video.mc_close")
        assert w.call("video.mc_open", b) is True                          # the one at work shows, whoever asks
        shown = w.state("video")["mkclip"]
        assert shown["open"] and shown["state"] == "work" and tab._mc_now["rel"] == a
        assert w.call("video.mc_pick") is False and w.call("video.mc_unpick") is False
        assert w.call("video.mc_cancel") is True
        shown = _wait(w, lambda st: st["mkclip"]["state"] == "ask")["mkclip"]
        assert not shown["clips"] and not shown["error"] and shown["text"] == "it moves"
        assert w.chips() == {}
        job.join(10)

        ready[0] = "ok"
        w.call("video.mc_start", "it moves", 3)
        assert _made(w)["still"]["name"] == "Me.png"
        assert w.chips() == {"mkclip": "done"}
        offered = tab._mc_dir
        w.call("video.mc_close")
        assert w.call("video.mc_open", b) is True and tab._mc_now["rel"] == b      # another slot: a new start
        assert w.state("video")["mkclip"]["clips"] == [] and not os.path.exists(offered)
        assert w.chips() == {}


@needs_ffmpeg
def test_a_failure_shows_and_the_window_goes_on(tmp_path, ready):
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        w.call("video.mc_open", rel)
        ready[0] = "die"
        w.call("video.mc_start", "a car", 3)
        assert "short of memory" in _wait(w, lambda st: st["mkclip"]["state"] == "error")["mkclip"]["error"]
        ready[0] = "ok"
        assert w.call("video.mc_start", "a car", 3) is True
        _made(w)


@needs_ffmpeg
def test_the_clip_waits_when_another_project_is_open(tmp_path, monkeypatch, ready):
    from pinball_decryptor.webui import clip_maker_ui
    folder = _real_project(tmp_path)
    said = []
    monkeypatch.setattr(clip_maker_ui.compat.messagebox, "showinfo", lambda *a, **k: said.append(a[1]))
    with web_app(tmp_path, mfr="jjp") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        w.call("video.mc_open", rel)
        w.call("video.mc_start", "a car", 3)
        _made(w)
        tab._mc_now["project"] = str(tmp_path / "other")
        assert w.call("video.mc_use", 0, True) is False and "no longer open" in said[0]
        assert not tab._assign.get(rel)


@needs_ffmpeg
def test_a_computer_that_cannot_says_why(tmp_path, monkeypatch, ready):
    monkeypatch.setattr(maker, "problem", lambda: "Making clips needs more.")
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("video.mc_open", _rels(_scan(w, folder))[0])
        shown = w.state("video")["mkclip"]
        assert shown["blocked"] and shown["error"] == "Making clips needs more."
        assert w.call("video.mc_start", "a car", 3) is False


@needs_ffmpeg
def test_the_apps_own_window_gets_a_copy_it_can_play(tmp_path, ready):
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("video.mc_open", _rels(_scan(w, folder))[0])
        assert w.call("video.mc_proxy", 0, "webm") is False                # nothing made yet
        w.call("video.mc_start", "a car", 3)
        _made(w)
        assert w.call("video.mc_proxy", 0, "webm") is True
        clip = _wait(w, lambda st: not st["mkclip"]["clips"][0]["proxy_busy"])["mkclip"]["clips"][0]
        assert not clip["proxy_err"] and clip["proxy"].endswith(".webm") and os.path.isfile(clip["proxy"])
        assert w.call("video.mc_proxy", 0, "webm") is False
