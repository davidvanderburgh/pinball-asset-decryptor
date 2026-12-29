"""PAD-686: Godzilla's start menu gets ONE "MODE CHALLENGE" entry whose flippers step through every challenge of the
modes' own (David: "One MODE CHALLENGE entry whose flippers step through all 13 modes, then the menu moves on"). The
entry's rules are lifted from the runtime verbatim and run on the desk; the port lines and the app's offer are read."""
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")
LE_PORT = os.path.join(SDK, "ports", "godzilla_le-1.16.port")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")


def _rt():
    with open(RUNTIME, encoding="utf-8") as f:
        return f.read()


def _lift(src, signature):
    i = src.index(signature)
    while src.find(";", i) < src.find("{", i):
        i = src.index(signature, i + 1)
    depth = 0
    for k in range(src.index("{", i), len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise AssertionError("unbalanced braces after " + signature)


@needs_cc
def test_the_flippers_step_through_the_modes_then_move_on(tmp_path):
    src = _rt()
    code = "#include <stdio.h>\n" + _lift(src, "static int challenge_frame_step(") + "\n" + \
        _lift(src, "static int challenge_frame_arrive(") + r"""
int main(void)
{
    unsigned eat;
    int sub, k;
    /* thirteen modes: from the first, twelve right presses step, the thirteenth moves the cursor on */
    sub = challenge_frame_arrive(13, 1);
    printf("arrive_left %d\n", sub);
    for (k = 0; k < 13; k++) {
        sub = challenge_frame_step(13, sub, 0, 1, &eat);
        printf("right %d %u\n", sub, eat);
    }
    /* from the right (a left press onto the entry): the last, then back down to the first, then on */
    sub = challenge_frame_arrive(13, 0);
    printf("arrive_right %d\n", sub);
    for (k = 0; k < 13; k++) {
        sub = challenge_frame_step(13, sub, 1, 0, &eat);
        printf("left %d %u\n", sub, eat);
    }
    sub = challenge_frame_step(1, 0, 0, 1, &eat);
    printf("one %d %u\n", sub, eat);
    sub = challenge_frame_step(0, 5, 1, 1, &eat);
    printf("none %d %u\n", sub, eat);
    sub = challenge_frame_step(13, 40, 0, 0, &eat);
    printf("stale %d %u\n", sub, eat);
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    r = subprocess.run([CC, "-std=gnu17", "-Wall", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, timeout=30).stdout.splitlines()
    assert out[0] == "arrive_left 0"
    rights = [tuple(map(int, l.split()[1:])) for l in out[1:14]]
    assert rights[:12] == [(k, 2) for k in range(1, 13)]          # each press steps, the press eaten
    assert rights[12] == (12, 0)                                    # past the last: the cursor moves on
    assert out[14] == "arrive_right 12"
    lefts = [tuple(map(int, l.split()[1:])) for l in out[15:28]]
    assert lefts[:12] == [(k, 1) for k in range(11, -1, -1)] and lefts[12] == (0, 0)
    assert out[28:] == ["one 0 0", "none 0 0", "stale 0 0"]


def test_the_name_changes_on_the_frame_the_cursor_moves():
    """PAD-1715 (David: the text "flickers on the first frame... like it's trying to load what it previously used to
    say"): the hook runs before the game applies the frame's press and draws it. Arriving, the mode's name goes up
    in that same frame (not the next, which showed King of the Monsters for a frame); leaving, the game's own words
    go back in that frame (the entry landed on shares the message and showed the mode's name for a frame)."""
    frame = _lift(_rt(), "static void challenge_menu_frame(")
    on = frame[frame.index("    if (on) {"):frame.index("    } else {", frame.index("    if (on) {"))]
    assert "leaving = !eat && (lp || rp);" in frame
    assert "if (msg > 0 && leaving) pm_message_restore((unsigned)msg);" in on
    assert on.index("pm_message_restore((unsigned)msg)") < on.index("const char *now = back_row ? name")   # Simon (2026-12-15): or a phrase
    off = frame[frame.index("frame_sub = challenge_frame_arrive(mt, 1);"):]
    assert "arriving = 0;" in off
    assert re.search(r"if \(frame_moving && msg > 0\)\s*pm_message_set\(\(unsigned\)msg, top\[frame_sub\] < 0", off)
    # the hint line under it (USE FLIPPERS TO CHANGE / ACTION TO OPEN on a folder) follows in the same frame
    assert "frame_moving = arriving && frame_sub >= 0 && frame_sub < mt;" in off and "frame_moving = leaving ? -1 : 0;" in on
    hint = _lift(_rt(), "static int challenge_frame_hint_kind(")
    assert "(frame_on ? frame_moving >= 0 : frame_moving > 0)" in hint and "frame_shows_folder >= 0 ? 1" in hint


def test_the_frame_hook_appends_the_entry_and_names_the_mode():
    frame = _lift(_rt(), "static void challenge_menu_frame(")
    # PAD-1504: counted through cnt, the game's count slot written back less one where it holds the last index
    assert "list[ours_at] = entry" in frame and "cnt = ours_at + 1" in frame and "*count = cnt - clast" in frame
    assert "at >= cap" in frame                                     # never past the game's room
    # PAD-1572: at the slot frame_append_at gives (after the last entry, or a Bluetooth row's place in its copy)
    assert "at = frame_append_at(list, cnt, copy)" in frame and "frame_own(list, ours_at)" in frame
    # the mode or (PAD-1715) the folder shown (or a phrase), with last week's winner on a mode of the week
    assert "const char *now = back_row ? name : phrase_now(" in frame
    assert "pm_message_set((unsigned)msg, now == name && item >= 0 && !back_row ? week_menu_name(own[item]) : now)" in frame
    assert "pm_message_restore((unsigned)msg)" in frame             # off the entry: the game's own name again
    assert "own_pending = play < 0 || frame_shows_coop ? -1 : item >= 0 ? frame_ver_pick(play) : play;" in frame and "own_pending = -1" in frame
    # on the entry the King of the Monsters challenge's own flag is cleared (set, the game starts its battle with the
    # game and the picked mode is refused); back onto the game's own entry it is set again
    assert "game_flag_clear((unsigned)flag)" in frame and "game_flag_set((unsigned)flag)" in frame
    # and the game-play pick is Standard's on the entry (the game re-applies the picked index's flags as it starts),
    # the game's own again off it
    assert '*gpm = (unsigned)pm_port_value("challenge_mode_plain", 1)' in frame and "*gpm = entry" in frame
    assert re.search(r"#define N_OWN_CHALLENGE (\d+)", _rt()).group(1) == "96"   # PAD-1715: was 16, then 32; PAD-2004: Practice Mode's stock modes too (Venom's 56)


def test_the_port_names_the_menu_frame():
    with open(LE_PORT, encoding="utf-8") as f:
        port = f.read()
    assert re.search(r"^site\s+challenge_menu_frame\s+0x000603d8 0xe0833106 0xe51330d4", port, re.M)
    want = {"challenge_menu_frame_list_at": "300", "challenge_menu_frame_count_at": "64",
            "challenge_menu_frame_cap": "9", "challenge_menu_frame_entry": "4", "challenge_menu_frame_cursor_reg": "6",
            "challenge_menu_frame_left": "4", "challenge_menu_frame_buttons_reg": "5", "challenge_menu_frame_right": "2", "challenge_menu_slot": "0",
            "game_play_mode_at": "8", "challenge_mode_plain": "1", "challenge_menu_sets_on": "1"}
    assert re.search(r"^data\s+game_play_modes\s+0x007b2814\b", port, re.M)
    for k, v in want.items():
        assert re.search(r"^value\s+%s\s+%s\b" % (k, v), port, re.M), k


def test_the_app_offers_a_challenge_of_its_own_on_godzilla_le():
    from pinball_decryptor.plugins.stern import mode_project as MP
    p = MP.profile("godzilla_le_1_16")
    assert getattr(p, "challenge_menu", 0) == MP.CHALLENGE_FRAME_ROOM
    from pinball_decryptor.plugins.stern import block_modes as BM
    assert BM.CHALLENGE_NEW in BM.card_checks(p)["challenges"]


def test_a_ball_left_in_the_lane_goes_out_as_the_challenge_ends_it():
    """PAD-1715 (David: Block City "when it was over it just freezes... it should be immediate after it's over"): a
    video mode's challenge ball still waits in the shooter lane, the player's to launch, as the mode's end ends the
    ball; the game held its bonus until its own player-control time fired the plunger (11 s on the emulator). As the
    ball ends, the runtime clears that flag and calls the game's launch until no ball waits, 5 s at most."""
    src = _rt()
    end = _lift(src, "static void chg_end_ball_now(")
    assert end.index("(1, 1);") < end.index("end_launch_arm();")
    arm = _lift(src, "static void end_launch_arm(")
    assert "endl.armed = pm_ball_launch_known();" in arm
    tick = _lift(src, "static void end_launch_tick(")
    assert "if (!sg_ball_waits())" in tick and "END_LAUNCH_FOR_MS" in tick
    assert tick.index("game_flag_clear((unsigned)w)") < tick.index('fn("ball_launch")')
    assert "sg_own_launch = 1;" in tick                     # past a screen game's hold on the game's launch
    assert re.search(r"#define END_LAUNCH_FOR_MS 5000u", src)
    assert "    end_launch_tick();" in src


def test_the_hint_line_holds_while_mode_challenge_steps():
    """PAD-1715 (David's recording: stepping MODE CHALLENGE, "the secondary line is flickering"): the start menu's
    other hook (the style step's hint) runs first and reckoned each press moved the cursor to the game's entry beside
    ours, putting the chooser's hint up for a frame. A press that is a step of ours keeps the cursor where it is."""
    src = _rt()
    keeps = _lift(src, "static int challenge_frame_keeps(")
    # Simon (2026-12-14): the steps go round - every press on the entry is its own until BACK at its top
    assert "cursor != frame_ours_g" in keeps and "|| frame_released) return 0;" in keeps
    assert "return 1;" in keeps
    team = _lift(src, "static void team_menu_frame(")
    assert "challenge_frame_keeps((unsigned)r[creg]" in team
    assert team.index("challenge_frame_keeps(") < team.index("comp_frame_cursor((unsigned)r[creg]")
    menu = _lift(src, "static void challenge_menu_frame(")
    assert "frame_ours_g = ours_at;" in menu and "frame_m_g = m;" in menu


def test_the_game_entry_never_keeps_a_mode_name():
    """PAD-1715 (David: on "VIDEO MODES" Action started King of the Monsters): the name made ready for an arrival
    that did not happen stayed on the message the game's own challenge entry shares. Off our entry with no arrival
    this frame, the game's own words go back."""
    menu = _lift(_rt(), "static void challenge_menu_frame(")
    arrive = menu.index("if (frame_moving && msg > 0)")
    back = menu.index("else {", arrive)               # PAD-2004 round 5: a block, the caption put back too
    assert menu.index("if (msg > 0) pm_message_restore((unsigned)msg);", back) < menu.index("}", back)
    assert back > arrive
