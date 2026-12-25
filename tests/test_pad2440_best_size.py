"""PAD-2440 (DoomWalrus666: "best size for every clip"): a clip goes on at the biggest size that needs no more of the
machine's video memory than its slot's own clip, and one button on the Video tab sets that for every replacement."""
import json
import os
import sys

import pytest

from pinball_decryptor.core import video_sizes as core
from pinball_decryptor.core.video import find_ffmpeg
from pinball_decryptor.plugins.stern import scene_edit
from pinball_decryptor.plugins.stern.video_sizes import frame_units
from tests.test_video_screen_sizes import _man, _slot
from tests.webui_harness import web_app

CORNER, FULL = (176, 128), (1360, 768)


def test_what_a_frame_takes():
    for wh, units in ((FULL, 6), ((1920, 1088), 12), ((520, 294), 1), (CORNER, 1), ((800, 608), 3), ((1024, 768), 5)):
        assert frame_units(*wh) == units, wh


def test_the_best_size_never_needs_more_memory_than_the_slot():
    def best(slot, mine, zoom, cost=frame_units):
        return core.best_size(slot, mine, (*slot, zoom), (1920, 1088), True, cost)
    # Godzilla's clips fill their memory already
    assert best(FULL, (1920, 1080), 1.32) == FULL
    # a small clip has room to grow, up to what the machine shows and what the file has
    got = best(CORNER, (1920, 1400), 1.6)
    assert got[0] > 270 and got[1] > 196 and frame_units(*got) == 1
    assert abs(got[0] / got[1] - CORNER[0] / CORNER[1]) < 0.02
    assert max(best(CORNER, (200, 146), 1.6)) <= 200
    # never zoomed, smaller than the slot, or a machine whose memory PAD doesn't know: the slot's size
    assert best(CORNER, (1920, 1400), 1.0) == CORNER
    assert best(CORNER, (100, 80), 1.6) == CORNER
    assert best(CORNER, (1920, 1400), 1.6, None) == CORNER
    for slot in (CORNER, FULL, (788, 591), (1360, 578), (400, 300)):
        for zoom in (1.05, 1.3, 1.6, 2.0):
            w, h = best(slot, (3840, 2160), zoom)
            assert w >= slot[0] and h >= slot[1] and frame_units(w, h) <= frame_units(*slot), (slot, zoom)


def _picks(tmp_path, monkeypatch):
    monkeypatch.setattr(scene_edit, "trees_of", lambda d: {"card": _man(1.32, clips=("big", "small"))})
    for n in ("big", "small"):
        (tmp_path / (n + ".mp4")).write_bytes(b"x")
    dims = {"big.mp4": (3840, 2160), "small.mp4": (640, 360)}
    return (str(tmp_path), {"video/big.mov": _slot(), "video/small.mov": _slot()},
            {"video/%s.mov" % n: str(tmp_path / (n + ".mp4")) for n in ("big", "small")},
            lambda p: dims.get(os.path.basename(p)) if p else None)


def test_what_a_write_puts_on(tmp_path, monkeypatch, manufacturers_by_key):
    folder, slots, picks, probe = _picks(tmp_path, monkeypatch)
    stern = manufacturers_by_key["stern"]
    stern.set_era("spike2")
    saved = {core.KEEP_KEY: {"video/big.mov": core.KEEP_BEST}}
    # 1360x768 has no room: the slot's size
    assert core.sizes_for(stern, folder, slots, picks, probe=probe, saved=saved) == {}
    # a machine with room to grow: that size, not the full 1794x1012
    monkeypatch.setattr(type(stern), "video_frame_cost", lambda self: lambda w, h: 0 if w <= 1500 else 1)
    got = core.sizes_for(stern, folder, slots, picks, probe=probe, saved=saved)
    assert list(got) == ["video/big.mov"] and 1490 < got["video/big.mov"][0] <= 1500
    # "Use my files as-is" doesn't put the 4K file on: only a hand-ticked Imported size does (PAD-2421)
    assert core.keeps_own(True) and not core.keeps_own(core.KEEP_BEST) and not core.keeps_own(None)


def test_only_spike_2_knows_its_frame_cost(manufacturers_by_key):
    stern = manufacturers_by_key["stern"]
    try:
        stern.set_era("spike2")
        assert core.frame_cost(stern)(*FULL) == 6
        stern.set_era("spike3")
        assert core.frame_cost(stern) is None
    finally:
        stern.set_era("spike2")
    assert core.frame_cost(manufacturers_by_key["jjp"]) is None


@pytest.fixture
def project(tmp_path):
    if not find_ffmpeg():
        pytest.skip("no ffmpeg")            # the clips are made with it; the Linux CI runner has none
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))
    try:
        import shot_pad2440
        return shot_pad2440.make(str(tmp_path / "p"))
    finally:
        sys.path.pop(0)


def test_the_button_undo_and_reopen(tmp_path, project):
    from tests.test_webui_video import _row, _scan, _wait
    intro, corner = "video/battle_intro.mp4", "video/tv_in_the_corner.mp4"

    def side():
        with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
            return json.load(f).get(core.KEEP_KEY) or {}

    def row(w, rel):
        return _row(w.state("video"), rel)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        _wait(w, lambda _st: row(w, intro)["rw"] and row(w, corner)["rw"])
        assert w.state("video")["best_size"] is True
        assert row(w, intro)["rw"] == "1794×1012" and row(w, intro)["k"] is True
        assert row(w, corner)["rw"] == "176×128"
        w.answers.append("no")                                # asked, and said no
        assert w.call("video.best_sizes") is False
        assert side() == {intro: True}
        w.answers.append("yes")
        assert w.call("video.best_sizes") is True
        assert set(side().values()) == {core.KEEP_BEST} and len(side()) == 4
        assert row(w, intro)["rw"] == "1360×768" and row(w, intro)["k"] is False and row(w, intro)["kb"] is True
        best = row(w, corner)["rw"]
        assert int(best.split("×")[0]) > 250
        assert w.call("video.best_sizes") is False            # nothing left to change: says so
        assert w.call("video.undo") is True
        assert side() == {intro: True} and row(w, intro)["rw"] == "1794×1012" and row(w, corner)["rw"] == "176×128"
        assert w.call("video.undo", True) is True
        assert row(w, corner)["rw"] == best
    with web_app(tmp_path, mfr="stern") as w:                 # and it is still so when the project is opened again
        _scan(w, project)
        _wait(w, lambda _st: row(w, corner)["rw"])
        assert row(w, corner)["rw"] == best and row(w, corner)["kb"] is True


def test_the_words():
    f = core.Facts((1920, 1088), None, False, (*FULL, 1.32), True, "Risk.", frame_units)
    text = core.words(FULL, (3840, 2160), f, core.KEEP_BEST, "")
    assert "1360×768, the best size for this slot" in text and "WARNING" not in text
