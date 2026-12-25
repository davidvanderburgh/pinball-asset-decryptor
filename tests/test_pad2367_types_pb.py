"""PAD-2367: game types and score tables on Pinball Brothers: the builder's lines, and tools/padvm/pbtypes.h played by
tests/pb_types_harness.c (a Linux gcc)."""
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pinball_decryptor.plugins.pb import custom_modes as PM

PADVM = os.path.join(HERE, "..", "tools", "padvm")
needs_gcc = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("gcc")), reason="needs Linux gcc")


def _cfg(tmp_path, label, title="", mode=""):
    mk, port = PM.mk(), PM.load_port(label)
    (tmp_path / "title.cfg").write_text("game = %s\n%s" % (port.get("game", port["title"]).lower(), title))
    (tmp_path / "1_plain.mode").write_text("name = Plain\nstart = %s\nseconds = 20\n" % port["switches"][0])
    (tmp_path / "2_final.mode").write_text("name = Final\nseconds = 20\nshots = %s\npoints = 1000\n%s"
                                           % (port["switches"][1], mode))
    modes, problems = mk.check(str(tmp_path), port)
    return mk, port, modes, problems


@pytest.mark.parametrize("label", PM.labels())
def test_the_lines_the_runtime_reads(tmp_path, label):
    mk, port, modes, problems = _cfg(
        tmp_path, label, "game_type_title = PICK A GAME\ngame_type_item_color = 112233\ngame_type_at = 10 10 50 50\n"
                         "game_type_hint = none\n",
        "game_type = FINAL BATTLE\nscore_table = 5\nscore_table_title_color = 80ff00\nvalue_color = 00ff00\n")
    assert not problems, problems
    head, plain, final = mk.cfg_text(modes, port).split("\nmode\n")
    for line in ("tm_title PICK A GAME", "tm_rgb3 112233ff", "tm_at 10 10 50 50", "tm_hint none"):
        assert line in head.splitlines()
    assert "pbuttons " in head                                       # the menu is driven by the flippers
    assert "type " not in plain
    for line in ("type FINAL BATTLE", "table 5 45 8 2_final", "table_title FINAL HIGH SCORES",
                 "table_rgb 000000c8 80ff00ff 00ff00ff"):
        assert line in final.splitlines()
    assert "type_over" not in final


def test_the_whole_game_type_needs_the_flippers_off(tmp_path):
    mk, port, modes, problems = _cfg(tmp_path, "queen-2.1G", "", "game_type = FINAL\ngame_over = yes\n")
    assert not problems, problems
    assert "type_over 1" in mk.cfg_text(modes, port).splitlines()


def test_a_version_whose_flippers_stay_on_refuses_the_whole_game(tmp_path):
    mk, port, _m, problems = _cfg(tmp_path, "alien-4.1.2", "", "game_type = FINAL\ngame_over = yes\n")
    assert len(problems) == 1 and "flippers" in problems[0], problems
    keys = [k for _g, ks in PM.form_groups(port) for k in ks]
    assert "game_over" not in keys and "game_type" in keys and "score_table" in keys


def test_modes_with_no_game_type_write_no_new_line(tmp_path):
    mk, port, modes, _p = _cfg(tmp_path, "queen-2.1G", "", "start = %s\n" % PM.load_port("queen-2.1G")["switches"][2])
    text = mk.cfg_text(modes, port)
    assert not any(x.startswith(("tm_", "type", "table", "pbuttons")) for x in text.splitlines())


@needs_gcc
def test_the_menu_pick_the_places_and_the_initials(tmp_path):
    exe = str(tmp_path / "h")
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=address,undefined", "-I", PADVM, "-o", exe,
                    os.path.join(HERE, "pb_types_harness.c")], check=True)
    r = subprocess.run([exe], capture_output=True, text=True, cwd=str(tmp_path))
    assert r.stdout.strip() == "ok", r.stdout + r.stderr
    assert (tmp_path / "pad_scores_2_final.txt").read_text().splitlines()[1:] == ["7000 ---", "6000 A"]
