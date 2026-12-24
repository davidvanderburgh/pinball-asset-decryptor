"""PAD-2440: the Video tab's Full frame tick takes the game's zoom off its in-game clips (stern/full_frame.py)."""
import os

from pinball_decryptor.plugins.stern import full_frame, scene_edit
from pinball_decryptor.plugins.stern.video_sizes import player_zooms
from tests.test_pad2440_best_size import project  # noqa: F401 - the fixture
from tests.test_webui_video import _row, _scan, _wait
from tests.webui_harness import web_app

CARD = "/card"


def _zoom(project, name):
    return round(player_zooms(project)[name][2], 3)


def test_on_and_off_keep_the_other_edits(project):  # noqa: F811
    mine = {"op": "move", "node": 600, "dx": 5, "dy": 0}
    scene_edit.save(project, {CARD: [mine]})
    assert full_frame.state(project) == {"clips": 3, "most": 1.32, "on": False}
    assert _zoom(project, "battle_intro") == 1.32
    assert full_frame.set_on(project, True) == 3
    assert full_frame.set_on(project, True) == 3                    # twice is once
    ops = scene_edit.load(project)[CARD]
    assert len(ops) == 2 and ops[1] == mine and ops[0]["full_frame"] is True
    assert [f for f, _m in ops[0]["tr"]] == [1, 2, 3, 4]
    assert {tuple(m) for _f, m in ops[0]["tr"]} == {(1.0, 0, 0, 1.0, 0, 0)}
    assert scene_edit.describe(ops[0]) == "clips shown at full frame"
    assert full_frame.state(project)["on"] is True
    assert _zoom(project, "battle_intro") == 1.0
    assert _zoom(project, "tv_in_the_corner") == 1.6                # its own player, no crops: left alone
    full_frame.set_on(project, False)
    assert scene_edit.load(project) == {CARD: [mine]}
    assert full_frame.state(project)["on"] is False and _zoom(project, "battle_intro") == 1.32


def test_no_tick_where_nothing_zooms(tmp_path):
    assert full_frame.state(str(tmp_path)) is None and full_frame.state("") is None


def test_a_card_read_back_can_still_be_unticked(tmp_path, project):  # noqa: F811
    full_frame.set_on(project, True)
    edits = scene_edit.load(project)
    os.remove(os.path.join(project, *scene_edit.RELDIR, "scene_tree.json"))
    assert scene_edit.load(project) == edits
    assert full_frame.state(project) == {"clips": 0, "most": 1.0, "on": True}
    full_frame.set_on(project, False)
    assert full_frame.state(project) is None and not scene_edit.load(project)


def test_the_tick(tmp_path, project):  # noqa: F811
    intro = "video/battle_intro.mp4"
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, project)
        _wait(w, lambda st: st["full_frame"] and _row(st, intro)["rw"])
        assert w.state("video")["full_frame"]["on"] is False
        assert _row(w.state("video"), intro)["rw"] == "1794×1012"
        assert w.call("video.set_full_frame", True) is True
        assert w.state("video")["full_frame"]["on"] is True
        assert _row(w.state("video"), intro)["rw"] == "1360×768"     # Imported size follows: shown 1:1 now
        assert w.call("video.set_full_frame", False) is True
        assert w.state("video")["full_frame"]["on"] is False
        assert _row(w.state("video"), intro)["rw"] == "1794×1012"
