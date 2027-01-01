"""Play in the screen layout editor (PAD-2762): the screen's state at each moment (modes_layout_play.js, run in Node), the
facts Python gives it (core/screen_layout.py, webui/modes_s3_layout.py), and those facts held to the runtimes' source."""
import json
import os
import re
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import screen_layout as SL

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABS = os.path.join(REPO, "pinball_decryptor", "webui", "static", "js", "tabs")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node not installed")


def _read(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8", errors="replace") as f:
        return f.read()


def _frames(tmp_path, play, times, end_ms=0):
    """frameAt(play, t) for each of *times* (ms)."""
    with open(os.path.join(TABS, "modes_layout_play.js"), encoding="utf-8") as f:
        src = f.read()
    (tmp_path / "play.mjs").write_text(src, encoding="utf-8")
    (tmp_path / "run.mjs").write_text(
        'import { frameAt, playable } from "./play.mjs";\nconst [p, ts, e] = JSON.parse(process.argv[2]);\n'
        "console.log(JSON.stringify({ playable: playable(p), f: ts.map((t) => frameAt(p, t, e)) }));\n", encoding="utf-8")
    r = subprocess.run([NODE, "run.mjs", json.dumps([play, list(times), end_ms])], cwd=str(tmp_path),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _mode(**form):
    return SL.mode_play(dict({"shots": "switch_a"}, **{k: str(v) for k, v in form.items()}))


def _text(frames, key):
    return [f["texts"].get(key) for f in frames["f"]]


# ------------------------------------------------------------------ a mode's screen
@needs_node
def test_the_timer_loses_one_each_second_and_the_total_jumps_at_each_shot(tmp_path):
    got = _frames(tmp_path, _mode(seconds=12, points=750000), [0, 999, 1000, 1999, 2000, 3999, 4000, 11999, 12000])
    assert got["playable"]
    assert _text(got, "timer_at")[:8] == ["12", "12", "11", "11", "10", "9", "8", "1"]
    assert _text(got, "value_at")[:8] == ["0", "0", "0", "0", "750,000", "750,000", "1,500,000", "3,750,000"]
    assert [f["done"] for f in got["f"]] == [False] * 8 + [True]
    assert all("video_end_at" in f["hide"] for f in got["f"][:8])


@needs_node
def test_a_jersey_jack_mode_timer_shows_0_for_a_second(tmp_path):
    # filmed on Guns N' Roses 03.03: 12 ... 1, 0, each as long as the next, then the end video
    play = SL.mode_screen({"shots": "a", "seconds": "12"}, {}, zero=True)["play"]
    got = _frames(tmp_path, play, [11999, 12000, 12999, 13000])
    assert _text(got, "timer_at")[:3] == ["1", "0", "0"]
    assert [f["done"] for f in got["f"]] == [False, False, False, True]
    assert not SL.mode_screen({"seconds": "12"}, {})["play"]["zero"]


@needs_node
def test_a_rising_ladder_pays_the_nth_shot_n_times_and_complete_ends_the_mode(tmp_path):
    play = _mode(seconds=30, points=1000, points_ladder="rising", complete=3, complete_points=500, video_end="e.webm")
    got = _frames(tmp_path, play, [2000, 4000, 5999, 6000, 8999, 9000], end_ms=3000)
    assert _text(got, "value_at")[:3] == ["1,000", "3,000", "3,000"]
    end = got["f"][3]
    assert end["phase"] == "end" and not end["done"] and "video_end_at" not in end["hide"]
    assert {"panel_at", "title_at", "value_at", "timer_at", "video_at", "picture_at"} <= set(end["hide"])
    assert [f["done"] for f in got["f"][3:]] == [False, False, True]


@needs_node
def test_no_clock_has_no_timer_and_runs_until_stop(tmp_path):
    got = _frames(tmp_path, _mode(seconds=0, points=10), [0, 3600000])
    assert _text(got, "timer_at") == ["", ""] and not got["f"][1]["done"]
    assert not _frames(tmp_path, SL.mode_play({"seconds": "0"}), [0])["playable"]       # nothing on it would move


@needs_node
def test_the_end_video_stops_at_the_runtimes_longest(tmp_path):
    got = _frames(tmp_path, _mode(seconds=1, video_end="e.webm"), [30999, 31000], end_ms=90000)
    assert [f["done"] for f in got["f"]] == [False, True]
    assert "VEND_MAX_MS 30000" in _read("tools", "jjp_emu", "jjpmodes.c")


@needs_node
def test_pinball_brothers_keeps_its_panel_up_as_a_mode_ends(tmp_path):
    geo = SL.GEOMETRY["freewpc"]
    form = {"shots": "a", "seconds": "3", "points": "10"}
    got = _frames(tmp_path, SL.mode_play(form, geo=geo), [2999, 3000, 5499, 5500])
    assert _text(got, "timer_at")[:3] == ["1", "OVER", "OVER"]
    assert [f["done"] for f in got["f"]] == [False, False, False, True]
    got = _frames(tmp_path, SL.mode_play(dict(form, complete="1"), geo=geo), [2000])
    assert _text(got, "timer_at") == ["COMPLETE"] and _text(got, "value_at") == ["10"]
    src = _read("tools", "padvm", "pbmodes.h")
    assert '"COMPLETE" : "OVER"' in src and "PM.shown_until = now + 2.5;" in src


@needs_node
def test_a_dot_display_says_minutes_and_seconds(tmp_path):
    got = _frames(tmp_path, SL.mode_play({"seconds": "65"}, geo=SL.GEOMETRY["pinheck"]), [0, 5000, 6000])
    assert _text(got, "timer_at") == ["1:05", "1:00", "0:59"]


@needs_node
def test_spike_3_says_what_a_shot_pays_then_its_total(tmp_path):
    from pinball_decryptor.plugins.stern import mode_project as MP
    from pinball_decryptor.webui import modes_s3_layout as S3
    spec = MP.ModeSpec(seconds=5, award=1000)
    got = _frames(tmp_path, S3.play("", "x", True, spec), [0, 2000, 4000, 5000, 10999, 11000])
    assert _text(got, "value_at") == ["1,000 A SHOT", "+1,000", "+2,000"] + ["TOTAL 3,000"] * 3
    assert _text(got, "timer_at") == ["5", "3", "1", "", "", ""]
    assert [f["done"] for f in got["f"]] == [False] * 5 + [True]                       # restore_after: 6 s
    src = _read("tools", "spike2_emu", "modes", "sdk", "mode_file.c")
    for line in ('words(M, "", cfg.award, " A SHOT")', 'words(M, "+", got, "")', '"TOTAL "', "cfg.restore_after ? cfg.restore_after : 4"):
        assert line in src, line


@needs_node
def test_a_spike_3_mode_of_blocks_runs_its_clock_and_keeps_its_own_words(tmp_path, monkeypatch):
    from pinball_decryptor.webui import modes_s3_layout as S3
    monkeypatch.setattr(S3.MX, "has_clock", lambda *a: True)
    monkeypatch.setattr(S3.BM, "load", lambda *a: {})
    monkeypatch.setattr(S3.BM, "normalize", lambda p: {"seconds": 4})
    got = _frames(tmp_path, S3.play("", "x", False, SimpleNamespace()), [0, 3000, 4000])
    assert _text(got, "timer_at")[:2] == ["4", "1"] and _text(got, "value_at")[:2] == [None, None]
    assert got["f"][2]["done"]
    monkeypatch.setattr(S3.MX, "has_clock", lambda *a: False)
    assert not _frames(tmp_path, S3.play("", "x", False, SimpleNamespace()), [0])["playable"]


# ------------------------------------------------------------------ the board and the menu
@needs_node
def test_the_board_lights_a_pane_a_second_then_stays_its_seconds(tmp_path):
    board = SL.progress_board({"progress": "a a.png b.png\nc c.png", "progress_seconds": "2"})
    got = _frames(tmp_path, board["play"], [0, 1000, 2000, 3999, 4000])
    assert [f["lit"] for f in got["f"]] == [0, 1, 2, 2, 2]
    assert [f["done"] for f in got["f"]] == [False] * 4 + [True]


def test_the_board_picture_is_drawn_first_in_the_shared_box():
    form = {"progress": "a a.png b.png 1 2 3 4", "progress_picture": "back.png", "progress_at": "5 5 90 90"}
    els = SL.progress_board(form, "F")["elements"]
    assert [e["key"] for e in els] == ["progress_at", "progress#0"]                    # under the panes, as draw_progress
    assert els[0]["file"] == os.path.join("F", "back.png") and els[0]["box"] == [5, 5, 90, 90]
    del form["progress_picture"]
    assert [e["key"] for e in SL.progress_board(form)["elements"]] == ["progress#0"]


@needs_node
def test_the_menu_goes_round_its_lines_then_counts_down(tmp_path):
    menu = SL.game_menu({"game_type_hint": "PICK"}, ["ONE", "TWO"], defaults={"game_type_normal": "NORMAL"})
    got = _frames(tmp_path, menu["play"], [0, 1499, 1500, 3000, 4500, 5500, 34499, 34500])
    assert [f["pick"] for f in got["f"]] == [0, 0, 1, 2, 0, 0, 0, 0]
    assert _text(got, "game_type_hint_at") == ["PICK   30", "PICK   29", "PICK   30", "PICK   30", "PICK   30", "PICK   29",
                                               "PICK   1", "PICK   0"]
    assert [f["done"] for f in got["f"]] == [False] * 7 + [True]
    assert SL.game_menu({"practice_count": "12"}, [])["play"]["seconds"] == 12


@needs_node
def test_a_long_menu_is_a_window_of_its_lines(tmp_path):
    menu = SL.game_menu({"game_type_title": "GAMES"}, ["T%d" % i for i in range(1, 15)])
    rows = next(e for e in menu["elements"] if e["kind"] == "lines")["rows"]
    assert len(rows) == 12 and next(e for e in menu["elements"] if e["key"] == "game_type_at")["box"][3] == 96.0
    got = _frames(tmp_path, menu["play"], [0, 1500 * 11, 1500 * 12, 1500 * 14])
    assert [(f["rows"][0], f["rows"][-1], f["pick"]) for f in got["f"]][1:] == [(rows[0], "T11", 11), ("T1", "T12", 11), ("T3", "T14", 11)]
    assert _text(got, "game_type_title_at") == ["GAMES (%d of 15)" % n for n in (1, 12, 13, 15)]


# ------------------------------------------------------------------ the numbers are the runtimes'
def test_the_facts_are_the_runtimes_own():
    src = _read("tools", "jjp_emu", "jjpmodes.c")
    assert "m->points = %d; m->seconds = %d;" % (SL.POINTS, SL.SECONDS) in src
    assert "m->prog_secs = %d;" % SL.BOARD_SECONDS in src
    assert re.search(r"#define PR_WINDOW %d\b" % SL.MENU_LINES, src)
    assert "value * (m->hits + 1)" in src and '"%s (%d of %d)"' in src and '"%s   %ld"' in src
    assert re.search(r"#define ML_SECS %d\b" % SL.MENU_SECONDS, _read("tools", "jjp_emu", "padlayout.h"))
    for form in ("points", "seconds"):
        want = {"points": SL.POINTS, "seconds": SL.SECONDS}[form]
        assert 'm.Get("%s", "%d")' % (form, want) in _read("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
        assert 'cfg.get("%s", "%d")' % (form, want) in _read("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
        assert 'cfg.get("%s"), %d)' % (form, want) in _read("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")


def test_only_shots_that_pay_are_made_up():
    assert SL.mode_play({"points": "5"})["points"] == 0                                # no scoring shots
    assert SL.mode_play({"shot_points": "switch_a switch_b 2500\nswitch_c 1"})["points"] == 2500
    assert SL.mode_play({}, scope="title")["points"] == SL.POINTS                      # every mode's screen: a plain mode


@pytest.mark.parametrize("engine", sorted(set(SL.GEOMETRY) - {"spike3"}))
def test_every_makers_mode_screen_says_what_play_runs(engine):
    lay = SL.mode_screen({"shots": "a", "video": "v.webm", "video_loop": "no"}, {}, geo=SL.GEOMETRY[engine])
    assert lay["play"]["kind"] == "mode" and lay["play"]["media"] and lay["play"]["loop"] is False
