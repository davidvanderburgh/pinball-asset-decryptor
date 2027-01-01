"""PAD-2602 Record a clip: a webcam or the screen, filmed by FFmpeg, goes on to "Use part of a clip" and into the slot."""
import array
import math
import os
import re
import subprocess
import sys
import threading
import time

import pytest

from pinball_decryptor.core import checksums, clip_cut, original_match, staged_changes, video, video_record as vr, voice_record
from tests.test_pad2344_clip_cut import _makers, _real_project, _tab
from tests.test_webui_video import _rels, _scan, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")

# ffmpeg 7.1's list and 8.1's: only the name in front differs
DSHOW = """[dshow @ 000001ec7074fa00] "HD Pro Webcam C920" (video)
[dshow @ 000001ec7074fa00]   Alternative name "@device_pnp_\\\\?\\usb#vid_046d&pid_082d#1"
[dshow @ 000001ec7074fa00] "HD Pro Webcam C920" (video)
[dshow @ 000001ec7074fa00]   Alternative name "@device_pnp_\\\\?\\usb#vid_046d&pid_082d#2"
[dshow @ 000001ec7074fa00] "OBS Virtual Camera" (none)
[dshow @ 000001ec7074fa00]   Alternative name "@device_sw_{860BB310}\\{A3FCE0F5}"
[dshow @ 000001ec7074fa00] "Capture (4K) card" (audio, video)
[dshow @ 000001ec7074fa00]   Alternative name "@device_pnp_x"
[dshow @ 000001ec7074fa00] "Microphone (Blue Snowball )" (audio)
[dshow @ 000001ec7074fa00]   Alternative name "@device_cm_{33D9A762}\\wave_{FC23493F}"
[in#0 @ 000001ec7074f640] Error opening input: Immediate exit requested
Error opening input file dummy.
"""
NO_CAMERA = """[dshow @ 0000028eb0f1fa40] Could not enumerate video devices (or none found).
[dshow @ 0000028eb0f1fa40] "Microphone (Blue Snowball )" (audio)
[dshow @ 0000028eb0f1fa40]   Alternative name "@device_cm_{33D9A762}\\wave_{FC23493F}"
"""
MODES = """[dshow @ 1] DirectShow video device options (from video devices)
[dshow @ 1]  Pin "Capture" (alternative pin name "0")
[dshow @ 1]   pixel_format=yuyv422  min s=640x480 fps=5 max s=640x480 fps=30
[dshow @ 1]   pixel_format=yuyv422  min s=1920x1080 fps=5 max s=1920x1080 fps=5
[dshow @ 1]   vcodec=mjpeg  min s=1280x720 fps=5 max s=1280x720 fps=60
[dshow @ 1]   vcodec=mjpeg  min s=1920x1080 fps=5 max s=1920x1080 fps=30 (tvrange, bt470bg)
[dshow @ 1]   vcodec=mjpeg  min s=3840x2160 fps=5 max s=3840x2160 fps=30
"""
MAC = """[AVFoundation indev @ 0x7f8] AVFoundation video devices:
[AVFoundation indev @ 0x7f8] [0] FaceTime HD Camera
[AVFoundation indev @ 0x7f8] [1] Capture screen 0
[AVFoundation indev @ 0x7f8] AVFoundation audio devices:
[AVFoundation indev @ 0x7f8] [0] MacBook Pro Microphone
"""
MAC_MODES = """[AVFoundation indev @ 0x7f8] Selected video size (1x1) is not supported by the device.
[AVFoundation indev @ 0x7f8] Supported modes:
[AVFoundation indev @ 0x7f8]   1920x1080@[15.000000 30.000000]fps
[AVFoundation indev @ 0x7f8]   640x480@[15.000000 30.000000]fps
"""
V4L2 = """[video4linux2,v4l2 @ 0x55] Raw       :     yuyv422 :           YUYV 4:2:2 : 640x480 320x240 1920x1080
[video4linux2,v4l2 @ 0x55] Compressed:       mjpeg :          Motion-JPEG : 640x480 1920x1080 1280x720
"""


# --------------------------------------------------------------------- what there is to film with
@pytest.mark.parametrize("text", [DSHOW, re.sub(r"\[dshow @", "[in#0 @", DSHOW)])
def test_the_cameras_of_windows(text):
    got = vr._numbered(vr.parse_dshow(text))
    assert [g["name"] for g in got] == ["HD Pro Webcam C920", "HD Pro Webcam C920 (2)", "Capture (4K) card"]
    assert got[0]["input"].endswith("#1") and got[1]["input"].endswith("#2") and got[0]["id"] == got[0]["input"]


def test_no_camera_in_the_list():
    assert vr.parse_dshow(NO_CAMERA) == [] and vr.parse_dshow("") == []


def test_the_cameras_and_screens_of_a_mac():
    got = vr.parse_avfoundation(MAC)
    assert got == [("FaceTime HD Camera", "0"), ("Capture screen 0", "1")]
    assert [vr._is_screen(n) for n, _ in got] == [False, True]
    assert vr._numbered(got[:1]) == [{"id": "FaceTime HD Camera", "name": "FaceTime HD Camera", "input": "0"}]
    assert vr.best_mode(vr.parse_avfoundation_modes(MAC_MODES)) == (1920, 1080, 30)


def test_the_cameras_of_linux(tmp_path):
    for node, name, index in (("video10", "Second", "0"), ("video2", "First", "0"), ("video3", "First", "1"), ("vbi0", "TV", "0")):
        (tmp_path / node).mkdir()
        (tmp_path / node / "name").write_text(name + "\n")
        (tmp_path / node / "index").write_text(index + "\n")
    assert vr._v4l2(str(tmp_path)) == [("First", "/dev/video2"), ("Second", "/dev/video10")]
    assert vr._v4l2(str(tmp_path / "none")) == []
    assert vr.parse_v4l2_modes(V4L2)[0] == ("mjpeg", 640, 480) and ("yuyv422", 1920, 1080) in vr.parse_v4l2_modes(V4L2)


def test_the_largest_smooth_picture_is_asked_for():
    assert vr.best_mode(vr.parse_dshow_modes(MODES)) == (1920, 1080, 30)
    assert vr.best_mode([(1920, 1080, 5), (640, 480, 15)]) == (640, 480, 15)        # nothing smooth: the smoothest
    assert vr.best_mode([(1280, 720, 60)]) == (1280, 720, 30)
    assert vr.best_mode([(3840, 2160, 30)]) is None and vr.best_mode([]) is None


@pytest.mark.parametrize("system,reader", [("win32", "dshow"), ("darwin", "avfoundation"), ("linux", "v4l2")])
def test_a_camera_that_refuses_is_asked_for_nothing_in_particular(monkeypatch, system, reader):
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(vr, "ffmpeg_for", lambda kind: "ffmpeg")
    monkeypatch.setattr(vr, "_ask", lambda *a, **k: {"dshow": MODES, "avfoundation": MAC_MODES, "v4l2": V4L2}[reader])
    ways = vr.camera_ways({"input": "/dev/video0"})
    assert "1920x1080" in ways[0] and "-video_size" not in ways[-1] and len(ways) >= 2
    assert all(w[:2] == ["-f", reader] and w[-2] == "-i" for w in ways)
    if reader == "v4l2":
        assert ways[0][ways[0].index("-input_format") + 1] == "mjpeg" and "640x480" in ways[1]


def test_the_monitors_of_linux(monkeypatch):
    text = "Monitors: 2\n 0: +HDMI-1 1920/527x1080/296+2560+0  HDMI-1\n 1: +*DP-1 2560/597x1440/336+0+0  DP-1\n"
    assert vr.parse_xrandr(text) == [(0, 0, 2560, 1440), (2560, 0, 1920, 1080)]
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setattr(vr, "_x11_monitors", lambda: vr.parse_xrandr(text))
    got = vr.screens()
    assert [g["name"] for g in got] == ["Screen 1 (2560 × 1440)", "Screen 2 (1920 × 1080)"] and got[1]["ways"][0][-1] == ":0+2560,0"
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert "Wayland" in vr.why_no_screen() and vr.screens() == []


def test_an_ffmpeg_that_cannot_read_a_camera_is_passed_over(monkeypatch):
    monkeypatch.setattr(vr, "_found", {})
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(vr, "find_ffmpeg", lambda: "small")
    monkeypatch.setattr(vr, "_imageio_ffmpeg_exe", lambda: "ours")
    lists = {"small": " D  lavfi           Libavfilter virtual input device\n",
             "ours": " D  lavfi           x\n DE video4linux2,v4l2 Video4Linux2 output device\n"}
    monkeypatch.setattr(vr, "_ask", lambda exe, *a, **k: lists[exe])
    assert vr.ffmpeg_for("camera") == "ours"
    lists["ours"] = lists["small"]
    with pytest.raises(vr.RecordError, match="cannot read the screen"):
        vr.ffmpeg_for("screen")


# --------------------------------------------------------------------- filming, from a drawn camera
def _drawn(size="320x240", more=""):
    """A camera whose picture says how old it is: its red goes up by 20 a second."""
    return ["-re", "-f", "lavfi", "-i", "color=black:s=%s:r=30%s,format=gbrp,geq=r='20*T':g=0:b=0" % (size, more)]


@pytest.fixture
def drawn(monkeypatch):
    """One camera and one screen, drawn by FFmpeg, and no microphone."""
    there = {"camera": [{"id": "cam", "name": "Drawn camera", "input": "cam"}]}
    monkeypatch.setattr(vr, "ffmpeg_for", lambda kind: video.find_ffmpeg())
    monkeypatch.setattr(vr, "cameras", lambda: there["camera"])
    monkeypatch.setattr(vr, "camera_ways", lambda cam: there.get("ways") or [_drawn()])
    monkeypatch.setattr(vr, "screens", lambda: [{"id": "1", "name": "The screen", "ways": [_drawn("640x360")]}])
    monkeypatch.setattr(vr, "why_no_screen", lambda: "")
    monkeypatch.setattr(vr, "_windows_says_no", lambda: False)
    monkeypatch.setattr(voice_record, "why_not", lambda: "none")
    return there


def _red(path, at):
    raw = subprocess.run([video.find_ffmpeg(), "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", "-vf", "scale=1:1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, check=True).stdout
    return raw[0]


def test_the_countdown_is_cut_off_at_its_end(drawn, tmp_path):
    feed, film = vr.Feed(), str(tmp_path / "f.nut")
    cap, which = vr.start("camera", "cam", feed, film)
    assert which == "cam"
    seq, jpeg = feed.frame(0, 5)
    assert jpeg[:2] == b"\xff\xd8" and jpeg[-2:] == b"\xff\xd9" and feed.frame(seq, 5)[0] > seq
    time.sleep(vr.COUNT + 1.5)
    cap.stop()
    whole = time.monotonic() - cap.began                                    # a busy PC takes longer to end it
    assert cap._proc.poll() is not None
    path = vr.finish(film, str(tmp_path / "p"))
    assert path == str(tmp_path / "p" / "Recorded clips" / "Recording.mp4")
    assert _red(path, 0) == pytest.approx(_red(film, vr.COUNT), abs=1)      # its first picture is the camera's of second 3
    assert _red(path, 0) == pytest.approx(20 * vr.COUNT, abs=8)             # (an older FFmpeg reads it a little darker)
    assert 1 <= clip_cut.read(path)["seconds"] <= whole - vr.COUNT + 0.9      # the drawn camera sends its first half second at once
    assert vr.finish(film, str(tmp_path / "p")).endswith("Recording 2.mp4")     # never over another


def test_a_picture_no_larger_than_full_hd_with_even_sides(drawn, tmp_path):
    drawn["ways"] = [["-f", "lavfi", "-i", "testsrc=s=2561x1441:r=30:d=4"]]
    cap, _ = vr.start("camera", "", vr.Feed(), str(tmp_path / "f.nut"))
    cap._proc.wait(60)
    cap.stop()
    got = clip_cut.read(vr.finish(cap.film, str(tmp_path)))
    assert (got["w"], got["h"]) == (1918, 1080) or (got["w"], got["h"]) == (1920, 1080)


@pytest.mark.parametrize("late", [0, 1])
def test_the_sound_lies_where_it_was_heard(drawn, tmp_path, late):
    """A beep 4 seconds after the film began is 1 second into the clip, whenever the microphone came on."""
    film = str(tmp_path / "f.nut")
    subprocess.run([video.find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=30:d=6", *vr.film_args(film)], check=True)
    rate, on = 48000, 3.5 if late else -0.7                                # when it came on, in the film's seconds
    n = range(int(rate * (5 - on)))
    wav = array.array("h", (int(9000 * math.sin(i * .06)) if 4 <= i / rate + on < 4.2 else 0 for i in n))
    voice_record.write_wav(str(tmp_path / "s.wav"), wav, rate)
    path = vr.finish(film, str(tmp_path), str(tmp_path / "s.wav"), vr.COUNT - on)
    raw = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, check=True).stdout
    got = array.array("h", raw)
    first = next(i for i, v in enumerate(got) if abs(v) > 2000) / 8000
    assert first == pytest.approx(1.0, abs=0.06)
    assert clip_cut.read(path)["seconds"] == pytest.approx(3, abs=0.1)      # the sound ended a second early


def test_what_goes_wrong_is_said(drawn, tmp_path, monkeypatch):
    drawn["ways"] = [["-f", "lavfi", "-i", "nosuchfilter"], ["-f", "lavfi", "-i", "nosuchfilter"]]
    with pytest.raises(vr.RecordError, match="Close any other program|Check that no other"):
        vr.start("camera", "", vr.Feed())
    drawn["ways"] = [["-f", "lavfi", "-i", "nosuchfilter"], _drawn()]
    cap = vr.start("camera", "", vr.Feed())[0]                              # the second way opens
    cap.stop()
    looked = []
    look = vr.open_ways
    monkeypatch.setattr(vr, "open_ways", lambda *a: looked.append(a) or look(*a))
    vr.start("camera", "", vr.Feed(), again=cap.opened)[0].stop()           # recording does not look it all up again
    assert not looked
    exe, _ways, which = cap.opened
    vr.start("camera", which, vr.Feed(), again=(exe, [["-i", str(tmp_path / "gone")]], which))[0].stop()
    assert looked                                                           # unless that no longer opens
    drawn["camera"] = []
    with pytest.raises(vr.RecordError, match="No camera found"):
        vr.start("camera", "", vr.Feed())
    (tmp_path / "file").write_text("")
    with pytest.raises(vr.RecordError, match="project folder"):
        vr.finish("x", str(tmp_path / "file"))
    with pytest.raises(vr.RecordError, match="could not be saved"):
        vr.finish(str(tmp_path / "gone.nut"), str(tmp_path))
    assert os.listdir(tmp_path / vr.RECORDED_CLIPS_DIR) == []


def test_the_recordings_are_not_game_files():
    assert checksums.RECORDED_CLIPS_DIR in checksums.NON_ASSET_DIRS and checksums.RECORDED_CLIPS_DIR in original_match._EXTRACT_SKIP
    src = open(staged_changes.__file__, encoding="utf-8").read()
    assert "checksums.RECORDED_CLIPS_DIR" in src


# --------------------------------------------------------------------- the window
def _phase(w, *phases, timeout=25):
    return _wait(w, lambda st: st.get("record") and st["record"]["phase"] in phases, timeout=timeout)["record"]


def _record(w, rel, seconds=0.8, mic=None):
    """Record *seconds* for *rel*, and wait for the cutter."""
    assert w.call("video.record_open", rel) is True
    _phase(w, "live")
    assert w.call("video.record_start", mic) is True
    _phase(w, "rec")
    time.sleep(seconds)
    assert w.call("video.record_stop") is True
    return _wait(w, lambda st: st.get("clip_cut") and not st["clip_cut"]["busy"], timeout=25)["clip_cut"]


def _gone(path, seconds=10):
    end = time.time() + seconds
    while os.path.exists(path) and time.time() < end:
        time.sleep(0.05)
    return not os.path.exists(path)


@pytest.mark.parametrize("mfr", _makers())
def test_every_maker_has_it(tmp_path, drawn, mfr):
    where = {"pedretti": "update/pinball/assets/fh2/videos/%s.mp4", "bof": "video/%s.ogv"}.get(mfr, "video/%s.mp4")
    folder = _real_project(tmp_path, [where % n for n in "ab"])
    with web_app(tmp_path, mfr=mfr, era="spike2" if mfr == "stern" else None) as w:
        rel = _rels(_scan(w, folder))[0]
        assert w.call("video.record_open", rel) is True
        shown = _phase(w, "live")
        assert (shown["rel"], shown["sw"], shown["sh"], shown["camera"], shown["mic"]) == (rel, 320, 240, "cam", None)
        cap = _tab(w)._rec.capture
        assert w.call("video.record_close") is True
        cap._proc.wait(10)                                      # the camera is off
        assert w.state("video").get("record") is None


def test_a_recording_goes_in_the_slot(tmp_path, drawn):
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        tab = _tab(w)
        cut = _record(w, rel)
        assert w.state("video").get("record") is None and cut["rel"] == rel and cut["name"] == "Recording.mp4"
        rec = str(folder / "Recorded clips" / "Recording.mp4")
        c = cut["clip"]
        assert os.path.exists(rec) and _red(rec, 0) == pytest.approx(20 * vr.COUNT, abs=5)
        assert w.call("video.clipcut_use", 0, 0.5, c["box"]) is True
        _wait(w, lambda st: not st.get("clip_cut") and tab._open_target(rel, "rep"), timeout=25)
        part = tab._open_target(rel, "rep")
        assert os.path.dirname(part) == str(folder / "Cut clips") and os.path.exists(rec)      # kept: the part can be changed
        assert clip_cut.find(str(folder), part)["source"] == rec
        assert w.call("video.clipcut_open", rel) is True
        assert _wait(w, lambda st: st.get("clip_cut") and not st["clip_cut"]["busy"])["clip_cut"]["name"] == "Recording.mp4"
        w.call("video.clipcut_close")
        time.sleep(0.8)
        assert os.path.exists(rec)                              # closing it again throws nothing away
        # one that is not used goes
        _record(w, rel, 0.6)
        other = str(folder / "Recorded clips" / "Recording 2.mp4")
        assert os.path.exists(other)
        w.call("video.clipcut_close")
        assert _gone(other) and os.path.exists(rec)


def test_no_camera_says_so_and_one_plugged_in_is_found(tmp_path, drawn):
    cams, drawn["camera"] = drawn["camera"], []
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        assert w.call("video.record_open", rel) is True
        shown = _phase(w, "off")
        assert shown["cameras"] == [] and "Plug a webcam in" in shown["why_camera"] and not shown["error"]
        assert w.call("video.record_start") is False
        assert w.call("video.record_source", "screen") is True          # the screen still works
        assert _phase(w, "live")["kind"] == "screen"
        assert w.call("video.record_source", "camera") is True
        assert _phase(w, "off")["kind"] == "camera"
        drawn["camera"] = cams
        assert w.call("video.record_look") is True
        assert _phase(w, "live")["camera"] == "cam"
        assert w.call("video.record_source", "nonsense") is False


def test_stop_during_the_countdown_goes_back_and_too_short_says_so(tmp_path, drawn):
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        w.call("video.record_open", rel)
        _phase(w, "live")
        w.call("video.record_start")
        assert _phase(w, "count")["count"] == 3
        assert w.call("video.record_stop") is True
        assert _phase(w, "live")["error"] == ""
        w.call("video.record_start")
        _phase(w, "rec")
        w.call("video.record_stop")
        assert "too short" in _phase(w, "live")["error"]
        assert not (folder / "Recorded clips").exists()


def test_a_camera_that_goes_away_keeps_what_it_filmed(tmp_path, drawn):
    drawn["ways"] = [["-re", "-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=4.5"]]
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        w.call("video.record_open", rel)
        _phase(w, "live")
        w.call("video.record_start")
        cut = _wait(w, lambda st: st.get("clip_cut") and not st["clip_cut"]["busy"], timeout=25)["clip_cut"]
        assert "stopped sending pictures" in cut["note"] and cut["clip"]["seconds"] == pytest.approx(1.5, abs=0.3)


def test_the_longest_recording_ends_by_itself(tmp_path, drawn, monkeypatch):
    monkeypatch.setattr(vr, "LONGEST", 1)
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        w.call("video.record_open", _rels(_scan(w, folder))[0])
        _phase(w, "live")
        w.call("video.record_start")
        cut = _wait(w, lambda st: st.get("clip_cut") and not st["clip_cut"]["busy"], timeout=25)["clip_cut"]
        assert cut["clip"]["seconds"] == pytest.approx(1, abs=0.3) and not cut["note"]


class _Mic:
    """A microphone that comes on with the film; *bad* says nothing was heard."""
    bad, made = False, []

    def __init__(self, name="", on_level=None, on_full=None, longest=None, keep=True):
        self.name, self.longest, self.keep, self.off = name, longest, keep, False
        _Mic.made.append(self)
        on_level(0.5, 0.05)

    def cancel(self):
        self.off = True

    def stop(self, path):
        self.off = True
        if self.bad:
            raise voice_record.RecordError("The recording is silent.")
        voice_record.write_wav(path, array.array("h", [3000, -3000] * 48000 * 4), 48000)


@pytest.mark.parametrize("bad", [False, True])
def test_the_microphone_is_recorded_when_picked(tmp_path, drawn, monkeypatch, bad):
    monkeypatch.setattr(voice_record, "why_not", lambda: "")
    monkeypatch.setattr(voice_record, "inputs", lambda refresh=True: ["Mic One"])
    monkeypatch.setattr(voice_record, "Recorder", _Mic)
    monkeypatch.setattr(_Mic, "bad", bad)
    monkeypatch.setattr(_Mic, "made", [])
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        cut = _record(w, rel, mic="Mic One")
        mic, = _Mic.made
        assert mic.name == "Mic One" and mic.off and mic.longest > vr.LONGEST + vr.COUNT
        sound = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", str(folder / "Recorded clips" / "Recording.mp4"), "-map",
                                "0:a:0", "-f", "null", "-"], stderr=subprocess.DEVNULL).returncode == 0
        assert sound is not bad and ("no sound" in cut["note"]) is bad           # the picture is kept either way
        w.call("video.clipcut_close")
        w.call("video.record_open", rel)
        assert _phase(w, "live")["mic"] == "Mic One"                            # picked again next time


def test_closing_the_app_turns_the_camera_off(tmp_path, drawn):
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        w.call("video.record_open", _rels(_scan(w, folder))[0])
        _phase(w, "live")
        w.call("video.record_start")
        _phase(w, "count")
        cap = _tab(w)._rec.capture
        folder_of_takes = _tab(w)._rec.dir
    cap._proc.wait(10)
    assert _gone(folder_of_takes)


def test_the_page_gets_the_live_picture():
    feed = vr.Feed()
    assert feed.frame(0, 0.01) == (0, None)
    threading.Timer(0.1, feed.put, [b"one"]).start()
    assert feed.frame(0, 5) == (1, b"one")
    feed.end()
    assert feed.frame(1, 5) is None


def test_the_mac_app_may_ask_for_the_camera():
    with open(os.path.join(ROOT, "installer", "build_macos.sh"), encoding="utf-8") as f:
        mac = f.read()
    assert mac.index("NSCameraUsageDescription") < mac.rindex("codesign")
