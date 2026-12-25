"""PAD-2420 (DoomWalrus666, Godzilla): the start menu PAD draws under the game's Home Team screens.

"Game Mode select ... should always start at the top level", "There is no helper text to indicate that holding both
flippers goes back", "Why is there a start menu setting for practice mode AND game modes?"
"""
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import practice_menu as PM

ROOT = os.path.join(os.path.dirname(__file__), "..")
SRC = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _src():
    with open(SRC, encoding="utf-8") as f:
        return f.read()


def _fn(src, head):
    a = src.index(head + "\n{")
    return src[a:src.index("\n}\n", a) + 3]


def test_the_select_opens_at_the_top_and_is_read_after_a_new_menus_reset():
    frame = _fn(_src(), "static void challenge_menu_frame(pm_reg *r)")
    assert frame.index("frame_overlay = frame_overlay_read();") < frame.index("frame_modes_step(frame_modes_read());")
    assert "smn.ov == STY_OV_MODES" in _src()[_src().index("static int frame_modes_read(void) {"):][:80]


def test_action_on_an_entry_in_the_select_is_the_games_too():
    edge = _fn(_src(), "static int challenge_frame_edge(unsigned id, int press)")
    a = edge.index("if (press && frame_modes && id")
    assert a < edge.index("if (fhold_side == FHOLD_ACTION && id && id == frame_act_id())")   # not kept for a hold
    own = edge[a:]
    assert own.index("frame_modes_took = 1;") < own.index("return 0;")


@pytest.mark.skipif(not (shutil.which("gcc") or shutil.which("cc")), reason="no C compiler here")
def test_the_pick_before_stands_when_the_select_closes_with_nothing_taken(tmp_path):
    c = tmp_path / "t.c"
    c.write_text("""#include <stdio.h>
#define FRAME_PATH_MAX 64
#define say(...) ((void)0)
static char frame_path[FRAME_PATH_MAX] = "STANDARD";
static struct { int open, at; } fver;
static int frame_sub = 2, frame_modes, frame_modes_took, frame_released, frame_resay, flist_back;
static unsigned long flist_both_ms, fone_ms, fact_held = 7, flist_snap_ms;
static void str_copy(char *d, int n, const char *s, int m) { (void)m; snprintf(d, n, "%s", s); }
""" + _fn(_src(), "static void frame_modes_step(int up)") + """
int main(void) {
    frame_modes_step(1); printf("[%s]%d %lu,", frame_path, frame_sub, fact_held);
    snprintf(frame_path, 64, "CO-OP PLAY"); frame_sub = 1; frame_modes_step(1); printf("[%s]%d,", frame_path, frame_sub);
    frame_modes_step(0); printf("[%s]%d,", frame_path, frame_sub);
    frame_modes_step(1); snprintf(frame_path, 64, "TEAM PLAY"); frame_sub = 3; frame_modes_took = 1;
    frame_modes_step(0); printf("[%s]%d\\n", frame_path, frame_sub); return 0; }""", encoding="utf-8")
    exe = tmp_path / "t"
    subprocess.run([shutil.which("gcc") or shutil.which("cc"), "-w", "-o", str(exe), str(c)], check=True)
    got = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.strip()
    assert got == "[]0 0,[CO-OP PLAY]1,[STANDARD]2,[TEAM PLAY]3"


def test_a_folder_with_swap_text_on_says_how_to_go_back():
    # Simon (2026-12-24: "the whole point of the swap text", "being able to choose"): only where its owner switched it on
    src = _src()
    remind = _fn(src, "static const char *frame_remind_now(void)")
    assert "!falt_is(frame_path)" in remind and "!fremind" in remind and "frame_overlay" in remind
    assert "frame_select_hint(frame_remind_now());" in _fn(src, "static void sty_menu_hint(int chooser)")   # its hint too
    ids = re.findall(r"#define \w+ (0xC00[0-9A-Fa-f]{2})u", src)
    assert len(ids) == len(set(ids))                                                    # a borrow id of its own


def _mode(name):
    return {"name": name, "kind": "mode", "mode": name}


def test_modes_with_no_place_join_the_folder_that_holds_them():
    tree = [{"name": "PRACTICE MODE", "kind": "folder", "items": [_mode("A"), _mode("B")]},
            {"name": "OTHER", "kind": "folder", "items": [_mode("C")]}]
    assert PM.modes_home(tree)[1]["name"] == "PRACTICE MODE"
    tree.append({"name": PM.MODES_HOME, "kind": "folder", "items": []})
    assert PM.modes_home(tree)[1]["name"] == PM.MODES_HOME              # an owner's own GAME MODES keeps them
    assert PM.modes_home([]) is None
