"""PAD-2771: long VP9 / VP8 / Theora clips are encoded in pieces on every core."""

import io
import json
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.core import video, video_pieces as vp
from pinball_decryptor.core.video import VideoInfo

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="needs ffmpeg")

VP9 = ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "4", "-row-mt", "1"]


@pytest.fixture(autouse=True)
def eight_cores(monkeypatch):
    monkeypatch.setattr(vp, "_CORES", 8)


def _slot(codec="vp9", **kw):
    got = dict(width=320, height=180, fps=30.0, duration=0.0, has_audio=True,
               audio_rate=48000, audio_channels=2, vcodec=codec,
               pix_fmt="yuv420p")
    got.update(kw)
    return VideoInfo("slot", **got)


# -- which clips ----------------------------------------------------------

def test_only_long_clips_of_the_slow_encoders():
    assert vp.suits(VP9, False, 300, 30)
    assert vp.suits(["-c:v", "libvpx"], False, 300, 30, budget=10 ** 7)
    assert vp.suits(["-c:v", "libtheora"], False, 300, 30)
    assert not vp.suits(["-c:v", "libx264"], False, 300, 30)
    assert not vp.suits(VP9, True, 300, 30), "see-through clips stay whole"
    assert not vp.suits(VP9, False, 20, 30), "short clips stay whole"
    assert not vp.suits(VP9, False, None, 30)
    assert not vp.suits(VP9, False, 300, 0)
    assert not vp.suits(["-c:v", "libtheora"], False, 300, 30, budget=10 ** 7)


def test_few_cores_stay_whole(monkeypatch):
    monkeypatch.setattr(vp, "_CORES", 2)
    assert not vp.suits(VP9, False, 300, 30)


@pytest.mark.parametrize("codec,gop,frames", [
    ("vp9", 0, 128), ("vp8", 0, 128), ("theora", 0, 120), ("vp9", 3, 126),
    ("theora", 1, 128), ("vp8", 8, 128)])
def test_a_piece_keeps_the_key_frame_spacing(codec, gop, frames):
    assert vp.piece_frames(codec, gop) == frames


def test_spread_is_even():
    assert vp._spread(range(10), 2) == [2, 7]
    assert vp._spread(range(3), 9) == [0, 1, 2]
    assert vp._spread(range(5), 0) == []


# -- the cutter -----------------------------------------------------------

def _el(ident, body):
    return ident + (len(body) | 1 << 28).to_bytes(4, "big") + body


def test_the_stream_is_cut_by_frames():
    head = (_el(b"\x1a\x45\xdf\xa3", b"doctype")
            + vp._SEGMENT + b"\x01" + b"\xff" * 7
            + _el(b"\x16\x54\xae\x6b", vp._CLUSTER * 3))     # an id in a body
    frames = [_el(vp._CLUSTER, bytes([i]) * 50) for i in range(7)]
    tail = _el(b"\x1c\x53\xbb\x6b", b"cues")
    got = [(h, list(f)) for h, f in
           vp._pieces(io.BytesIO(head + b"".join(frames) + tail), 3)]
    assert [h for h, _ in got] == [head] * 3
    assert [f for _, f in got] == [frames[:3], frames[3:6], frames[6:]]


def test_a_stream_that_stops_halfway_is_trouble():
    head = vp._SEGMENT + b"\x01" + b"\xff" * 7
    with pytest.raises(vp._Trouble):
        for _h, f in vp._pieces(
                io.BytesIO(head + _el(vp._CLUSTER, b"x" * 50)[:-9]), 3):
            list(f)


# -- rate control ---------------------------------------------------------

def test_vp8_is_given_a_ceiling_it_obeys():
    """``-b:v 0`` made libvpx's VP8 ignore the quality number altogether."""
    info = _slot("vp8", width=1360, height=768)
    args = video._vpx_quality_args(["-c:v", "libvpx"], info)
    assert args[args.index("-crf") + 1] == "32"
    assert int(args[args.index("-b:v") + 1]) == video.best_quality_cap(info) > 10 ** 7
    assert args[args.index("-qmin") + 1] == "20"
    assert video._vpx_quality_args(VP9, info) == ["-crf", "32", "-b:v", "0"]
    assert video._vpx_quality_args(VP9, info, True) == ["-crf", "20", "-b:v", "0"]
    assert video._vpx_quality_args(["-c:v", "libx264"], info) == []


def test_surround_sound_comes_down_to_the_slot():
    """libopus refuses a film's 5.1, so the clip could not go in at all."""
    film = _slot(audio_channels=6)
    assert video._surround_args(film, _slot()) == ["-ac", "2"]
    assert video._surround_args(film, _slot(audio_channels=0)) == ["-ac", "2"]
    assert video._surround_args(film, film) == []
    assert video._surround_args(_slot(), _slot(audio_channels=1)) == []
    assert video._surround_args(None, _slot()) == []


# -- real clips -----------------------------------------------------------

def _source(path, seconds=9, rate="24000/1001", sound="", size="320x180"):
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=s=%s:r=%s:d=%s" % (size, rate, seconds)]
        + (["-itsoffset", "0.5"] if sound == "late" else [])
        + ["-f", "lavfi", "-i", "sine=d=%s" % (seconds - 0.5), "-pix_fmt",
           "yuv420p", "-c:v", "libx264", "-preset", "ultrafast"]
        + (["-ac", "6"] if sound == "5.1" else []) + [str(path)], check=True)
    return str(path)


def _probe(path):
    got = json.loads(subprocess.run(
        [FFPROBE, "-v", "error", "-count_packets", "-show_streams", "-of",
         "json", str(path)], capture_output=True, check=True).stdout)
    return {s["codec_type"]: s for s in got["streams"]}


def _times(path):
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries",
         "packet=pts_time", "-of", "csv=p=0", str(path)],
        capture_output=True, check=True, text=True).stdout.split()
    return [float(t.strip(",")) for t in out]


def _same_picture(a, b):
    """Average PSNR of two clips' frames, in order."""
    err = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", a, "-i", b, "-lavfi",
         "[0:v]setpts=N[a];[1:v]setpts=N[b];[a][b]psnr", "-f", "null", "-"],
        capture_output=True, text=True).stderr
    got = err.split("average:")[1].split()[0]
    return float("inf") if got == "inf" else float(got)


def _both(monkeypatch, src, tmp_path, slot, ext=".webm", **kw):
    """The clip made in pieces and made whole."""
    made = []
    real = vp.encode
    monkeypatch.setattr(vp, "MIN_SECONDS", 2.0)
    monkeypatch.setattr(vp, "MIN_FREE", 0)
    monkeypatch.setattr(vp, "encode", lambda *a, **k: made.append(real(*a, **k)) or made[-1])
    new, old = str(tmp_path / ("new" + ext)), str(tmp_path / ("old" + ext))
    ok, detail = video.transcode_video_to(src, new, slot, **kw)
    assert ok, detail
    assert made == [True], detail
    monkeypatch.setattr(vp, "suits", lambda *a, **k: False)
    ok, detail = video.transcode_video_to(src, old, slot, **kw)
    assert ok, detail
    return new, old


@needs_ffmpeg
@pytest.mark.parametrize("codec,ext", [("vp9", ".webm"), ("vp8", ".webm"),
                                       ("theora", ".ogv")])
def test_pieces_make_the_same_clip(monkeypatch, tmp_path, codec, ext):
    src = _source(tmp_path / "src.mkv", sound="late")
    new, old = _both(monkeypatch, src, tmp_path, _slot(codec), ext)
    a, b = _probe(new), _probe(old)
    for kind, keys in (("video", ("codec_name", "nb_read_packets", "pix_fmt",
                                  "width", "height", "color_range",
                                  "color_space", "color_primaries")),
                       ("audio", ("codec_name", "nb_read_packets",
                                  "channels", "sample_rate"))):
        for key in keys:
            assert a[kind].get(key) == b[kind].get(key), key
    assert float(a["audio"]["start_time"]) == pytest.approx(
        float(b["audio"]["start_time"]), abs=0.002)
    ta, tb = _times(new), _times(old)
    assert ta == pytest.approx(tb, abs=0.0021)
    assert _same_picture(new, old) > 30
    err = subprocess.run([FFMPEG, "-v", "error", "-i", new, "-f", "null", "-"],
                         capture_output=True).stderr
    if codec != "theora":                      # this ffmpeg may damage Theora
        assert not err


@needs_ffmpeg
@pytest.mark.parametrize("extra", [
    ["-pix_fmt", "yuvj420p", "-color_range", "pc", "-colorspace", "bt709"],
    ["-pix_fmt", "yuv420p", "-colorspace", "smpte170m", "-color_primaries",
     "smpte170m", "-color_trc", "smpte170m"],
    ["-pix_fmt", "yuv444p"]], ids=["full", "bt601", "444"])
@pytest.mark.parametrize("limit", [None, 900_000])
def test_colours_stay_the_same(monkeypatch, tmp_path, extra, limit):
    """Full range and labelled clips, through both lossless codecs."""
    src = str(tmp_path / "src.mkv")
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "smptehdbars=s=180x320:r=30:d=14", "-c:v", "libx264",
                    "-preset", "ultrafast", "-qp", "4"] + extra + [src], check=True)
    new, old = _both(monkeypatch, src, tmp_path, _slot(has_audio=False),
                     max_bytes=limit)
    a, b = _probe(new)["video"], _probe(old)["video"]
    for key in ("color_range", "color_space", "color_transfer",
                "color_primaries", "pix_fmt", "nb_read_packets"):
        assert a.get(key) == b.get(key), key
    assert _same_picture(new, old) > 38


@needs_ffmpeg
def test_a_clip_whose_rate_changes(monkeypatch, tmp_path):
    a, b = (_source(tmp_path / ("%s.mkv" % r), seconds=5, rate=r) for r in ("30", "12"))
    listing = tmp_path / "l.txt"
    listing.write_text("file 30.mkv\nfile 12.mkv\n")
    src = str(tmp_path / "src.mkv")
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "concat", "-i",
                    str(listing), "-c", "copy", src], check=True)
    new, old = _both(monkeypatch, src, tmp_path, _slot())
    assert _times(new) == pytest.approx(_times(old), abs=0.0021)
    assert _same_picture(new, old) > 30


@needs_ffmpeg
def test_a_slot_that_does_not_say_its_rate(monkeypatch, tmp_path):
    """Barrels of Fun's Theora clips: the replacement keeps its own rate."""
    src = _source(tmp_path / "src.mkv", rate="25")
    new, old = _both(monkeypatch, src, tmp_path, _slot("theora", fps=0.0), ".ogv")
    assert _probe(new)["video"]["r_frame_rate"] == "25/1"
    assert _times(new) == pytest.approx(_times(old), abs=0.0021)


@needs_ffmpeg
@pytest.mark.parametrize("codec", ["vp9", "vp8"])
def test_a_size_limit_is_met_and_used(monkeypatch, tmp_path, codec):
    src = _source(tmp_path / "src.mkv", seconds=14)
    limit = 900_000
    new, _old = _both(monkeypatch, src, tmp_path, _slot(codec), max_bytes=limit)
    assert limit * 0.7 < os.path.getsize(new) <= limit


@needs_ffmpeg
@pytest.mark.parametrize("kw,seconds", [
    (dict(loop=True), 20), (dict(stretch=True), 14), (dict(), 13), (dict(), 6)],
    ids=["loop", "stretch", "pad", "trim"])
def test_length_choices_come_out_the_same(monkeypatch, tmp_path, kw, seconds):
    src = _source(tmp_path / "src.mkv", rate="25")
    new, old = _both(monkeypatch, src, tmp_path,
                     _slot(duration=float(seconds)), match_length=True, **kw)
    assert _times(new) == pytest.approx(_times(old), abs=0.0021)
    assert (_probe(new)["audio"]["nb_read_packets"]
            == _probe(old)["audio"]["nb_read_packets"])


@needs_ffmpeg
def test_surround_and_silent_slots(monkeypatch, tmp_path):
    src = _source(tmp_path / "src.mkv", sound="5.1")
    new, _old = _both(monkeypatch, src, tmp_path, _slot())
    assert _probe(new)["audio"]["channels"] == 2


@needs_ffmpeg
def test_a_silent_slot_stays_silent(monkeypatch, tmp_path):
    src = _source(tmp_path / "src.mkv")
    new, _old = _both(monkeypatch, src, tmp_path, _slot(has_audio=False))
    assert "audio" not in _probe(new)


@needs_ffmpeg
def test_shrinking_a_long_clip_goes_in_pieces_too(monkeypatch, tmp_path):
    src = _source(tmp_path / "src.mkv", seconds=14)
    big = str(tmp_path / "big.webm")
    assert video.transcode_video_to(src, big, _slot())[0]
    monkeypatch.setattr(vp, "MIN_SECONDS", 2.0)
    monkeypatch.setattr(vp, "MIN_FREE", 0)
    monkeypatch.setattr(video, "_run_budgeted_attempt", None)
    out = str(tmp_path / "fit.webm")
    limit = int(os.path.getsize(big) * 0.6)
    ok, detail = video.shrink_video_to_size(big, out, limit, _slot())
    assert ok and int(detail) <= limit
    assert _probe(out)["video"]["nb_read_packets"] == _probe(big)["video"]["nb_read_packets"]


@needs_ffmpeg
def test_trouble_falls_back_to_one_go(monkeypatch, tmp_path):
    src = _source(tmp_path / "src.mkv", seconds=5)
    monkeypatch.setattr(vp, "MIN_SECONDS", 2.0)
    monkeypatch.setattr(vp, "MIN_FREE", 1 << 60)           # no room, ever
    out = str(tmp_path / "out.webm")
    ok, detail = video.transcode_video_to(src, out, _slot())
    assert ok and "free space" in detail
    assert int(_probe(out)["video"]["nb_read_packets"]) == 150


@needs_ffmpeg
def test_cancel_stops_and_cleans_up(monkeypatch, tmp_path):
    src = _source(tmp_path / "src.mkv", seconds=20, size="960x540")
    monkeypatch.setattr(vp, "MIN_SECONDS", 2.0)
    monkeypatch.setattr(vp, "MIN_FREE", 0)
    folders = []
    real = vp.pad_temp.mkdtemp
    monkeypatch.setattr(vp.pad_temp, "mkdtemp",
                        lambda **k: folders.append(real(**k)) or folders[-1])
    asked = []
    got = video.transcode_video_to(
        src, str(tmp_path / "out.webm"), _slot(width=960, height=540),
        cancel_cb=lambda: asked.append(1) or len(asked) > 6)
    assert got == (False, "cancelled")
    assert folders and not any(os.path.exists(f) for f in folders)
