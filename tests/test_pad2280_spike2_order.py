"""PAD-2280: a Spike 2 Extract lists the card first and decodes in a queue the
user can jump."""
import os

import pytest

from pinball_decryptor.core.extract_feed import ExtractFeed
from pinball_decryptor.plugins.stern import engine


def _sounds(*idxs):
    return [{"idx": i, "length": 44100, "chan": 1} for i in idxs]


class _Emu:
    """Decodes any sound to ten samples; *bad* ones come to nothing."""

    def __init__(self, bad=()):
        self.bad, self.order = bad, []

    def decode(self, p, cancel=None, progress=None):
        import numpy as np
        self.order.append(p["idx"])
        if p["idx"] in self.bad:
            return None
        return np.zeros(10, np.int64), None, False

    def boot(self):
        pass

    def close(self):
        pass


def _run(tmp_path, params, feed, monkeypatch, emu, workers=1, cancel=lambda: False):
    from pinball_decryptor.plugins.stern.spike2 import emulator
    monkeypatch.setattr(emulator, "Spike2Emu", lambda *a: emu)
    monkeypatch.setattr(emulator, "emitted_total", lambda p: p["length"])
    monkeypatch.setattr(engine, "_decode_workers", lambda *a: workers)
    (tmp_path / "audio").mkdir(exist_ok=True)
    names = engine._sound_file_names(params, {2: "SE FX HORN"}, False)
    return engine._SoundRun("gr", "img", params, names, str(tmp_path),
                            lambda *a, **k: None, cancel, None, feed)


@pytest.fixture
def feed(tmp_path):
    f = ExtractFeed(str(tmp_path))
    f.begin()
    yield f
    f.finish(False)


def test_a_sound_asked_for_is_next(tmp_path, feed, monkeypatch):
    emu = _Emu()
    run = _run(tmp_path, _sounds(1, 2, 3), feed, monkeypatch, emu)
    feed.expect("audio", run.rows())
    row = feed.row("audio/idx0002 - SE FX HORN.wav")
    assert row.waiting and row.duration == 1.0 and row.size == 44 + 88200
    feed.want("audio/idx0003.wav")
    run.start()
    assert run.finish(None) == 3
    assert emu.order == [3, 1, 2]
    feed.settle()
    assert not feed.row("audio/idx0002 - SE FX HORN.wav").waiting
    assert not [f for f in os.listdir(tmp_path / "audio") if f.endswith(".part")]


def test_a_broken_pool_leaves_what_it_decoded_alone(tmp_path, feed, monkeypatch):
    """Those files may hold the user's own sound by the time the rest decodes."""
    emu = _Emu()
    run = _run(tmp_path, _sounds(1, 2, 3), feed, monkeypatch, emu, workers=2)

    def pool(gr, img, sounds, out, log, progress, cancel, n, log_line=None, feed=None):
        (tmp_path / "audio" / "idx0001.wav").write_bytes(b"mine")
        feed.landed("audio/idx0001.wav", final=True)
        raise RuntimeError("a worker died")
    monkeypatch.setattr(engine, "_parallel_decode", pool)
    run.start()
    assert run.finish(None) == 3
    assert emu.order == [2, 3]
    assert (tmp_path / "audio" / "idx0001.wav").read_bytes() == b"mine"


def test_a_sound_that_never_decodes_leaves_no_older_copy(tmp_path, feed, monkeypatch):
    run = _run(tmp_path, _sounds(1, 2), feed, monkeypatch, _Emu(bad=(1,)))
    feed.expect("audio", run.rows())
    (tmp_path / "audio" / "idx0001.wav").write_bytes(b"an earlier extract's")
    run.start()
    assert run.finish(None) == 1
    assert sorted(os.listdir(tmp_path / "audio")) == ["idx0002 - SE FX HORN.wav"]
    assert feed.row("audio/idx0001.wav").failed


def test_a_cancelled_run_keeps_the_older_copies(tmp_path, feed, monkeypatch):
    run = _run(tmp_path, _sounds(1), feed, monkeypatch, _Emu(), cancel=lambda: True)
    (tmp_path / "audio" / "idx0001.wav").write_bytes(b"an earlier extract's")
    run.start()
    assert run.finish(None) == 0
    assert os.listdir(tmp_path / "audio") == ["idx0001.wav"]


def test_twins_this_run_writes_again_stay_until_replaced(tmp_path):
    for fn in ("idx0001 - OLD NAME.wav", "idx0002 - SE FX HORN.wav", "idx0003.wav"):
        (tmp_path / fn).write_bytes(b"x")
    engine._remove_renamed_audio_twins(str(tmp_path),
                                       keep={"idx0002 - SE FX HORN.wav"})
    assert sorted(os.listdir(tmp_path)) == ["idx0002 - SE FX HORN.wav", "idx0003.wav"]


class _Reader:
    def __init__(self):
        self.order = []

    def extract_file(self, node, out):
        self.order.append(node["name"])
        with open(out, "wb") as f:
            f.write(b"x" * node["size"])


def test_a_video_asked_for_is_next(tmp_path, feed):
    vids = [("/v/%s" % n, {"name": n, "size": 4}, "") for n in "abc"]
    (tmp_path / "video").mkdir()
    plan = engine.VideoPlan(vids, [(n + ".mp4", True) for n in "abc"], {},
                            str(tmp_path / "video"))
    feed.expect("video", plan.rows())
    reader = _Reader()
    plan.copy_wanted(reader, feed)
    assert reader.order == []            # nobody asked: videos wait their turn
    feed.want("video/c.mp4")
    plan.copy_wanted(reader, feed)
    assert reader.order == ["c"]
    assert engine.extract_videos(reader, str(tmp_path), plan=plan, feed=feed) == 3
    assert reader.order == ["c", "a", "b"]
    lines = (tmp_path / "video" / "manifest.txt").read_text("utf-8").splitlines()
    assert [ln.split("\t")[0] for ln in lines[1:]] == ["a.mp4", "b.mp4", "c.mp4"]
