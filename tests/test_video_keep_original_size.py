"""Keep original size on the Video tab (Simon, 2026-12-27): ""keep original size" needs putting back ... by default do
not have keep original size checked", a pop-up when a clip larger than native is loaded, a very clear WARNING when it
is ticked, and a "do not show this pop up again" on both."""
import json
import os
import sys

import pytest

from pinball_decryptor.core import project_carry, video_sizes as core
from pinball_decryptor.core.video import find_ffmpeg
from tests.webui_harness import web_app

INTRO = "video/battle_intro.mp4"


def test_one_setting_for_every_clip_and_a_clips_own_wins():
    assert core.keep_of({}, "video/a.mov", False) is False                      # off by default
    keeps = {core.KEEP_ALL: True, "video/a.mov": False, "video/b.mov": core.KEEP_BEST}
    assert core.keep_of(keeps, "video/c.mov", False) is True
    assert core.keep_of(keeps, "video/a.mov", False) is False
    assert core.keep_of(keeps, "video/b.mov", False) == core.KEEP_BEST


def test_it_moves_to_another_extract_with_the_clips_own_settings():
    moved, lost = project_carry._move_slots({core.KEEP_ALL: True, "video/a.mov": False}, lambda rel: [])
    assert moved == {core.KEEP_ALL: True} and lost == 1


@pytest.fixture
def project(tmp_path):
    if not find_ffmpeg():
        pytest.skip("no ffmpeg")            # the clips are made with it; the Linux CI runner has none
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts"))
    try:
        import shot_pad2440
        root = shot_pad2440.make(str(tmp_path / "p"))
    finally:
        sys.path.pop(0)
    side = os.path.join(root, ".staged_changes.json")
    with open(side, encoding="utf-8") as f:
        data = json.load(f)
    data.pop(core.KEEP_KEY, None)
    with open(side, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return root


def _boxes(w, title):
    return [s for s in w.asked if s.get("title") == title]


def test_the_tick_warns_is_undone_and_is_kept(tmp_path, project):
    from tests.test_webui_video import _row, _scan, _wait

    def side():
        with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
            return json.load(f).get(core.KEEP_KEY) or {}

    def size(w):
        return _row(w.state("video"), INTRO)["rw"]
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        _wait(w, lambda _st: size(w))
        assert w.state("video")["keep_all"] == {"on": False, "why": ""} and size(w) == "1360×768"
        w.answers.append("no")
        assert w.call("video.set_keep_all", True) is False and side() == {}
        box = _boxes(w, "WARNING")[-1]
        assert box["message"] == (
            "Videos equal to or exceeding 1794x1012 can cause a Spike 2 machine to show a black screen or crash.\n\n"
            "PAD recommends videos no larger than native - 1360x768\n\nContinue?")
        assert box["default"] == "no" and box["remember"]
        w.answers.append("yes")
        assert w.call("video.set_keep_all", True) is True
        assert side() == {core.KEEP_ALL: True} and size(w) == "1794×1012"
        assert w.call("video.set_keep", INTRO, False) is True                   # one clip on its own
        assert side() == {core.KEEP_ALL: True, INTRO: False} and size(w) == "1360×768"
        w.answers.append("yes|remember")                                        # ... and not asked again
        assert w.call("video.set_keep", INTRO, True) is True and side() == {core.KEEP_ALL: True}
        assert w.call("video.undo") is True and side() == {core.KEEP_ALL: True, INTRO: False}
        assert w.call("video.undo") is True and w.call("video.undo") is True
        assert side() == {} and w.state("video")["keep_all"]["on"] is False
        assert w.call("video.undo", True) is True and side() == {core.KEEP_ALL: True}
        n = len(_boxes(w, "WARNING"))
        assert w.call("video.set_keep_all", False) is True and side() == {}
        assert w.call("video.set_keep_all", True) is True and len(_boxes(w, "WARNING")) == n
        assert w.state("video")["size_warnings_off"] is True
        assert w.call("video.size_warnings_on") is True and w.state("video")["size_warnings_off"] is False
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        assert w.state("video")["keep_all"]["on"] is True                       # kept with the project


def test_a_clip_larger_than_native_is_said_once_until_told_not_to(tmp_path, project):
    from tests.test_webui_video import _scan, _wait
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        big = json.load(f)["video"][INTRO]
    title = "Larger than native"
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        w.answers.append(big)                                                   # the file picker
        w.answers.append("ok|remember")
        assert w.call("video.choose", INTRO) is True
        _wait(w, lambda _st: _boxes(w, title))
        assert _boxes(w, title)[0]["message"].startswith(
            "Your video is larger than native. PAD will automatically resize the video to native")
        _wait(w, lambda _st: w.state("video")["size_warnings_off"])
        w.answers.append(big)
        assert w.call("video.choose", INTRO) is True
        w.drain()
        assert len(_boxes(w, title)) == 1


def test_no_warning_where_nothing_is_larger_than_native(tmp_path, project):
    """Simon (2026-12-27): "if the user clicks keep original size but the replacement is the native size anyway - just
    accept it without any warning"."""
    from tests.test_webui_video import _row, _scan, _wait
    small = "video/monster_wins.mp4"                                            # 1280x720 in a 1360x768 slot
    path = os.path.join(project, ".staged_changes.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    big = data["video"][INTRO]
    data["video"] = {small: os.path.join(project, *INTRO.split("/"))}           # exactly native
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        assert w.call("video.set_keep", small, True) is True
        assert w.call("video.set_keep_all", True) is True and w.state("video")["keep_all"]["on"] is True
        assert not _boxes(w, "WARNING")
        # a larger clip chosen after that still says so; No puts just that clip at native
        w.answers.extend([big, "no"])
        assert w.call("video.choose", INTRO) is True
        _wait(w, lambda _st: _boxes(w, "WARNING") and _row(w.state("video"), INTRO)["k"] is False)
        assert w.state("video")["keep_all"]["on"] is True and not _boxes(w, "Larger than native")
