"""PAD-2367: game_type, game_over and score_table in the P-ROC runtime (Rick and Morty, Houdini, Hot Wheels) and in its
Big Lebowski adapter, on stand-ins for the games' classes."""
import types

import pytest

from tests.test_pad2130_spooky_proc import _Mode, _press, _setup
from tests.test_pad2357_bof_ap_dp import tbl  # noqa: F401 - a fixture

FINAL = ("name = Final\ntitle = FINAL\nshots = slingRight\nseconds = 60\ngame_type = FINAL BATTLE CHALLENGE\n"
         "game_over = yes\nscore_table = 5\n")
PLAIN = "name = Plain\ntitle = PLAIN\nshots = slingRight\nseconds = 60\ngame_type = PLAIN GAME\n"


class Rig:
    def __init__(self, tmp_path, monkeypatch, title="", modes=None):
        self.pm, self.r, self.g, self.d, self.clock = _setup(
            tmp_path, monkeypatch, title, modes or {"1_final.mode": FINAL, "2_plain.mode": PLAIN})
        g, pm = self.g, self.pm
        g.balls_per_game, g.trough = 3, types.SimpleNamespace(num_balls_in_play=0)
        g.enable_flippers = lambda on: setattr(self, "flippers", on)
        self.flippers = True
        pm.load_practice(self.r.pad_title if hasattr(self.r, "pad_title") else {"practice": "on"} if "practice" in title else {})
        pm.load_types(dict(x.split(" = ", 1) for x in title.splitlines()), self.r.pad_modes, str(self.d))
        g.ball = 0
        self.page = pm._page_class(_Mode)(g)
        pm._state.update(page=self.page, runtime=self.r, attract=None)
        self.seen, self.tables = [], []

        def show(t, v, lines, look=None, hint=""):
            self.page.shows = ""
            self.seen.append((t, v, hint))
        self.page.pad_show = show
        self.page.pad_table = lambda t, lit: self.tables.append((pm.st_title(t), [list(x) for x in t["rows"]], lit))
        self.page.pad_clear = lambda *a: None

    def run(self, secs, step=0.05):
        end = self.clock[0] + secs
        while self.clock[0] < end:
            self.clock[0] += step
            self.page.mode_tick()
            self.r.mode_tick()

    def keys(self, l, r):
        for n, on in (("flipperLwL", l), ("flipperLwR", r)):
            if bool(self.page.down.get(n)) != on:
                _press(self.page, n, on)
        self.run(0.1)

    def tap(self, l, r):
        self.keys(l, r)
        self.keys(False, False)

    def ball(self, n, p=0):
        self.g.ball, self.g.current_player_index = n, p
        self.r.evt_ball_starting()
        self.run(0.1)

    def end_ball(self):
        self.r.evt_ball_ending((False, False)) if self.r.evt_ball_ending.__code__.co_argcount > 1 else self.r.evt_ball_ending()

    def over(self):
        self.r.evt_game_ending()
        self.g.ball = 0

    def menu(self):
        self.keys(True, True)
        self.run(1.7)
        self.keys(False, False)

    def mode(self, name):
        return next(m for m in self.r.pad_modes if m["name"] == name)


def test_a_challenge_game_and_its_table(tmp_path, monkeypatch):
    x = Rig(tmp_path, monkeypatch)
    pm, m = x.pm, x.mode("Final")
    assert pm.page_wanted()
    x.menu()
    assert x.seen[-1] == ("GAME TYPE  (1 of 3)", "NORMAL GAME", "FLIPPERS TO CHOOSE - START TO PLAY   30")
    x.tap(False, True)
    assert x.seen[-1][1] == "FINAL BATTLE CHALLENGE"
    x.g.ball = 1
    x.r.evt_game_starting()
    assert pm.TYPES["game"] is m and pm.TYPES["over"] and pm.PRACTICE["game"] is None
    x.ball(1, 0)
    assert m["running"] and x.g.balls_per_game == 1
    m["total"] = 5000
    x.r.pad_stop(m, "won")
    x.run(1.8)
    assert pm.PRACTICE["flip_off"] and x.r.pr_drain() is m
    x.end_ball()
    assert not pm.PRACTICE["flip_off"] and x.r.pr_drain() is None
    x.ball(1, 1)
    assert m["running"]
    m["total"] = 7000
    x.end_ball()
    if m["running"]:
        x.r.pad_stop(m, "ball over")
    x.over()
    assert x.g.balls_per_game == 3 and [n["at"][0][1:] for n in pm.TYPES["new"]] == [(5000, 1), (7000, 0)]
    x.run(0.2)
    assert x.seen[-1] == ("PLAYER 1 - PLACE 2", "[A]  -  -", x.page.ST_HELP)
    x.tap(False, True)
    x.tap(True, True)
    x.tap(True, False)
    x.tap(True, True)
    assert x.seen[-1][1] == "B  A  [A]"
    x.tap(True, True)
    assert x.seen[-1][0] == "PLAYER 2 - PLACE 1"
    x.run(20.5)
    assert x.tables == [("FINAL HIGH SCORES", [[7000, "---"], [5000, "BAA"]], 0)]
    path = x.d.parent / "pad_scores_1_final.txt"
    if not path.exists():
        path = next(tmp_path.rglob("pad_scores_1_final.txt"))
    assert path.read_text().splitlines()[1:] == ["7000 ---", "5000 BAA"]
    x.run(9)
    assert x.page.st_cur is None
    x.run(60)
    assert len(x.tables) >= 2 and x.tables[-1][2] == -1
    # a restart reads them back
    pm.load_types({}, x.r.pad_modes, str(x.d))
    assert pm.TYPES["tables"][0]["rows"] == [[7000, "---"], [5000, "BAA"]]


def test_a_plain_type_starts_on_the_first_ball_only(tmp_path, monkeypatch):
    x = Rig(tmp_path, monkeypatch)
    m = x.mode("Plain")
    x.menu()
    x.tap(True, False)                          # left from the first line is the last
    assert x.seen[-1][1] == "PLAIN GAME"
    x.g.ball = 1
    x.r.evt_game_starting()
    x.ball(1)
    assert m["running"] and x.g.balls_per_game == 3 and x.r.pr_drain() is None
    x.end_ball()
    x.ball(2)
    assert not m["running"]
    x.over()
    assert x.pm.TYPES["game"] is None and not x.pm.TYPES["new"]
    x.g.ball = 1
    x.r.evt_game_starting()                     # and a normal game starts neither
    x.ball(1)
    assert not m["running"] and not x.mode("Final")["running"]


def test_a_new_game_keeps_a_place_as_typed_and_off_keeps_tables_out(tmp_path, monkeypatch):
    x = Rig(tmp_path, monkeypatch, "attract_champions = off\n")
    t = x.pm.TYPES["tables"][0]
    x.pm.TYPES["new"] = [{"p": 0, "at": [(t, 900, 0)]}]
    x.page.st_begin()
    x.run(0.2)
    x.tap(True, True)
    x.g.ball = 1
    x.r.evt_game_starting()
    assert t["rows"] == [[900, "A"]] and x.page.st_cur is None
    x.over()
    n = len(x.tables)
    x.run(60)
    assert len(x.tables) == n


def test_the_places_and_the_file(tmp_path, monkeypatch):
    pm = Rig(tmp_path, monkeypatch).pm
    rows = [[50, "A"], [30, "B"]]
    assert pm.st_put(rows, 50, "C", 3) == 1 and rows == [[50, "A"], [50, "C"], [30, "B"]]
    assert pm.st_put(rows, 10, "D", 3) == -1 and pm.st_put(rows, 0, "D", 9) == -1
    assert pm.st_parse("# x\n5 AB\nbad\n9 \n", 5) == [[9, ""], [5, "AB"]]


def test_lebowski_draws_the_menu_and_the_table(tbl, monkeypatch):  # noqa: F811
    m, pm = tbl.m, tbl.pm
    made = []
    monkeypatch.setattr(m, "dp_boxes", lambda mode, at, texts: made.append(("boxes", at, texts)) or "b")
    monkeypatch.setattr(m, "dp_lines", lambda *a: made.append(("lines", a[1:])) or "l")
    page = m._state["page"]
    page.pad_show("GAME TYPE", "X", [], {"panel_color": "000000"}, "FLIPPERS TO CHOOSE - START TO PLAY")
    assert made.pop() == ("lines", ("GAME TYPE", "X", ["FLIPPERS TO CHOOSE", "START TO PLAY"]))
    page.pad_show("GAME TYPE", "X", [], {"panel_at": "10 10 50 50"}, "H")
    assert made.pop()[1] == (10, 10, 50, 50)
    t = {"m": {"cfg": {}, "name": "Final"}, "places": 5, "rows": [[7000, "ABC"], [5000, "DEF"]]}
    page.pad_table(t, 0)
    texts = [x[0] for x in made.pop()[2]]
    assert texts == ["FINAL HIGH SCORES", ">1.", "ABC", "7,000", "2.", "DEF", "5,000"]
    # a challenge game is one ball there too
    pm.TYPES.update(game={"name": "Final"}, over=True)
    tbl.main.ball, tbl.main.balls_per_game = 1, 1
    assert tbl.main.get_balls_per_game() == 1
    pm.TYPES.update(game=None, over=False)
    assert tbl.main.get_balls_per_game() == 10
