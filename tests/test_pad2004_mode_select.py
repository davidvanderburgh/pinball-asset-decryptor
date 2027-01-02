"""PAD-2004: MODE SELECT - a service menu row that puts the game's own modes on the start menu, for testing a card's
videos and sounds on the machine (DoomWalrus666: "select any game mode from the main start menu and have it start
immediately", with a row to turn it on and off and Insider Connected not active while it is on)."""
import importlib.util
import inspect
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
RUNTIME = os.path.join(SDK, "pad_mode_runtime.c")
PORTS = os.path.join(SDK, "ports")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")


def _rt():
    with open(RUNTIME, encoding="utf-8") as f:
        return f.read()


def _port(name):
    with open(os.path.join(PORTS, name), encoding="utf-8") as f:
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


@pytest.fixture
def project(tmp_path, monkeypatch):
    from pinball_decryptor.core import staged_changes
    side = {}
    monkeypatch.setattr(staged_changes, "load", lambda p: dict(side))
    monkeypatch.setattr(staged_changes, "save", lambda p, d: (side.clear(), side.update(d)))
    return str(tmp_path), side


def test_the_values_and_help():
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import menu_settings as MS
    assert MSel.MENU_NAMES == ("Off", "On") and MSel.MENU_DEFAULT == 2             # counted from 1: On
    assert len(MSel.MENU_HELP) <= 63                                              # the machine's help line
    assert MS.SETTINGS[MS.MODE_SELECT][1:] == ("PRACTICE MODE", "Practice Mode", 16)   # round 2: renamed
    assert "On by default" in MSel.WHERE and "Insider Connected" in MSel.WHERE
    assert "as the rows" not in MSel.WHERE and "see the" not in MSel.WHERE.lower()


def test_unticked_to_start_and_wanted_once_ticked(project):
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import service_menu as SM
    path, _side = project
    assert SM.MSEL_KEY == MSel.KEY and SM.MSEL_KEY in SM.TICK_KEYS and SM.MSEL_KEY not in SM.OFF_KEYS
    assert SM.MSEL_KEY not in SM.on_keys(path)
    assert not [w for w in SM.wanted(path) if w[0] == MSel.KEY]
    SM.save(path, {"on": [MSel.KEY]})
    got = [w for w in SM.wanted(path) if w[0] == MSel.KEY]
    assert got == [(MSel.KEY, 2, ["Off", "On"], {"default": 2, "help_text": MSel.MENU_HELP, "onoff": True})]
    assert MSel.KEY in SM.ENGINE_ORDER


def test_the_cfg_lists_the_games_own_modes(tmp_path):
    from pinball_decryptor.plugins.stern import engine as E

    class _S:
        live, default, where = 0x00a1b2c4, 2, "a row of its own"
    said = []
    job = E._ModeSelectMenu(lambda *a, **k: said.append(a[0]))
    job.setting = _S()
    job.done()
    assert job.ok and "On by default" in said[0]
    port = os.path.join(PORTS, "godzilla_pro-1.16.port")
    path = E._mode_select_cfg(job, str(tmp_path), port, only=True)
    assert os.path.basename(path) == "modeselect.cfg"
    lines = open(path, encoding="utf-8").read().splitlines()
    assert lines[:2] == ["row\t0x00a1b2c4", "only"]
    modes = [ln for ln in lines if ln.startswith("mode\t")]
    assert len(modes) >= 20 and "mode\trule 12\tBattle vs Ebirah" in modes
    assert all(re.match(r"mode\t(rule|wizard|go|block) \d+\t\S", ln) for ln in modes)
    assert "Practice mode: %d of the game's modes are under PRACTICE" % len(modes) in said[-1]
    assert not [ln for ln in lines if ln.split()[0] in ("left", "right", "action")]   # no program: no buttons
    # a build PAD can show neither way on (no frame menu, no message table placed): said
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import game_mode_start as GMS
    none = next(n for n in sorted(os.listdir(PORTS))
                if n.endswith(".port") and not MSel.fits(_port(n)) and GMS.modes(_port(n)))
    said.clear()
    E._mode_select_cfg(job, str(tmp_path), os.path.join(PORTS, none))
    assert "cannot show the modes" in said[-1]


def test_a_short_menu_picks_on_the_ball_line(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine as E, mode_select as MSel, sound_modes as SMo, coop_play as CP
    dp = _port("deadpool_pro-1.16.port")
    assert not MSel.menu_fits(dp) and MSel.ball_line_fits(dp) and MSel.fits(dp)
    fits = [n for n in os.listdir(PORTS) if n.endswith(".port") and MSel.fits(_port(n))]
    assert len(fits) >= 60                                        # 6 frame menus and 55 BALL lines (2026-12-09)
    monkeypatch.setattr(SMo, "flipper_buttons", lambda elf: [11, 12])
    monkeypatch.setattr(CP, "action_button", lambda elf: 34)

    class _S:
        live, default, where = 0x00a1b2c4, 2, "a row of its own"
    said = []
    job = E._ModeSelectMenu(lambda *a, **k: said.append(a[0]))
    job.setting = _S()
    path = E._mode_select_cfg(job, str(tmp_path), os.path.join(PORTS, "deadpool_pro-1.16.port"), game_elf=b"x")
    lines = open(path, encoding="utf-8").read().splitlines()
    assert lines[1:4] == ["left 11", "right 12", "action 34"]
    assert any("picked on the top line while the first ball waits" in x for x in said)
    assert MSel.cfg_text(1, (), False, [11, 12, None]).splitlines()[1:] == ["left 11", "right 12"]
    assert MSel.cfg_text(1, (), False, []).splitlines() == ["row\t0x00000001"]


def test_an_older_build_with_no_table_in_its_port_reads_it_off_the_program(tmp_path, monkeypatch):
    """Jurassic Park LE 1.16 and 15 other older builds: their ports place no message table, so the Write reads the table and
    its BALL line off the card's program into modeselect.cfg, and the runtime uses them once the line says BALL %d."""
    from pinball_decryptor.plugins.stern import engine as E, mode_select as MSel, sound_modes as SMo, coop_play as CP
    assert not MSel.fits(_port("jurassic_park_le-1.16.port"))
    monkeypatch.setattr(SMo, "flipper_buttons", lambda elf: [11, 12])
    monkeypatch.setattr(CP, "action_button", lambda elf: 34)
    monkeypatch.setattr(MSel, "ball_line_of", lambda elf: (0x006b07b4, 1255))

    class _S:
        live, default, where = 0x00a1b2c4, 2, "a row of its own"
    said = []
    job = E._ModeSelectMenu(lambda *a, **k: said.append(a[0]))
    job.setting = _S()
    path = E._mode_select_cfg(job, str(tmp_path), os.path.join(PORTS, "jurassic_park_le-1.16.port"), game_elf=b"x")
    lines = open(path, encoding="utf-8").read().splitlines()
    assert lines[1:6] == ["left 11", "right 12", "action 34", "table 0x006b07b4", "ball 1255"]
    assert any("picked on the top line while the first ball waits" in x for x in said)
    # a port that places the table keeps the port's: no table line
    path = E._mode_select_cfg(job, str(tmp_path), os.path.join(PORTS, "deadpool_pro-1.16.port"), game_elf=b"x")
    assert not [ln for ln in open(path, encoding="utf-8").read().splitlines() if ln.startswith(("table", "ball"))]
    monkeypatch.undo()
    assert MSel.ball_line_of(b"not a program") is None
    elf = os.path.join(ROOT, "..", "..", "artifacts", "PAD-1894", "elfs", "venom_le-1.07.0.elf")
    if os.path.isfile(elf):                                   # the program, where this machine keeps one
        assert MSel.ball_line_of(open(elf, "rb").read()) == (0x006b07b4, 1255)
    src = open(RUNTIME, encoding="utf-8").read()
    assert "(msg_table() + sizeof(void *) * idx)" in src                       # the borrow reads the cfg's table
    arm = src[src.index("static void msel_arm(void)\n{"):]
    assert 'str_starts(p, "table ")' in arm and "ball_line_cfg(cfg_table, cfg_ball" in arm
    line = src[src.index("static void ball_line_cfg("):]                       # PAD-2778: TIMED GAME's cfg reads it too
    line = line[:line.index("\n}\n")]
    assert 'str_eq(group[0], "BALL %d")' in line and "msg_table_cfg = table" in line


def test_the_write_and_the_installers_carry_the_file():
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_write as MW
    src = inspect.getsource(E)
    assert "mode_plan.modeselect_file = msel_cfg" in src
    assert "only=not (_modes_on or _coop_on)" in src
    assert 'modeselect_file: str = ""' in inspect.getsource(MW)
    path = os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py")
    spec = importlib.util.spec_from_file_location("mode_install_msel", path)
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("modeselect.cfg", 0o100644) in mi.EXTRA_FILES and "modeselect.cfg" in mi.STANDALONE_FILES
    modes = os.path.join(ROOT, "tools", "spike2_emu", "modes")
    tryit = open(os.path.join(modes, "tryit.sh"), encoding="utf-8").read()
    assert 'put "$S/modeselect.cfg" "$DUMP/modeselect.cfg"' in tryit and tryit.count('"$DUMP"/modeselect.cfg') == 2
    cm = open(os.path.join(modes, "cardmodes.sh"), encoding="utf-8").read()
    assert cm.count('"$DUMP/modeselect.cfg"') == 1 and cm.count('"$DUMP"/modeselect.cfg') == 1
    assert '[ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ]; }; then' in cm   # (+ startmenu.cfg)


def test_the_service_menu_tab_offers_it():
    from pinball_decryptor.webui.tabs import svcmenu
    names = dict((k, n) for k, n, _w in svcmenu.SETTINGS)
    assert names["mode_select"] == "Practice Mode"
    assert "key in (SM.HISTORY_KEY, SM.QUIET_KEY, SM.PLAY_KEY, SM.MSEL_KEY)" in inspect.getsource(svcmenu.ServiceMenuTab)


def test_the_godzilla_pro_start_menu_is_ported_like_the_le():
    from pinball_decryptor.plugins.stern import mode_select as MSel
    pro, le = _port("godzilla_pro-1.16.port"), _port("godzilla_le-1.16.port")
    assert MSel.menu_fits(pro) and MSel.menu_fits(le)

    def values(text):
        out = {}
        for line in text.splitlines():
            w = line.split()
            if len(w) >= 3 and w[0] == "value" and (w[1].startswith("challenge_menu") or w[1] in (
                    "game_play_mode_at", "challenge_mode_plain")):
                out[w[1]] = w[2]
        return out
    assert values(pro) == values(le)
    assert re.search(r"^site\s+challenge_menu_frame\s+0x0005ff60\b", pro, re.M)


def test_the_runtime_puts_the_modes_on_the_entry():
    src = _rt()
    assert re.search(r"#define N_OWN_CHALLENGE 96\b", src)
    assert '"/usr/local/padmode/modeselect.cfg"' in src and '"/dump/modeselect.cfg"' in src
    assert re.search(r"challenges_arm\(\);[^\n]*\n\s*msel_arm\(\);", src)
    start = _lift(src, "static void challenge_ball_start(")
    assert re.search(r"own_challenge\[k\]\.stock\) \{[^}]*own_pending = -1;\s*msel_picked\(k\);\s*return;", start)
    hold = _lift(src, "static int insider_holding_now(")
    assert hold.index("msel_insider()") < hold.index("return", hold.index("msel_insider()") + 40)
    picked = _lift(src, "static void msel_picked(")
    assert "prc_begin((int)i, " in picked                       # round 2: a practice game
    begin = _lift(src, "static void prc_begin(")
    assert "prc_start_ball();" in begin
    assert "startm_queue(" in _lift(src, "static void prc_start_ball(") and "MSEL_AFTER_MS" in _lift(src, "static void prc_start_ball(")
    # the BALL line's pick: both drains hand it the edges, the start-a-mode tick runs it, the arm falls back to it
    assert src.count("if (msel_live) msel_edge(id, level, flags, pol);") == 2
    tick = _lift(src, "static void on_startm_tick(")
    assert tick.index("msel_ball_tick();") < tick.index("if (!startm.pending) return;")
    arm = _lift(src, "static void msel_arm(")
    assert "coop_ball_find()" in arm and "msel.ball = msel.armed = 1;" in arm and "msel_live = 1;" in arm
    ball = _lift(src, "static void msel_ball_tick(")
    assert "msel_lane()" in ball and "switch_held(" in _lift(src, "static int msel_lane(") and "taken as the ball was launched" in ball
    assert "pk.open || ci.phase" in ball                          # co-op's pick and intro keep the line first
    close = _lift(src, "static void msel_pick_close(")
    assert "pm_message_restore(MSEL_MSG_ID);" in close and "prc_begin(i, how);" in close


@needs_cc
def test_the_row_the_insider_gate_and_a_mode_line(tmp_path):
    src = _rt()
    code = "#include <stdio.h>\n#include <string.h>\n" + "\n".join(_lift(src, s) for s in (
        "static int msel_on_in(", "static int msel_insider_in(", "static int msel_line(",
        "static int msel_step(")) + r"""
int main(void)
{
    char r[8]; unsigned n = 0; const char *name = 0; int ok;
    printf("on %d %d %d\n", msel_on_in(0, 0), msel_on_in(1, 0), msel_on_in(1, 1));
    printf("ins %d %d %d %d %d\n", msel_insider_in(0, 0, 1, 1), msel_insider_in(1, 0, 1, 1),
           msel_insider_in(1, 1, 1, 1), msel_insider_in(1, 1, 0, 1), msel_insider_in(1, 0, 0, 1));
    printf("std %d %d %d\n", msel_insider_in(1, 1, 1, 0), msel_insider_in(1, 0, 1, 0), msel_insider_in(0, 1, 1, 0));
    ok = msel_line("rule 12\tBattle vs Ebirah", r, sizeof r, &n, &name);
    printf("line %d %s %u [%s]\n", ok, r, n, name);
    printf("bad %d %d\n", msel_line("rule x\tFoo", r, sizeof r, &n, &name), msel_line("rule 3", r, sizeof r, &n, &name));
    printf("step %d %d %d %d %d\n", msel_step(0, 1, 3), msel_step(3, 1, 3), msel_step(0, -1, 3), msel_step(2, -5, 3),
           msel_step(0, 1, 0));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.splitlines()
    assert out[0] == "on 1 0 1"                      # no row: On; a row: its value
    assert out[1] == "ins -1 1 1 0 -1"               # On holds back; Off alone: the game's own; Off with modes: the card's
    # PAD-2004 round 5: a game that is not a practice game is the game's own (alone) or the card's (with modes)
    assert out[2] == "std 0 -1 -1"
    assert out[3] == "line 1 rule 12 [Battle vs Ebirah]"
    assert out[4] == "bad 0 0"
    assert out[5] == "step 1 0 3 1 0"                # round the list: PICK A MODE, the modes, back to PICK A MODE


def test_round_2_help_names_off_and_on_plainly():
    """DoomWalrus666 asked for helper text on the row: what Off and On do, inside the machine's 63 characters."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    assert len(MSel.MENU_HELP) <= 63
    assert MSel.MENU_HELP.startswith("On: ") and " Off: " in MSel.MENU_HELP
    assert "PRACTICE" in MSel.WHERE and "each one plays the mode once" in MSel.WHERE
    assert "On by default" in MSel.WHERE and "MODE CHALLENGE" not in MSel.WHERE


def test_round_2_the_start_menu_letters_practice():
    """The start menu's category over the game's own modes reads PRACTICE, a pack's challenges keep CHALLENGE."""
    frame = _lift(_rt(), "static void challenge_menu_frame(")
    caption = _lift(_rt(), "static void frame_caption(")
    assert 'stock ? pw_word(PW_GROUP, "PRACTICE")' in caption and "frame_caption(cmsg, " in frame
    assert "cap > 0 ? message_text((unsigned)cap) : 0" in caption      # Godzilla names no CHALLENGE message of its own
    for name in ("godzilla_pro-1.16.port", "godzilla_le-1.16.port"):
        assert re.search(r"^value challenge_menu_frame_caption_msg 1921\b", _port(name), re.M)


def test_round_2_the_practice_game():
    """A pick is a practice game: each player's ball starts the mode, its end ends the ball, and after the last player
    the BALL line's menu (REPLAY, NEW MODE, START MENU) decides whether the game goes on."""
    src = _rt()
    end = _lift(src, "static void on_ball_end(")
    assert end.index("ball_end_hold_run();") < end.index("prc_ball_end();")
    assert "prc_tick();" in _lift(src, "static void on_startm_tick(")
    # the ticks stop with the game: the practice game ends when the game_over count moves, asked by the getters
    assert 'prc_overs() != prc.overs) prc_off("the game ended");' in _lift(src, "static int prc_on(")
    assert "prc.overs = prc_overs();" in _lift(src, "static void prc_begin(")
    # player 2's first ball waits in the lane too: the first-ball picker must not open over a practice game
    assert "if (prc_on()) { mpk.seen = 1; return; }" in _lift(src, "static void msel_ball_tick(")
    # the balls-per-game getters' refused answer is word 7 of the trampoline, rewritten as the game goes
    put = _lift(src, "static __attribute__((unused)) void chg_balls_set(")
    assert "t[7] = 0x13a00000u | v;" in put and "__builtin___clear_cache" in put
    assert "if (prc_on()) return 1;" in _lift(src, "static int challenge_balls_veto(")
    assert "!prc_on()" in _lift(src, "static int challenge_extra_veto(")
    getters = _lift(src, "static void chg_getters_hook(")
    assert getters.count("was = tramp_used;") == 2 and "chg_balls_slot[0] = was;" in getters
    assert "chg_getters_hook();" in _lift(src, "static void prc_arm(")
    # the mode's end: the game's own challenge end of ball, from its next bus call
    stop = _lift(src, "static void prc_end_ball(")
    assert "chg_end_owed = 1;" in stop and "prc.end_ok" in stop
    tick = _lift(src, "static void prc_tick(")
    assert "PRC_END_QUIET_MS" in tick and "stock_ball_ends != prc.ends" in tick
    assert tick.index("if (prc.menu) return;") < tick.index('pm_trigger("practice.end")')
    assert re.search(r'if \(pm_trigger\("practice\.end"\)\) \{[^}]*prc_end_ball\(\);', tick)   # the rig's stand-in end
    # each player once, then the menu; START MENU makes this round the last
    turn = _lift(src, "static void prc_ball_end(")
    assert "if (p < players) {" in turn and "prc_menu(&mode)" in turn
    assert re.search(r"prc\.menu = 1;\s*how = prc_menu\(&mode\);\s*prc\.menu = 0;", turn)
    assert re.search(r"if \(how >= 2\) \{[^\n]*\n\s*chg_balls_set\(ball\);", turn)   # PAD-2193: 3 too
    assert turn.count("chg_balls_set(ball + 1u);") == 2
    menu = _lift(src, "static int prc_menu(")
    assert 'fn("proc_sleep")' in menu and "fl_hold(1)" in menu and "pm_message_restore(MSEL_MSG_ID);" in menu
    assert "PRC_MENU_MS" in menu and "prc_sw(msel.left)" in menu
    words = _lift(src, "static void prc_menu_say(")
    assert '"REPLAY %s"' in words and '"NEW MODE"' in words and '"START MENU"' in words
    # Deadpool's line holds 16: a REPLAY too long for it shows "REPLAY" and the mode's name by turns
    assert "ball_line_len(w) > ball_line_cap()" in _lift(src, "static int prc_menu_long(")
    assert "prc_menu_long(level, at) && pm_ms() - swap >= PRC_SWAP_MS" in menu


def test_round_4_practice_is_lettered_on_the_frame_the_cursor_arrives():
    """DoomWalrus666 (v1.764.1 video): scrolling onto the entry showed CHALLENGE for one frame, then PRACTICE. The
    arrival frame puts the caption up with the mode's name, before the game draws it."""
    frame = _lift(_rt(), "static void challenge_menu_frame(")
    arrive = frame[frame.index("frame_moving = arriving && "):]
    rest = arrive[arrive.index("        else {\n            if (msg > 0) pm_message_restore"):]
    arrive = arrive[:arrive.index("        else {\n            if (msg > 0) pm_message_restore")]
    assert "if (frame_moving)\n            frame_caption(cmsg, " in arrive
    assert arrive.index("frame_caption(cmsg, ") < arrive.index("pm_message_set((unsigned)msg")
    # round 5 (DoomWalrus666 photo: King of the Monsters under a PRACTICE heading): an arrival made ready that did not
    # happen puts the game's own heading back with its name
    assert "if (frame_caption_msg) frame_caption(cmsg, 0, 1, 0);" in rest[:rest.index("}")]


def test_round_5_mode_names_follow_the_projects_text():
    """DoomWalrus666: "the mode names in the selection on the start menu do not match the text replacements of my
    project" (Battle vs Titanosaurus where his card reads DESTOROYAH)."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    edits = {"game": [("GODZILLA VS TITANOSAURUS", "GODZILLA VS DESTOROYAH")], "hud.radium": [("MECHAGODZILLA", "KIRYU")]}
    assert MSel.follow_text("Battle vs Titanosaurus", edits) == "Battle vs Destoroyah"   # a word the line's edit changed
    assert MSel.follow_text("Battle vs Mechagodzilla", edits) == "Battle vs Kiryu"
    assert MSel.follow_text("Battle vs Mechagodzilla", {"g": [("MECHA", "X")]}) == "Battle vs Mechagodzilla"  # words only
    assert MSel.follow_text("Monster Zero", edits) == "Monster Zero"
    assert MSel.follow_text("Battle vs Ebirah", {}) == "Battle vs Ebirah"
    assert MSel.follow_text("Battle vs Ebirah", {"g": [("EBIRAH", "EBIRAH")]}) == "Battle vs Ebirah"
    eng = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "plugins", "stern", "engine.py"), encoding="utf-8").read()
    assert "text_edits=text_edits, save_menu=psave_menu, idle_menu=pidle_menu, project=assets_dir)" in eng and "_MSel.follow_text(m[\"label\"], text_edits)" in eng


def test_round_4_the_row_is_off_and_on_stored_0_and_1():
    """DoomWalrus666: the row showed a bare 1 and the help named Off and On. It is an Off/On row like the game's own
    now (stored 0 and 1), so the machine shows Off / On and Off (0) is Off to the runtime (any other value is On)."""
    import struct
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable, OFF_DEFAULT, OFF_MAX, OFF_MIN
    from tests.test_boot_flip_row import LE116, _program
    assert MSel.MENU_HELP == "On: Practice on. Insider off only in Practice. Off: no Practice"
    t = AdjustmentTable(_program(LE116))
    row = (MSel.KEY, MSel.MENU_VALUES, list(MSel.MENU_NAMES),
           {"default": MSel.MENU_DEFAULT, "help_text": MSel.MENU_HELP, "onoff": True})
    settings, w, _c, refused = MS.plan_many(t, [row])
    assert not refused, refused
    s = next(s for s in settings if s.key == MSel.KEY)
    assert (s.low, s.values, s.default, s.kind) == (0, 2, 1, MS.onoff_kind(t)) and s.help == MSel.MENU_HELP
    desc = t._off(t.table_va + s.id * t.elem)
    got = {k: struct.unpack("<i", dict(w)[desc + off])[0]
           for k, off in (("default", OFF_DEFAULT), ("min", OFF_MIN), ("max", OFF_MAX))}
    assert got == {"default": 1, "min": 0, "max": 1}                  # On to start, Off 0



def test_pad2021_a_reset_with_start_and_the_left_flipper_ends_the_practice_game():
    """PAD-2021 (DoomWalrus666: Biollante Battle picked in Practice Mode, "he used Start + Left Flipper to reset the
    game and the screen/game froze entirely"). The reset leaves the game with no game_over and the player byte still 1,
    so the practice game outlived it; and a ball's end in the reset opened the practice menu on the game's thread, which
    waits minutes with the flippers off. The gesture now ends the practice game: no menu, nothing queued after it."""
    src = _rt()
    held = _lift(src, "static int prc_reset_held(")
    assert "in_id[PM_BTN_START]" in held and "in_id[PM_BTN_LEFT]" in held and "msel.left" in held
    assert "prc_sw(st) && prc_sw(l)" in held
    turn = _lift(src, "static void prc_ball_end(")
    # the reset's own end of ball: off before any turn or menu
    assert turn.index("if (prc_reset_seen()) {") < turn.index("prc.state = PRC_IDLE;") < turn.index("prc_menu(&mode)")
    assert re.search(r"if \(how == 2 && prc_reset_seen\(\)\) \{[^\n]*\n\s*prc_off\(", turn)
    menu = _lift(src, "static int prc_menu(")
    assert re.search(r"if \(prc_reset_held\(\)\) \{[^}]*at = 2; level = 0; break; \}", menu)
    tick = _lift(src, "static void prc_tick(")
    assert "if (prc_reset_seen() && !pm_in_game()) {" in tick       # out of play after it: no game_over to say so
    assert tick.index("if (prc.menu) return;") < tick.index("prc_reset_seen()") < tick.index("if (prc.owed) {")
    off = _lift(src, "static void prc_off(")
    assert "startm.pending = 0;" in off and "chg_end_owed = 0;" in off and "prc.reset_at = 0;" in off
    assert "prc.reset_at = 0;" in _lift(src, "static void prc_begin(")


@needs_cc
def test_pad2021_the_reset_window_lapses_after_10_s_and_never_at_once(tmp_path):
    """The first emulator run said the gesture again every tick: reset_at is pm_ms() | 1, a millisecond ahead of an
    even now, and the unsigned difference read that as long lapsed."""
    lapsed = _lift(_rt(), "static int prc_reset_lapsed(")
    code = "#include <stdio.h>\n#define PRC_RESET_MS 10000u\n" + lapsed + r"""
int main(void)
{
    printf("%d %d %d %d %d\n", prc_reset_lapsed(235014, 235015), prc_reset_lapsed(235015, 235015),
           prc_reset_lapsed(245015, 235015), prc_reset_lapsed(245016, 235015), prc_reset_lapsed(999, 0));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "0 0 0 1 0"


def test_round6_cfg_names_the_reset_and_the_font_set():
    """Round 6 (DoomWalrus666 on v1.765.1: the top-line menu too small, the outro frozen over it, match and game over
    after it): modeselect.cfg names the game's own reset and the full-screen menu's font set."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    lines = MSel.cfg_text(1, (), False, [], None, 0x2A80B0, MSel.GFX_NAME).splitlines()
    assert lines == ["row\t0x00000001", "reset 0x002a80b0", "gfx practice.padgfx"]
    assert MSel.cfg_text(1, (), False, []).splitlines() == ["row\t0x00000001"]
    assert MSel.reset_of(b"not a program") is None


def test_round6_the_menu_waits_in_the_player_change_after_the_bonus():
    src = _rt()
    wrap = _lift(src, "static unsigned coop_change_wrap(")
    assert wrap.index("if (prc_held) return prc_change(r0, r1, r2, r3);") < wrap.index("if (!n) return")
    turn = _lift(src, "static void prc_ball_end(")
    assert turn.index("prc_held = 1;") < turn.index("prc_menu(&mode)")       # the BALL line only with no change
    change = _lift(src, "static unsigned prc_change(")
    assert change.index("prc_screen(1);") < change.index("prc_menu(&mode)") < change.index("prc_screen(0);")
    assert "return prc_to_start(ball, prc_reset_seen(), r0, r1, r2, r3);" in change
    assert "chg_balls_set(ball + 1u);" in change and change.rstrip().endswith("return coop_change_game(r0, r1, r2, r3);\n}")
    start = _lift(src, "static unsigned prc_to_start(")
    assert "mk(id + 50u, prc_reset_proc, 0)" in start               # the game's reset, from a process of ours
    screen = _lift(src, "static void prc_screen(")
    assert "coop_cer_keep = coop_cer_keep_player = 0;" in screen and "coop_cards_backdrop(prc_bonus_clip)" in screen
    arm = _lift(src, "static void prc_arm(")
    assert "if (prc.menu_ok && !coop_change_game && fn(\"coop_player_change\"))" in arm
    assert "!(coop_change_game ? coop_change_game" in src           # co-op shares the one wrap


def test_a_failed_runtime_install_names_everything_the_card_is_left_without():
    """PAD-2059: the error named only the first feature ("carries no random clips") when co-op, handicaps and the
    menu rows went with it, and fell back to "music modes" for a feature it had no word for."""
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_select as MSel
    path = os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py")
    spec = importlib.util.spec_from_file_location("mode_install_pad2059", path)
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("practice.padgfx", 0o100644) in mi.EXTRA_FILES and MSel.GFX_NAME == "practice.padgfx"
    assert "practice.padgfx" not in mi.STANDALONE_FILES               # it only ever comes with modeselect.cfg
    modes = {"variants": [1], "music_modes": ["x"], "coop": 1, "handicap": 1, "service_menu": 1}
    assert E._p2_lost_words(modes, "Random clips") == ("random clips, music modes, co-op play, handicaps and "
                                                       "service menu settings")
    assert E._p2_lost_words({"coop": 1}, "Co-op play") == "co-op play"
    assert E._p2_lost_words({"music_modes": ["a in attract"]}, "Attract flipper sounds") == \
        "sounds for the flipper buttons in attract"
    assert E._p2_lost_words({"names": ["m"]}, "Modes") == "modes"


def test_round7_replay_and_new_mode_begin_a_new_game():
    """Round 7 (DoomWalrus666 on v1.781.1: "Replay and New Mode should both be treated like a brand new game. No
    progress should be saved and all scoring should be reset ... It should say Ball 1 each time"): the menu's REPLAY /
    NEW MODE run the game's reset, then the game start with the words of the player's Start, the pick set first."""
    src = _rt()
    wrap = _lift(src, "static unsigned coop_start_game_wrap(")
    assert "sg_a[4] = s0; sg_have = 1;" in wrap
    hook = _lift(src, "static int sg_hook(void)")
    assert "if (lb_start_game) return 1;" in hook and "hook_wrap(" in hook
    assert "if (!sg_hook()) {" in _lift(src, "static void coop_lobby_arm(")   # one wrap, shared with co-op's lobby
    assert "sg_hook()" in _lift(src, "static void prc_arm(")
    proc = _lift(src, "static void prc_fresh_proc(")
    assert proc.index("prc_reset_fn") < proc.index("frame_pick = 0;") < proc.index("own_pending = prf.k;") \
        < proc.index("lb_start_game(sg_a[0]") < proc.index("prc_players() < prf.players")
    fresh = _lift(src, "static int prc_fresh(")
    assert "!sg_have || !lb_start_game || !prc_reset_fn" in fresh and "prc_off(" in fresh
    change = _lift(src, "static unsigned prc_change(")
    assert change.index("if (how == 2) return prc_to_start(") < change.index("if (!prc_fresh(mode, players))") \
        < change.index("prc.round++;")
    assert "own_challenge[k].stock == i + 1" in _lift(src, "static int prc_own_of(")


def test_round7_no_city_select_at_the_scoop_in_practice():
    """Round 7 ("City Select should never be available in any mode at any time during Practice. The scoop should only
    offer power-ups and allies"): the battle rule's shot handler does not hear the scoop in a practice game, unless
    a battle runs."""
    src = _rt()
    assert "prc_scoop_shot(r);" in _lift(src, "static void on_battle_shots(")
    shot = _lift(src, "static void prc_scoop_shot(")
    assert "prc_scoop_strip(prc_on(), pm_stock_mode_running(PM_STOCK_BATTLE)" in shot


@needs_cc
def test_round7_the_scoop_strip_decides(tmp_path):
    strip = _lift(_rt(), "static int prc_scoop_strip(")
    code = "#include <stdio.h>\n" + strip + r"""
int main(void)
{
    printf("%d %d %d %d %d %d\n", prc_scoop_strip(1, 0, 0, 0x20, 0, 0x20), prc_scoop_strip(0, 0, 0, 0x20, 0, 0x20),
           prc_scoop_strip(1, 1, 0, 0x20, 0, 0x20), prc_scoop_strip(1, -1, 0, 0x20, 0, 0x20),
           prc_scoop_strip(1, 0, 0, 0x20, 0x300000, 0), prc_scoop_strip(1, 0, 0, 0, 0, 0x20));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "1 0 0 1 0 0"


def test_round7_practice_ball_save_row(project):
    """Round 7 (DoomWalrus666: "a service menu row called Practice Ball Save. There should be a variety of options for
    how many seconds to add, as well as the ability to set the starting value in PAD on the service menu tab")."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.webui.tabs import svcmenu as SV
    assert MSel.SAVE_SECONDS == tuple(range(0, 61, 5)) and MSel.SAVE_NAMES[0] == "Off"   # PAD-2068: 5 s steps
    assert len(MSel.SAVE_HELP) <= 63 and MSel.SAVE_DEFAULT == 1                 # Off by default
    assert MS.SETTINGS[MS.PRACTICE_SAVE][1:] == ("PRACTICE BALL SAVE", "Practice Ball Save", 16)
    assert "Off by default" in MSel.SAVE_WHERE
    assert SM.PSAVE_KEY == MSel.SAVE_KEY and SM.PSAVE_KEY in SM.TICK_KEYS and SM.PSAVE_KEY in SM.ENGINE_ORDER
    path, _side = project
    SM.save(path, {"on": [MSel.SAVE_KEY]})                                       # alone: not on the card
    assert not [w for w in SM.wanted(path) if w[0] == MSel.SAVE_KEY]
    SM.save(path, {"on": [MSel.KEY, MSel.SAVE_KEY], "values": {MSel.SAVE_KEY: 4}})
    got = [w for w in SM.wanted(path) if w[0] == MSel.SAVE_KEY]
    assert got and got[0][1] == 13 and got[0][3]["from_zero"] and got[0][3]["default"] == 4   # the owner's start: 15 s
    labels, start = SV._values_of(MSel.SAVE_KEY, SV._switched_off(MSel.SAVE_KEY, path))
    assert labels == list(MSel.SAVE_NAMES) and start == 1
    text = MSel.cfg_text(0x1000, save_row=0x2000, save_adj=17)
    assert "save_row 0x00002000\nsave_adj 17\n" in text
    assert "save_row" not in MSel.cfg_text(0x1000)


def test_round7_the_runtime_adds_the_seconds_at_launch():
    from pinball_decryptor.plugins.stern import mode_select as MSel
    src = _rt()
    secs = _lift(src, "static unsigned prc_save_secs(")
    assert "return secs > 120 ? 120 : secs;" in secs                           # PAD-2068: the row stores seconds
    assert MSel.SAVE_CEILING == 120
    tick = _lift(src, "static void prc_save_tick(")
    assert "psv.given = 1;" in tick and "pm_ball_save(total)" in tick and "adj_chain(psv.adj)" in tick
    assert "psv.given = 0;" in _lift(src, "static void prc_start_ball(")       # once a practice ball
    assert "prc_save_tick();" in _lift(src, "static void prc_tick(")
    assert 'str_starts(p, "save_row ")' in src and 'str_starts(p, "save_adj ")' in src


def test_pad2068_the_owner_picks_the_rows_top(project):
    """PAD-2068 (DoomWalrus666: "The author in PAD should be able to determine which value is the maximum available in
    the machine service menu"): the row steps by 5 s up to the owner's top, and stores the seconds (the machine shows
    them: it showed 0 to 7 for an index before)."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.webui.tabs import svcmenu as SV
    assert MSel.SAVE_MOST_DEFAULT == 60 and max(MSel.SAVE_MOSTS) == MSel.SAVE_CEILING == 120
    assert all(m % MSel.SAVE_STEP == 0 for m in MSel.SAVE_MOSTS)
    assert MS.STEPS[MS.PRACTICE_SAVE] == MSel.SAVE_STEP and MS.low_of({"from_zero": True}, 13) == 0
    assert MS.ceiling_of(MS.PRACTICE_SAVE, {"help_text": MSel.SAVE_HELP}) == len(MSel.save_seconds(120)) == 25
    assert MSel.save_seconds(30) == (0, 5, 10, 15, 20, 25, 30) and MSel.save_names(90)[-2:] == ("85", "90")
    assert MSel.save_seconds(77) == MSel.SAVE_SECONDS                          # not a top on offer: 60
    path, _side = project
    SM.save(path, {"on": [MSel.KEY, MSel.SAVE_KEY], "most": {MSel.SAVE_KEY: 120}})
    assert SM.most_of(path, MSel.SAVE_KEY) == 120
    got = [w for w in SM.wanted(path) if w[0] == MSel.SAVE_KEY]
    assert got[0][1] == 25 and got[0][2][-1] == "120" and got[0][3]["from_zero"]
    SM.save(path, {"on": [MSel.KEY, MSel.SAVE_KEY], "most": {MSel.SAVE_KEY: 30}, "values": {MSel.SAVE_KEY: 20}})
    got = [w for w in SM.wanted(path) if w[0] == MSel.SAVE_KEY]
    assert got[0][1] == 7 and got[0][3]["default"] == 7                          # a start above the top: the top
    labels, _start = SV._values_of(MSel.SAVE_KEY, SV._switched_off(MSel.SAVE_KEY, path))
    assert labels == ["Off", "5", "10", "15", "20", "25", "30"]
    SM.save(path, {"on": [MSel.KEY, MSel.SAVE_KEY], "most": {MSel.SAVE_KEY: 60}})
    assert SM.load(path)["most"] == {} and SM.most_of(path, MSel.SAVE_KEY) is None   # the default is not stored
    SM.save(path, {"most": {MSel.SAVE_KEY: 33, "handicap": 90, "x": True}})
    assert SM.load(path)["most"] == {}                                          # only a known row and top
    job = E._PracticeSaveMenu(lambda *a, **k: None, 90)
    assert job.count == 19 and job.names[-1] == "90" and job.wanted()[0] == MSel.SAVE_KEY


def test_pad2068_the_tab_sets_the_top(project, monkeypatch):
    """PAD-2068: the Service menu tab's row carries the tops on offer and the one picked; set_most keeps a known one."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.webui.tabs import svcmenu as SV
    path, _side = project
    SM.save(path, {"on": [MSel.KEY, MSel.SAVE_KEY]})
    tab = SV.ServiceMenuTab.__new__(SV.ServiceMenuTab)
    saved = []
    monkeypatch.setattr(tab, "_project", lambda: path, raising=False)
    monkeypatch.setattr(tab, "_save", lambda p, d, what: (saved.append(what), SM.save(p, d)), raising=False)
    assert tab.set_most(MSel.SAVE_KEY, 90) is True and SM.most_of(path, MSel.SAVE_KEY) == 90
    assert tab.set_most(MSel.SAVE_KEY, 33) is False and tab.set_most("handicap", 90) is False
    assert saved == ["most of Practice Ball Save"]
    row = next(r for r in tab._settings(path) if r["key"] == MSel.SAVE_KEY)
    assert row["mosts"] == list(MSel.SAVE_MOSTS) and row["most"] == 90 and len(row["values"]) == 19


@needs_cc
def test_round7_the_save_total(tmp_path):
    code = "#include <stdio.h>\n" + _lift(_rt(), "static unsigned prc_save_total(") + r"""
int main(void)
{
    printf("%u %u %u %u\n", prc_save_total(8, 15), prc_save_total(8, 0), prc_save_total(100, 60),
           prc_save_total(0, 5));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "23 0 120 5"


def test_pad2069_practice_auto_quit_row(project):
    """PAD-2069 (DoomWalrus666: "practice mode stops and resets to the start menu if the flippers have not been used for
    15 seconds", "Allow the author in pad to determine how many seconds"): PRACTICE AUTO QUIT beside Practice Mode,
    0 (off) to 120 s in steps of 5, 15 s where it starts unless the owner picks another start on the tab."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import menu_settings as MS
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.webui.tabs import svcmenu as SV
    assert (MSel.IDLE_STEP, MSel.IDLE_MAX, MSel.IDLE_VALUES) == (5, 120, 25) and MS.STEPS[MSel.IDLE_KEY] == 5
    assert MS.ceiling_of(MSel.IDLE_KEY, {"help_text": MSel.IDLE_HELP}) == MSel.IDLE_VALUES   # a row may offer all 25
    assert MS.ceiling_of(MSel.SAVE_KEY, {"help_text": MSel.SAVE_HELP}) == MSel.SAVE_CEILING // MSel.SAVE_STEP + 1
    assert len(MSel.IDLE_HELP) <= 63
    assert MS.SETTINGS[MS.PRACTICE_IDLE][1:] == ("PRACTICE AUTO QUIT", "Practice Auto Quit", 16)
    assert len(MS.SETTINGS[MS.PRACTICE_IDLE][1]) <= len(MS.SETTINGS[MS.PRACTICE_SAVE][1])
    assert SM.PIDLE_KEY == MSel.IDLE_KEY and SM.PIDLE_KEY in SM.TICK_KEYS
    assert SM.ENGINE_ORDER.index("practice_idle") == SM.ENGINE_ORDER.index("practice_save") + 1
    assert any("practice_idle" in keys for _n, keys, _s in SM.DEFAULT_FOLDERS)
    path, _side = project
    SM.save(path, {"on": [MSel.IDLE_KEY]})                                       # alone: not on the card
    assert not [w for w in SM.wanted(path) if w[0] == MSel.IDLE_KEY]
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY]})
    got = [w for w in SM.wanted(path) if w[0] == MSel.IDLE_KEY]
    assert got and got[0][1] == 25 and got[0][3]["from_zero"] and not got[0][2]
    labels, start = SV._values_of(MSel.IDLE_KEY, SV._switched_off(MSel.IDLE_KEY, path))
    assert labels[0] == "0" and labels[-1] == "120" and labels[start - 1] == "15"   # 15 s unless changed
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY], "values": {MSel.IDLE_KEY: 7}})  # the author's own: 30 s
    got = [w for w in SM.wanted(path) if w[0] == MSel.IDLE_KEY]
    assert labels[got[0][3]["default"] - 1] == "30"
    text = MSel.cfg_text(0x1000, idle_row=0x3000)
    assert "idle_row 0x00003000\n" in text and "idle_row" not in MSel.cfg_text(0x1000)
    rows = {k: (n, w) for k, n, w in SV.SETTINGS}
    assert rows["practice_idle"][0] == "Practice Auto Quit" and rows["practice_idle"][1] == MSel.IDLE_WHERE
    assert "15 seconds" in MSel.IDLE_WHERE and "Practice Mode" in MSel.IDLE_WHERE


def test_pad2069_round2_the_owner_picks_the_top(project, monkeypatch):
    """PAD-2069 round 2 (DoomWalrus666: "Can the author please define the maximum in PAD? The operator is offered the
    choice in service menu up to the maximum set in PAD"): PRACTICE AUTO QUIT's top is the owner's pick, 120 by default."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    from pinball_decryptor.plugins.stern import service_menu as SM
    from pinball_decryptor.webui.tabs import svcmenu as SV
    assert SM.PIDLE_KEY in SM.MOST_KEYS and SM.most_default(SM.PIDLE_KEY) == 120 == max(MSel.IDLE_MOSTS)
    assert [MSel.idle_values(m) for m in (10, 30, 120, 33, None)] == [3, 7, 25, 25, 25]
    path, _side = project
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY], "most": {MSel.IDLE_KEY: 30}})
    assert SM.most_of(path, MSel.IDLE_KEY) == 30
    got = [w for w in SM.wanted(path) if w[0] == MSel.IDLE_KEY][0]
    assert got[1] == 7 and got[3]["default"] == 4                              # 0 .. 30, starts at 15
    labels, _start = SV._values_of(MSel.IDLE_KEY, SV._switched_off(MSel.IDLE_KEY, path))
    assert labels[0] == "0" and labels[-1] == "30"
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY], "most": {MSel.IDLE_KEY: 10}})
    got = [w for w in SM.wanted(path) if w[0] == MSel.IDLE_KEY][0]
    assert got[1] == 3 and got[3]["default"] == 3                              # 15 is past the top: 10
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY], "most": {MSel.IDLE_KEY: 20}, "values": {MSel.IDLE_KEY: 9}})
    got = [w for w in SM.wanted(path) if w[0] == MSel.IDLE_KEY][0]
    assert got[1] == 5 and got[3]["default"] == 5                              # the start, 40 s, past the top: 20
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY], "most": {MSel.IDLE_KEY: 120}})
    assert SM.load(path)["most"] == {} and SM.most_of(path, MSel.IDLE_KEY) is None   # the default is not stored
    SM.save(path, {"on": [MSel.KEY, MSel.IDLE_KEY]})
    tab = SV.ServiceMenuTab.__new__(SV.ServiceMenuTab)
    saved = []
    monkeypatch.setattr(tab, "_project", lambda: path, raising=False)
    monkeypatch.setattr(tab, "_save", lambda p, d, what: (saved.append(what), SM.save(p, d)), raising=False)
    assert tab.set_most(MSel.IDLE_KEY, 45) is True and SM.most_of(path, MSel.IDLE_KEY) == 45
    assert tab.set_most(MSel.IDLE_KEY, 33) is False and saved == ["most of Practice Auto Quit"]
    row = next(r for r in tab._settings(path) if r["key"] == MSel.IDLE_KEY)
    assert row["mosts"] == list(MSel.IDLE_MOSTS) and row["most"] == 45 and len(row["values"]) == 10
    save_row = next(r for r in tab._settings(path) if r["key"] == MSel.SAVE_KEY)
    assert save_row["most"] == MSel.SAVE_MOST_DEFAULT                          # Ball Save's own default untouched
    assert "second box" in MSel.IDLE_WHERE and "120 by default" in MSel.IDLE_WHERE


def test_pad2069_the_write_carries_it():
    from pinball_decryptor.plugins.stern import engine as E
    src = inspect.getsource(E)
    assert "pidle_menu = (_PracticeIdleMenu(log, _SvM_f.most_of(assets_dir, _SvM_f.PIDLE_KEY))" in src
    assert src.count("save_menu=psave_menu, idle_menu=pidle_menu") == 2
    assert "idle_row = idle_menu.setting.live if idle_menu is not None and idle_menu.ok else None" in src


def test_pad2069_the_runtime_quits_a_practice_game_left_alone():
    src = _rt()
    tick = _lift(src, "static int prc_idle_tick(")
    assert "prc_sw(msel.left) || prc_sw(msel.right)" in tick and "!pm_in_game()" in tick
    assert "prc.state == PRC_ENDED" in tick
    assert "mk(id + 50u, prc_reset_proc, 0)" in tick and 'prc_off("PRACTICE AUTO QUIT' in tick
    assert tick.index("prc.reset_at = now | 1;") < tick.index("prc_off(")       # nothing of ours after the reset
    assert "if (prc_idle_tick()) return;" in _lift(src, "static void prc_tick(")
    assert "pidle.press = pm_ms() | 1;" in _lift(src, "static void prc_start_ball(")
    assert "pidle.press = pm_ms() | 1;" in _lift(src, "static void prc_begin(")
    edge = _lift(src, "static void msel_edge(unsigned id, unsigned level, unsigned flags, unsigned polarity)\n{")
    assert edge.index("pidle.press = pm_ms() | 1;") < edge.index("if (!mpk.open")  # every press, pick open or not
    menu = _lift(src, "static int prc_menu(")
    assert "prc_idle_due(pm_ms(), idle, prc_idle_secs())" in menu and "if (l || rr || a) idle = pm_ms() | 1;" in menu
    assert 'str_starts(p, "idle_row ")' in src
    secs = _lift(src, "static unsigned prc_idle_secs(")
    assert "PRC_IDLE_MAX_S" in secs and "#define PRC_IDLE_MAX_S 120u" in src


@needs_cc
def test_pad2069_the_idle_clock(tmp_path):
    code = "#include <stdio.h>\n" + _lift(_rt(), "static int prc_idle_due(") + r"""
int main(void)
{
    printf("%d %d %d %d %d %d\n", prc_idle_due(20001, 5001, 15), prc_idle_due(20000, 5001, 15),
           prc_idle_due(99999, 5001, 0), prc_idle_due(99999, 0, 15), prc_idle_due(5000, 5001, 15),
           prc_idle_due(4294967295ul, 4294962001ul, 5));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "1 0 0 0 0 1"


def test_round8_a_cover_hides_the_attract_between_the_pick_and_the_new_game():
    """DoomWalrus666: after NEW MODE "the main menu attract mode is shown briefly before the new mode is started"."""
    src = _rt()
    change = _lift(src, "static unsigned prc_change(")
    assert change.index("if (how < 2) prc_cover(mode);") < change.index("prc_screen(0);")   # PAD-2193: 3 as 2
    assert 'if (!prc_fresh(mode, players)) prc_cover_down("the round plays on in this game");' in change
    screen = _lift(src, "static void prc_screen(")
    assert "if (!prc_cover_at) pm_gfx_clear();" in screen           # the cover stays when the menu goes down
    cover = _lift(src, "static void prc_cover(")
    assert "pm_gfx_box(0, 0, 1360.0f, 768.0f, 0x000000u, 1.0f, 0);" in cover   # opaque: nothing of attract shows
    begin = _lift(src, "static void prc_begin(")
    assert begin.index("prc_cover_hold();") < begin.index("prc.on = 1;")      # round 9: held, not dropped, at ball 1
    assert "prc_cover_down(" not in begin
    assert "prc_cover_tick();" in _lift(src, "static void prc_tick(")
    assert "#define PRC_COVER_MS 12000u" in src


def test_round9_the_cover_stays_until_the_games_own_clip_is_on_the_glass():
    """DoomWalrus666 on v1.794.3 (video): as the PRACTICE cover went, the attract's Insider Connected slide showed for a
    moment before the battle's intro - the cover went at ball 1, before the game had asked for its start film."""
    src = _rt()
    asked = _lift(src, "static void sf_asked(")
    assert asked.index("prc_cover_clip(name);") < asked.index("if (!sf_armed")      # every clip of the game's
    hold = _lift(src, "static void prc_cover_hold(")
    assert "prc_cover_ball = pm_ms() | 1ul;" in hold and "pm_gfx_clear" not in hold
    clip = _lift(src, "static void prc_cover_clip(")
    assert "if (!prc_cover_at || !prc_cover_ball || prc_cover_clip_at) return;" in clip   # only after ball 1, first one
    tick = _lift(src, "static void prc_cover_tick(")
    assert "prc_cover_due(pm_ms(), prc_cover_ball, prc_cover_clip_at)" in tick
    down = _lift(src, "static void prc_cover_down(")
    assert "prc_cover_at = prc_cover_ball = prc_cover_clip_at = 0;" in down


@needs_cc
def test_round9_cover_due_waits_for_the_clip_and_its_first_frames(tmp_path):
    code = ("#include <stdio.h>\n#define PRC_COVER_CLIP_MS 500u\n#define PRC_COVER_BALL_MS 3000u\n"
            + _lift(_rt(), "static int prc_cover_due(") + r"""
int main(void)
{
    printf("%d %d %d %d %d %d\n",
           prc_cover_due(5000, 0, 0),          /* no ball 1 yet: stays */
           prc_cover_due(5100, 5001, 0),       /* ball 1, no clip yet: stays */
           prc_cover_due(5534, 5001, 5035),    /* clip asked 499 ms ago: stays */
           prc_cover_due(5535, 5001, 5035),    /* 500 ms after the clip: down */
           prc_cover_due(8000, 5001, 0),       /* 2999 ms, no clip: stays */
           prc_cover_due(8001, 5001, 0));      /* 3000 ms, no clip: down anyway */
    return 0;
}
""")
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "0 0 0 1 0 2"


@needs_cc
def test_round8_the_cover_lapses_after_12_s_and_never_at_once(tmp_path):
    code = "#include <stdio.h>\n#define PRC_COVER_MS 12000u\n" + _lift(_rt(), "static int prc_cover_lapsed(") + r"""
int main(void)
{
    printf("%d %d %d %d\n", prc_cover_lapsed(5000, 5001), prc_cover_lapsed(17000, 5001),
           prc_cover_lapsed(17001, 5001), prc_cover_lapsed(99999, 0));
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    subprocess.run([CC, "-Wall", "-Werror", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "0 0 1 0"


def test_round8_a_battle_whose_time_is_up_ends_the_practice_ball():
    """DoomWalrus666: "When a mode timer reaches zero, the mode is over" - a practice battle whose timer read more
    than 0 this ball and reads 0 now ends the ball there (flippers off, then the menu), not ~5 s later when the game
    has stopped the battle and the rule's quiet wait has run."""
    src = _rt()
    tick = _lift(src, "static void prc_tick(")
    i = tick.index("r = prc_battle_left(prc.mode);")
    j = tick.index("r = prc_running(prc.mode);", i)
    body = tick[i:j]
    assert "if (r > 0) prc.tleft = r;" in body and "!r && prc.tleft > 0 && pm_in_game()" in body
    assert "prc_end_ball();" in body and "return;" in body
    assert tick.index("if (stock_ball_ends != prc.ends)") < i       # a drain first is still the game's own end
    assert "prc.tleft = -1;" in _lift(src, "static void prc_start_ball(")  # a timer seen above 0 counts for this ball only
    left = _lift(src, "static int prc_battle_left(")
    for need in ('"battle_timer_at"', '"battle_timer_left_at"', '"battle_timer_full_at"', "prc_battle_slot(i) < 0",
                 "roster_battle_obj(msel_mode[i].n)", "prc_readable(t + (unsigned)left_at, 4)",
                 "if (!full || full > 600u || left > full) return -1;"):
        assert need in left, need
    slot = _lift(src, "static int prc_battle_slot(")
    assert 'str_eq(msel_mode[i].route, "rule")' in slot and "battle_own_stop_slots" in slot
    assert "prc_battle_stopped" not in src
    # the practice titles (the latest builds, whose start menus carry the modes); Pro 1.15 has no start-menu frame
    for port in ("godzilla_le-1.16.port", "godzilla_pro-1.16.port"):
        text = _port(port)
        for line in ("value battle_timer_at        0x5c", "value battle_timer_left_at   0x2c",
                     "value battle_timer_full_at   0x30", "value roster_slots", "data rule_battle",
                     "value battle_own_stop_slots", "site stock_rule_get"):
            assert line in text, (port, line)


def test_round8_pro_115_carries_no_practice_menu_so_no_timer_values():
    from pinball_decryptor.plugins.stern import mode_select as MSel
    text = _port("godzilla_pro-1.15.port")       # PAD-2844: its menu takes the modes' own challenges, not the game's modes
    assert not MSel.menu_fits(text) and "battle_timer_at" not in text


def test_pad2168_a_refused_runtime_install_says_do_not_use_the_card(monkeypatch):
    """PAD-2168 (DoomWalrus666 on v1.809.1): the installer refused battleidle.cfg, the Write said only "this card
    carries no modes, ...", and the card went in the machine with the game program's menu rows ("Setting 1") and
    co-op screens but no runtime to run them. The failure now says plainly not to use the card."""
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_write as MW

    def refuse(*a, **k):
        raise RuntimeError("[mode] refused: battleidle.cfg is not a file the mode runtime reads")
    monkeypatch.setattr(MW, "install_p2", refuse)
    lines = []
    rec, ok = E._install_modes("card.raw", {"names": ["m"], "coop": 1, "payload": {}, "p2_epoch": 0}, 1, 1,
                               lambda msg, level="info": lines.append((level, msg)))
    assert (rec, ok) == (None, False)
    errs = [m for lvl, m in lines if lvl == "error"]
    assert "this card carries no modes and co-op play" in errs[0] and "battleidle.cfg" in errs[0]
    assert errs[1] == ("Modes: the game's own changes that need it are already on the card, so its menus and "
                       "screens will look wrong. Do not use this card: fix the issue above and Write again.")


def test_pad2193_the_practice_menu_gives_way_to_the_coin_door():
    """PAD-2193 (DoomWalrus666: on the practice menu the open coin door brought no service menu, and after START MENU
    the coin door at the start menu froze the machine): the open door takes START MENU, a Service Select ends the
    game as its own (no reset of ours under the service menu), and PRACTICE AUTO QUIT waits for both."""
    from pinball_decryptor.plugins.stern import cabinet_buttons as CB
    assert CB.INPUT_BUTTONS[-1] == "door" and "COIN DOOR INTERLOCK" in CB.DOOR_NAMES
    assert CB.input_lines({"left": 60, "right": 59, "service": 25, "door": 33})[-2:] == [
        "input service 25", "input door 33"]
    src = _rt()
    assert 'if (str_eq(nm, "door")) { door_id = id; return 1; }' in src
    door = _lift(src, "static int prc_door_open(")
    assert "prc_door_shut_seen = 1;" in door and "return prc_door_shut_seen;" in door   # open only after seen shut
    menu = _lift(src, "static int prc_menu(")
    assert "if (pm_service_presses() != svc0) {" in menu and "at = 3;" in menu
    assert 'how = "for the open coin door"; at = 2;' in menu and "PRC_DOOR_MS" in menu
    assert "return at == 0 ? 0 : at;" in menu
    change = _lift(src, "static unsigned prc_change(")
    assert "if (how < 2) prc_cover(mode);" in change
    three = change[change.index("if (how == 3) {"):]
    assert three.index("chg_balls_set(ball);") < three.index("return coop_change_game(r0, r1, r2, r3);")
    assert "prc_off(" not in three[:three.index("return")]          # the balls-per-game answer holds till the end
    assert "prc_to_start" not in three[:three.index("}")]
    assert "if (how >= 2) {" in _lift(src, "static void prc_ball_end(")
    tick = _lift(src, "static int prc_idle_tick(")
    assert "pm_service_presses() != pidle.svc" in tick and "|| prc_door_open()) {" in tick
    assert "pidle.svc = pm_service_presses();" in _lift(src, "static void prc_begin(")
