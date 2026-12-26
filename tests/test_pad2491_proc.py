"""PAD-2491: score_table on a mode of an ordinary game (no game_type) in the P-ROC runtime."""
from tests.test_pad2367_types_proc import FINAL, Rig

HUNT = "name = Hunt\ntitle = HUNT\nshots = slingRight\nseconds = 60\nscore_table = 2\nscore_table_every = 30\n"
DIVE = "name = Dive\ntitle = DIVE\nshots = slingLeft\nseconds = 60\nscore_table = 3\n"
NONE = "name = None\ntitle = NONE\nshots = slingRight\nseconds = 60\n"


def rig(tmp_path, monkeypatch, title="", **more):
    return Rig(tmp_path, monkeypatch, title, dict({"1_hunt.mode": HUNT, "2_dive.mode": DIVE, "3_none.mode": NONE}, **more))


def play(x, runs, mode=None):
    """A game: runs of (mode, player, total)."""
    x.g.ball = 1
    x.r.evt_game_starting()
    x.pm.PRACTICE["game"] = mode
    for name, p, total in runs:
        x.g.current_player_index = p
        x.ball(1, p)
        m = x.mode(name)
        m["running"], m["run_player"], m["total"] = True, p, total
        x.r.pad_stop(m, "time ran out")
    x.over()


def test_two_tables_one_question_a_player(tmp_path, monkeypatch):
    x = rig(tmp_path, monkeypatch)
    pm = x.pm
    assert pm.page_wanted() and not pm.TYPES["items"] and len(pm.TYPES["tables"]) == 2
    x.menu()
    assert not pm.PRACTICE["open"]              # tables alone put no menu up
    play(x, [("Hunt", 0, 5000), ("Hunt", 0, 3000), ("Dive", 0, 800), ("None", 0, 9000)])
    x.run(0.2)
    assert x.seen[-1][:2] == ("PLAYER 1 - PLACE 1", "[A]  -  -")
    for _ in range(3):
        x.tap(True, True)
    x.run(20)
    assert x.tables[:2] == [("HUNT HIGH SCORES", [[5000, "AAA"]], 0), ("DIVE HIGH SCORES", [[800, "AAA"]], 0)]
    assert next(tmp_path.rglob("pad_scores_1_hunt.txt")).read_text().splitlines()[1:] == ["5000 AAA"]
    assert next(tmp_path.rglob("pad_scores_2_dive.txt")).read_text().splitlines()[1:] == ["800 AAA"]
    x.run(120)                                  # and both take their turns after that
    assert {t[0] for t in x.tables[2:]} == {"HUNT HIGH SCORES", "DIVE HIGH SCORES"} and all(t[2] == -1 for t in x.tables[2:])
    pm.load_types({}, x.r.pad_modes, str(x.d))  # a restart reads them back
    assert [t["rows"] for t in pm.TYPES["tables"]] == [[[5000, "AAA"]], [[800, "AAA"]]]
    play(x, [("Hunt", 0, 100)])
    x.run(0.2)
    assert x.seen[-1][0] == "PLAYER 1 - PLACE 2"


def test_a_place_another_player_takes_is_not_asked_for(tmp_path, monkeypatch):
    x = rig(tmp_path, monkeypatch)
    x.pm.TYPES["tables"][0]["rows"] = [[50, "OLD"], [40, "OLD"]]
    play(x, [("Hunt", 0, 60), ("Hunt", 1, 90), ("Hunt", 2, 70)])
    assert [(n["p"], n["at"][0][2]) for n in x.pm.TYPES["new"]] == [(1, 0), (2, 1)]


def test_a_practice_game_posts_nothing(tmp_path, monkeypatch):
    x = rig(tmp_path, monkeypatch)
    play(x, [("Hunt", 0, 5000)], x.mode("Hunt"))
    assert not x.pm.TYPES["new"]


def test_a_challenge_games_table_stays_its_own(tmp_path, monkeypatch):
    x = rig(tmp_path, monkeypatch, **{"4_final.mode": FINAL})
    play(x, [("Final", 0, 5000), ("Dive", 0, 700)])
    assert [t["m"]["name"] for n in x.pm.TYPES["new"] for t, _n, _i in n["at"]] == ["Dive"]


def test_champions_off_still_shows_a_new_place_once(tmp_path, monkeypatch):
    x = rig(tmp_path, monkeypatch, "attract_champions = off\n")
    play(x, [("Hunt", 0, 5000), ("Dive", 0, 700)])
    x.run(21)
    x.run(120)
    assert [t[2] for t in x.tables] == [0, 0]
