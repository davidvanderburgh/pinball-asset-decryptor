"""The PRACTICE folders on the start menu (Simon, 2026-12-13): the project's layout and the modeselect.cfg lines the
Write makes of it (plugins/stern/practice_menu.py, engine._mode_select_cfg)."""

import json
import os
import shutil
import subprocess

from tests.practice_sample import SAMPLE
import pytest

from pinball_decryptor.plugins.stern import practice_menu as PMn

CFG = ("row\t0x007a0000\nleft 60\nright 59\naction 34\ngfx practice.padgfx\n"
       "mode\tbattle 1\tBATTLE VS EBIRAH\nmode\tbattle 2\tBATTLE VS GIGAN\n"
       "ftq_gfx flipper.padgfx\nftq_name POST PASS\nftq_time 10\nftq_time 5\nftq_time 1\n")


def test_simons_layout_is_the_lines_proven_in_the_emulator():
    got = PMn.arrange(CFG, PMn.clean(SAMPLE), 36).splitlines()
    head = ["row\t0x007a0000", "left 60", "right 59", "action 34", "gfx practice.padgfx", "ftq_gfx flipper.padgfx",
            "ftq_name POST PASS"]
    tree = ["start 36", "takeover", "fstyle |step",       # Simon (2026-12-17): PAD draws the whole start menu
            "action_entry pick",                          # Simon (2026-12-24): only Start starts a game
            "hold BASIC TRAINING|TARGET PRACTICE", "hold BASIC TRAINING|SCOOPS AND LOOPS",
            "ftq_folder FLIPPER TRAINING/FLIPPER SKILLS 1", "ftq_time 10", "ftq_time 5", "ftq_time 1",
            "hold FLIPPER TRAINING|FLIPPER SKILLS 2", "hold FLIPPER TRAINING|FLIPPER SKILLS 3",
            "hold FUNCTION TRAINING|BATTLE SELECT", "hold FUNCTION TRAINING|MULTIBALL 1",
            "hold FUNCTION TRAINING|MULTIBALL 2",
            "modes_folder GAME MODES", "mode\tbattle 1\tBATTLE VS EBIRAH", "mode\tbattle 2\tBATTLE VS GIGAN"]
    assert got == head + tree


def test_flipper_techniques_off_leaves_its_folder_out():
    cfg = "\n".join(ln for ln in CFG.splitlines() if not ln.startswith("ftq_")) + "\n"
    got = PMn.arrange(cfg, PMn.clean(SAMPLE), 36)
    assert "ftq_folder" not in got and "ftq_time" not in got
    assert "hold FLIPPER TRAINING|FLIPPER SKILLS 2" in got


def test_what_the_tree_has_no_place_for_keeps_the_runtimes_own_folders():
    tree = PMn.clean([{"name": "Basics", "kind": "folder", "items": [{"name": "Target", "kind": "hold"}]}])
    got = PMn.arrange(CFG, tree).splitlines()
    assert "hold BASICS|TARGET" in got
    assert not any(ln.startswith("start ") for ln in got)
    # Simon (2026-12-20: "no folder is special"): what the map has no place for goes in folders of the card's old names,
    # each mode and length under its folder line
    assert got[-7:] == ["modes_folder GAME MODES", "mode\tbattle 1\tBATTLE VS EBIRAH", "mode\tbattle 2\tBATTLE VS GIGAN",
                        "ftq_folder FLIPPER TECHNIQUES", "ftq_time 10", "ftq_time 5", "ftq_time 1"]


def test_names_fit_the_screen_and_the_runtime():
    assert PMn.name_of(" scoops  and/loops|x ") == "SCOOPS AND LOOPS X"
    assert len(PMn.name_of("x" * 80)) == PMn.NAME_MAX
    said = []
    deep = [{"name": "A" * 30, "kind": "folder", "items": [{"name": "B" * 30, "kind": "folder", "items": [
        {"name": "C" * 30, "kind": "folder", "items": [{"name": "D", "kind": "hold"}]}]}]}]
    got = PMn.arrange(CFG, PMn.clean(deep), log=lambda t, lvl: said.append(t))
    assert "hold " not in got
    assert said and "too deep" in said[0]
    # Simon (2026-12-17): the top of the menu is a level of PAD's own - an entry may stand there
    loose = PMn.arrange(CFG, PMn.clean([{"name": "Lonely", "kind": "hold"}]), log=lambda t, lvl: said.append(t))
    assert "hold |LONELY" in loose.splitlines()


def test_the_runtime_keeps_room_for_the_paths_and_names():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk",
                            "pad_mode_runtime.c"), encoding="utf-8", errors="replace").read()
    assert "#define FRAME_PATH_MAX 64" in src and PMn.PATH_MAX == 63
    assert "char name[40]; int launch; char folder[64];" in src and PMn.NAME_MAX < 40
    assert "#define N_OWN_CHALLENGE 96" in src and PMn.ENTRIES_MAX == 96
    for word in ('"start "', '"modes_folder "', '"hold "', '"ftq_folder "'):
        assert word in src


def test_the_layout_is_kept_in_the_project(tmp_path, monkeypatch):
    project = str(tmp_path)
    assert [n["name"] for n in PMn.load(project)] == ["STANDARD"]       # Simon (2026-12-22): nothing on, nothing more
    monkeypatch.setattr(PMn, "_practice_on", lambda p: True)
    monkeypatch.setattr(PMn, "_game_modes_safe", lambda p: ["BATTLE VS EBIRAH"])
    # Simon (2026-12-17): the whole start menu - the game's own STANDARD an entry of it, PAD's folders after it
    std = PMn.game_entries(project)["STANDARD"]
    # Simon (2026-12-17): named STANDARD, the game's line under it its help
    assert (std["kind"], std["game"], std["name"], std["help"]) == ("coop", "own", "STANDARD", "NORMAL PLAY")
    # Simon (2026-12-17: "remove "menu" as a choice full stop"): every folder has a style of its own
    def made(tree, style="step"):                       # Simon (2026-12-20): PAD's old filled folders as ordinary ones
        return PMn._styled(PMn.expand(project, PMn.clean(tree), [])[0], style)
    assert PMn.load(project) == made([std] + PMn.PLAIN[:1])             # (Flipper Techniques is off)
    assert [n["kind"] for n in PMn.load(project)] == ["coop", "folder"]   # an ordinary folder now
    PMn.save(project, SAMPLE)
    assert PMn.load(project) == made([std] + SAMPLE)
    raw = json.load(open(os.path.join(project, ".staged_changes.json"), encoding="utf-8"))
    assert raw[PMn.STAGED_KEY]["v"] == PMn.LAYOUT_V
    assert [n["name"] for n in raw[PMn.STAGED_KEY]["tree"]][:2] == ["STANDARD", "BASIC TRAINING"]
    PMn.save(project, None)
    assert PMn.load(project) == made([std] + PMn.PLAIN[:1])


def test_the_engine_lays_the_cfg_out_by_the_project():
    src = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "plugins", "stern", "engine.py"),
               encoding="utf-8").read()
    body = src[src.index("def _mode_select_cfg("):src.index("def _game_history_cfg(")]
    assert "cfg = _PMn.arrange(cfg, tree, start, menu.log, opts, unused=_PMn.load_unused(project),\n" in body
    assert "own_words=_PMn.own_words_now(project)," in body and "opts = _PMn.options(project)" in body
    assert "comp_flag=_PMn.comp_flag_of(game_elf))" in body           # Simon (2026-12-17): COMPETITION's flag
    assert body.index("cfg += ftq") < body.index("_PMn.arrange") < body.index("f.write(cfg)")


def test_the_page_is_told_what_the_write_would_leave_off():
    deep = PMn.clean([{"name": "A" * 30, "kind": "folder", "items": [{"name": "B" * 30, "kind": "folder", "items": [
        {"name": "C" * 10, "kind": "hold"}, {"name": "D" * 10, "kind": "folder", "items": [{"name": "E", "kind": "hold"}]}]}]},
        {"name": "Lonely", "kind": "hold"}])
    why = PMn.problems(deep)
    # Simon (2026-12-20): an entry needs room for its folder's path only (its name is kept beside it), a folder for its own
    assert "A" * 30 + "/" + "B" * 30 + "/" + "C" * 10 not in why
    assert any("Too deep" in w for k, w in why.items() if k.endswith("D" * 10))
    assert "LONELY" not in why                          # Simon (2026-12-17): an entry may stand at the top
    assert PMn.problems(PMn.clean(SAMPLE)) == {}


def test_the_start_menu_drawing_is_spike2s_until_pad_reads_a_machines_own():
    scr = PMn.screen("")
    assert scr["source"] == "pad" and scr["group"] == "PRACTICE"
    # Simon (2026-12-17): PAD draws the whole start menu - the game's own entries are the map's, not drawn beside it
    assert scr["takeover"] and scr["own"] == [] and scr["own_branches"] == {}
    assert (scr["change"], scr["open"], scr["pick"], scr["hold"]) == (
        "USE FLIPPERS TO CHANGE", "ACTION TO OPEN", "START TO SELECT", "NOT SET UP YET")
    assert PMn.game_modes("") == []


def test_the_page_saves_the_maps_layout(tmp_path, monkeypatch):
    from pinball_decryptor.webui.tabs import playopts as PO
    tab = PO.PlayOptionsTab.__new__(PO.PlayOptionsTab)
    monkeypatch.setattr(tab, "_project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(tab, "publish", lambda: None, raising=False)
    tree = [{"name": "drills", "kind": "folder", "items": [{"name": "ramp shots", "kind": "hold"}]},
            {"name": "GAME MODES", "kind": "modes"}]
    assert tab.set_practice_tree(tree)
    assert PMn.load(str(tmp_path))[0] == {"name": "DRILLS", "kind": "folder", "style": "step",
                                          "items": [{"name": "RAMP SHOTS", "kind": "hold", "items": []}]}
    tab.set_practice_layout(False)
    assert PMn.load(str(tmp_path)) == PMn.takeover_tree(str(tmp_path), {})[0]   # the plain menu


def test_the_map_steps_the_screen_as_the_runtime_does():
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    # Simon (2026-12-14): every level goes round at either end; BACK (both held, or a BACK step) climbs one level
    # (Simon, 2026-12-17: the top level is a level like any other - it goes round too, and BACK there closes the menu)
    assert "return setNav({ folders: nav.folders, i: (i + d + list.length) % list.length });" in js
    assert 'setSaid("The start menu closes and the game goes back to attract.");' in js
    assert "const outer = nav.folders.slice(0, -1);" in js
    assert 'call("attractmenu.set_practice_tree", next, u);' in js
    assert '"hidden"' not in js                       # app.css hides .hidden: the map's own class is pm-unlisted


# ---- Simon (2026-12-13): the Menu style - Step through or List ---------------------------------------------------

RUNTIME = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


def _rt():
    return open(RUNTIME, encoding="utf-8", errors="replace").read()


def test_a_project_stays_on_step_through_until_the_modder_picks_list(tmp_path):
    project = str(tmp_path)
    def two(o):
        return {k: o[k] for k in ("style", "top")}
    assert two(PMn.options(project)) == {"style": "step", "top": "steps"}
    assert two(PMn.save_options(project, style="list", ends="back")) == {"style": "list", "top": "steps"}   # no ends
    plain = PMn.takeover_tree(project, {})[0]
    assert PMn.load(project) == plain                         # the settings kept beside the plain menu's layout
    PMn.save(project, SAMPLE)                              # a new layout keeps the settings
    assert PMn.options(project)["style"] == "list" and PMn.load(project) == PMn._styled(
        PMn.expand(project, PMn.clean(plain[:1] + SAMPLE), [])[0], "list")
    assert PMn.save_options(project, style="sideways")["style"] == "step"   # unknown words: the default
    PMn.save(project, None)
    assert PMn.options(project)["style"] == "step"


def test_step_through_writes_the_same_lines_as_before():
    tree = PMn.clean(SAMPLE)
    assert PMn.arrange(CFG, tree, 36) == PMn.arrange(CFG, tree, 36, opts={"style": "step", "top": "one"})
    assert not [ln for ln in PMn.arrange(CFG, tree, 36).splitlines() if ln.startswith("style ")]


def test_the_list_writes_its_settings():
    tree = PMn.clean(SAMPLE)
    got = PMn.arrange(CFG, tree, 36, opts={"style": "list"}).splitlines()
    assert "style list" in got
    assert "list_top one" not in got and not any(ln.startswith("list_ends") for ln in got)
    # Simon (2026-12-17): "All in one step" is a folder of the tree itself now - the card never wraps it
    got = PMn.arrange(CFG, tree, 36, opts={"style": "list", "top": "one"}).splitlines()
    assert "list_top one" not in got and "hold BASIC TRAINING|TARGET PRACTICE" in got
    # an earlier Write's style lines never doubled
    again = PMn.arrange("\n".join(got) + "\n", tree, 36, opts={"style": "list"})
    assert again.count("style list") == 1


def test_one_practice_step_counts_its_folder_in_the_room():
    tree = PMn.clean([{"name": "A" * 24, "kind": "folder", "items": [{"name": "B" * 24, "kind": "folder", "items": [
        {"name": "C", "kind": "hold"}]}]}])
    assert PMn.problems(tree) == {}
    # Simon (2026-12-17): a layout kept with every folder in one PRACTICE step keeps that step, a folder of the tree
    got, _u = PMn.takeover_tree("", {"style": "list", "top": "one", "tree": tree})
    assert [n["name"] for n in got] == ["STANDARD", PMn.ROOT_NAME] and got[1]["items"] == PMn._styled(tree, "list")


def test_the_runtime_reads_the_list_lines_and_falls_back_without_its_lettering():
    src = _rt()
    for word in ('str_eq(p, "style list")', 'str_eq(p, "style back")', 'str_eq(p, "list_top one")'):
        assert word in src
    assert "#define FLIST_ROWS 10" in src and PMn.LIST_ROWS == 10   # Simon (2026-12-14): "fit 10 items in the list"
    assert "static unsigned long fhold_need = 1000ul;" in src      # Simon: "Hold both flippers for say 1 second"
    # no font set on the card: the folders step through as before
    assert "int listing = frame_lists() && (frame_path[0] || msel_takeover) && !leaving && flist_font();" in src


def test_the_lists_words_are_the_pages():
    src = _rt()
    i = src.index("static const char *flist_help(int kind)")
    body = src[i:src.index("\n}\n", i)]
    for opts in ({}, {"hold": "left"}, {"hold": "right"}, {"style": "list", "hold": "none"}):
        help_ = PMn.list_help(opts)
        hold = help_["entry"][len("FLIPPERS: UP / DOWN   START: PLAY"):]
        assert ('"%s"' % hold) in body or hold == ""
        for kind in ("entry", "folder", "hold", "back"):
            assert ('"%s"' % help_[kind][:len(help_[kind]) - len(hold)]) in body
    assert PMn.list_help({})["folder"] == "FLIPPERS: UP / DOWN   ACTION: OPEN   START: PLAY   HOLD BOTH FLIPPERS: BACK"
    assert 'nm[m] = pw_word(PW_BACK, "BACK");' in src and PMn.screen("")["back"] == "BACK"

def test_start_always_starts_a_game():
    src = _rt()
    i = src.index("static int challenge_frame_edge(unsigned id, int press)")
    edge = src[i:src.index("\n}\n", i)]
    assert "if (!id || id != frame_act_id() || !challenge_frame_hint_kind()) return 0;" in edge   # Start never taken
    assert "challenge_frame_held" not in src
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    assert "Starts a normal game. Start always starts a game." in js
    assert "does nothing" not in js


def test_the_page_saves_the_style(tmp_path, monkeypatch):
    from pinball_decryptor.webui.tabs import playopts as PO
    tab = PO.PlayOptionsTab.__new__(PO.PlayOptionsTab)
    monkeypatch.setattr(tab, "_project", lambda: str(tmp_path), raising=False)
    monkeypatch.setattr(tab, "publish", lambda: None, raising=False)
    assert tab.set_practice_options({"style": "list", "top_style": "back", "junk": 1})
    got = PMn.options(str(tmp_path))
    assert (got["style"], got["top_style"]) == ("list", "back")
    assert tab._practice(str(tmp_path))["options"]["style"] == "list"


# ---- Simon (2026-12-14): three styles, the ends always go round, both flippers held go back -------------------------

def test_step_through_with_back_writes_its_line():
    tree = PMn.clean(SAMPLE)
    got = PMn.arrange(CFG, tree, 36, opts={"style": "back"}).splitlines()
    assert "style back" in got and "style list" not in got
    assert PMn.STYLES == ("step", "back", "list")
    assert "BACK step" in PMn.summary(tree, {"style": "back"})


def test_the_runtime_goes_round_and_backs_out_in_every_style():
    src = _rt()
    frame = src[src.index("static void challenge_menu_frame(pm_reg *r)"):src.index("/* the hint line under the menu")]
    assert "else frame_sub = frame_wrap_step(m + (frame_backs() ? 1 : 0), frame_sub, lp, rp, &eat);" in frame
    assert "frame_released = 1;" in frame                     # BACK at the top: the start menu's entries again
    assert "return st ? st >= 2 : (flist_on || fback_on);" in src
    i = src.index("static int challenge_frame_edge(unsigned id, int press)")
    edge = src[i:src.index("\n}\n", i)]
    assert "if (id && (id == flist_l || id == flist_r)) {" in edge   # both held: every style, not the List only
    assert '"USE FLIPPERS TO CHANGE / ACTION TO GO BACK"' in src and PMn.screen("")["goback"] == "ACTION TO GO BACK"


@pytest.mark.skipif(not shutil.which("gcc") or os.name == "nt", reason="needs a C compiler (WSL or Linux)")
def test_the_wrap_step(tmp_path):
    src = _rt()
    i = src.index("static int frame_wrap_step(")
    fn = src[i:src.index("\n}\n", i) + 3]
    c = tmp_path / "t.c"
    c.write_text("#include <stdio.h>\n" + fn + r"""
int main(void)
{
    unsigned e;
    int a = frame_wrap_step(4, 3, 0, 1, &e), b, c1, d;
    printf("%d %u ", a, e);
    b = frame_wrap_step(4, 0, 1, 0, &e); printf("%d %u ", b, e);
    c1 = frame_wrap_step(1, 0, 0, 1, &e); printf("%d %u ", c1, e);
    d = frame_wrap_step(4, 1, 0, 1, &e); printf("%d %u\n", d, e);
    return 0;
}
""")
    subprocess.check_call([shutil.which("gcc"), "-O0", "-o", str(tmp_path / "t"), str(c)])
    assert subprocess.check_output([str(tmp_path / "t")], text=True).strip() == "0 2 3 1 0 2 2 2"


def test_the_list_has_its_icons():
    """Simon (2026-12-14): no ">" - an icon column (a folder, a game to play, a ring for one not set up yet, BACK's
    arrow) and arrows when the list scrolls, drawn from the practice menu's font set."""
    from pinball_decryptor.plugins.stern import mode_select as MSel
    icons = MSel.list_icons(32)
    assert [n for n, _im in icons] == ["icon_" + n for n in MSel.LIST_ICONS]
    assert all(im.size == (32, 32) for _n, im in icons)
    src = _rt()
    for n in MSel.LIST_ICONS:
        assert '"icon_%s"' % n in src
    assert '"%s  >"' not in src


def test_help_lines_are_kept_and_written():
    """Simon (2026-12-14): "User MAY want help text on each item ... perhaps under the menu list in it's own box".
    Simon (2026-12-18: "the first option IS the actual name of the item ... The remaining items ARE help text"): an old
    help line folds into the item's two help lines, which the card writes as the phrases its name line swaps with."""
    tree = PMn.clean(SAMPLE)
    assert "help" not in tree[0] and "phrases" not in tree[0]      # none until the modder writes one
    tree[1]["items"][0]["help"] = "Hold and pass  | the ball." + " then trap it" * 20
    tree = PMn.clean(tree)
    item = tree[1]["items"][0]
    assert "help" not in item and item["phrases"][0].startswith("HOLD AND PASS THE BALL.")
    assert len(item["phrases"]) == 2 and all(len(x) <= PMn.LINE_MAX for x in item["phrases"])
    got = PMn.arrange(CFG, tree, 36, opts={"style": "list"}).splitlines()
    assert any(ln.startswith("phrase FLIPPER TRAINING/FLIPPER SKILLS 1|2000|HOLD AND PASS THE BALL.") for ln in got)
    assert not any(ln.startswith("help ") for ln in got)
    again = PMn.arrange("\n".join(got) + "\n", tree, 36, opts={"style": "list"})
    assert sum(1 for ln in again.splitlines() if ln.startswith("phrase ")) == 1    # never doubled
    src = _rt()
    assert 'str_starts(p, "help ")' in src and "flist_box_of(" in src             # older cards' help still read
    assert "any_help = 1;" in src                                  # the box on every list (2026-12-18)



def test_the_controls_never_leave_the_menu_without_a_way_back(tmp_path):
    """Simon (2026-12-14): "let the modder choose the controls ... make sure they can't conflict"."""
    o = PMn.clean_options({"style": "step", "hold": "none"})
    assert o["hold"] == "both"                                    # Step through has no BACK step: the hold stays
    assert PMn.why_not({"style": "step"}, "hold", "none")
    assert PMn.why_not({"style": "list", "hold": "none"}, "top_style", "step")   # Simon (2026-12-17): the top's own
    assert not PMn.why_not({"style": "list"}, "hold", "none")
    assert PMn.clean_options({"hold_ms": 777})["hold_ms"] == 1000
    got = PMn.arrange(CFG, PMn.clean(SAMPLE), 36, opts={"style": "back", "hold": "left", "hold_ms": 2000,
                                                             "action": "none", "colors": {"pick": "#123456"}})
    for line in ("back_hold left", "back_ms 2000", "action_entry pick", "color pick 123456", "style back"):
        assert line in got.splitlines()
    assert "color " not in PMn.arrange(CFG, PMn.clean(SAMPLE), 36)   # PAD's own colours write nothing
    from pinball_decryptor.webui.tabs import playopts as PO
    tab = PO.PlayOptionsTab.__new__(PO.PlayOptionsTab)
    tab._project = lambda: str(tmp_path)
    tab.publish = lambda: None
    assert tab.set_practice_options({"style": "step"})
    assert not tab.set_practice_options({"hold": "none"})         # refused: no way back
    assert PMn.options(str(tmp_path))["hold"] == "both"
    src = _rt()
    for word in ('str_starts(p, "back_hold ")', 'str_starts(p, "back_ms ")', 'str_eq(p, "action_entry pick")',
                 'str_starts(p, "color ")'):
        assert word in src
    names = src[src.index("flist_color_names[FC_N] = {"):]
    for k, d, _w in PMn.COLORS:                                   # the page's colours are the runtime's
        assert '"%s"' % k in names[:300]
        assert ("0x%su" % d[1:]) in src


def test_the_lists_size():
    """Simon (2026-12-14): "max being full width (100%) x and y ... let user choose list length with mins and max"."""
    o = PMn.clean_options({})
    assert (o["width"], o["rows"]) == (75, 10)                    # between the first panel (56%) and the full one
    assert PMn.clean_options({"width": 30, "rows": 40}) == dict(o, width=75, rows=10)
    got = PMn.arrange(CFG, PMn.clean(SAMPLE), 36, opts={"style": "list", "width": 100, "rows": 11}).splitlines()
    assert "list_width 100" in got and "list_rows 11" in got
    assert "list_width" not in PMn.arrange(CFG, PMn.clean(SAMPLE), 36, opts={"style": "list"})
    src = _rt()
    assert "#define FLIST_ROWS_MAX 16" in src and PMn.ROWS_MAX == 16   # (the text size cuts it to what fits)
    assert 'str_starts(p, "list_width ")' in src and 'str_starts(p, "list_rows ")' in src
    assert "static float flist_w = 1020.0f;" in src                # 75% of the 1360 glass


def test_the_text_size_keeps_the_list_on_the_screen():
    """Simon (2026-12-14): "let fonts scale? (within min/max amounts)" - "Yes, add text size"."""
    assert [PMn.rows_fit(t) for t in PMn.TEXTS] == [16, 13, 11, 10, 8, 7]
    o = PMn.clean_options({"style": "list", "text": 130, "rows": 11})
    assert (o["text"], o["rows"]) == (130, 7)                    # larger text: fewer rows fit
    assert "list_text 130" in PMn.arrange(CFG, PMn.clean(SAMPLE), 36, opts=o).splitlines()
    src = _rt()
    assert 'str_starts(p, "list_text ")' in src and "static int flist_rows_fit(int help)" in src
    assert "if (rows > flist_rows_fit(1)) rows = flist_rows_fit(1);" in src


def _coop(monkeypatch, chooser, mask, challenges=("King of the Monsters",)):
    from pinball_decryptor.plugins.stern import coop_play as CP
    monkeypatch.setattr(CP, "load", lambda _p: True)
    monkeypatch.setattr(CP, "load_characters", lambda _p: {"pick": bool(chooser), "list": ["x"] if chooser else []})
    monkeypatch.setattr(CP, "load_grid", lambda _p: mask)
    monkeypatch.setattr(PMn, "game_challenges", lambda _p: [c.upper() for c in challenges])


def test_the_fixed_entries_branches_follow_co_ops_grid(monkeypatch):
    """Simon (2026-12-15): the greyed, read-only branches under the start menu's fixed entries on the Attract menu map."""
    from pinball_decryptor.plugins.stern import coop_play as CP
    every = sum(CP.grid_bit(g, st) for g in CP.GRID_GROUPS for st in CP.STYLES_DEFAULT)
    _coop(monkeypatch, True, every)
    got = PMn.own_branches("p")
    names = lambda nodes: [n["name"] for n in nodes]          # noqa: E731
    assert names(got["STANDARD"]) == ["NORMAL", "CHARACTERS", "ENHANCED"]
    assert names(got["CHALLENGE"]) == ["KING OF THE MONSTERS"]
    assert names(got["CHALLENGE"][0]["items"]) == ["NORMAL", "CHARACTERS", "ENHANCED"]
    assert names(got["CO-OP PLAY"]) == ["NORMAL", "CHARACTERS", "ENHANCED"]
    assert names(got["TEAM PLAY"]) == ["TEAMS 2 VS 2", "TEAMS 2 VS 1", "TEAMS 3 VS 1"]
    assert names(got["TEAM PLAY"][0]["items"]) == ["NORMAL", "CHARACTERS", "ENHANCED"]
    assert "COMPETITION" not in got
    assert all(n["tip"] for v in got.values() for n in v)


def test_no_style_step_without_characters_or_with_one_style(monkeypatch):
    from pinball_decryptor.plugins.stern import coop_play as CP
    normal = sum(CP.grid_bit(g, "normal") for g in CP.GRID_GROUPS)
    _coop(monkeypatch, True, normal)
    got = PMn.own_branches("p")
    assert set(got) == {"CHALLENGE", "TEAM PLAY"}               # one style each: no step; the team games still listed
    assert "items" not in got["CHALLENGE"][0] and "items" not in got["TEAM PLAY"][0]
    _coop(monkeypatch, False, normal, challenges=())
    assert PMn.own_branches("p") == {}


def test_the_screen_carries_the_branches():
    assert PMn.screen(None)["own_branches"] == {}


def test_the_game_own_entries_text_goes_on_the_card():
    """Simon (2026-12-15: "expose ALL aspects of all menu items including challenge, standard"): STANDARD's help text
    and the phrases its big line takes turns with. Simon (2026-12-17): STANDARD is an entry of the map now, so an old
    layout's words go onto that entry and are written as any entry's."""
    o = PMn.clean_options({"own_text": {"STANDARD": {"help": "Play | the game", "phrases": ["play now", ""],
                                                     "phrase_secs": [3, 11]},
                                        "NOPE": {"help": "x"}, "COMPETITION": {}}})
    assert o["own_text"] == {"STANDARD": {"help": "Play the game", "phrases": ["PLAY NOW"], "phrase_secs": [3, 2]}}
    tree, _u = PMn.takeover_tree("", dict(o, tree=SAMPLE))
    std = tree[0]
    assert (std.get("help"), std["phrases"], std["phrase_secs"]) == (None, ["PLAY NOW", "PLAY THE GAME"], [3, 2, 2])
    out = PMn.arrange(CFG, tree, 36, opts=o).splitlines()
    assert "coopgame |STANDARD|7|1" in out and not any(ln.startswith("fcaption ") for ln in out)
    assert "phrase STANDARD|3000|PLAY NOW|2000|PLAY THE GAME|2000" in out and "help STANDARD|" not in out
    assert not [ln for ln in out if ln.startswith("ownword ")]
    again = PMn.arrange("\n".join(out), tree, 36, opts=o).splitlines()
    assert again.count("phrase STANDARD|3000|PLAY NOW|2000|PLAY THE GAME|2000") == 1


def test_the_runtime_reads_the_own_entries_lines():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c").read_text(encoding="utf-8")
    assert 'str_starts(p, "ownword ")' in src and "own_text_line(p + 8)" in src
    assert "own_text_frame(list, cnt, cursor, other, on, frame_moving > 0)" in src and "own_text_stale();" in src
    assert "if (own_help_shown(smn.open || smn.taken))" in src      # an IF in front of co-op's hint lines


def test_the_page_may_save_the_own_entries_text():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "pinball_decryptor/webui/tabs/playopts.py").read_text(encoding="utf-8")
    assert '"chal_hide", "style_order", "shape_order", "ours_pos", "pos",' in src   # set_practice_options lets them through


def test_co_ops_own_words_change_only_when_the_owner_changes_them():
    """Simon (2026-12-15, stage C): co-op's steps and entries worded by the owner, else co-op's own."""
    assert PMn.coop_step_words("style/CO-OP/ENHANCED", "YOUR GODZILLA TEAM") == \
        ["CO-OP ENHANCED", "POWERS UP YOUR GODZILLA TEAM", "ACTION SELECTS"]
    assert PMn.coop_step_words("shape/2 VS 1")[:2] == ["TEAMS 2 VS 1", "3 PLAYERS, 2 AGAINST 1"]
    o = PMn.clean_options({"step_text": {
        "style/CO-OP/CHARACTERS": {"name": "pick a hero", "phrases": ["no powers"], "phrase_secs": [3, 4],
                                   "help": "flippers change, action picks"},
        "coop/1": {"phrases": ["bring a friend"], "name": "ignored", "help": "ignored"}, "nope": {"name": "x"}}})
    assert o["step_text"] == {"style/CO-OP/CHARACTERS": {"name": "PICK A HERO", "help": "flippers change, action picks",
                                                         "phrases": ["NO POWERS"], "phrase_secs": [3, 4]},
                              "coop/1": {"phrases": ["BRING A FRIEND"], "phrase_secs": [2, 2]}}
    out = PMn.arrange(CFG, PMn.clean(SAMPLE), 36, opts=o).splitlines()
    assert "sname @style/CO-OP/CHARACTERS|PICK A HERO" in out
    assert "phrase @style/CO-OP/CHARACTERS|3000|NO POWERS|4000" in out
    assert "help @style/CO-OP/CHARACTERS|flippers change, action picks" in out
    assert "phrase @coop/1|2000|BRING A FRIEND|2000" in out
    assert PMn.arrange("\n".join(out), PMn.clean(SAMPLE), 36, opts=o).splitlines().count(
        "sname @style/CO-OP/CHARACTERS|PICK A HERO") == 1


def test_the_runtime_puts_the_owners_words_in_front_of_co_ops():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c").read_text(encoding="utf-8")
    assert 'str_starts(p, "sname ")' in src
    assert "if (!sty_owner_words(w, sizeof w, &say_it)) {" in src      # an IF in front; co-op's three lines unchanged
    assert "    if (smn.open && smn.shaping) sty_menu_shape_words(smn.shape_at, phase, w, sizeof w), say_it = 1;" in src
    assert '"@style/%s/%s"' in src and '"@shape/%s"' in src and '"@coop/%u"' in src


def test_the_games_challenges_take_the_owners_words(monkeypatch):
    """Simon (2026-12-15: "Do the challenges"): each challenge keyed chal/<n>, worded by the owner only (no co-op words)."""
    _coop(monkeypatch, False, 0, challenges=("King of the Monsters", "King of the Monsters Time Attack"))
    ch = PMn.own_branches("p")["CHALLENGE"]
    assert [(n["name"], n["key"]) for n in ch] == [("KING OF THE MONSTERS", "chal/0"),
                                                   ("KING OF THE MONSTERS TIME ATTACK", "chal/1")]
    assert "words" not in ch[0]
    o = PMn.clean_options({"step_text": {"chal/0": {"name": "kotm", "phrases": ["one ball"], "phrase_secs": [5, 2],
                                                    "help": "beat the clock"}}})
    out = PMn.arrange(CFG, PMn.clean(SAMPLE), 36, opts=o).splitlines()
    assert {"sname @chal/0|KOTM", "phrase @chal/0|5000|ONE BALL|2000", "help @chal/0|beat the clock"} <= set(out)
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c").read_text(encoding="utf-8")
    assert "chal_text_frame(list, cnt, cursor, other, on, frame_moving > 0);" in src


def test_a_challenge_left_off_goes_on_the_hide_line_by_its_index():
    """Simon (2026-12-15: "ALL of the original boxes that were grey are not draggable"): a challenge after the first is
    left off the start menu by its game-mode index (the runtime's own_menu_hidden takes an index as it takes a name)."""
    o = PMn.clean_options({"chal_hide": ["5", "x", 0, 7], "own_hide": ["COMPETITION"]})
    assert o["chal_hide"] == ["5", "7"]
    # Simon (2026-12-17): PAD draws the whole menu - a challenge left off is in Not used, no hide line
    assert not [ln for ln in PMn.arrange("", [], None, opts=o).splitlines() if ln.startswith("own_hide")]


def test_co_ops_styles_and_team_games_in_the_owners_order():
    """Simon (2026-12-15: "I cannot re-order characters in teams above normal in teams by dragging")."""
    o = PMn.clean_options({"style_order": {"teams": ["characters", "normal", "enhanced"], "coop": ["normal"],
                                           "nope": ["normal", "characters", "enhanced"]},
                           "shape_order": ["3v1", "2v2", "2v1"]})
    assert o["style_order"] == {"teams": ["characters", "normal", "enhanced"]}   # a full order of a known group only
    assert o["shape_order"] == ["3v1", "2v2", "2v1"]
    out = PMn.arrange("", [], None, opts=o).splitlines()
    assert "sorder 2|1,0,2" in out and "shorder 2,0,1" in out
    same = PMn.clean_options({"style_order": {"coop": ["normal", "characters", "enhanced"]}, "shape_order": ["2v2", "2v1", "3v1"]})
    assert not [ln for ln in PMn.arrange("", [], None, opts=same).splitlines() if "order" in ln]   # co-op's own order: no line
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c").read_text(encoding="utf-8")
    assert 'str_starts(p, "sorder ")' in src and 'str_starts(p, "shorder ")' in src
    assert "if (sty_order_on(smn.kind)) smn.at = sty_order_walk(smn.kind, smn.at, w);" in src   # IF in front of co-op's walk
    assert "    smn.at = ((smn.at + w) % 3 + 3) % 3;\n    smn.at = sty_grid_skip(smn.kind, smn.at, w);" in src   # unchanged
