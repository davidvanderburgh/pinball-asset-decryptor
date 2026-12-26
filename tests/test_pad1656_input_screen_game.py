"""PAD-1656: the cabinet buttons as levels (pad_mode.h pm_input: down, pressed / released this step, hold time,
presses in the last second, alternations) and screen game state (pm_screen_game). Desk parts: the one step the
runtime and the desk harness share (pm__input_fold), the harness playing screen_game_test_mode.c, buttons.cfg's
`input` lines, and the runtime's wiring. The emulator proof (Godzilla LE 1.16, Uncanny X-Men LE 0.98) is
newbuild/sgjob.sh + sgcheck.py, recorded in docs/plans/pad1656_input_screen_game.md."""

import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import cabinet_buttons as CB
from tests.test_spike2_mode_roster import _lift

REPO = pathlib.Path(__file__).resolve().parents[1]
SDK = REPO / "tools" / "spike2_emu" / "modes" / "sdk"
HEADER = SDK / "pad_mode.h"
RUNTIME = SDK / "pad_mode_runtime.c"
DESK = SDK / "examples" / "desk_harness.c"


def _cc():
    if os.name == "nt":
        pytest.skip("the desk harness needs an ELF linker (__start_pm_modes / __stop_pm_modes)")
    if sys.platform == "darwin":
        pytest.skip("the desk harness needs an ELF toolchain (section(\"pm_modes\"))")
    for c in ("gcc", "cc", "clang"):
        if shutil.which(c):
            return c
    pytest.skip("no host C compiler")


# ---- the one step ---------------------------------------------------------------------------------------------
FOLD_MAIN = r'''
#include <stdio.h>
#define PM_INPUT_FOLD
#include "pad_mode.h"
static struct pm_input in;
static struct pm__input_hist h;
static unsigned long now;
/* one step: presses / releases this step and the level, for one button (k), the rest idle */
static inline void step(int k, unsigned p, unsigned r, int down, unsigned alts)
{
    unsigned dp[PM_BTN_N] = {0}, dr[PM_BTN_N] = {0};
    int lv[PM_BTN_N] = {0}, kn[PM_BTN_N] = {1, 1, 1, 0};
    if (k >= 0) dp[k] = p, dr[k] = r, lv[k] = down;
    now += 16;
    pm__input_fold(&in, &h, dp, dr, lv, kn, alts, now, 0, 0);
}
/* one step with the edges' own times (the runtime's drain stamps them) */
static unsigned long pms[PM_BTN_N], rms[PM_BTN_N];
static inline void step_at(int k, unsigned p, unsigned r, int down, unsigned long gap)
{
    unsigned dp[PM_BTN_N] = {0}, dr[PM_BTN_N] = {0};
    int lv[PM_BTN_N] = {0}, kn[PM_BTN_N] = {1, 1, 1, 0};
    dp[k] = p, dr[k] = r, lv[k] = down;
    now += gap;
    pm__input_fold(&in, &h, dp, dr, lv, kn, 0, now, pms, rms);
}
static inline void say(int k)
{
    const struct pm_button_level *b = &in.b[k];
    printf("k%u d%u p%u r%u hs%u hm%u lh%u ps%u n%u|", b->known, b->down, b->pressed, b->released, b->held_steps,
           b->held_ms, b->last_hold_ms, b->per_sec, b->presses);
}
int main(int argc, char **argv)
{
    int i;
    const char *t = argv[1];
'''


def fold(tmp_path, body, case):
    cc = _cc()
    (tmp_path / "f.c").write_text(FOLD_MAIN + body + "\n return 0;\n}\n")
    r = subprocess.run([cc, "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-parameter", "-Werror", "-I", str(SDK),
                        "-o", str(tmp_path / "f"), str(tmp_path / "f.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return subprocess.run([str(tmp_path / "f"), case], capture_output=True, text=True, timeout=30).stdout


def test_a_tap_inside_one_step_is_never_lost(tmp_path):
    out = fold(tmp_path, " (void)i; (void)t; step(PM_BTN_ACTION, 1, 1, 0, 0); say(PM_BTN_ACTION);"
                         " step(PM_BTN_ACTION, 0, 0, 0, 0); say(PM_BTN_ACTION);", "")
    assert out == "k1 d0 p1 r1 hs0 hm0 lh0 ps1 n1|k1 d0 p0 r0 hs0 hm0 lh0 ps1 n1|"


def test_a_hold_counts_its_steps_and_its_release_says_how_long(tmp_path):
    out = fold(tmp_path, " (void)t; step(PM_BTN_LEFT, 1, 0, 1, 0); say(PM_BTN_LEFT);"
                         " for (i = 0; i < 89; i++) step(PM_BTN_LEFT, 0, 0, 1, 0); say(PM_BTN_LEFT);"
                         " step(PM_BTN_LEFT, 0, 1, 0, 0); say(PM_BTN_LEFT);", "")
    first, held, gone = out.split("|")[:3]
    assert first == "k1 d1 p1 r0 hs1 hm0 lh0 ps1 n1"
    assert held == "k1 d1 p0 r0 hs90 hm1424 lh0 ps0 n1"          # 89 steps of 16 ms; the press out of the second
    assert gone == "k1 d0 p0 r1 hs0 hm0 lh1440 ps0 n1"


def test_holds_are_timed_from_the_edges_not_the_steps_that_saw_them(tmp_path):
    # Led Zeppelin Pro under a busy rig: Action down at 29772 and up at 29925 (153 ms), the step after the release
    # 85 ms late - the steps alone read 216 ms. Then a hold whose steps run late, and a tap inside one step.
    out = fold(tmp_path, " (void)i; (void)t; now = 29778; pms[2] = 29772; step_at(PM_BTN_ACTION, 1, 0, 1, 16); say(PM_BTN_ACTION);"
                         " rms[2] = 29925; step_at(PM_BTN_ACTION, 0, 1, 0, 216); say(PM_BTN_ACTION);"
                         " pms[2] = 31000; step_at(PM_BTN_ACTION, 1, 0, 1, 1300); say(PM_BTN_ACTION);"
                         " step_at(PM_BTN_ACTION, 0, 0, 1, 90); say(PM_BTN_ACTION);"
                         " rms[2] = 31500; step_at(PM_BTN_ACTION, 0, 1, 0, 200); say(PM_BTN_ACTION);"
                         " pms[2] = 32100; rms[2] = 32160; step_at(PM_BTN_ACTION, 1, 1, 0, 1300); say(PM_BTN_ACTION);", "")
    first, tap, held, later, let_go, quick = out.split("|")[:6]
    assert first == "k1 d1 p1 r0 hs1 hm22 lh0 ps1 n1"          # 22 ms since its edge as the step saw it
    assert tap == "k1 d0 p0 r1 hs0 hm0 lh153 ps1 n1"
    assert held == "k1 d1 p1 r0 hs1 hm310 lh153 ps1 n2"
    assert later == "k1 d1 p0 r0 hs2 hm400 lh153 ps1 n2"
    assert let_go == "k1 d0 p0 r1 hs0 hm0 lh500 ps1 n2"
    assert quick == "k1 d0 p1 r1 hs0 hm0 lh60 ps1 n3"          # pressed and let go between two steps: its 60 ms


def test_a_release_and_a_new_press_in_one_step_start_the_hold_again(tmp_path):
    out = fold(tmp_path, " (void)t; step(PM_BTN_RIGHT, 1, 0, 1, 0); for (i = 0; i < 5; i++) step(PM_BTN_RIGHT, 0, 0, 1, 0);"
                         " step(PM_BTN_RIGHT, 1, 1, 1, 0); say(PM_BTN_RIGHT);", "")
    assert out == "k1 d1 p1 r1 hs1 hm0 lh96 ps2 n2|"


def test_a_mash_at_eight_a_second_reads_eight_and_falls_away(tmp_path):
    # a press every 125 ms (8 of 16 ms steps), 24 of them; then 1.2 s of nothing
    out = fold(tmp_path, " (void)t; for (i = 0; i < 23 * 8 + 1; i++) step(PM_BTN_ACTION, i % 8 == 0, i % 8 == 4, i % 8 < 4, 0);"
                         " say(PM_BTN_ACTION); for (i = 0; i < 75; i++) step(PM_BTN_ACTION, 0, 0, 0, 0); say(PM_BTN_ACTION);", "")
    during, after = out.split("|")[:2]
    assert " ps8 n24" in during
    assert " ps0 n24" in after


def test_alternations_count_and_rate_and_a_reset(tmp_path):
    out = fold(tmp_path, " (void)t; for (i = 0; i < 24 * 8; i++) step(-1, 0, 0, 0, i % 8 == 0);"
                         " printf(\"%u %u %u|\", in.alternations, in.alt_step, in.alt_per_sec);"
                         " step(-1, 0, 0, 0, 3); printf(\"%u %u %u|\", in.alternations, in.alt_step, in.alt_per_sec);"
                         " pm__input_reset(&in, &h); step(-1, 0, 0, 0, 0);"
                         " printf(\"%u %u %u %u|\", in.alternations, in.alt_step, in.alt_per_sec, in.b[0].presses);", "")
    assert out == "24 0 7|27 3 10|0 0 0 0|"          # one every 8 steps of 16 ms is 7.8 a second


def test_a_button_the_game_has_not_never_moves(tmp_path):
    out = fold(tmp_path, " (void)i; (void)t; step(PM_BTN_START, 1, 0, 1, 0); say(PM_BTN_START);", "")
    assert out == "k0 d0 p0 r0 hs0 hm0 lh0 ps0 n0|"


def test_the_ring_wraps_and_still_counts_the_last_second(tmp_path):
    # 300 presses, one a step: the ring keeps the last 32, and 1000 ms is 63 steps: all 32 count
    out = fold(tmp_path, " (void)t; for (i = 0; i < 300; i++) step(PM_BTN_LEFT, 1, 1, 0, 2); say(PM_BTN_LEFT);"
                         " printf(\"%u %u\", in.alternations, in.alt_per_sec);", "")
    assert out == "k1 d0 p1 r1 hs0 hm0 lh0 ps32 n300|600 32"


# ---- the desk harness ------------------------------------------------------------------------------------------
def desk(tmp_path, *args):
    cc = _cc()
    exe = tmp_path / "harness"
    r = subprocess.run([cc, "-std=gnu17", "-Wall", "-Wextra", "-Wno-unused-parameter", "-I", str(SDK),
                        "-I", str(SDK / "examples"), "-o", str(exe), str(DESK), str(SDK / "screen_game_test_mode.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "warning" not in r.stderr.lower(), r.stderr
    env = dict(os.environ, HARNESS_DUMP=str(tmp_path))
    r = subprocess.run([str(exe), "new_game", "secs", "2.5"] + [str(a) for a in args], capture_output=True, text=True,
                       timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _in(out, k):
    return re.findall(r"\[SG TEST\] in \d+ %s p(\d+) r(\d+) d(\d+) hs(\d+) was(\d+) lh(\d+) ps(\d+) n(\d+) "
                      r"alt (\d+)\+(\d+) aps(\d+) sg(\d)" % k, out)


def test_the_harness_hands_the_test_mode_the_sequence(tmp_path):
    out = desk(tmp_path, "trigger", "sg.on", "tap", "left", 150, "tap", "right", 150, "tap", "action", 150,
               "tap", "start", 150, "tap", "action", 1500, "tap", "left", 700, "mash", "action", 8, 3,
               "ms", 1500, "alternate", 8, 3, "ms", 1200, "trigger", "sg.off")
    assert "SG TEST START" in out and "SCREENGAME ON 1f SG TEST" in out
    assert re.search(r"SG ON \(trigger\): bits 0x1f, on 1", out)
    assert max(int(r[7]) for r in _in(out, "A")) == 26 and max(int(r[7]) for r in _in(out, "S")) == 1
    holds = [int(r[5]) for r in _in(out, "A") if r[1] == "1"]
    assert 1480 <= holds[1] <= 1520 and 130 <= holds[0] <= 170
    assert max(int(r[6]) for r in _in(out, "A")) in (8, 9)    # 8 a second; a tick's rounding may fit a ninth
    alts = [int(r[8]) for r in _in(out, "L") + _in(out, "R")]
    assert max(alts) == 25                     # L-R, R-L at the hold, then 23 of the 24 (it starts on the left)
    assert "SCREENGAME OFF 1f SG TEST (the mode left it)" in out
    assert all(r[11] == "1" for r in _in(out, "A"))
    # the button shots go on meanwhile, as the runtime's do (the fake game names "Left flipper button")
    assert ">> tap left" in out


def test_twenty_in_and_out_pause_the_layer_beside_it_each_time(tmp_path):
    out = desk(tmp_path, "trigger", "sg.cycle=20 30", "secs", 25)
    assert out.count("SCREENGAME ON 1f SG TEST") == 20 and out.count("SCREENGAME OFF 1f SG TEST (the mode left it)") == 20
    assert "SG CYCLES DONE 20" in out
    assert out.count("CLOCK WATCH paused 1") == 20 and out.count("CLOCK WATCH paused 0") == 21


def test_ending_the_mode_the_ball_or_the_game_gives_it_back(tmp_path):
    out = desk(tmp_path, "trigger", "sg.on", "trigger", "sg.end")
    assert "SCREENGAME OFF 1f SG TEST (the mode ended)" in out and "SG TEST ENDED: screen game on 0" in out
    out = desk(tmp_path, "trigger", "sg.on", "ball_end")
    assert "SCREENGAME OFF 1f SG TEST (the ball ended)" in out
    out = desk(tmp_path, "trigger", "sg.on", "game_over", "tick", 2)
    assert "SCREENGAME OFF 1f SG TEST (the game ended)" in out


def test_a_ball_in_the_scoop_waits_for_the_screen_game(tmp_path):
    out = desk(tmp_path, "trigger", "sg.on", "scoop", "secs", 20, "trigger", "sg.off")
    assert "SCOOP ball held for the screen game" in out
    kick = re.search(r"SCOOP KICK after (\d+) ms \(the game on the screen is over\)", out)
    assert kick and int(kick.group(1)) >= 20000


def test_armed_it_goes_on_the_step_the_ball_waits_in_the_shooter_lane(tmp_path):
    # Rush Pro launches its served ball by itself 0.55 s on: armed, the mode enters on the lane's first step
    out = desk(tmp_path, "trigger", "sg.arm", "ms", 1000, "lane", 1, "ms", 200)
    assert re.search(r"SG ARM \(the lane reads 0\)", out)
    arm = out.index("SG ARM ("); lane = out.index(">> lane 1"); on = out.index("SG ON (trigger)")
    assert arm < lane < on and "SG ARMED: a ball in the shooter lane (1)" in out
    assert out.count("SG ON (trigger)") == 1


def test_out_of_a_game_nothing_counts(tmp_path):
    out = desk(tmp_path, "game_over", "tap", "action", 150, "inputlog", 1, "tap", "left", 100)
    assert "INPUT " not in out and "[SG TEST] in " not in out


# ---- the app: buttons.cfg's input lines --------------------------------------------------------------------------
def test_buttons_cfg_names_the_four_buttons_first():
    ids = {"left": 60, "right": 59, "action": 34, "start": 36}
    assert CB.input_lines(ids) == ["input left 60", "input right 59", "input action 34", "input start 36"]
    assert CB.input_lines({"left": 68, "right": 67, "start": 36}) == ["input left 68", "input right 67", "input start 36"]
    # PAD-1660: the coin door's Service Select last (a video mode ends when the service menu is asked for)
    assert CB.input_lines(dict(ids, service=25))[-1] == "input service 25"
    text = CB.cfg_text([("Action button", 1 << 63)], ids)
    assert text.splitlines()[1:6] == ["input left 60", "input right 59", "input action 34", "input start 36",
                                      "button 0x8000000000000000 press 34 Action button"]


def test_buttons_into_writes_the_file_with_no_button_shot_of_its_own(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import mode_write as MW

    class P:
        label = "Test"
        button_shots = ()
        shots = ()

    class R:
        lines = []
        buttons_file = ""

    monkeypatch.setattr(CB, "switch_ids", lambda elf: {"left": 68, "right": 67, "start": 36})
    r = MW.buttons_into(R(), b"", str(tmp_path), P())
    assert r.buttons_file and (tmp_path / CB.CFG_NAME).read_text().splitlines()[1:] == [
        "input left 68", "input right 67", "input start 36"]


# ---- the runtime's wiring -------------------------------------------------------------------------------------
def test_the_calls_are_declared_defined_and_in_the_harness():
    h, rt, desk_src = (p.read_text(encoding="utf-8") for p in (HEADER, RUNTIME, DESK))
    for decl in ("const struct pm_input *pm_input(void)", "void pm_input_reset(void)",
                 "unsigned pm_screen_game(int on)", "int pm_screen_game_on(void)"):
        assert decl + ";" in h, decl
        assert decl + "\n{" in rt or decl + " {" in rt, decl
        assert decl + "\n{" in desk_src or decl + " {" in desk_src, decl
    assert rt.index("#define PM_INPUT_FOLD") < rt.index('#include "pad_mode.h"')


def test_the_tick_reads_the_buttons_before_the_modes_and_keeps_the_screen_game():
    rt = RUNTIME.read_text(encoding="utf-8")
    tick = _lift(rt, "static void on_tick(pm_reg *r)\n{")
    assert tick.index(" btn_tick();") < tick.index(" in_tick();") < tick.index(" sg_tick();") < tick.index("m->tick()")  # spaces: not mgain_tick
    edge = _lift(rt, "static void btn_edge(unsigned id, unsigned level, unsigned polarity)\n{")
    assert "in_press_edge(id);" in edge
    assert rt.count("if (n_btn || n_in) btn_edge(id, level, pol);") == 2          # both drain hooks
    assert " ".join(rt.split()).count("|| btn_hide_n || sg_hide || acode.hide || hand_hide.on || hand_hide.eat || lock_on())") == 2                                      # the hider runs for it
    assert "if (sg_hide && sg_hides(id)) return 1;" in _lift(rt, "static int coop_hides(unsigned id)\n{")
    assert "if (sg_owner && current != sg_owner) return 1;" in _lift(rt, "int pm_paused(void)\n{")
    assert 'sg_leave("the mode ended")' in _lift(rt, "void pm_end(void)\n{")
    assert 'sg_leave("the ball ended")' in _lift(rt, "static void on_ball_end(pm_reg *r)\n{")
    assert "if (sg_owner) return;" in _lift(rt, "static void launch_tick(void)\n{")
    assert "sg_fl" in _lift(rt, "static unsigned long fl_query(unsigned long id, unsigned long args")
    scoop = _lift(rt, "static unsigned scoop_wrap(unsigned ev, unsigned a1, unsigned a2, unsigned a3)\n{")
    assert "(sg_owner ? PM_SG_MAX_MS : SCOOP_MAX_MS)" in scoop and "|| sg_owner\n               || sg_waits() || (lit_held && lit_waits()" in scoop
    assert "&& !sg_waits() && !lit_waits())" in scoop          # PAD-1785: a mode waiting for the ball has one that settles held


def test_the_test_mode_builds_with_build_mode_sh(tmp_path):
    if os.name == "nt":
        pytest.skip("build_mode.sh runs under bash with arm-linux-gnueabihf-gcc (WSL or Linux)")
    if not shutil.which("bash") or not shutil.which("arm-linux-gnueabihf-gcc"):
        pytest.skip("no arm-linux-gnueabihf-gcc here")
    r = subprocess.run(["bash", str(SDK / "build_mode.sh"), "-o", str(tmp_path / "sg.so"),
                        str(SDK / "screen_game_test_mode.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---- the other input path: the game's own launch and add a player ---------------------------------------------
from tests.test_spike2_mode_roster import _host_run  # noqa: E402

PORTS = SDK / "ports"
NEWEST_LINES = 3                      # every newest build: three launch routines past the launch button's handler


def test_the_launch_is_held_in_a_screen_game_and_after_a_hidden_press_in_a_menu(tmp_path):
    rt = RUNTIME.read_text(encoding="utf-8")
    held = _lift(rt, "static int sg_launch_held(const char *which)\n{")
    code = ("#include <stdio.h>\n#define PM_BTN_LEFT 0\n#define PM_BTN_RIGHT 1\n#define PM_BTN_ACTION 2\n#define PM_BTN_START 3\n"
            "#define LAUNCH_PRESS_MS 400ul\n#define N_SWITCH_IDS 256\nstatic void say(const char *f, ...) { (void)f; }\n"
            "static const void *sg_owner; static int sg_own_launch, btn_hide_n, hidden, held;\n"
            "static unsigned in_id[4] = { 60, 59, 34, 36 };\nstatic unsigned long now = 10000, btn_press_at[N_SWITCH_IDS];\n"
            "static unsigned long pm_ms(void) { return now; }\n"
            "static int btn_hides(unsigned id) { return hidden && id == 34; }\n"
            "static int sg_fire_only(void) { return 0; }\n"   # PAD_TEST_SG_FIRE_ONLY unset
            "static int switch_held(unsigned id) { return held && id == 34; }\n"
            + held + "\nint main(void) {\n"
            " printf(\"%d\", sg_launch_held(\"x\"));\n"                          # nothing: the game launches
            " sg_owner = &now; printf(\"%d\", sg_launch_held(\"x\"));\n"         # a screen game: every launch held
            " sg_own_launch = 1; printf(\"%d\", sg_launch_held(\"x\"));\n"       # ... but the runtime's own
            " sg_own_launch = 0; sg_owner = 0; btn_hide_n = 1; hidden = 1;\n"
            " printf(\"%d\", sg_launch_held(\"x\"));\n"                          # a menu, no press: the game's own serve
            " btn_press_at[34] = 9800; printf(\"%d\", sg_launch_held(\"x\"));\n"  # a hidden Action press 200 ms ago
            " btn_press_at[34] = 9000; printf(\"%d\", sg_launch_held(\"x\"));\n"  # 1 s ago: no longer
            " held = 1; printf(\"%d\", sg_launch_held(\"x\"));\n"                 # held down now
            " hidden = 0; printf(\"%d\", sg_launch_held(\"x\"));\n"               # not one the menu hides
            " return 0; }\n")
    assert _host_run(tmp_path, code) == "01001010"


def test_the_holds_are_armed_after_co_op_and_co_op_asks_first():
    rt = RUNTIME.read_text(encoding="utf-8")
    assert rt.index("    coop_arm();") < rt.index("    sg_arm();")
    add = _lift(rt, "static unsigned coop_add_wrap(unsigned r0, unsigned r1, unsigned r2, unsigned r3)\n{")
    assert add.split("\n")[3].strip() == "if (sg_holds_add()) return 0;"
    arm = _lift(rt, "static void sg_arm(void)\n{")
    assert "if (n_in || lock_wanted()) sg_add_hook();" in arm       # PAD-2470: play times holds the add too
    assert "!coop.on" in _lift(rt, "static void sg_add_hook(void)\n{")
    assert '"launch_hold_%d"' in arm and "sg_launch_wrap" in arm
    tick = _lift(rt, "static void launch_tick(void)\n{")
    assert "sg_own_launch = 1;" in tick and "sg_own_launch = 0;" in tick


def test_every_newest_port_names_its_launch_routines():
    import json
    newest = [p for p in PORTS.glob("*.port") if "launch_hold_0" in p.read_text(encoding="utf-8")]
    assert len(newest) >= 53
    for p in newest:
        lines = [ln.split() for ln in p.read_text(encoding="utf-8").splitlines() if re.match(r"site +launch_hold_", ln)]   # PAD-2185: 1.17's are one-space
        assert [ln[1] for ln in lines] == ["launch_hold_%d" % n for n in range(NEWEST_LINES)], p.name
        for ln in lines:
            assert int(ln[3], 16) & 0xFFFF4000 == 0xE92D4000, (p.name, ln)     # push {..., lr}: wrappable
    gz = (PORTS / "godzilla_le-1.16.port").read_text(encoding="utf-8")
    assert "site  launch_hold_2       0x0038bbec 0xe92d4070 0xe3034930" in gz      # Action's (emulator-proven)


@pytest.mark.parametrize("elf, want", [
    (os.environ.get("PAD_GZ_ELF", "C:/tmp/PAD-1656/re/game"), (0x386E30, 0x38B1D8, 0x38BBEC)),
    (os.environ.get("PAD_XMEN_ELF", "C:/tmp/PAD-1656/re/xmen"), (0x133CC8, 0x13805C, 0x138A70))])
def test_the_finder_reads_them_off_the_program(elf, want):
    from pinball_decryptor.plugins.stern import portchallenge as P
    if not os.path.isfile(elf):
        pytest.skip("no game program here")
    got = [int(ln.split()[2], 16) for ln in P.launch_hold_lines(elf) if ln.startswith("site  launch_hold_")]
    assert tuple(got) == want


@pytest.mark.parametrize("elf, fires, dev", [
    (os.environ.get("PAD_GZ_ELF", "C:/tmp/PAD-1656/re/game"), (0x386888, 0x3884B4, 0x386438, 0x38800C), 0x7D3944),
    (os.environ.get("PAD_XMEN_ELF", "C:/tmp/PAD-1656/re/xmen"), (0x133720, 0x13534C, 0x1332D0, 0x134EA4), 0x649374),
    (os.environ.get("PAD_GOTG_ELF", "C:/tmp/PAD-1656/re/guardians"), (0x2F89F8, 0x2FA5D0, 0x2F85A8, 0x2FA128), 0x621ECC)])
def test_the_device_fire_handlers_and_the_plunger_device(elf, fires, dev):
    """The device kinds' fire handlers (a table's +8, kinds 0-8) and the halfword the launch routines read the auto
    plunger's device from: Godzilla LE 1.16 through its dispatcher 0x386d60 (table 0x667eb4, the device at
    0x7d3930 + 20), Guardians LE 1.15 with the dispatch inlined (table 0x531f20) - the route its lane timeout took."""
    from pinball_decryptor.plugins.stern import portchallenge as P
    if not os.path.isfile(elf):
        pytest.skip("no game program here")
    lines = P.launch_hold_lines(elf)
    assert tuple(int(ln.split()[2], 16) for ln in lines if ln.startswith("site  device_fire_")) == fires
    assert [int(ln.split()[2], 16) for ln in lines if ln.startswith("data  plunger_device")] == [dev]


def test_every_newest_port_names_the_device_fires():
    """Each of the 53 ports the launch holds went into names the four fire handlers and the plunger's device too."""
    have = [p for p in PORTS.glob("*.port") if "site  launch_hold_0" in p.read_text(encoding="utf-8")]
    assert len(have) >= 53
    for p in have:
        t = p.read_text(encoding="utf-8")
        assert sum(ln.startswith("site  device_fire_") for ln in t.splitlines()) == 4, p.name
        assert "data  plunger_device" in t, p.name
