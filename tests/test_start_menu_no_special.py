"""Simon (2026-12-20: "no folder is "special" ... We MUST be able to recreate all this from scratch in ANY way we want
... Any "final outcome" must be movable to just about any location"): the game's modes and Flipper Techniques' lengths
are entries of their own, placed anywhere; a mode's own challenge left in Not used is off the card; its name matches
the card's however long; and the map warns where the machine would merge two boxes."""
import os

from pinball_decryptor.plugins.stern import practice_menu as PMn

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
CFG = ("gfx practice.padgfx\nftq_name POST PASS\nmode\tbattle 1\tBATTLE VS EBIRAH\nmode\tbattle 2\tBATTLE VS GIGAN\n"
       "mode\tbattle 3\tTESLA STRIKE\nftq_time 10\nftq_time 5\nftq_time 1\n")


def _mode(name, orig=None):
    return {"name": name, "kind": "mode", "orig": orig or name}


def test_an_old_filled_folder_becomes_an_ordinary_one():
    old = [{"name": "GAME MODES", "kind": "modes", "names": {"BATTLE VS GIGAN": "GIGAN FIGHT"}, "off": ["TESLA STRIKE"],
            "times": {"BATTLE VS EBIRAH": [10, 5]}},
           {"name": "FT", "kind": "flipper", "times": [3, 2], "off": ["2 MINUTES"]}]
    tree, unused = PMn.expand(None, PMn.clean(old), [],
                              modes=["BATTLE VS EBIRAH", "BATTLE VS GIGAN", "TESLA STRIKE"], flipper=True)
    gm, ft = tree
    assert gm["kind"] == "folder" and [(n["kind"], n["name"], n["orig"]) for n in gm["items"]] == [
        ("mode", "BATTLE VS EBIRAH", "BATTLE VS EBIRAH"), ("mode", "GIGAN FIGHT", "BATTLE VS GIGAN")]
    assert gm["items"][0]["times"] == [10, 5]
    assert ft["kind"] == "folder" and [(n["kind"], n["minutes"]) for n in ft["items"]] == [("time", 3)]
    assert sorted((n["kind"], n["name"]) for n in unused) == [("mode", "TESLA STRIKE"), ("time", "2 MINUTES")]


def test_a_mode_and_a_length_go_anywhere():
    tree = PMn.clean([
        {"name": "BASIC TRAINING", "kind": "folder", "items": [
            {"name": "TARGET", "kind": "hold"}, _mode("TESLA STRIKE"),
            {"name": "QUICK", "kind": "time", "minutes": 2}]},
        _mode("EBIRAH AT THE TOP", "BATTLE VS EBIRAH"),
        {"name": "10 MINUTES", "kind": "time", "minutes": 10},
    ])
    got = PMn.arrange(CFG, tree).splitlines()
    i = got.index("hold BASIC TRAINING|TARGET")
    assert got[i + 1:i + 5] == ["modes_folder BASIC TRAINING", "mode\tbattle 3\tTESLA STRIKE",
                                "ftq_folder BASIC TRAINING", "ftq_time 2 QUICK"]
    j = got.index("modes_folder ")                   # the start menu's own level
    assert got[j + 1] == "mode\tbattle 1\tEBIRAH AT THE TOP"
    assert got[got.index("ftq_folder ") + 1] == "ftq_time 10"   # a length named as PAD names it: no name on the line
    # PAD-2420: the one mode the map has no place for joins the folder that holds modes, no second GAME MODES
    assert "modes_folder GAME MODES" not in got and "mode\tbattle 2\tBATTLE VS GIGAN" in got
    assert not [ln for ln in got if ln.startswith("ftq_time 5")]   # lengths are on the map: no default ones added


def test_a_length_off_flipper_techniques_is_not_written():
    tree = PMn.clean([{"name": "10 MINUTES", "kind": "time", "minutes": 10}])
    cfg = "\n".join(ln for ln in CFG.splitlines() if not ln.startswith("ftq_")) + "\n"
    assert not [ln for ln in PMn.arrange(cfg, tree).splitlines() if ln.startswith("ftq_")]


def test_a_mode_in_not_used_is_left_off():
    tree = PMn.clean([_mode("TESLA STRIKE")])
    unused = PMn.clean([_mode("BATTLE VS GIGAN")])
    got = PMn.arrange(CFG, tree, unused=unused).splitlines()
    assert not [ln for ln in got if "GIGAN" in ln]
    assert "mode\tbattle 1\tBATTLE VS EBIRAH" in got      # the one nowhere: GAME MODES at the end


def test_a_modes_own_challenge_in_not_used_is_off_the_card():
    unused = PMn.clean([{"name": "My Long Challenge Name With Many Words", "kind": "pmode"}])
    got = PMn.arrange(CFG, [], unused=unused).splitlines()
    assert "unplace MY LONG CHALLENGE NAME WITH MANY WORDS" in got


def test_a_modes_own_challenge_keeps_the_cards_name():
    # the card matches up to 39 capitals, spacing kept (pad_mode_runtime.c challenge_words); not cut to 32
    n = PMn.clean([{"name": "the  very long name of a challenge here", "kind": "pmode"}])[0]["name"]
    assert n == "THE  VERY LONG NAME OF A CHALLENGE HERE"


def test_a_new_challenge_lands_in_a_folder_of_its_name_at_any_depth(tmp_path):
    PMn.save(str(tmp_path), [{"name": "OUTER", "kind": "folder", "items": [
        {"name": "VIDEO MODES", "kind": "folder", "items": [{"name": "X", "kind": "hold"}]}]}], from_map=True)
    tree = PMn.shown_tree(str(tmp_path), [{"name": "Zap", "folder": "Video Modes"}])
    inner = [n for _p, n in PMn._walk(tree) if n["name"] == "VIDEO MODES"][0]
    assert [n["name"] for n in inner["items"]] == ["X", "ZAP"]


def test_two_boxes_of_one_name_side_by_side_are_flagged():
    tree = PMn.clean([{"name": "A", "kind": "folder", "items": [{"name": "X", "kind": "hold"}]},
                      {"name": "A", "kind": "folder", "items": [{"name": "Y", "kind": "hold"}]},
                      {"name": "B", "kind": "hold"}, {"name": "B", "kind": "hold"}])
    why = PMn.problems(tree)
    assert "A" in why and "same name" in why["A"]
    assert "B" not in why                              # two entries of one name are two entries on the machine


def test_the_runtime_takes_each_line_where_the_map_put_it():
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    assert "static unsigned char own_unused[N_OWN_CHALLENGE];" in c and 'str_starts(p, "unplace ")' in c
    assert "own_rank[k] = (unsigned short)(f + 1);" in c          # an early challenge keeps the file's order
    assert "ftq.folder_set || ftq.folder[0] ? ftq.folder" in c     # a length at the top of the start menu
    assert "if (ftq_named[k]) { n++; continue; }" in c             # ... and its own name


def test_a_modes_own_challenge_can_be_renamed():
    # Simon (2026-12-20: "we need to be able to rename challenges here like everything else"): the card finds it by
    # the mode's name and shows the map's (pad_mode_runtime.c msel_place, own_key)
    tree = PMn.clean([{"name": "Zappy", "kind": "pmode", "orig": "Spark Burst"}])
    assert (tree[0]["name"], tree[0]["orig"]) == ("ZAPPY", "SPARK BURST")
    assert "place |SPARK BURST|ZAPPY" in PMn.arrange(CFG, tree).splitlines()
    plain = PMn.clean([{"name": "Spark Burst", "kind": "pmode"}])
    assert "place |SPARK BURST" in PMn.arrange(CFG, plain).splitlines()
    unused = PMn.clean([{"name": "Zappy", "kind": "pmode", "orig": "Spark Burst"}])
    assert "unplace SPARK BURST" in PMn.arrange(CFG, [], unused=unused).splitlines()


def test_every_entry_that_plays_something_takes_a_timer():
    # Simon (2026-12-20: "we must always have the option to add a timer if possible")
    tree = PMn.clean([{"name": "F", "kind": "folder", "items": [
        {"name": "KOTM", "kind": "coop", "game": "chal0", "times": [5, 2]},
        {"name": "Zappy", "kind": "pmode", "orig": "Spark Burst", "times": [3]}]}])
    got = PMn.arrange(CFG, tree).splitlines()
    assert got[got.index("coopgame F|KOTM|8|1") + 1] == "etime F|KOTM|5,2"
    assert got[got.index("place F|SPARK BURST|ZAPPY") + 1] == "etime F|ZAPPY|3"


def test_the_runtime_times_and_renames_them():
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    assert 'str_starts(p, "etime ")' in c and "static void tim_entry(const char *p)" in c
    assert "own_challenge[k].fn(CHALLENGE_OWN + (unsigned)(own_base[k] ? own_base[k] - 1 : k))" in c
    assert "static const char *own_key_of(int k)" in c
