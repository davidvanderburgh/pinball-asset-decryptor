"""PAD-2289: a clip converted for a game that plays Theora is whole, also with the ffmpeg whose encoder damages it."""
import subprocess

import pytest

from pinball_decryptor.core import video as V

FF = V.find_ffmpeg()


def _run(*args):
    return subprocess.run([FF, "-hide_banner", "-v", "error", "-nostdin", *args], capture_output=True, text=True, timeout=120)


@pytest.fixture
def clip(tmp_path):
    if not FF:
        pytest.skip("no ffmpeg")
    if "libtheora" not in subprocess.run([FF, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout:
        pytest.skip("this ffmpeg has no Theora encoder")
    src = str(tmp_path / "src.mp4")
    assert _run("-y", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=2", "-pix_fmt", "yuv420p", src).returncode == 0
    return src


def _whole(path):
    r = _run("-i", str(path), "-f", "null", "-")
    return r.returncode == 0 and not r.stderr.strip()


def test_converted_clip_reads_back_whole(clip, tmp_path):
    dst = str(tmp_path / "out.ogv")
    ok, why = V.transcode_video_to(clip, dst, V.detect_video_info(clip))
    assert ok, why
    assert _whole(dst)


def test_attract_clip_reads_back_whole(clip, tmp_path):
    from pinball_decryptor.plugins.jjp import maker_attract as MA
    dst = str(tmp_path / "a.ogv")
    args = MA._FFMPEG["ogv"]
    assert _run("-y", "-i", clip, *args, *V.theora_args(FF, args), dst).returncode == 0
    assert _whole(dst)


def test_spooky_clip_reads_back_whole(clip, tmp_path):
    from pinball_decryptor.plugins.spooky import video_modes as SV
    dst = str(tmp_path / "s.ogv")
    assert SV._webm(clip, dst, print, SV.CLIP_FORMATS["godot"][1])
    assert _whole(dst)


def test_only_a_broken_encoder_gets_the_bigger_clip(monkeypatch):
    asked = []
    monkeypatch.setattr(V, "_THEORA_BROKEN", {})
    monkeypatch.setattr(V, "_try_theora", lambda ff: asked.append(ff) or ff == "bad")
    theora, h264 = ["-c:v", "libtheora"], ["-c:v", "libx264"]
    assert V.theora_args("bad", theora) == ["-g", "1"] == V.theora_args("bad", theora)
    assert V.theora_args("good", theora) == []
    assert V.theora_args("bad", h264) == [] and asked == ["bad", "good"]


def test_a_check_that_cannot_run_changes_nothing():
    assert V._try_theora("no-such-ffmpeg-here") is False
