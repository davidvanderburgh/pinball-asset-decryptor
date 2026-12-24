"""Simon (2026-12-17: "create this lot from scratch and replace the Stern system"): stage 1 of the start menu takeover -
modeselect.cfg `takeover` leaves PAD's slot the start menu's only entry (the game's own STANDARD, COMPETITION and
CHALLENGE all off it), PAD's top level is a level like any folder (Step, Step with BACK or the List), BACK at the top
runs the menu's countdown out (the game closes it), and an entry can play the game's COMPETITION (kind 16, `compflag`)."""
import os
import shutil
import subprocess

from tests.practice_sample import SAMPLE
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
def test_taken_over_the_games_own_entries_all_come_off(tmp_path):
    src = _rt()
    code = r"""#include <stdio.h>
#include <string.h>
#define OWN_MENU_MAX 12
static char own_order[OWN_MENU_MAX][16], own_hide[OWN_MENU_MAX][16];
static unsigned own_order_n, own_hide_n;
static unsigned long own_menu_sp, team_frame_sp;
static unsigned team_frame_at, team_frame_n;
static unsigned own_menu_raw[OWN_MENU_MAX], own_menu_raw_n, comp_frame_at;
static int own_menu_placed;
static unsigned long comp_frame_sp;
static int msel_takeover;
static long pm_port_value(const char *k, long d)
{
    if (!strcmp(k, "comp_menu_end_index")) return 1;
    if (!strcmp(k, "comp_menu_index")) return 3;
    if (!strcmp(k, "comp_menu_challenge_0")) return 4;
    return d;
}
static void say(const char *f, ...) { (void)f; }
""" + "\n".join(_lift(src, s) for s in (
        "static int str_eq(", "static void str_copy(", "static void own_menu_list(", "static unsigned own_menu_index(",
        "static int own_menu_hidden(", "static void own_menu_arrange(")) + r"""
static void run(const char *what, unsigned long sp)
{
    unsigned list[9] = { 1, 3, 4 }, count = 3, k;
    own_menu_arrange(sp, list, &count, 0, -1);
    printf("%s %u:", what, count);
    for (k = 0; k < count; k++) printf(" %u", list[k]);
    printf("\n");
}
int main(void)
{
    own_menu_list("STANDARD,COMPETITION,CHALLENGE", own_hide, &own_hide_n);
    run("all-hidden", 100);              /* the old rule: one always stays - here all three as the game has them */
    own_hide_n = 0;
    msel_takeover = 1;
    run("takeover", 200);                /* taken over: none of the game's own left */
    return 0;
}
"""
    c = tmp_path / "t.c"
    c.write_text(code)
    exe = tmp_path / "t"
    subprocess.run([CC, "-w", "-o", str(exe), str(c)], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == ["all-hidden 3: 1 3 4", "takeover 0:"]


def test_the_frame_takes_over_the_top():
    src = _rt()
    frame = src[src.index("static void challenge_menu_frame(pm_reg *r)\n{"):]
    frame = frame[:frame.index("\n}\n")]
    # PAD's entries are counted first: with none offered (the operator's rows) the game's own menu stays
    assert frame.index("own[n++] = k;") < frame.index("if (n || !msel_takeover) own_menu_arrange(")
    assert "the game's own start menu stays" in frame
    # BACK at the top closes the menu (the port's bit), the List and the BACK step at the top too
    assert "if (both && !frame_path[0] && msel_takeover && secs_at > 0)" in frame
    assert "*secs = -1;" in frame                                          # its countdown run out: the game closes it
    # the game opens every menu on one stack: a frame that stopped a second ago starts the next menu at its top
    assert "if (frame_ms && pm_ms() - (frame_ms & ~1ul) > 1000ul) frame_sp = 0;" in frame
    assert "(frame_path[0] || msel_takeover) && !leaving && flist_font()" in frame
    assert "if (!frame_path[0] && !msel_takeover) return 0;" in src          # fstyle_here: `fstyle |<style>` is the top
    assert 'str_starts(p, "takeover")' in src and "msel_coop_own_hidden = 1;                   /* co-op's own" in src


def test_an_entry_plays_competition():
    src = _rt()
    assert "#define FRAME_COMP_KIND 16u" in src and "FRAME_COOP_STOCK - 68" in src
    assert "FRAME_PLAYS_GAME(kind)) || style > 3u" in src                     # coopgame <path>|<name>|16|<style>
    pick = _lift(src, "static void frame_game_pick(unsigned *gpm, long slot_flag)")
    assert 'idx = pm_port_value("comp_menu_index", 0);' in pick and "fl = (long)msel_comp_flag;" in pick
    assert 'str_starts(p, "compflag ")' in src
    offered = _lift(src, "static int frame_coop_offered(int stock)")
    assert 'if (kind == FRAME_COMP_KIND) return pm_port_value("comp_menu_index", 0) > 0;' in offered


def test_godzilla_le_116_names_where_its_menu_counts_down():
    with open(LE_PORT, encoding="utf-8") as f:
        port = f.read()
    assert "value start_menu_secs_at     500" in port                  # sp+336+164 at the menu's frame


# ---- stage 2 (Simon, 2026-12-17: "Go ahead"): the page, the conversion of old layouts and the off switch ----------

from pinball_decryptor.plugins.stern import practice_menu as PMn          # noqa: E402
from pinball_decryptor.plugins.stern import start_menu as SMn             # noqa: E402
from pinball_decryptor.plugins.stern import menu_settings as MS           # noqa: E402
from pinball_decryptor.plugins.stern import service_menu as SM            # noqa: E402


def _games(monkeypatch):
    games = {"STANDARD": PMn._n("NORMAL PLAY", "coop"), "COMPETITION": PMn._n("ALL RANDOMNESS REMOVED", "coop"),
             "CHALLENGE": PMn._n("CHALLENGE", "folder", [PMn._n("KOTM", "coop"), PMn._n("KOTM TA", "coop")])}
    for k, g in (("STANDARD", "own"), ("COMPETITION", "comp")):
        games[k].update(game=g, coop_style="normal", caption=k)
    games["CHALLENGE"]["caption"] = "CHALLENGE"
    monkeypatch.setattr(PMn, "game_entries", lambda project, opts=None: {k: PMn.clean([v])[0] for k, v in games.items()})
    monkeypatch.setattr(PMn, "game_challenge_indexes", lambda p: [4, 5])


def test_an_old_layout_becomes_the_whole_menu_in_the_order_it_showed(monkeypatch):
    _games(monkeypatch)
    folder = {"name": "TRAINING", "kind": "folder", "items": [{"name": "X", "kind": "hold"}]}
    old = {"tree": [folder], "own_order": ["CHALLENGE", "STANDARD", "COMPETITION"], "own_hide": ["COMPETITION"],
           "ours_pos": 1, "chal_hide": ["5"]}
    tree, unused = PMn.takeover_tree("", old)
    assert [n["name"] for n in tree] == ["CHALLENGE", "TRAINING", "NORMAL PLAY"]   # ours where ours_pos put them
    assert [n["name"] for n in tree[0]["items"]] == ["KOTM"]                        # a challenge left off ...
    assert [n["name"] for n in unused] == ["ALL RANDOMNESS REMOVED", "KOTM TA"]   # ... and COMPETITION: Not used
    # no ours_pos: PAD's folders after the game's own, as the machine always listed them
    tree, _u = PMn.takeover_tree("", {"tree": [folder]})
    assert [n["name"] for n in tree] == ["NORMAL PLAY", "ALL RANDOMNESS REMOVED", "CHALLENGE", "TRAINING"]


def test_a_kept_layout_is_the_tree_itself(tmp_path, monkeypatch):
    _games(monkeypatch)
    p = str(tmp_path)
    mine = [{"name": "comp", "kind": "coop", "game": "comp", "coop_style": "normal", "caption": "Compete"},
            {"name": "drills", "kind": "folder", "items": [{"name": "std", "kind": "coop", "game": "own"}]}]
    PMn.save(p, mine, [], from_map=True)
    raw = PMn._raw(p)
    assert raw["v"] == PMn.LAYOUT_V and not any(k in raw for k in PMn.OLD_KEYS)
    assert PMn.load(p) == PMn._styled(PMn.clean(mine), "step")
    assert PMn.takeover_saved(p)
    PMn.save_options(p, top_style="list")                                # an option change keeps the tree
    assert PMn.load(p) == PMn._styled(PMn.clean(mine), "step") and PMn.options(p)["top_style"] == "list"


def test_every_folder_and_the_top_have_a_style_of_their_own():
    """Simon (2026-12-17: "Menu style is close to meaningless so remove those options. remove "menu" as a choice full
    stop"): a folder that followed the menu's style takes the one it showed; the top's is the menu's when none."""
    tree, _u = PMn.takeover_tree("", {"style": "list", "tree": [
        {"name": "A", "kind": "folder", "items": [{"name": "B", "kind": "folder", "style": "back", "items": [
            {"name": "x", "kind": "hold"}]}]}]})
    a = next(n for n in tree if n["name"] == "A")
    assert a["style"] == "list" and a["items"][0]["style"] == "back"
    assert PMn.clean_options({"style": "list"})["top_style"] == "list"
    assert PMn.clean_options({"style": "list", "top_style": "back"})["top_style"] == "back"
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    assert ">Menu</option>" not in js and "Top of the menu" not in js and "Menu style</span>" not in js


def test_a_kept_layout_names_the_games_entries_by_themselves(tmp_path):
    """Simon (2026-12-17: "Why does Standard challenge and coop have orange lozenges"): a layout kept while STANDARD
    was named NORMAL PLAY under a big STANDARD is read as STANDARD, NORMAL PLAY its help."""
    old = {"v": PMn.LAYOUT_V, "coop_added": True, "tree": [
        {"name": "NORMAL PLAY", "kind": "coop", "game": "own", "caption": "STANDARD"},
        {"name": "ALL RANDOMNESS REMOVED", "kind": "coop", "game": "comp", "caption": "COMPETITION", "help": "mine"}]}
    tree, _u = PMn.takeover_tree(str(tmp_path), old)
    assert [(n["name"], n.get("phrases")) for n in tree] == [("STANDARD", ["NORMAL PLAY"]), ("COMPETITION", ["MINE"])]
    assert all("caption" not in n for n in tree)


def test_the_runtime_letters_a_step_with_its_name_and_help():
    src = _rt()
    # Simon (2026-12-18): the name stays still; the picked item's help is a smaller line PAD draws (shelp_show)
    assert "static void shelp_show(const char *text)" in src and "shelp_show(leaving || listing || back_row ? 0" in src
    assert ": msel_takeover ? name " in src
    assert 'str_copy(w, sizeof w, path[0] ? "" : "START MENU", sizeof w);' in src


def test_competition_is_an_entry_kind_and_entries_stand_at_the_top():
    assert PMn.game_kind_no("comp") == PMn.COMP_KIND == 16
    tree = PMn.clean([{"name": "all randomness removed", "kind": "coop", "game": "comp", "caption": "competition"},
                      {"name": "kotm", "kind": "coop", "game": "chal0"}, {"name": "later", "kind": "hold"}])
    out = PMn.arrange("", tree, opts={"top_style": "list"}, comp_flag=17).splitlines()
    assert out[:3] == ["takeover", "compflag 17", "fstyle |list"]
    assert not any(ln.startswith("fcaption ") for ln in out)   # Simon (2026-12-17): no big word
    assert "coopgame |ALL RANDOMNESS REMOVED|16|1" in out and "coopgame |KOTM|8|1" in out and "hold |LATER" in out
    assert PMn.problems(tree) == {}
    # no COMPETITION entry: no flag line
    assert "compflag 17" not in PMn.arrange("", tree[1:], comp_flag=17).splitlines()


def test_the_page_offers_competition_and_hides_nothing_beside_the_map():
    scr = PMn.screen("")
    assert scr["takeover"] and scr["own"] == [] and scr["coop_entries"] == [] and scr["own_branches"] == {}
    assert ["own", "Standard (the game's own)"] in scr["coop_games"]
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    # (the page always draws the whole menu now: no switch between that and the game's own entries beside the map)
    assert "const tk = " not in js and "pm-tk-root" in js and "ownEntries" not in js
    assert 'const GAME_OWN = (k) => k === "own" || k === "comp"' in js     # the game's own games need no co-op


# ---- the off switch (Simon, 2026-12-17: "This entire system should have an off facility. On by default")

def test_the_custom_start_menus_are_on_by_default_and_switch_off(tmp_path):
    p = str(tmp_path)
    assert SMn.load(p)["menus"] is True and not SMn.wants(p)
    SMn.save_menus(p, False)
    assert SMn.load(p) == {"count": None, "menus": False} and SMn.wants(p)
    assert SMn.cfg_text(SMn.load(p)) == "menus off\n"
    SMn.save_menus(p, True)
    assert SMn.STAGED_KEY not in __import__("pinball_decryptor.core.staged_changes", fromlist=["x"]).load(p)
    assert SMn.cfg_text({"count": None, "menus": True}, menus_row=0x7a4e58) == "menus_row 0x007a4e58\n"
    # switched off for the card, the row is not written (it would switch nothing)
    assert SMn.cfg_text({"count": None, "menus": False}, menus_row=0x7a4e58) == "menus off\n"


def test_the_row_and_its_words():
    assert SMn.MENUS_HELP == "This will disable all custom code start menus"   # Simon's words
    assert len(SMn.MENUS_HELP) <= 63
    assert MS.SETTINGS[MS.CUSTOM_MENUS][1] == "CUSTOM START MENUS"
    assert "custom_menus" in SM.TICK_KEYS and "custom_menus" in SM.ENGINE_ORDER and "custom_menus" in SM.SMENU_KEYS
    from pinball_decryptor.plugins.stern import engine as E
    row = E._StartMenuRowMenu("custom_menus", "", None).wanted()
    assert row[1] == 2 and row[3]["onoff"] and row[3]["default"] == 2   # Off / On, On by default
    from pinball_decryptor.webui.tabs import svcmenu as SV
    tip = dict((k, t) for k, _n, t in SV.SETTINGS)["custom_menus"]
    assert "as Stern made it" in tip and "On by default" in tip
    js = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "attractmenu.js"), encoding="utf-8").read()
    assert "goto-start-menus" in js and "exactly as Stern made it" in js


def test_the_runtime_leaves_the_games_own_menu_alone_when_off():
    src = _rt()
    assert 'str_eq(s, "menus off")' in src and 'str_starts(s, "menus_row ")' in src
    gate = _lift(src, "static int custom_menus_off(void)")
    assert "smc_menus_card_off ||" in gate and "== 0u" in gate
    frame = src[src.index("static void challenge_menu_frame(pm_reg *r)\n{"):]
    frame = frame[:frame.index("\n}\n")]
    assert frame.index("if (custom_menus_off()) {") < frame.index("own_menu_arrange(")   # before anything is changed
    assert "    if (custom_menus_off()) return 0;                         /* Simon (2026-12-17): the game's own menu alone */" in src
    comp = _lift(src, "static int comp_row_off(void)")
    assert "if (smc_menus_card_off || (smc_menus_row && " in comp        # no PROLONGED entry either
    sty = _lift(src, "static int sty_wanted(void)")
    assert sty.index("if (custom_menus_off()) return 0;") < sty.index("return coop.on")   # an IF in front of co-op's


def test_a_new_menu_opens_on_its_first_entry():
    """Simon (2026-12-17, emulator): a menu closed with Action on the top's BACK step opened on BACK again."""
    frame = _rt()
    frame = frame[frame.index("static void challenge_menu_frame(pm_reg *r)\n{"):]
    i = frame.index("if ((unsigned long)sp != frame_sp) {                     /* a new menu: the top */")
    assert "if (msel_takeover) frame_sub = 0;" in frame[i:i + 600]


def test_every_service_menu_setting_is_decided_for_the_start_menu():
    """Simon (2026-12-18: "What if more stuff is added later?"): a new setting must say whether it changes the start
    menu (menu_settings.START_MENU, which the map's shortcuts read) or not (NOT_START_MENU)."""
    from pinball_decryptor.plugins.stern import menu_settings as MS
    decided = set(MS.START_MENU) | set(MS.NOT_START_MENU) | {MS.MORE_SELECT, MS.MORE_VALUE} | set(MS.SLOT_KEYS)
    assert set(MS.SETTINGS) - decided == set()
    assert not set(MS.START_MENU) & set(MS.NOT_START_MENU)


def test_the_map_gets_the_rows_for_each_kind_of_box():
    from pinball_decryptor.plugins.stern import practice_menu as PM
    rows = PM.screen()["svc_rows"]
    keys = lambda tag: [k for k, _n in rows[tag]]            # noqa: E731
    assert keys("menu") == ["menu_countdown", "custom_menus"]
    assert keys("practice") == ["mode_select", "practice_save"]
    assert "online_coop" in keys("coop") and "coop_awards" in keys("coop")
    assert keys("competition") == ["online_coop", "prolonged_comp"]


def test_colour_schemes_set_every_list_colour():
    """Simon (2026-12-18): "a pallete of colours for the whole menu - grey, red, green, yellow and so on"."""
    import re
    from pinball_decryptor.plugins.stern import practice_menu as PM
    assert PM.SCHEMES[0][0] == "blue" and PM.scheme_colors("blue") == {}
    for key, _label, cols in PM.SCHEMES:
        assert len(cols) == len(PM.COLORS) and all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in cols)
    got = PM.clean_options({"colors": PM.scheme_colors("greenred")})["colors"]
    assert got == PM.scheme_colors("greenred") and got["pick"] == "#b4231e"
    assert PM.scheme_colors("nope") is None


def test_own_colour_schemes_kept_saved_and_loaded(tmp_path, monkeypatch):
    """Simon (2026-12-18): "Let the player add their own colour schemes with save and load options"."""
    from pinball_decryptor.plugins.stern import practice_menu as PM
    monkeypatch.setenv("PAD_START_MENU_SCHEMES", str(tmp_path / "s.json"))
    assert PM.own_schemes() == []
    assert PM.save_own_scheme("  Fallout  green ", {"accent": "#11FF22", "pick": "bad"}) == "own:Fallout green"
    assert PM.save_own_scheme("Gray scale", {}) is None          # PAD's own scheme names stay PAD's
    (key, name, cols), = PM.own_schemes()
    assert name == "Fallout green" and cols["accent"] == "#11ff22" and cols["pick"] == "#1c46c8"
    PM.save_own_scheme("fallout GREEN", {"accent": "#000000"})    # same name: replaced, not added
    assert [r[1] for r in PM.own_schemes()] == ["fallout GREEN"]
    assert PM.all_schemes()[-1][3] is True and PM.all_schemes()[0][3] is False
    name2, cols2 = PM.read_scheme_file(PM.scheme_file("Mine", {"text": "#123456"}))
    assert name2 == "Mine" and cols2["text"] == "#123456" and set(cols2) == set(PM.COLOR_KEYS)
    assert PM.read_scheme_file({"kind": "other"}) is None
    assert PM.remove_own_scheme(PM.own_schemes()[0][0]) and PM.own_schemes() == []


def test_a_modes_own_challenge_is_on_the_map_and_placed(monkeypatch):
    """Simon (2026-12-18: "make sure that any future play types that would need a start menu item - get one"): a mode
    that adds a challenge of its own shows on the map where the card puts it, and the map's place goes on the card."""
    from pinball_decryptor.plugins.stern import practice_menu as PM
    tree = [{"name": "VIDEO MODES", "kind": "folder", "items": [{"name": "A", "kind": "hold", "items": []}]}]
    monkeypatch.setattr(PM, "load", lambda project: PM.clean(tree))
    monkeypatch.setattr(PM, "load_unused", lambda project: [])
    shown = PM.shown_tree("p", [{"name": "Kaiju Rush", "folder": ""}, {"name": "Tank Run", "folder": "video modes"}])
    assert shown[-1] == {"name": "KAIJU RUSH", "kind": "pmode", "orig": "KAIJU RUSH", "items": []}   # (2026-12-20: the mode's own name kept)
    assert shown[0]["items"][-1]["name"] == "TANK RUN" and shown[0]["items"][-1]["kind"] == "pmode"
    text = PM.arrange("", PM.clean(shown))
    assert "place VIDEO MODES|TANK RUN" in text and "place |KAIJU RUSH" in text


def test_every_play_type_has_a_start_menu_entry():
    """Simon (2026-12-18): "make sure that any future play types that would need a start menu item - get one". Every
    group of games co-op knows (coop_play.GRID_GROUPS) and every co-op style is a choice an entry's box offers; a new
    group or style added there without one fails here."""
    from pinball_decryptor.plugins.stern import coop_play as CP
    from pinball_decryptor.plugins.stern import practice_menu as PM
    games = {g for g, _l in PM.screen()["coop_games"]}
    covers = {"standard": {"own"}, "coop": {"coop"}, "teams": {"2v2", "2v1", "3v1"}, "challenge": set()}
    assert set(CP.GRID_GROUPS) == set(covers), "a new group of games: give it a start menu entry (practice_menu)"
    for group, need in covers.items():
        assert need <= games, group
    assert {st for st, _n, _l in PM.COOP_STYLES} >= {st for st in CP.STYLES_DEFAULT}
    assert "pmode" in PM.KINDS                                # the modes' own challenges (Modes tab)


def test_inside_a_folder_the_step_screen_keeps_the_folders_name_above():
    """Simon (2026-12-18: "We should see the sub menu appear below the main folder")."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert "static const char *frame_open_word(void)" in src
    assert "msel_takeover && frame_path[0] ? frame_open_word()" in src
    pm = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    assert "const bigLine = inside ? openF.name : topShown;" in pm


def test_the_screens_lines_move_and_their_offsets_go_on_the_card(tmp_path, monkeypatch):
    """Simon (2026-12-18: "allow the user to move and reposition all items on the preview screen and have that
    reflected in the actual game"): PAD's own lines keep offsets in the options (card helppos / listpos); the game's
    are scene parts moved as the Scenes tab moves them; the runtime reads the offsets."""
    o = PMn.clean_options({"pos": {"help": [12.6, -40], "list": [0, 0], "nope": [1, 1], "big": [9999, 0]}})
    assert o["pos"] == {"help": [13, -40]}
    out = PMn.arrange("", PMn.clean(SAMPLE), opts=o)
    assert "helppos 13 -40" in out.splitlines() and "listpos" not in out
    assert PMn.arrange(out, PMn.clean(SAMPLE), opts=o).count("helppos") == 1
    src = _rt()
    assert "static int shelp_dx, shelp_dy, flist_dx, flist_dy;" in src
    assert '#define FLIST_X ((1360.0f - flist_w) / 2.0f + (float)flist_dx)' in src
    assert 'str_starts(p, "helppos ") || str_starts(p, "listpos ")' in src
    from pinball_decryptor.plugins.stern import start_screen as SS
    assert callable(SS.parts) and callable(SS.move_part)
    pm = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    assert "function MoveLayer(" in pm and "GRID ${grid" in pm and "ALIGN ${align" in pm and "function MoveBar(" in pm


def test_the_lists_look_and_the_way_back_are_settings_on_the_card():
    """Simon (2026-12-19: "it dims the background too much so we can't see the timers anymore ... Potentially we could
    allow all three with a check box and sliders"; "there is no visual sign the player has done this"; "We don't tell
    people ... that they can back out with both flippers"): how dark behind the List, how solid its panel, its
    countdown, and the hint line's turn saying how to go back - on the card only when changed, read by the runtime,
    which also draws a bar while the hold is down and flashes BACK when it went back."""
    o = PMn.clean_options({})
    assert (o["dim"], o["see"], o["timer"], o["remind"]) == (60, 100, True, True)
    assert PMn.clean_options({"dim": 55, "see": 10, "timer": "x"})["dim"] == 60
    assert PMn.clean_options({"dim": 55, "see": 10})["see"] == 100
    out = PMn.arrange("", PMn.clean(SAMPLE), opts=o).splitlines()
    assert not [ln for ln in out if ln.startswith(("list_dim", "list_see", "list_timer", "remind"))]
    o = PMn.clean_options({"dim": 0, "see": 70, "timer": False, "remind": False})
    out = PMn.arrange("", PMn.clean(SAMPLE), opts=o)
    lines = out.splitlines()
    for ln in ("list_dim 0", "list_see 70", "list_timer off", "remind off"):
        assert ln in lines
    assert PMn.arrange(out, PMn.clean(SAMPLE), opts=o).count("list_dim") == 1   # (written again, not twice)
    src = _rt()
    for bit in ('str_starts(p, "list_dim ")', 'str_starts(p, "list_see ")', 'str_eq(p, "list_timer off")',
                'str_eq(p, "remind off")', "static const char *frame_remind_now(void)", "static int fhold_steps(void)",
                "fback_ms = pm_ms() | 1ul;", "0.93f * (float)flist_dim / 100.0f"):
        assert bit in src
    pm = open(os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "practice_map.js"), encoding="utf-8").read()
    assert "List look" in pm and "Swap text in folders" in pm and "pm-l-timer" in pm


def test_the_hold_bar_is_on_by_default_moves_and_has_its_own_colours():
    """Simon (2026-12-19: "Make the progress bar work by default but allow user to turn it off. Also make it visible and
    moveable in the preview window ... allow the user to change colours"; "Remove the "BACK" - replace with the progress
    bar going full green for 2 seconds"): `holdbar off` only when switched off, `barpos` where the owner moved it,
    `color bar` / `color bardone` its colours - every scheme has them."""
    assert PMn.clean_options({})["holdbar"] is True
    o = PMn.clean_options({"holdbar": False, "pos": {"bar": [10, -20]}, "colors": {"bar": "#123456", "bardone": "#00ff00"}})
    lines = PMn.arrange("", PMn.clean(SAMPLE), opts=o).splitlines()
    for ln in ("holdbar off", "barpos 10 -20", "color bar 123456", "color bardone 00ff00"):
        assert ln in lines
    assert all(len(cols) == len(PMn.COLORS) for _k, _n, cols in PMn.SCHEMES)
    src = _rt()
    for bit in ('str_eq(p, "holdbar off")', 'str_starts(p, "barpos ")', '"bar", "bardone", "bartrack" };',
                "#define FBACK_FLASH_MS 250ul", "flist_col[FC_BARDONE]"):
        assert bit in src
    assert 'pw_word(PW_BACK, "BACK"), 680.0f' not in src                    # (no BACK word flashed any more)


def test_action_held_goes_back():
    """Simon (2026-12-19: "a held action button to go back ... YUP!"): `back_hold action` - held, Action goes back (its
    bar fills as a flipper hold's); a quick press acts when let go; an entry's Action does nothing, so only Start plays."""
    o = PMn.clean_options({"hold": "action", "action": "play"})
    assert (o["hold"], o["action"]) == ("action", "pick")
    lines = PMn.arrange("", PMn.clean(SAMPLE), opts=o).splitlines()
    assert "back_hold action" in lines and "action_entry pick" in lines
    assert PMn.list_help(o)["folder"].endswith("HOLD ACTION: BACK")
    src = _rt()
    for bit in ("#define FHOLD_ACTION 4", 'str_eq(p + 10, "action") ? FHOLD_ACTION', '"   HOLD ACTION: BACK"',
                '"HOLD ACTION TO GO BACK"', "took = challenge_frame_edge(id, 1);"):
        assert bit in src


def test_the_hold_bars_background_has_a_colour_and_how_solid():
    """Simon (2026-12-19: "change the hold bar progress back from nothing to any colour and transparency level"):
    `color bartrack` and `bar_track <percent>` (0: none)."""
    o = PMn.clean_options({})
    assert o["track"] == 100
    o = PMn.clean_options({"track": 0, "colors": {"bartrack": "#ff0000"}})
    lines = PMn.arrange("", PMn.clean(SAMPLE), opts=o).splitlines()
    assert "bar_track 0" in lines and "color bartrack ff0000" in lines
    assert all(len(cols) == len(PMn.COLORS) for _k, _n, cols in PMn.SCHEMES)
    src = _rt()
    assert 'str_starts(p, "bar_track ")' in src and "flist_col[FC_BARTRACK], (float)fbar_track / 100.0f" in src


def test_only_the_chosen_flipper_is_a_single_hold():
    """Simon (2026-12-19, emulator: "holding both flippers ... does nothing when I am in it but holding just the right
    flipper DOES work"): the one-flipper hold is the left or right one only - with Action's hold, or none, a flipper
    held does not go back."""
    src = _rt()
    assert "fhold_side != FHOLD_BOTH && id ==" not in src
    assert "(fhold_side == FHOLD_LEFT || fhold_side == FHOLD_RIGHT)" in src


def test_the_hold_bar_can_be_left_out_in_attract_or_the_menu():
    """Simon (2026-12-19: "disable the progress bar only in attract mode, only in start menu")."""
    o = PMn.clean_options({})
    assert o["bar_attract"] is True and o["bar_menu"] is True
    lines = PMn.arrange("", PMn.clean(SAMPLE), opts=PMn.clean_options({"bar_attract": False, "bar_menu": False})).splitlines()
    assert "holdbar_attract off" in lines and "holdbar_menu off" in lines and "holdbar off" not in lines
    src = _rt()
    assert 'str_eq(p, "holdbar_attract off")' in src and 'str_eq(p, "holdbar_menu off")' in src
    assert "fatt_ms && fholdbar && fbar_att" in src and "fholdbar && fbar_menu ? fhold_steps()" in src
