"""PR #101 review (PAD-2253): what was put right on top of the start menu PAD draws - the ways out of a menu level, what a
game cut short leaves behind, a layout file's round trip, the Write that carries a countdown alone, and the map's undo."""
import json
import os
import re
import subprocess

from tests.practice_sample import SAMPLE
import pytest

from pinball_decryptor.plugins.stern import engine, flipper_techniques as FT, practice_menu as PM, start_menu as SM
from pinball_decryptor.webui.tabs import attractmenu
from tests.test_pad1715_menu_folders import CC, ROOT, _lift, _rt, needs_cc

STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")


def _js(name):
    with open(os.path.join(STATIC, "js", "tabs", name), encoding="utf-8") as f:
        return f.read()


def _run(tmp_path, code):
    c, exe = tmp_path / "t.c", tmp_path / "t"
    c.write_text(code, encoding="utf-8")
    subprocess.run([CC, "-std=gnu11", "-w", "-fsanitize=undefined,address", "-o", str(exe), str(c)], check=True)
    return subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.split("\n")


# ---- the runtime ----

BACK_STUBS = """#include <stdio.h>
enum { FHOLD_FLIPPERS = 0, FHOLD_ACTION = 91, FHOLD_NONE = 92 };
static int msel_takeover, backs, act, fhold_side, frame_on, frame_m_g, frame_released, frame_sub;
static char frame_path[64];
static unsigned flist_l, flist_r, frame_ours_g;
static struct { int open; } fver;                          /* PAD-2078 round 20: the version step */
static int frame_backs(void) { return backs; }
static unsigned frame_act_id(void) { return act; }
static int sty_menu_up(void) { return 0; }
"""


@needs_cc
def test_a_level_with_no_way_back_lets_the_cursor_out(tmp_path):
    """A card with no modeselect.cfg names neither the flippers' hold nor Action: a level going round there would keep
    the cursor for good, so past either end the press is the start menu's again."""
    src = _rt()
    code = BACK_STUBS + "\n".join(_lift(src, s) for s in (
        "static int challenge_frame_step(", "static int frame_can_back(", "static int challenge_frame_keeps(")) + r"""
static void at(const char *what, int sub)
{
    frame_sub = sub;
    printf("%s %d %d\n", what, challenge_frame_keeps(3, 1, 0) != 0, challenge_frame_keeps(3, 0, 1) != 0);
}
int main(void)
{
    frame_on = 1; frame_ours_g = 3; frame_m_g = 3;
    at("first", 0); at("middle", 1); at("last", 2);
    flist_l = 5; flist_r = 6; at("held", 2);
    fhold_side = FHOLD_NONE; at("no hold", 2);
    fhold_side = FHOLD_ACTION; at("action unknown", 2);
    act = 9; at("action", 2);
    fhold_side = FHOLD_NONE; backs = 1; at("back step", 2);
    flist_l = flist_r = act = backs = 0; msel_takeover = 1; at("whole menu", 2);
    frame_path[0] = 'A'; at("in a folder", 2);
    frame_path[0] = 0; msel_takeover = 0; at("out again", 2);
    fver.open = 1; at("version step", 2);                  /* the flippers walk the versions: both are the step's */
    return 0;
}
"""
    assert _run(tmp_path, code)[:-1] == [
        "first 0 1", "middle 1 1", "last 1 0", "held 1 1", "no hold 1 0", "action unknown 1 0", "action 1 1",
        "back step 1 1", "whole menu 1 1", "in a folder 1 1",
        "out again 1 0", "version step 1 1"]


@needs_cc
def test_a_phrase_line_with_too_much_on_it_stays_in_its_place(tmp_path):
    src = _rt()
    code = """#include <stdio.h>
#define PHRASES_N 4
static struct { char key[64]; char p[3][40]; unsigned short ms[3]; } phrases[PHRASES_N];
static int phrases_n;
""" + _lift(src, "static void str_copy(") + "\n" + _lift(src, "static void phrase_line(") + r"""
int main(void)
{
    phrase_line("A/B|3000|TWO|4000|THREE|5000|FOUR|6000|FIVE|7000");
    printf("%d %s %s %d %d %d [%s]\n", phrases_n, phrases[0].p[1], phrases[0].p[2], phrases[0].ms[0], phrases[0].ms[1],
           phrases[0].ms[2], phrases[1].key);
    return 0;
}
"""
    assert _run(tmp_path, code)[0] == "1 TWO THREE 3000 4000 5000 []"


@needs_cc
def test_a_practice_cut_short_owes_the_next_game_nothing(tmp_path):
    """The timed ball's end waits for the game's player change to go to the start menu. A slam tilt or a reset before it
    must not send the next game's first ball there; with more than one player the reset would take the others' turns."""
    src = _rt()
    tick = _lift(src, "static void ftq_tick(")
    i = tick.index("    if (ftq.ending) {")
    head = "static void ftq_tick(void)\n{\n    unsigned long now = pm_ms();\n    if (!ftq.on) return;\n" \
        + tick[i:tick.index("    }\n", i) + 6] + "}\n"
    assert "return;" in head and "ftq_off(" in head
    code = """#include <stdio.h>
static struct { int on, kind, ending, time_up; unsigned overs; unsigned long held_since; } ftq;
static int ftq_live, prc_held, player, players = 1, started;
static unsigned overs;
static unsigned long now_ms = 1000;
static void *coop_change_game = &ftq;
#define say(...) ((void)0)
static unsigned long pm_ms(void) { return now_ms; }
static int pm_player(void) { return player; }
static unsigned prc_overs(void) { return overs; }
static unsigned prc_players(void) { return players; }
static void ftq_things(int on) { (void)on; }
static void ftq_to_start(const char *w) { (void)w; started++; }
""" + _lift(src, "static void ftq_off(") + "\n" + _lift(src, "static void ftq_ball_end(") + "\n" + head + r"""
static void begin(void) { ftq.on = 1; ftq.ending = 0; ftq.held_since = 0; ftq.overs = overs; prc_held = 0; player = 1; }
static void show(const char *w) { printf("%s on %d ending %d held %d\n", w, ftq.on, ftq.ending, prc_held); }
int main(void)
{
    int k;
    begin(); ftq_ball_end(); show("end");
    for (k = 0; k < 40; k++) { now_ms += 1000; ftq_tick(); }
    show("long bonus");
    overs++; ftq_tick(); show("game over");
    begin(); ftq_ball_end(); player = 0; ftq_tick(); now_ms += 2000; ftq_tick(); show("a moment");
    now_ms += 2000; ftq_tick(); show("reset");
    begin(); players = 2; ftq_ball_end(); show("two players");
    printf("%d\n", started);
    return 0;
}
"""
    assert _run(tmp_path, code)[:-1] == [
        "end on 1 ending 1 held 1", "long bonus on 1 ending 1 held 1", "game over on 0 ending 0 held 0",
        "a moment on 1 ending 1 held 1", "reset on 0 ending 0 held 0", "two players on 0 ending 0 held 0", "0"]


@needs_cc
def test_a_challenge_flag_left_by_the_menu_is_cleared(tmp_path):
    src = _rt()
    code = """#include <stdio.h>
static unsigned long frame_ms, now_ms; static long frame_game_flag_set; static int frame_pick, own_pending = -1, unpicked;
static struct { char name[4]; } own_challenge[1]; static struct { unsigned long ms; } fcoop;
static int ver_resets, frame_on, frame_folder, frame_shows_folder, frame_shows_hold, frame_shows_coop, frame_help_now, frame_shows_back;
static int fpick, fpick_seek, fpick_want, fpick_shown;
static char frame_path[4];
#define say(...) ((void)0)
static unsigned long pm_ms(void) { return now_ms; }
static void frame_game_unpick(unsigned l) { (void)l; unpicked++; frame_game_flag_set = 0; }
static void frame_ver_reset(const char *w) { (void)w; ver_resets++; }   /* PAD-2078 round 20: the version step */
""" + _lift(src, "static void challenge_frame_stale(") + r"""
int main(void)
{
    frame_game_flag_set = 77; challenge_frame_stale(); printf("%d\n", unpicked);
    frame_ms = 1; now_ms = 2000; challenge_frame_stale(); printf("%d\n", unpicked);
    now_ms = 9000; frame_pick = 1; challenge_frame_stale(); challenge_frame_stale(); printf("%d %d\n", unpicked, ver_resets);
    return 0;
}
"""
    assert _run(tmp_path, code)[:-1] == ["0", "0", "1 1"]


# ---- the layout file ----

def _project(tmp_path, name, sidecar):
    p = tmp_path / name
    p.mkdir()
    (p / ".staged_changes.json").write_text(json.dumps(sidecar), encoding="utf-8")
    return str(p)


def _tab(project, path):
    class Window:
        def ask_save(self, *a, **k):
            return path

        ask_open = ask_save

    class Tab(attractmenu.AttractMenuTab):
        def __init__(self):
            self.window, self.said = Window(), []

        def _project(self):
            return project

        def publish(self):
            pass

        def toast(self, text, level="info"):
            self.said.append((level, text))
    return Tab()


def _raw(project):
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        return json.load(f)


OWN = {"name": "STANDARD", "kind": "coop", "game": "own"}


def test_a_saved_menu_loads_as_it_was(tmp_path):
    """The game's own entries keep their places: they were put round the loaded menu a second time."""
    path = str(tmp_path / "menu.json")
    p = _project(tmp_path, "a", {})
    tree, _unused = PM.takeover_tree(p, {"tree": SAMPLE})
    tree = tree[1:] + tree[:1]                           # moved: the first entry now last
    PM.save(p, tree, [], from_map=True)
    PM.save_options(p, hold_ms=1500)
    SM.save(p, 25)
    assert _tab(p, path).save_layout() is True
    saved = json.load(open(path, encoding="utf-8"))
    q = _project(tmp_path, "b", {})
    assert _tab(q, path).load_layout() is True
    assert PM.load(q) == PM.load(p) and PM.load_unused(q) == PM.load_unused(p)
    assert PM.options(q)["hold_ms"] == PM.options(p)["hold_ms"] == 1500 and SM.load(q)["count"] == 25
    # one saved before the mark was written, with the game's entries in it, is the whole menu too
    saved.pop("v")
    saved["tree"].append(dict(OWN))
    assert PM.has_own_entries(saved["tree"]) and not PM.has_own_entries(SAMPLE)


def test_a_file_of_pads_folders_alone_gets_the_games_entries(tmp_path):
    path = str(tmp_path / "menu.json")
    kind = attractmenu.AttractMenuTab.LAYOUT_FILE_KIND
    json.dump({"kind": kind, "version": 1, "tree": SAMPLE, "options": {}}, open(path, "w", encoding="utf-8"))
    p = _project(tmp_path, "a", {})
    assert _tab(p, path).load_layout() is True
    assert PM.load(p) == PM.takeover_tree(p, {"tree": SAMPLE})[0]


@pytest.mark.parametrize("bad", [{"countdown": 5000}, {"tree": 7}, {"kind": "something else"}])
def test_a_damaged_file_changes_nothing(tmp_path, bad):
    path = str(tmp_path / "menu.json")
    st = {"kind": attractmenu.AttractMenuTab.LAYOUT_FILE_KIND, "v": PM.LAYOUT_V, "tree": SAMPLE, "options": {"hold_ms": 1500}}
    json.dump(dict(st, **bad), open(path, "w", encoding="utf-8"))
    p = _project(tmp_path, "a", {})
    before = _raw(p)
    tab = _tab(p, path)
    assert tab.load_layout() is False and tab.said[-1][0] == "error"
    assert _raw(p) == before


def test_a_files_unknown_options_are_left_out(tmp_path):
    path = str(tmp_path / "menu.json")
    json.dump({"kind": attractmenu.AttractMenuTab.LAYOUT_FILE_KIND, "v": PM.LAYOUT_V, "tree": SAMPLE,
               "options": {"nonsense": 1, "hold_ms": 1500}, "countdown": True}, open(path, "w", encoding="utf-8"))
    p = _project(tmp_path, "a", {})
    assert _tab(p, path).load_layout() is True
    assert "nonsense" not in json.dumps(_raw(p)) and PM.options(p)["hold_ms"] == 1500 and SM.load(p)["count"] is None


# ---- the Write, the clip ----

def test_a_countdown_alone_is_written(tmp_path):
    p = _project(tmp_path, "a", {})
    assert not engine._start_menu_due(p)
    SM.save(p, 25)
    assert engine._start_menu_due(p)
    cfg = engine._start_menu_cfg(p, [], str(tmp_path / "work"), only=False)
    assert "25" in open(cfg, encoding="utf-8").read()
    SM.save(p, None)
    SM.save_menus(p, False)                              # the game's own menu, nothing else asked for: nothing to write
    assert not engine._start_menu_due(p)


def test_the_clip_in_use_can_be_picked_again(tmp_path):
    from PIL import Image
    p = _project(tmp_path, "a", {})
    src = tmp_path / "one.gif"
    Image.new("RGB", (80, 60)).save(src)
    FT.bring_clip(p, str(src))
    held = FT.clip_path(p)
    data = open(held, "rb").read()
    FT.bring_clip(p, held)
    assert open(FT.clip_path(p), "rb").read() == data and os.listdir(os.path.dirname(held)) == ["clip.gif"]
    with pytest.raises(Exception):
        FT.bring_clip(p, str(tmp_path / "gone.gif"))     # a clip that cannot be read leaves the one there
    assert open(FT.clip_path(p), "rb").read() == data


# ---- the page ----

def test_undo_knows_every_menu_option():
    js = _js("practice_map.js")
    keys = re.findall(r'"([a-z_]+)"', re.search(r"const OPT_KEYS = \[(.*?)\];", js, re.S).group(1))
    assert sorted(keys) == sorted(PM.OPTION_KEYS)


def test_a_setting_is_an_undo_step_and_a_new_project_a_new_map():
    js = _js("practice_map.js")
    assert "rememberSetting(k); return call(\"attractmenu.set_practice_options\"" in js
    assert 'call("attractmenu.load_layout").then((ok) => ok && keep(was))' in js      # a cancelled pick is no step
    assert "key=${a.project}" in _js("attractmenu.js")
    assert "if (mapRemember === mine.current) mapRemember = null" in js     # the old map must not clear the new one's


def test_the_jump_to_play_options_finds_its_card():
    js, po = _js("practice_map.js"), _js("playopts.js") + _js("battle_page.js")
    for sel in re.findall(r'sel: "\.goto-([a-z-]+)"', js):
        assert 'goto="%s"' % sel in po or "goto-%s\"" % sel in po, sel
