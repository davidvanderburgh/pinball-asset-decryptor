"""Simon (2026-12-15: "DO NOT treat coop entries any differently at all ... ANYTHING that can be changed in the menu
must be exposed and be adjustable with our new system ... in coop we should be able to change items into a list"):
co-op's start menu entries are the Attract menu map's own folders - every folder's facility (style, timers, help,
alternative text, Not used, rename, drag) - and co-op's own entries are switched off once the map keeps them. The
operator's co-op rows still rule which of them the machine offers."""
import subprocess
import shutil
import os

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import practice_menu as P

SRC = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


@pytest.fixture
def coop(monkeypatch, tmp_path):
    """A project with co-op on, its characters and every style of co-op and teams in the grid."""
    monkeypatch.setattr(CP, "load", lambda p: True)
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": True, "list": ["x"]})
    monkeypatch.setattr(CP, "load_grid", lambda p: sum(CP.grid_bit(g, st) for g in ("coop", "teams")
                                                       for st in CP.STYLES_DEFAULT))
    return str(tmp_path)


def _sidecar(project):
    from pinball_decryptor.core import staged_changes
    return staged_changes.load(project).get(P.STAGED_KEY)


def test_coop_shows_as_folders_with_no_layout_kept_yet(coop):
    tree = P.shown_tree(coop)
    # Simon (2026-12-17): PAD draws the whole start menu - the game's STANDARD first, then co-op's games, as they showed
    assert [n["name"] for n in tree[:3]] == ["STANDARD", "CO-OP PLAY", "TEAM PLAY"]
    assert all(n["kind"] == "folder" for n in tree[1:3])                     # ordinary folders, nothing special
    assert not P.takeover_saved(coop)                                        # nothing kept yet


def test_the_first_save_keeps_them_and_switches_co_ops_own_off(coop):
    P.save(coop, P.clean(P.PLAIN))                                           # e.g. a layout button
    raw = _sidecar(coop)
    assert raw["coop_added"] and P.has_coop_games(raw["tree"])
    assert [n["name"] for n in raw["tree"][1:3]] == ["CO-OP PLAY", "TEAM PLAY"]
    P.save(coop, raw["tree"], from_map=True)                                 # never twice
    assert [n["name"] for n in _sidecar(coop)["tree"]].count("CO-OP PLAY") == 1


def test_the_map_s_own_tree_is_kept_as_it_is(coop):
    shown = P.shown_tree(coop)
    without = [n for n in shown if n["name"] != "TEAM PLAY"]                 # the owner took TEAM PLAY off
    P.save(coop, without, from_map=True)
    raw = _sidecar(coop)
    assert "TEAM PLAY" not in [n["name"] for n in raw["tree"]] and raw["coop_added"]
    assert [n["name"] for n in P.load(coop)].count("TEAM PLAY") == 0         # does not come back


def test_a_folder_of_co_op_takes_a_style_and_goes_on_the_card(coop):
    tree = P.shown_tree(coop)
    tree[1]["style"] = "list"                                                # Simon's picture: no drop-down before (CO-OP PLAY)
    P.save(coop, tree, from_map=True)
    out = P.arrange("", P.load(coop), opts=P.options(coop)).splitlines()
    assert "takeover" in out                         # Simon (2026-12-17): co-op's own entries off with the rest
    assert any(ln.startswith("coopgame CO-OP PLAY|CO-OP NORMAL|1|1") for ln in out)
    assert any(ln.startswith("fstyle CO-OP PLAY|list") or "CO-OP PLAY" in ln and "list" in ln for ln in out
               if not ln.startswith("coopgame"))


def test_the_owner_s_words_and_order_carry_over(coop):
    opts = {"coop_names": {"coop": "PLAY TOGETHER"}, "coop_hints": {"coop": "TEAM UP"},
            "style_order": {"coop": ["enhanced", "normal", "characters"]}, "shape_order": ["3v1", "2v2", "2v1"],
            "step_text": {"style/CO-OP/ENHANCED": {"name": "SUPER CO-OP", "help": "ALL POWERS"}}}
    t = P.coop_today(coop, opts)
    assert t[0]["name"] == "PLAY TOGETHER" and t[0]["help"] == "TEAM UP"
    assert [n["name"] for n in t[0]["items"]] == ["SUPER CO-OP", "CO-OP NORMAL", "CO-OP CHARACTERS"]
    assert t[0]["items"][0]["help"] == "ALL POWERS"
    assert [f["name"] for f in t[1]["items"]] == ["TEAMS 3 VS 1", "TEAMS 2 VS 2", "TEAMS 2 VS 1"]


def test_a_layout_with_co_op_games_already_is_left_alone(coop):
    mine = P.clean([{"name": "MINE", "kind": "folder", "items": [{"name": "C", "kind": "coop", "game": "coop"}]}])
    P.save(coop, mine)
    assert [n["name"] for n in _sidecar(coop)["tree"]] == ["STANDARD", "MINE"]   # no co-op folders added


def test_no_co_op_no_change(monkeypatch, tmp_path):
    monkeypatch.setattr(CP, "load", lambda p: False)
    # Simon (2026-12-22): with nothing switched on the map is the game's own menu alone
    plain = P._styled(P.clean([P.game_entries(str(tmp_path))["STANDARD"]]), "step")
    assert P.shown_tree(str(tmp_path)) == P.expand(str(tmp_path), plain, [], modes=[], flipper=False)[0]


def test_the_map_has_no_co_op_step_switch_nor_a_co_op_set_button():
    pm = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    assert "Co-op's own: shown" not in pm and "Co-op's own: hidden" not in pm
    assert "+ Co-op's games" not in pm and "+ Co-op</div>" not in pm   # Simon (2026-12-16): entries pick what they play


def test_the_operator_s_rows_still_rule_our_co_op_entries():
    src = open(SRC, encoding="utf-8").read()
    fn = src.split("static int frame_coop_offered(int stock)")[1][:1600]
    assert "team_menu_kinds(kinds)" in fn and "sty_grid_count(kind)" in fn and "sty_grid_style(kind, style)" in fn
    assert "frame_coop_offered(own_challenge[k].stock)" in src


def test_inside_a_top_folder_its_own_big_word_shows():
    """Emulator, 2026-12-15: TEAMS 2 VS 2 inside TEAM PLAY read the menu's group word where co-op's own read TEAMS."""
    src = open(SRC, encoding="utf-8").read()
    assert "static const char *fcaption_inside(const char *path)" in src
    assert "frame_path[0] ? fcaption_inside(frame_path)" in src


def test_an_entry_in_a_list_blanks_the_hint_and_never_copies_nothing():
    """Emulator, 2026-12-15: a co-op entry in a List folder crashed the game (the hint's words were none)."""
    src = open(SRC, encoding="utf-8").read()
    fn = src.split("static const char *challenge_frame_hint_text(int kind)\n{")[1].split("\n}\n")[0]
    assert 'kind == 4 ? " "' in fn


def _between(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a)]


def test_the_home_team_screen_keeps_its_own_buttons():
    """DoomWalrus666 (2026-12-24: "When entering the home team menu I have to press the action button twice to select my
    user ... when I go to Game Mode select it's already cycling through the sub menu of Standard"): the game draws its
    start menu on under its Home Team screen, and the first Action opened PAD's folder there, out of sight."""
    src = open(SRC, encoding="utf-8").read()
    edge = _between(src, "static int challenge_frame_edge(unsigned id, int press)\n{", "\n}\n")
    own = edge.index("if (press && frame_overlay && frame_ms")
    assert own < edge.index("flist_both_ms = 0;") and own < edge.index("frame_eat_id = id;")
    assert "return 0;" in edge[own:edge.index("every style backs out on both")]      # left to the game, not taken
    read = _between(src, "static int frame_overlay_read(void)\n{", "\n}\n")
    assert "smn.ov == STY_OV_LOGIN || smn.ov == STY_OV_START" in read                # the game-mode select is PAD's menu's
    frame = _between(src, "static void challenge_menu_frame(pm_reg *r)\n{", "\n}\n")
    assert "frame_overlay = frame_overlay_read();" in frame
    assert "if (frame_overlay) listing = 0;" in frame                  # its List is off the roster


def test_a_version_taken_on_the_menu_is_not_asked_for_again():
    """DoomWalrus666 (2026-12-24: "Once I start a game after selecting a version, it gives me the choice of normal,
    characters, enhanced AGAIN"): STANDARD's and a challenge's style went in with no word of whose it was (the log read
    CO-OP CHARACTERS), so ball 1 found none taken and asked."""
    src = open(SRC, encoding="utf-8").read()
    begin = _between(src, "static void frame_coop_begin(void)\n{", "\n}\n")
    own = begin[begin.index("smn.go_style = sty_grid_style(own, style);"):begin.index("the game begins as the game's %s %s")]
    assert "smn.go_kind = own;" in own and "smn.go_team = 0;" in own


@pytest.mark.skipif(not (shutil.which("gcc") or shutil.which("cc")), reason="no C compiler here")
def test_the_menus_pick_holds_through_a_login(tmp_path):
    src = open(SRC, encoding="utf-8").read()
    fn = _between(src, "#define FRAME_GO_MS", "/* whether") + _between(
        src, "static int frame_go_holds(unsigned long since_frame, unsigned long since_go, unsigned long within)\n{", "\n}\n") + "\n}\n"
    c = tmp_path / "t.c"
    c.write_text("#include <stdio.h>\n" + fn + """int main(void) { printf("%d%d%d%d\\n",
        frame_go_holds(100, ~0ul, 2000), frame_go_holds(2500, ~0ul, 2000),
        frame_go_holds(60000, 60000, 2000), frame_go_holds(200000, 200000, 2000)); return 0; }""", encoding="utf-8")
    exe = tmp_path / "t"
    subprocess.run([shutil.which("gcc") or shutil.which("cc"), "-w", "-o", str(exe), str(c)], check=True)
    assert subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.strip() == "1010"


def test_co_op_with_nothing_to_ask_is_one_press(coop, monkeypatch):
    """2026-12-24 (emulator, LE 1.17): with no characters CO-OP PLAY was a
    folder of one entry of the same name - Action opened CO-OP PLAY on CO-OP PLAY, and Start on it began a plain game."""
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": False, "list": []})
    first, teams = P.coop_today(coop, {"coop_hints": {"coop": "TEAM UP"}})
    assert (first["kind"], first["name"], first["game"], first["coop_style"]) == ("coop", "CO-OP PLAY", "coop", "ask")
    assert first["help"] == "TEAM UP" and not first["items"]
    assert teams["kind"] == "folder" and len(teams["items"]) == 3            # three games: still asked
    assert "coopgame |CO-OP PLAY|1|0" in P.arrange("", P.clean([first])).splitlines()
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": True, "list": ["x"]})
    monkeypatch.setattr(CP, "load_grid", lambda p: CP.grid_bit("coop", "characters"))
    (one,) = P.coop_today(coop)
    assert (one["kind"], one["name"], one["coop_style"]) == ("coop", "CO-OP PLAY", "characters")


def test_a_start_menu_opened_again_at_once_is_a_new_one():
    """2026-12-24 (emulator): closed on BACK and opened again inside a second, the menu was taken for the one already
    arranged and the game's own showed. The game's fresh list, without our entry in its place, tells them apart - and
    has to be asked before the entries are arranged."""
    src = open(SRC, encoding="utf-8").read()
    new = src.index("own_menu_sp == (unsigned long)sp && (ours_at >= *count + clast || list[ours_at] != entry)")
    assert new < src.index("own_menu_arrange((unsigned long)sp, list, count, clast, last_at);")
