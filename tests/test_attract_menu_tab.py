"""The Attract menu tab (Simon, 2026-12-14): the start menu's countdown and PRACTICE folders on a tab of their own,
above Service menu, its map the Service menu tab's ("we MUST be as consistent as possible across as many areas as
possible")."""
import os

from tests.practice_sample import SAMPLE
from pinball_decryptor.webui import tabs
from pinball_decryptor.webui.tabs import attractmenu as AM

ROOT = os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static")


def _js(name):
    with open(os.path.join(ROOT, "js", "tabs", name), encoding="utf-8") as f:
        return f.read()


def test_the_tab_sits_just_above_service_menu():
    keys = [t[0] for t in tabs.TABS]
    assert keys.index("attractmenu") + 1 == keys.index("svcmenu")


def test_play_options_no_longer_has_the_two_pages():
    from pinball_decryptor.webui.tabs import playopts as PO
    assert [s[0] for s in PO.SUBS] == ["handicap", "coop", "online", "battle", "insider", "encounters", "flipper"]


def test_the_map_is_the_service_menus():
    js = _js("practice_map.js")
    assert 'from "./svcmenu.js"' in js
    for word in ("sm-board-card", "Arrange the menu", "mm-wires", "mm-side", "pm-add-grid", "See it on the machine",
                 "Save layout…", "Load layout…", "Automatic layout", "Example layout", "sm-example-on", "mm-warn"):
        assert word in js, word
    for f in ("attractmenu.save_layout", "attractmenu.load_layout", "attractmenu.clear_layout",
              "attractmenu.set_practice_tree", "attractmenu.set_practice_layout"):
        assert f in js, f


def test_the_layout_file_kind():
    assert AM.AttractMenuTab.LAYOUT_FILE_KIND == "pad-attract-menu-layout"


def test_a_game_modes_name_and_help_go_on_the_card():
    """Simon (2026-12-14: "the user needs to be able to edit"): the owner's name for one of the game's modes and a help
    line for any entry of a folder PAD fills, written by the entry's own name"""
    from pinball_decryptor.plugins.stern import practice_menu as P
    tree = P.clean([{"name": "GAME MODES", "kind": "modes", "names": {"Battle vs Gigan": "gigan fight"},
                     "helps": {"BATTLE VS GIGAN": "Fight Gigan.", "BATTLE VS EBIRAH": "|"}},
                    {"name": "F", "kind": "folder", "items": [{"name": "FT", "kind": "flipper", "names": {"10 MINUTES": "X"},
                                                               "helps": {"10 MINUTES": "Ten."}}]}])
    assert tree[0]["names"] == {"BATTLE VS GIGAN": "GIGAN FIGHT"} and tree[0]["entry_phrases"] == {"BATTLE VS GIGAN": ["FIGHT GIGAN."]}
    assert "names" not in tree[1]["items"][0]                   # the runtime names Flipper Techniques' lengths
    text = "gfx x\nmode\tA 1\tBattle vs Gigan\nmode\tA 2\tBattle vs Ebirah\nftq_time 10\n"
    out = P.arrange(text, tree).splitlines()
    assert "mode\tA 1\tGIGAN FIGHT" in out and "mode\tA 2\tBattle vs Ebirah" in out
    assert "phrase GAME MODES/GIGAN FIGHT|2000|FIGHT GIGAN.|2000" in out       # (2026-12-18: its help lines)
    assert "phrase F/FT/10 MINUTES|2000|TEN.|2000" in out


def test_the_screen_is_the_games_own_start_menu():
    """Simon (2026-12-14): "The preview doesn't really look like it does on the table" - the game's own scene drawn
    with the page's words (only where a Godzilla extraction is on this PC)"""
    import pytest
    from pinball_decryptor.plugins.stern import start_screen as SS
    project = os.path.join(os.environ.get("PAD494_CARDS", ""), "Godzilla PREMIUM ORIGINAL V1.16 EXTRACTION")
    if not os.path.isfile(os.path.join(project, "images", "scene_textures", "scene_tree.json")):
        pytest.skip("no Godzilla extraction here")
    url = SS.picture(project, "PRACTICE", "FLIPPER TRAINING", "USE FLIPPERS TO CHANGE / ACTION TO OPEN", "30")
    assert url and url.startswith("data:image/jpeg;base64,")
    assert SS.picture("", "X") is None


def test_pads_own_words_go_on_the_card():
    """Simon (2026-12-14: "this is all editable in the service menu preview"): PAD's own words on the start menu, the
    owner's written as word lines the runtime reads (pw_words)"""
    from pinball_decryptor.plugins.stern import practice_menu as P
    o = P.clean_options({"words": {"group": "training", "back": "BACK", "help_entry": "flip | it", "nope": "x"}})
    assert o["words"] == {"group": "TRAINING", "help_entry": "FLIP   IT"}
    lines = P.arrange("gfx x\n", P.clean(SAMPLE), opts=o).splitlines()
    assert "word group|TRAINING" in lines and "word help_entry|FLIP   IT" in lines
    assert not [ln for ln in lines if ln.startswith("word back")]
    assert P.list_help(o)["entry"] == "FLIP   IT"               # the owner's help line is the whole line
    assert P.list_help(o)["folder"].endswith("HOLD BOTH FLIPPERS: BACK")
    s = P.screen(None, o)
    assert s["group"] == "TRAINING" and s["back"] == "BACK" and s["hints"]["open"].endswith("ACTION TO OPEN")


def test_the_runtime_reads_the_word_lines():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    from pinball_decryptor.plugins.stern import practice_menu as P
    assert 'str_starts(p, "word ")' in src and "pw_line(p + 5)" in src
    for k, pad, _n in P.WORDS:
        assert '"%s"' % k in src                                    # pw_keys
        assert pad in src                                           # PAD's own words stay the default
    assert 'pw_word(PW_GROUP, "PRACTICE")' in src


def test_a_game_line_changed_on_the_screen_is_the_text_tabs(tmp_path):
    from pinball_decryptor.core import text_manifest
    from pinball_decryptor.webui.tabs import attractmenu as AMt
    text_manifest.save(str(tmp_path), [
        {"path": "/godzilla_le/game", "original": "STANDARD", "replacement": "", "budget": 96, "grow": True},
        {"path": "/a/scene.radium", "original": "STANDARD", "replacement": ""},
        {"path": "/godzilla_le/game", "original": "NORMAL PLAY", "replacement": "", "budget": 96, "grow": True}])

    class Win:
        def service(self, ns):
            return None

    tab = AMt.AttractMenuTab.__new__(AMt.AttractMenuTab)
    tab.window = Win()
    tab._project = lambda: str(tmp_path)
    tab.publish = lambda: None
    tab.toast = lambda *a, **k: None
    assert tab._game_text(str(tmp_path))["STANDARD"] == {"now": "STANDARD", "most": 96}
    assert tab.set_game_text("STANDARD", "normal") is True
    assert text_manifest.changed(str(tmp_path)) == {"/godzilla_le/game": [("STANDARD", "NORMAL")],
                                                    "/a/scene.radium": [("STANDARD", "NORMAL")]}
    assert tab.set_game_text("STANDARD", "X" * 97) is False                  # past the Text tab's budget
    assert tab.set_game_text("STANDARD", "") is True and not text_manifest.changed(str(tmp_path))
    assert tab.set_game_text("NOT A LINE", "x") is False


def test_not_used_is_left_off_the_card(tmp_path):
    """Simon (2026-12-14: "we don't have any way to remove or add an item - removing to make it dormant - invisible to
    the user. As with the service menu"): a folder or entry in Not used, or one of a filled folder's entries moved
    there, is kept in the project and left off the card"""
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.plugins.stern import practice_menu as P
    staged_changes.save(str(tmp_path), {})
    tree = [{"name": "GAME MODES", "kind": "modes", "off": ["Battle vs Gigan"]},
            {"name": "F", "kind": "folder", "items": [{"name": "X", "kind": "hold"}]}]
    P.save(str(tmp_path), tree, [{"name": "BASIC", "kind": "folder", "items": [{"name": "Y", "kind": "hold"}]},
                                 {"name": "FT", "kind": "flipper"}])
    # Simon (2026-12-20): the game mode left out of GAME MODES is an entry of its own in Not used
    assert [n["name"] for n in P.load_unused(str(tmp_path))] == [
        "BASIC", "Y", "FT", "10 MINUTES", "5 MINUTES", "1 MINUTE", "BATTLE VS GIGAN"]   # (each on its own: 2026-12-23)
    P.save_options(str(tmp_path), style="list")                 # an option changed keeps Not used
    assert len(P.load_unused(str(tmp_path))) == 7
    P.save(str(tmp_path), P.load(str(tmp_path)))                # a layout saved without it keeps it too
    assert len(P.load_unused(str(tmp_path))) == 7
    text = "gfx x\nmode\tA 1\tBattle vs Gigan\nmode\tA 2\tBattle vs Ebirah\nftq_time 10\n"
    out = P.arrange(text, P.load(str(tmp_path)), unused=P.load_unused(str(tmp_path))).splitlines()
    assert "mode\tA 2\tBattle vs Ebirah" in out and not [ln for ln in out if "Gigan" in ln]
    assert not [ln for ln in out if ln.startswith("ftq_time")]   # Flipper Techniques in Not used: off the card
    assert not [ln for ln in out if "BASIC" in ln or "|Y" in ln]
    # not in Not used and not on the map: PAD still adds it at the end of PRACTICE
    assert "ftq_time 10" in P.arrange(text, P.load(str(tmp_path))).splitlines()


def test_the_map_has_a_not_used_panel():
    js = _js("practice_map.js")
    assert "<b>Not used</b>" in js and 'target("unused")' in js and "toUnused" in js
    # Simon (2026-12-20: "no folder is special"): a game mode is a box of its own, dragged as any other
    assert "const FILLED = {};" in js and 'grab({ kind: "node", node: n })' in js and 'grab({ kind: "gen"' not in js
    assert 'call("attractmenu.set_practice_tree", next, u)' in js


def test_practice_is_a_box_of_its_own_on_the_map():
    """Simon (2026-12-14: "Practice is another variable named folder field. You need to expose all the menu"): the map
    draws PRACTICE as a box between the start menu and the folders, named by the owner's word, and each of the game's
    own entries with the line under it"""
    js = _js("practice_map.js")
    # Simon (2026-12-17: "create this lot from scratch and replace the Stern system"): PAD draws the whole start menu -
    # no PRACTICE box and no game entries beside the map; the tree hangs from the Start menu box
    assert "pm-prac" not in js and "pm-own-sub" not in js and "pm-tk-root" in js
    assert "PRACTICE</span>" not in js                          # no longer a word in front of each folder


def test_each_folder_has_its_own_style():
    """Simon (2026-12-14: "Every folder must be individually settable to have a list or a step system"): a folder's own
    style goes on the card as an fstyle line by its card path, which the runtime reads for that folder alone"""
    from pinball_decryptor.plugins.stern import practice_menu as P
    tree = P.clean([{"name": "A", "kind": "folder", "style": "step", "items": [
        {"name": "B", "kind": "folder", "style": "list", "items": [{"name": "X", "kind": "hold"}]}]},
        {"name": "GAME MODES", "kind": "modes", "style": "nonsense"}])
    assert tree[0]["style"] == "step" and "style" not in tree[1]
    lines = P.arrange("gfx x\n", tree, opts=P.clean_options({"style": "list"})).splitlines()
    assert "fstyle A|step" in lines and "fstyle A/B|list" in lines
    # Simon (2026-12-17): the top level's own style, as the card names it (the empty path)
    top = P.arrange("gfx x\n", tree, opts=P.clean_options({"style": "list", "top_style": "back"})).splitlines()
    assert "fstyle |back" in top
    assert P.why_not(P.clean_options({"style": "list"}), "hold", "none", tree)   # a Step folder needs the hold
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert 'str_starts(p, "fstyle ")' in src and "int listing = frame_lists()" in src
    assert "return st ? st >= 2 : (flist_on || fback_on);" in src


def test_timers_on_any_entry():
    """Simon (2026-12-14: "how do we add a timer to "target practice" ... How do we add timers to "BATTLE VS EBIRAH"?"):
    lengths in minutes on a placeholder (a timed free practice), a game mode (its ball save) and Flipper Techniques (in
    place of PAD's 10, 5, 1), as ttime / mtime / ftq_time lines the runtime reads"""
    from pinball_decryptor.plugins.stern import practice_menu as P
    assert P.times_of([5, "2", 0, 500, 5, "x"]) == [5, 2]
    tree = P.clean([{"name": "B", "kind": "folder", "items": [{"name": "TARGET PRACTICE", "kind": "hold", "times": [1]},
                                                              {"name": "S", "kind": "hold", "times": [5, 2]},
                                                              {"name": "X", "kind": "hold"}]},
                    {"name": "GAME MODES", "kind": "modes", "times": {"Battle vs Ebirah": [2]}},
                    {"name": "FT", "kind": "flipper", "times": [3, 2]}])
    text = "gfx x\nmode\tA 1\tBattle vs Ebirah\nftq_time 10\nftq_time 5\n"
    out = P.arrange(text, tree).splitlines()
    assert "ttime B|TARGET PRACTICE|1" in out and "ttime B|S|5,2" in out and "hold B|X" in out
    assert out.index("mtime BATTLE VS EBIRAH|2") > out.index("mode\tA 1\tBattle vs Ebirah")
    assert "ftq_time 3" in out and "ftq_time 2" in out and "ftq_time 10" not in out
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert 'str_starts(p, "ttime ") || str_starts(p, "mtime ")' in src and "FRAME_FREE_STOCK" in src
    assert "if (own_minutes[k]) ftq_begin_kind(own_minutes[k], 2);" in src


def test_the_co_op_entries_are_on_the_screen():
    """Simon (2026-12-14: "shouldn't coop mode be showing in the chart?")"""
    from pinball_decryptor.plugins.stern import practice_menu as P
    assert P.screen(None)["coop"] == []
    assert P.COOP_ENTRIES[0] == "CO-OP PLAY"
    assert "pm-time-chip" in _js("practice_map.js") and "scr.coop" in _js("practice_map.js")


def test_co_op_entries_are_exposed_not_changed(tmp_path):
    """Simon (2026-12-14: "don't hard code any changes to them, maintain current functionality but wherever possible
    expose the ability to do whatever the user wants"): the owner's names for co-op's entries go on the card as
    coopname lines the runtime copies into co-op's own names; hiding one is co-op's own grid"""
    from pinball_decryptor.plugins.stern import practice_menu as P
    o = P.clean_options({"coop_names": {"coop": "play together", "teams": "TEAM PLAY", "nope": "x"}})
    assert o["coop_names"] == {"coop": "PLAY TOGETHER"}
    # Simon (2026-12-17): PAD draws the whole menu - co-op's own entries are off it, so their names are not written
    assert not any(ln.startswith("coopname ") for ln in P.arrange("x\n", [], opts=o).splitlines())
    assert P.coop_entries(str(tmp_path)) == []                 # no co-op on the project: none
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert 'team_name_coop[40] = "CO-OP PLAY"' in src and 'str_starts(p, "coopname ")' in src
    assert '"CO-OP PLAY", "START ADDS PLAYERS", "UP TO 4 PLAYERS"' in src   # co-op's own words untouched
    from pinball_decryptor.webui.tabs import attractmenu as AMt
    assert hasattr(AMt.AttractMenuTab, "set_coop_shown")


# Simon (2026-12-15: "how would we implement a cycle on any menu - max three phrases", "we need to be able to set a
# cycle time 1-5 seconds use +/- style controls", "We also need the helper text ... editable and per folder"; "The
# gap of "nothing" between phrases ... say 0.5 secs. The only timer we need is one for each phrase")
def test_phrases_and_folder_words_are_kept():
    from pinball_decryptor.plugins.stern import practice_menu as P
    t = P.clean([{"name": "basic", "kind": "folder", "phrases": ["start here", "", "the basics", "extra"], "phrase_secs": [4, 11],
                  "words": {"hint_hold": "not ready", "group": "no", "hint_play": "start to play"},
                  "items": [{"name": "target", "kind": "hold", "phrases": ["hit|them"]}]},
                 {"name": "GAME MODES", "kind": "modes", "entry_phrases": {"Battle vs Gigan": ["gigan"], "X": []},
                  "entry_phrase_secs": {"battle vs gigan": [1, 5]}}])
    assert t[0]["phrases"] == ["START HERE", "THE BASICS"]               # two more at most, empty ones dropped
    assert t[0]["words"] == {"hint_hold": "NOT READY", "hint_play": "START TO PLAY"}   # folder keys only
    assert t[0]["items"][0]["phrases"] == ["HIT THEM"]
    assert t[0]["phrase_secs"] == [4, 2, 2]                              # one each, the name's first; out of range = 2
    assert t[0]["items"][0]["phrase_secs"] == [2, 2]
    assert t[1]["entry_phrases"] == {"BATTLE VS GIGAN": ["GIGAN"]}
    assert t[1]["entry_phrase_secs"] == {"BATTLE VS GIGAN": [2, 5]}   # 2-10 s: an old 1 s reads as 2
    assert "swap" not in P.clean_options({"swap": 5})                     # no one time for all any more


def test_phrases_and_folder_words_go_on_the_card():
    from pinball_decryptor.plugins.stern import practice_menu as P
    tree = [{"name": "BASIC", "kind": "folder", "phrases": ["START HERE"], "phrase_secs": [3, 1], "words": {"hint_hold": "NOT READY"},
             "items": [{"name": "TARGET", "kind": "hold", "phrases": ["HIT", "TWO"]}]},
            {"name": "GAME MODES", "kind": "modes", "names": {"BATTLE VS GIGAN": "GIGAN FIGHT"},
             "entry_phrases": {"BATTLE VS GIGAN": ["ON HIS OWN"]}, "entry_phrase_secs": {"BATTLE VS GIGAN": [5, 4]}}]
    text = "mode\trule 14\tBattle vs Gigan\n"
    out = P.arrange(text, P.clean(tree)).splitlines()
    assert "phrase BASIC|3000|START HERE|2000" in out                     # each phrase with its own time
    assert "phrase BASIC/TARGET|2000|HIT|2000|TWO|2000" in out
    assert "phrase GAME MODES/GIGAN FIGHT|5000|ON HIS OWN|4000" in out  # by the name the machine shows
    assert "fword BASIC|hint_hold|NOT READY" in out
    assert not any(ln.startswith("swap_ms") for ln in out)
    plain = [{"name": "BASIC", "kind": "folder", "items": [{"name": "TARGET", "kind": "hold"}]}]
    assert not any(ln.startswith(("swap_ms", "phrase", "fword")) for ln in P.arrange("", plain).splitlines())


def test_the_runtime_swaps_phrases_and_reads_folder_words():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert 'str_starts(p, "phrase ")' in src and "phrase_line(p + 7)" in src
    assert 'str_starts(p, "fword ")' in src and "fword_line(p + 6)" in src
    assert "#define PHRASE_GAP_MS 500" in src and "v >= 2000 && v <= 10000" in src
    assert 'return " ";' in src and "phrases[k].ms[i]" in src             # blank between, each its own time
    assert "phrase_now(item >= 0 ? own_challenge[own[item]].folder : frame_path, name)" in src
    for k in ("PW_HINT_OPEN", "PW_HINT_BACK", "PW_HINT_HOLD", "PW_HINT_PLAY", "PW_HELP_FOLDER", "PW_HELP_ENTRY"):
        assert "pw_word_at(%s" % k in src
    assert '"hint_play", "alt_open",' in src and '"hint_picked" }' in src


def test_the_page_has_the_phrase_times_and_helper_text():
    base = os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor", "webui", "static", "js", "tabs")
    pm = open(os.path.join(base, "practice_map.js"), encoding="utf-8").read()
    am = open(os.path.join(base, "attractmenu.js"), encoding="utf-8").read()
    assert "SwapTime" not in am and 'title="Timing"' in am
    assert "gapMs" in pm and "setSecs" in pm and "am-step" in pm         # a time per phrase, the preview's gap
    assert "function PhraseBox" in pm and "function FolderWords" in pm and "export function wordAt" in pm
    assert "pm-loz-help" in pm and "Help line ${k}" in pm                 # Simon (2026-12-18): one help text, 2 lines
    assert "phr[(pi / 2) % phr.length]" in pm                          # the preview swaps too


# Simon (2026-12-15: "on the right dock a timer setting and allow that to be dragged onto a valid item as a choice and
# then let the user edit it")
def test_the_dock_has_a_timer_to_drag_onto_an_entry():
    pm = _js("practice_map.js")
    assert "pm-new-timer" in pm and 'grab({ kind: "timer" })' in pm    # the dock's tile
    assert "const timerWhy" in pm and "Give the entries in" in pm  # a folder asks to time its entries (Simon, 2026-12-15)
    assert "TIMER_START = [10, 5, 1]" in pm and "setTimerOpen(keyOf(to))" in pm   # starts at 10, 5, 1 and opens
    assert "canClear" in pm and "Take the timer off" in pm               # an x takes it off
    assert "(n.times || []).length ? html`<${TimeChip}" in pm          # no empty chip on an entry with no timer


# Simon (2026-12-15: "expose "coop play" fully for editing - please check that we can duplicate its current functions
# and then edit them as needed")
def test_coop_games_are_kept_and_go_on_the_card():
    from pinball_decryptor.plugins.stern import practice_menu as P
    t = P.clean([{"name": "co-op", "kind": "folder", "items": [
        {"name": "co-op normal", "kind": "coop", "game": "coop", "coop_style": "normal"},
        {"name": "teams", "kind": "coop", "game": "2v1", "coop_style": "nonsense"},
        {"name": "x", "kind": "coop", "game": "nonsense"}]}])
    assert [(n["game"], n["coop_style"]) for n in t[0]["items"]] == [("coop", "normal"), ("2v1", "ask"), ("coop", "ask")]
    out = P.arrange("", t, opts={"coop_own": "off"}).splitlines()
    assert "coopgame CO-OP|CO-OP NORMAL|1|1" in out and "coopgame CO-OP|TEAMS|3|0" in out
    # Simon (2026-12-17): PAD draws the whole menu (takeover hides co-op's own entries itself) and an entry may stand
    # at its top
    assert "takeover" in out and "coop_own hidden" not in out
    loose = P.clean([{"name": "solo", "kind": "coop"}])
    assert "coopgame |SOLO|1|0" in P.arrange("", loose).splitlines()


def test_coop_as_it_is_today_is_made_of_folders_and_coop_games(monkeypatch):
    from pinball_decryptor.plugins.stern import practice_menu as P
    from pinball_decryptor.plugins.stern import coop_play as CP
    monkeypatch.setattr(CP, "load", lambda p: True)
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": True, "list": ["x"]})
    monkeypatch.setattr(CP, "load_grid", lambda p: CP.grid_bit("coop", "normal") | CP.grid_bit("coop", "enhanced")
                        | CP.grid_bit("teams", "characters"))
    t = P.coop_today("project")
    assert [n["name"] for n in t] == ["CO-OP PLAY", "TEAM PLAY"]
    assert [n["caption"] for n in t] == ["CO-OP", "TEAMS"]                    # lettered as co-op's own
    assert [(n["game"], n["coop_style"]) for n in t[0]["items"]] == [("coop", "normal"), ("coop", "enhanced")]  # the grid's
    assert [f["name"] for f in t[1]["items"]] == ["TEAMS 2 VS 2", "TEAMS 2 VS 1", "TEAMS 3 VS 1"]
    # 2026-12-24: one style to a team game is the game itself, not a folder of one
    assert all(f["kind"] == "coop" and not f["items"] for f in t[1]["items"])
    assert t[1]["items"][0]["game"] == "2v2" and t[1]["items"][0]["phrases"] == ["4 PLAYERS, 2 PER TEAM"]
    assert t[0]["items"][0]["phrases"] == ["THE GAME AS IT IS"]                # co-op's own words
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": False, "list": []})
    assert [n["game"] for n in P.coop_today("project")[1]["items"]] == ["2v2", "2v1", "3v1"]   # no style step


def test_the_runtime_starts_coop_from_a_coop_game():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert 'str_starts(p, "coopgame ")' in src and "msel_coop(p + 9)" in src
    assert "frame_coop_begin();" in src.split("static void sty_menu_begin(void)")[1][:300]   # as the game begins
    assert "fcoop.ms = pm_ms() | 1ul;" in src and "frame_coop_edge" not in src
    assert "if (msel_coop_own_hidden) return 0;" in src                     # co-op's own entries off the menu only
    assert "!team_menu_kinds(kinds) || !sty_grid_count(kind)" in src         # the operator's rows still rule


def test_the_page_has_coop_games():
    pm = _js("practice_map.js")
    # Simon (2026-12-16): no co-op entry of its own - any entry picks what it plays on its box
    assert "function PlaysPick" in pm and "setPlays" in pm and "Nothing yet" in pm
    assert "pm-new-coop" not in pm and "copyCoopToday" not in pm and "+ Co-op's games" not in pm


# Simon (2026-12-15: "COOP was implemented before Practice"): the map's co-op games go on with no Practice Mode, and a
# top-level folder may have a big word of its own
def test_a_top_folder_has_its_own_big_word_and_coop_games_need_no_practice():
    from pinball_decryptor.plugins.stern import practice_menu as P
    t = P.clean([{"name": "co-op games", "kind": "folder", "caption": "co-op play!!! and more words",
                  "items": [{"name": "a", "kind": "coop"}, {"name": "inner", "kind": "folder", "caption": "x",
                                                            "items": [{"name": "b", "kind": "hold"}]}]},
                 {"name": "basic", "kind": "folder", "items": [{"name": "c", "kind": "hold"}]}])
    # Simon (2026-12-17: "I don't know where we got the "big word" idea from"): no big word any more - the machine's
    # large line is the item's name, so a caption is dropped and never written
    assert "caption" not in t[0]
    out = P.arrange("", t).splitlines()
    assert not any(ln.startswith("fcaption ") for ln in out)
    assert P.has_coop_games(t) and not P.has_coop_games(t[1:])


def test_the_write_puts_the_coop_games_on_with_no_practice_mode():
    import inspect
    from pinball_decryptor.plugins.stern import engine as E
    src = inspect.getsource(E)
    assert "if (not msel_cfg and ((_coop_on and _map_has_coop_games(assets_dir)) or _own_menu_changed(assets_dir))):" in src and "msel_menu = _NoPracticeMenu(log)" in src
    assert 'cfg += "practice off\\n"' in src
    menu = E._NoPracticeMenu(lambda *a: None)
    assert menu.setting.live == 0 and menu.no_practice                         # no row: the runtime reads none


def test_the_runtime_shows_coop_games_with_practice_off():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    assert "if (msel_practice_off) return 0;" in src                          # no practice entries
    assert "|| FRAME_IS_COOP(own_challenge[k].stock))" in src                  # co-op games whatever the row says
    assert 'str_starts(p, "practice off")' in src and 'str_starts(p, "fcaption ")' in src
    assert "frame_folder_word ? frame_folder_word" in src


# Simon (2026-12-15: "it is important that we can add helper text to any of the different styles we have where there
# currently is none")
def test_coop_own_entries_get_hints_of_their_own():
    from pinball_decryptor.plugins.stern import practice_menu as P
    o = P.clean_options({"coop_hints": {"coop": "start adds a friend", "2v2": "x" * 60, "nope": "y"}})
    assert o["coop_hints"] == {"coop": "START ADDS A FRIEND", "2v2": "X" * P.HINT_ROOM}
    t = P.clean([{"name": "a", "kind": "folder", "items": [{"name": "b", "kind": "hold"}]}])
    out = P.arrange("", t, opts=o).splitlines()
    # Simon (2026-12-17): co-op's own entries are off the menu PAD draws whole: their hints are not written
    assert not any(ln.startswith("coophint ") for ln in out)


def test_the_runtime_puts_help_on_a_step_screens_hint_line():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    text = src[src.index("static const char *challenge_frame_hint_text(int kind)\n{"):][:900]
    # cut to the line, never in the List (4), nor over a version entry's own hint (6, PAD-2078 round 20)
    assert "kind != 4 && kind != 6 && !(kind == 1 && fpick_shown) && frame_help_now" in text and "FRAME_HELP_HINT" in text
    assert "pw_owner(PW_HINT_PLAY) || (fact_pick && frame_path[0]) || (frame_help_now && frame_help_now[0]) ? 5 : 0" in src   # Action stays the game's
    assert "frame_help_now = listing || back_row ? 0" in src
    assert 'str_starts(p, "coophint ")' in src and "coop_hint[tm.kind][0]" in src


def test_the_page_shows_help_on_the_step_hint_line():
    pm = _js("practice_map.js")
    # Simon (2026-12-18): help is the name line's turns on a Step screen, and the List's help box and heading box
    assert 'const second = "";' in pm and "pm-l-fhelp" in pm and "lineEls(cur)" in pm


# Simon (2026-12-15: "Now do stage 2, the machine menus"): the game's own start menu entries moved and hidden
def test_the_games_own_entries_are_ordered_and_hidden():
    from pinball_decryptor.plugins.stern import practice_menu as P
    o = P.clean_options({"own_order": ["CHALLENGE", "STANDARD", "NOPE"], "own_hide": ["COMPETITION"]})
    assert P.own_shown(o) == ["CHALLENGE", "STANDARD"]
    t = P.clean([{"name": "a", "kind": "folder", "items": [{"name": "b", "kind": "hold"}]}])
    out = P.arrange("", t, opts=o).splitlines()
    assert not any(ln.startswith("own_") for ln in out)       # Simon (2026-12-17): the tree holds them now
    every = P.clean_options({"own_hide": list(P.OWN_ENTRIES)})
    assert len(P.own_shown(every)) == 1                                                  # one always stays
    # an old layout's order and hidden entries become the tree's order and Not used
    games = {"STANDARD": P._n("NORMAL PLAY", "coop"), "COMPETITION": P._n("ALL RANDOMNESS REMOVED", "coop"),
             "CHALLENGE": P._n("CHALLENGE", "folder", [P._n("KOTM", "coop")])}
    import pinball_decryptor.plugins.stern.practice_menu as PM
    was = PM.game_entries
    PM.game_entries = lambda project, opts=None: {k: dict(v) for k, v in games.items()}
    try:
        tree, unused = P.takeover_tree("", dict(o, tree=t, ours_pos=1))
    finally:
        PM.game_entries = was
    assert [n["name"] for n in tree] == ["CHALLENGE", "A", "NORMAL PLAY"]
    assert [n["name"] for n in unused] == ["ALL RANDOMNESS REMOVED"]


def test_the_runtime_arranges_the_games_own_entries_before_co_op_and_practice():
    src = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"),
               encoding="utf-8").read()
    frame = src[src.index("static void challenge_menu_frame(pm_reg *r)\n{"):]
    assert frame.index("own_menu_arrange((unsigned long)sp, list, count, clast, last_at);") < frame.index("if (!n || cnt > cap) return;")
    assert "if (coop) team_frame_at -= gone;" in src                      # co-op's entries moved down with the list
    assert 'str_eq(w, "COMPETITION")) return (unsigned)pm_port_value("comp_menu_index", 0)' in src
    assert 'str_starts(p, "own_order ")' in src and 'str_starts(p, "own_hide ")' in src


def test_the_map_moves_and_hides_the_games_own_entries():
    import inspect
    from pinball_decryptor.plugins.stern import engine as E
    pm = _js("practice_map.js")
    # Simon (2026-12-17): the game's own entries are entries of the tree - moved and put in Not used as any box is
    assert "gown" not in pm and "ownPut" not in pm
    assert 'grab({ kind: "node", node: n })' in pm and 'target("unused")' in pm
    assert "_own_menu_changed(assets_dir)" in inspect.getsource(E)
