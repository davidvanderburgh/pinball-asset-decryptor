"""PAD-2015: a Spike 3 card's co-op pick, view, style and award cards are drawn over the game's display by the runtime
(the picture layer), since Spike 3 draws its screens through Godot and a grafted HUD screen has no place there."""
import pathlib
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import gfx_set

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c"
CHARS = [{"name": "SAVER", "ability": "longer_save"}, {"name": "GUARD", "ability": "action_save"},
         {"name": "LOADER", "ability": "addball"}]


def _project(tmp_path):
    project = str(tmp_path / "proj")
    (tmp_path / "proj").mkdir()
    CP.save_characters(project, {"pick": True, "list": CHARS})
    return project


def _runtime_body(head):
    src = RUNTIME.read_text(encoding="utf-8")
    body = src[src.index(head):]
    return body[:body.index("\n}\n")]


def test_drawn_lines_place_each_screen_and_its_words():
    import numpy as np
    art = np.zeros((300, 400, 4), dtype=np.uint8)
    lines = CP.drawn_lines([
        {"name": "coop_pick_0", "art_rgba": art, "x": 480, "y": 120.5, "words_name": "coop_pick_0_Words",
         "words_at": (200, 260), "words_scale": 1.25},
        {"name": "coop_award_1", "art_rgba": art, "scale": 0.5},
    ])
    assert lines[0] == "drawn coop_pick_0 4800 1205 2000 2600 1250 1000"
    # no words line: words scale 0; the defaults sit under the picture, as a grafted screen's do
    assert lines[1] == "drawn coop_award_1 3600 2000 200 3500 0 500"


def test_a_spike3_card_gets_one_picture_set_and_its_drawn_lines(tmp_path):
    project = _project(tmp_path)
    result = SimpleNamespace(asset_files=[], lines=[])
    from pinball_decryptor.plugins.stern import mode_write as MW
    text = MW.coop_drawn_into(result, project, str(tmp_path / "scratch"))
    lines = text.splitlines()
    assert lines[0] == "screens @" + CP.DRAWN_SET and lines[-1] == "award_cards on"
    drawn = [line.split()[1] for line in lines if line.startswith("drawn ")]
    assert [a for a, _ in result.asset_files] == [CP.DRAWN_SET]
    got = gfx_set.read(pathlib.Path(result.asset_files[0][1]).read_bytes())
    # each drawn line names a picture in the set, short enough for the runtime's 24-byte names, and one font
    assert set(drawn) <= {p["name"] for p in got["pictures"]} and all(len(n) < 24 for n in drawn)
    assert len(got["fonts"]) == 1
    assert {s["name"] for s in CP.award_screens(project)} <= set(drawn)         # the award cards too
    assert len(drawn) <= 64                                             # DRAWN_MAX
    assert "drawn over the game's display" in result.lines[-1]


def test_no_pick_means_no_set(tmp_path):
    project = str(tmp_path)
    CP.save_characters(project, {"pick": False, "list": CHARS})
    result = SimpleNamespace(asset_files=[], lines=[])
    from pinball_decryptor.plugins.stern import mode_write as MW
    assert MW.coop_drawn_into(result, project, str(tmp_path / "s")) == "" and result.asset_files == []


def test_coop_into_adds_the_drawn_cards_and_the_intro_on_spike3():
    src = (ROOT / "pinball_decryptor/plugins/stern/mode_write.py").read_text(encoding="utf-8")
    body = src[src.index("def coop_into("):]
    body = body[:body.index("\ndef ")]
    assert "if a64:\n            text += coop_drawn_into(result, project, scratch)" in body.replace("\r\n", "\n")
    assert "None if a64 else coop_intro_into" not in body          # the intro and picked clips play on Spike 3
    assert "[] if a64 else coop_picked_into" not in body
    assert "None if a64 else coop_bonus_into" in body              # no backdrop for the bonus loop


def test_the_runtime_routes_at_screens_to_the_drawn_cards():
    assert "if (drawn_show(node, on)) return;" in _runtime_body("void pm_show(void *node, int on)")
    src = RUNTIME.read_text(encoding="utf-8")
    assert 'str_starts(s, "drawn ")' in src
    # the drawn cards have their own owner that always runs, so gfx_tick never drops them
    src_line = [ln for ln in src.splitlines() if ln.startswith("static int runs_now(const struct pm_mode *m) {")]
    assert src_line and "m == &drawn_owner" in src_line[0]
    # the ceremony covers the game under the award cards, and uncovers it after
    assert "drawn_cover_set(1, COOP_CER_COVER)" in _runtime_body("static void coop_cer_begin(void)\n{")
    assert "drawn_cover_set(0, 0)" in _runtime_body("static void coop_cer_end(void)\n{")
    # a 64-bit clip pointer is not cut to 32 bits
    assert "r[0] = (pm_reg)(unsigned long)ci.clip;" in src


def test_the_spike3_note_says_what_is_left_out():
    note = CP.A64_LEFT_OUT
    assert "picture card" in note and "award cards" in note
    assert "cannot play a video behind a card" in note


@pytest.mark.parametrize("name", ["coop_pick_0", "coop_award_2"])
def test_drawn_names_fit_the_runtime(name):
    src = RUNTIME.read_text(encoding="utf-8")
    assert "char name[24];" in src[src.index("struct drawn_scr"):]
    assert len(name) < 24
