"""PAD-2334: a clip's frames are read by one ffmpeg, and are the same frames."""
import shutil
import subprocess

import pytest

from pinball_decryptor.core import picture_search as ps, video

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"),
                                  reason="needs ffmpeg")


@pytest.fixture
def clip(tmp_path):
    path = str(tmp_path / "it's a [clip], 50%.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=s=320x180:d=6:r=10", "-pix_fmt", "yuv420p", path],
                   check=True)
    return path


@needs_ffmpeg
def test_same_pictures_as_one_by_one(clip, monkeypatch):
    at = [0.0, 1.2, 3.0, 4.8]
    want = [video.extract_frame_png(clip, t, 224, 224) for t in at]
    assert len(set(want)) == 4
    # and without falling back
    monkeypatch.setattr(video, "extract_frame_png", None)
    from PIL import Image
    import io
    got = video.extract_frames_png(clip, at, 224, 224)
    assert [Image.open(io.BytesIO(p)).convert("RGB").tobytes() for p in got] \
        == [Image.open(io.BytesIO(p)).convert("RGB").tobytes() for p in want]


@needs_ffmpeg
def test_a_place_past_the_end_costs_only_that_frame(clip):
    assert len(video.extract_frames_png(clip, [1.0, 99.0], 224, 224)) == 1


@needs_ffmpeg
def test_falls_back_to_one_by_one(clip, monkeypatch):
    monkeypatch.setattr(video, "_frames_at_once", lambda *a: [])
    assert len(ps.look(clip, "video")) == 3


def test_no_file():
    assert video.extract_frames_png("", [1, 2], 9, 9) == []
