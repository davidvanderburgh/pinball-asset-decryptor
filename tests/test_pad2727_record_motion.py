"""PAD-2727 Record a clip: a take ends at the length of the slot's clip, the microphone's level shows, the clip lands."""
import json
import math
import os
import shutil
import subprocess
import time

import pytest

from pinball_decryptor.core import video, video_record as vr, voice_record
from tests.test_pad2344_clip_cut import _makers, _real_project, _tab
from tests.test_pad2602_video_record import _Mic, _drawn, _phase, drawn  # noqa: F401 (drawn is a fixture)
from tests.test_webui_video import _rels, _scan, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")
pytestmark = pytest.mark.skipif(not video.find_ffmpeg(), reason="needs ffmpeg")


def _pictures(path):
    """How many pictures the clip at *path* has."""
    r = subprocess.run([video.find_ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                       stdout=subprocess.PIPE, check=True)
    return sum(1 for line in r.stdout.splitlines() if not line.startswith(b"#"))


@pytest.fixture
def mic(monkeypatch):
    monkeypatch.setattr(voice_record, "why_not", lambda: "")
    monkeypatch.setattr(voice_record, "inputs", lambda refresh=True: ["Mic One"])
    monkeypatch.setattr(voice_record, "Recorder", _Mic)
    monkeypatch.setattr(_Mic, "made", [])
    return _Mic.made


def _heard(w, kind):
    got = []
    publish = w.ctx.bus.publish
    w.ctx.bus.publish = lambda event, **data: (got.append(data) if event == kind else None, publish(event, **data))[1]
    return got


@pytest.mark.parametrize("seconds,pictures", [(5, 150), (4.97, 150), (149 / 30, 149), (5.001, 151), (0.5, 15), (500, 3600), (None, 3600)])
def test_the_film_has_the_pictures_of_the_slot(seconds, pictures):
    """Picture n of the film is n / 30 seconds in; the countdown's 90 are cut off."""
    end = vr.film_seconds(seconds)
    assert sum(1 for n in range(4000) if n / vr.RATE < end) - vr.COUNT * vr.RATE == pictures


def test_a_film_is_cut_at_its_length_and_the_live_picture_goes_on(drawn, tmp_path):  # noqa: F811
    feed = vr.Feed()
    cap, _ = vr.start("camera", "", feed, str(tmp_path / "f.nut"), length=0.7)
    cap.wait_full(timeout=15)
    assert cap._shown >= cap._full and cap._proc.poll() is None
    seq = feed.frame(0, 5)[0]
    assert feed.frame(seq, 5)[0] > seq
    cap.stop()
    assert _pictures(vr.finish(cap.film, str(tmp_path))) == 21


@pytest.mark.parametrize("mfr,era,sound", [("stern", "spike2", None), ("stern", "spike2", "Mic One"), ("stern", "spike3", "Mic One")]
                         + [(m, None, "Mic One") for m in _makers() if m != "stern"])
def test_a_webcam_take_ends_by_itself_at_the_slots_length(tmp_path, drawn, mic, mfr, era, sound):  # noqa: F811
    """Every maker with Replace Video (PAD-2807), in the clips its games have."""
    where = {"pedretti": "update/pinball/assets/fh2/videos/%s.mp4", "bof": "video/%s.ogv"}.get(mfr, "video/%s.mp4")
    folder = _real_project(tmp_path, [where % n for n in "ab"])
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        rel = _rels(_scan(w, folder))[0]
        levels, kept = _heard(w, "video_mic_level"), _heard(w, "clip_kept")
        assert w.call("video.record_open", rel) is True
        st = _phase(w, "live")
        assert st["can_stop"] and st["stop_camera"] is True and st["stop_screen"] is False
        assert w.call("video.record_start", sound) is True
        assert _phase(w, "rec")["stops"] == st["stock"]
        cut = _wait(w, lambda s: s.get("clip_cut") and not s["clip_cut"]["busy"], timeout=25)["clip_cut"]     # nobody presses Stop
        assert _pictures(folder / "Recorded clips" / "Recording.mp4") == math.ceil(st["stock"] * 30 - 0.01) and not cut["note"]
        assert bool(levels) is (sound is not None)
        c = cut["clip"]
        assert (c["start"], c["end"]) == (0, pytest.approx(st["stock"], abs=0.05)) and not kept
        assert w.call("video.clipcut_use", c["start"], c["end"], c["box"]) is True
        _wait(w, lambda s: not s.get("clip_cut") and _tab(w)._open_target(rel, "rep"), timeout=25)
        end = time.time() + 5
        while not kept and time.time() < end:
            time.sleep(0.02)
        assert kept == [{"rel": rel}]                               # the page lands it
        assert video.detect_video_info(_tab(w)._open_target(rel, "rep")).duration == pytest.approx(st["stock"], abs=0.04)


def test_unticked_it_runs_on_and_each_kind_remembers(tmp_path, drawn):  # noqa: F811
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        rel = _rels(_scan(w, folder))[0]
        w.call("video.record_open", rel)
        stock = _phase(w, "live")["stock"]
        assert w.call("video.record_to_slot", False) is True
        w.call("video.record_start")
        assert _phase(w, "rec")["stops"] == 0
        time.sleep(stock + 0.5)
        assert w.state("video")["record"]["phase"] == "rec"
        assert w.call("video.record_to_slot", True) is False        # not while it records
        w.call("video.record_close")
        w.call("video.record_open", rel)
        assert _phase(w, "live")["stop_camera"] is False
        w.call("video.record_source", "screen")
        assert _phase(w, "live")["stop_screen"] is False
        assert w.call("video.record_to_slot", True) is True
        st = w.state("video")["record"]
        assert st["stop_screen"] is True and st["stop_camera"] is False


def test_the_level_shows_before_recording_and_the_microphone_goes_off(tmp_path, drawn, mic):  # noqa: F811
    folder = _real_project(tmp_path)

    def until(test):
        end = time.time() + 10
        while not test() and time.time() < end:
            time.sleep(0.02)
        assert test()
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        levels = _heard(w, "video_mic_level")
        w.call("video.record_open", _rels(_scan(w, folder))[0])
        _phase(w, "live")
        assert not mic                                              # No sound is picked: none is opened
        assert w.call("video.record_mic", "Mic One") is True
        until(lambda: mic and levels)
        assert mic[0].keep is False and levels[0] == {"peak": 0.5} and w.state("video")["record"]["phase"] == "live"
        assert w.call("video.record_mic", None) is True
        until(lambda: mic[0].off)
        w.call("video.record_mic", "Mic One")
        until(lambda: len(mic) == 2)
        w.call("video.record_start", "Mic One")
        _phase(w, "count")
        assert mic[1].off and mic[2].keep and not mic[2].off        # the one that listened makes way for the recording's
        w.call("video.record_stop")
        _phase(w, "live")
        until(lambda: len(mic) == 4)
        assert mic[2].off and not mic[3].off and not mic[3].keep
        w.call("video.record_close")
        until(lambda: mic[3].off)


def test_a_microphone_that_does_not_open_is_no_error_until_record(tmp_path, drawn, mic, monkeypatch):  # noqa: F811
    def no(*_a, **_k):
        raise voice_record.RecordError("The microphone could not be opened.")
    monkeypatch.setattr(voice_record, "Recorder", no)
    folder = _real_project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        w.call("video.record_open", _rels(_scan(w, folder))[0])
        _phase(w, "live")
        w.call("video.record_mic", "Mic One")
        time.sleep(0.5)
        assert w.state("video")["record"]["phase"] == "live" and not w.state("video")["record"]["error"]
        w.call("video.record_start", "Mic One")
        assert "could not be opened" in _phase(w, "off")["error"]


def test_a_recorder_that_only_listens_keeps_nothing(monkeypatch):
    monkeypatch.setattr(voice_record, "_sounddevice", lambda: object())
    monkeypatch.setattr(voice_record.Recorder, "_open", lambda self, _sd, _name: None)
    got, full = [], []
    r = voice_record.Recorder(on_level=lambda p, s: got.append((p, s)), on_full=lambda: full.append(1), longest=0.1, keep=False)
    for _ in range(50):
        r.feed(b"\xff\x3f" * 2400)
    assert len(got) == 50 and got[-1] == (pytest.approx(0.5, abs=0.001), 0) and not full and not len(r._samples)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_numbers_in_dots_fit_in_the_ring(tmp_path):
    with open(os.path.join(JS, "tabs", "video_record.js"), encoding="utf-8") as f:
        src = f.read()
    at = src.index("export function dotWord")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    shutil.copy(os.path.join(JS, "core", "dots.js"), tmp_path / "dots.js")
    (tmp_path / "run.js").write_text(
        'import { layout, litAt } from "./dots.js";\n' + src[at:src.index("\n}\n", at) + 3]
        + 'console.log(JSON.stringify(["3", "12", "1:05"].map(dotWord)));\n', encoding="utf-8")
    r = subprocess.run(["node", "run.js"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    for dots, lit in zip(json.loads(r.stdout), (14, 24, 48)):
        assert all(math.hypot(d["x"] - 100, d["y"] - 100) + d["r"] < 86 for d in dots)      # inside the ring's dots
        assert 0 < sum(1 for d in dots if "at" in d) < len(dots) and abs(sum(1 for d in dots if "at" in d) - lit) < 15
